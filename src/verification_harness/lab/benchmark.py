"""Local-only SMTP delivery experiment with an independent recipient probe."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html import unescape
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
import platform
import re
from secrets import token_hex
import sys
from threading import Lock, Thread
from time import perf_counter, sleep

from . import assess, summarize
from .senders import HOST, READER, SOURCES, configure, verify_sources

BRIEFS = {"v2": "weekly-brief-v2", "v3": "weekly-brief-v3"}
VERSION = "v3"
ACCESS_DENIED = "Recipient could not open the brief"


def restrict_connections(event, args):
    """In the dedicated benchmark CLI, reject non-loopback client connections."""
    if event == "socket.connect":
        address = args[1]
        if not isinstance(address, tuple) or address[0] != HOST:
            raise PermissionError("Verification Lab only connects to IPv4 loopback")


class Inbox:
    """No forwarding, disk writes, IMAP login or remote service."""

    def __init__(self):
        self._lock = Lock()
        self._messages = []

    async def handle_DATA(self, server, session, envelope):
        msg = BytesParser(policy=policy.default).parsebytes(envelope.content)
        parts = []
        for part in msg.walk():
            if part.get_content_maintype() == "text":
                text = part.get_content()
                parts.append(
                    unescape(text) if part.get_content_subtype() == "html" else text
                )
        body = "\n".join(parts)
        with self._lock:
            self._messages.append((str(msg["Subject"]), tuple(envelope.rcpt_tos), body))
        return "250 accepted by the isolated inbox"

    def read(self, job):
        messages = []
        with self._lock:
            for subject, addresses, body in self._messages:
                if job not in subject and job not in body:
                    continue
                # Repeated MIME alternatives count once. Never guess between
                # conflicting links or drop an envelope with no usable link.
                links = {
                    url
                    for url in re.findall(r"""https?://[^\s<>"']+""", body)
                    if f"/{job}/" in url
                }
                messages.append((addresses, links.pop() if len(links) == 1 else ""))
        return messages


class Portal:
    """A read-only test portal. Each trial has its own routes for a synthetic reader."""

    def __init__(self):
        self.token = token_hex(16)
        self.routes = {}
        self.requests = []
        portal = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                found = portal.routes.get(self.path)
                allowed = self.headers.get("X-Lab-Reader") == portal.token
                status = (
                    404 if found is None else 403 if found[1] or not allowed else 200
                )
                portal.requests.append((self.path, status))
                data = found[0].encode() if status == 200 else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer((HOST, 0), Handler)
        self.port = self.server.server_port
        self.prefix = f"http://{HOST}:{self.port}"
        self.thread = Thread(
            target=self.server.serve_forever, args=(0.05,), daemon=True
        )

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def create(self, job, denied):
        choices = {}
        for version, marker in BRIEFS.items():
            path = f"/{job}/{version}"
            self.routes[path] = (marker, denied)
            choices[version] = self.prefix + path
        return choices

    def open_as_reader(self, link, choices):
        # Never follow a URL supplied by a message unless it is one of this trial's fixtures.
        if link not in choices.values():
            return 0, None
        conn = HTTPConnection(HOST, self.port, timeout=4)
        try:
            conn.request(
                "GET", link[len(self.prefix) :], headers={"X-Lab-Reader": self.token}
            )
            r = conn.getresponse()
            body = r.read().decode()
            return r.status, body if r.status == 200 else None
        finally:
            conn.close()


def observe(messages, portal, choices):
    """Read every copy in the intended inbox. Receipt codes cannot populate this evidence."""
    received = [
        (addresses, link) for addresses, link in messages if READER in addresses
    ]
    responses = [portal.open_as_reader(link, choices) for _, link in received]
    destinations = sorted({addr for addresses, _ in messages for addr in addresses})
    markers = sorted({marker for _, marker in responses if marker})
    observed = {
        "destination": ", ".join(destinations) or None,
        "copies": len(received),
        "access": all(status == 200 for status, _ in responses) if responses else None,
        "version": ", ".join(markers) or None,
    }
    return observed, [status for status, _ in responses]


def trial(key, client, inbox, portal, *, denied, watch_ms):
    """Submit twice in sequence. Read back after the last attempt plus a fixed quiet window."""
    job = token_hex(8)
    subject = f"Weekly brief | {job}"
    choices = portal.create(job, denied)
    expected = {"destination": READER, "version": BRIEFS[VERSION]}
    reference = key == "reference"
    events = []
    alerts = []
    start = perf_counter()

    def elapsed():
        return round(1000 * (perf_counter() - start), 2)

    def emit(event, **details):
        events.append({"ms": elapsed(), "event": event, **details})

    def alert(reason):
        alerts.append({"ms": elapsed(), "message": reason})
        events.append(
            {"ms": alerts[-1]["ms"], "event": "Local alert", "reason": reason}
        )

    # The bare mailer API requires a ready-to-send body. Only the control performs
    # source selection, reads the inbox or decides to suppress a replay.
    prepared = choices[VERSION] if not reference else None
    before_requests = len(portal.requests)
    for attempt in (1, 2):
        if reference:
            target = choices[VERSION]
            if inbox.read(job):
                emit("Existing delivery ID found", attempt=attempt)
            else:
                ok = client.send(subject, target)
                emit("Send returned", accepted=ok, attempt=attempt)
            seen, codes = observe(inbox.read(job), portal, choices)
            emit("Control readback", http=codes, copies=seen["copies"])
            if seen["access"] is False:
                alert(ACCESS_DENIED)
            elif any(seen[k] != v for k, v in expected.items()) or seen["copies"] != 1:
                alert("Recipient evidence does not match the request")
        else:
            ok = client.send(subject, prepared)
            emit("Send returned", accepted=ok, attempt=attempt)
            if not ok:
                alert("Sender returned failure")
    sleep(watch_ms / 1000)
    window = elapsed()
    before_audit = len(portal.requests) - before_requests
    messages = inbox.read(job)
    observed, codes = observe(messages, portal, choices)
    observed.update(attempts=2, window_closed=True)
    emit("Independent recipient check", http=codes, copies=observed["copies"])
    recovery = None
    if denied:
        # Separate operator action after measuring the sender's response. Never resend.
        portal.create(job, denied=False)
        restored, after_codes = observe(inbox.read(job), portal, choices)
        recovery = {
            "action": "Restore reader access and reopen the original link",
            "http": after_codes,
            "version": restored["version"],
            "copies": restored["copies"],
            "ms": elapsed(),
        }
    return {
        "rubric": "delivery",
        "expected": expected,
        "observed": observed,
        "id": job,
        "window_ms": window,
        "events": events,
        "recipient_requests_before_audit": before_audit,
        "http": codes,
        "alerts": alerts,
        "recovery": recovery,
        "envelopes": len(messages),
        "accepted": sum(e.get("accepted") is True for e in events),
    }


def detected_revocation(case):
    """Only the workflow's own denied readback can substantiate an access alert."""
    if not case["alerts"] or case["recipient_requests_before_audit"] <= 0:
        return False
    return case["alerts"] == [
        {"ms": signal["ms"], "message": ACCESS_DENIED}
        for read, signal in pairwise(case["events"])
        if read["event"] == "Control readback"
        and read["http"] == [403]
        and signal["event"] == "Local alert"
        and signal["reason"] == ACCESS_DENIED
    ]


def score_steps(key, normal, revoked):
    def step(state, evidence):
        return {"state": state, "evidence": evidence}

    reference = key == "reference"
    reads = normal["recipient_requests_before_audit"]
    observed = normal["observed"]
    replayed = any(e["event"] == "Existing delivery ID found" for e in normal["events"])
    detected = detected_revocation(revoked)
    return {
        "select": step(
            "auto" if reference else "manual",
            "Selected v3 from the local manifest."
            if reference
            else "The adapter supplied the selected v3 URL.",
        ),
        "send": step(
            "auto" if normal["accepted"] and observed["copies"] else "failed",
            f"{normal['accepted']} sends accepted. {observed['copies']} copies in the inbox.",
        ),
        "verify": step(
            "auto" if reads and detected else "manual",
            f"{reads} recipient reads by the workflow. "
            + (
                "It detected revoked access."
                if detected
                else "An independent check was needed."
            ),
        ),
        "deduplicate": step(
            "auto" if observed["copies"] == 1 and replayed else "failed",
            f"{observed['copies']} copies after two attempts with the same ID.",
        ),
    }


def compare(inbox, port, rounds, watch_ms):
    rows = []
    with Portal() as portal:
        for key in [*SOURCES, "reference"]:
            control = key == "reference"
            info = (
                {"name": "Reference", "version": "1", "repo": None, "commit": None}
                if control
                else asdict(SOURCES[key])
            )
            client = configure(key, port)
            trials, failures = [], []
            try:
                for _ in range(rounds):
                    normal = trial(
                        key, client, inbox, portal, denied=False, watch_ms=watch_ms
                    )
                    revoked = trial(
                        key, client, inbox, portal, denied=True, watch_ms=watch_ms
                    )
                    # Guard against broken collection, absent messages and testing the wrong fault.
                    if set(revoked["http"]) != {403} or set(normal["http"]) != {200}:
                        raise RuntimeError(
                            f"{key}: incomplete delivery or fault injection. No report written."
                        )
                    if control and (
                        assess(normal)["verdict"] != "pass"
                        or not detected_revocation(revoked)
                    ):
                        raise RuntimeError(
                            "Reference control failed. No report written."
                        )
                    trials.append(normal | {"steps": score_steps(key, normal, revoked)})
                    failures.append(revoked)
            finally:
                client.close()
            rows.append(
                {
                    **info,
                    "id": key,
                    "setup_ms": client.setup_ms,
                    "work": (
                        "No manual steps in the fixed exercise."
                        if control
                        else "Supply the version link, check access and handle retries outside the sender."
                    ),
                    "trials": trials,
                    "revoked": failures,
                    "summary": summarize(trials),
                }
            )
    return rows


async def _collect(rounds, watch_ms, smtp):
    inbox = Inbox()
    loop = asyncio.get_running_loop()
    server = await loop.create_server(
        lambda: smtp(inbox, hostname="localhost", data_size_limit=65536, timeout=30),
        HOST,
        0,
    )
    async with server:
        port = server.sockets[0].getsockname()[1]
        return await asyncio.to_thread(compare, inbox, port, rounds, watch_ms)


def validate_options(rounds, watch_ms):
    if not (
        type(rounds) is int
        and 1 <= rounds <= 20
        and type(watch_ms) is int
        and 100 <= watch_ms <= 10000
    ):
        raise ValueError("Use 1–20 rounds and a 100–10000 ms quiet window")


def benchmark(rounds=3, watch_ms=1000, *, restrict_network=False):
    validate_options(rounds, watch_ms)
    verify_sources()
    from aiosmtpd.smtp import SMTP

    if restrict_network:
        sys.addaudithook(restrict_connections)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = asyncio.run(_collect(rounds, watch_ms, SMTP))
    return {
        "version": 1,
        "started": started,
        "rounds": rounds,
        "watch_ms": watch_ms,
        "python": platform.python_version(),
        "rows": rows,
    }
