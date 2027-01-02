"""Check internal consistency before recording or displaying a measured v1 run.

This checks the recorded observations against one another, not authorship.
The optional SMTP clients are imported only when collecting a new benchmark.
"""

from dataclasses import asdict
from datetime import datetime
import math

from . import assess, summarize
from .benchmark import (
    BRIEFS,
    VERSION,
    detected_revocation,
    score_steps,
    validate_options,
)
from .senders import READER, SOURCES


def require(condition, message):
    if not condition:
        raise ValueError(message)


def elapsed(value):
    require(
        type(value) in (float, int) and math.isfinite(value) and value >= 0,
        "Invalid time",
    )
    return value


def validate_trial(case, denied, control, watch_ms, seen):
    require(
        case["rubric"] == "delivery"
        and case["expected"] == {"destination": READER, "version": BRIEFS[VERSION]},
        "Wrong benchmark target",
    )
    uid = case["id"]
    require(
        isinstance(uid, str) and uid.strip() and uid not in seen,
        "Missing or repeated trial ID",
    )
    seen.add(uid)
    result = assess(case)
    obs = case["observed"]
    require(
        obs["attempts"] == 2 and obs["window_closed"] is True, "Missing completed retry"
    )
    events = case["events"]
    times = [elapsed(e["ms"]) for e in events]
    require(len(times) >= 3 and sorted(times) == times, "Missing or unordered events")
    require(
        times[-2] + watch_ms - 0.02 <= elapsed(case["window_ms"]) <= times[-1],
        "Window closed early or inspection logged before the deadline",
    )
    actions = [
        e
        for e in events
        if e["event"] in {"Send returned", "Existing delivery ID found"}
    ]
    require([e["attempt"] for e in actions] == [1, 2], "Missing attempt")
    sends = [e for e in actions if e["event"] == "Send returned"]
    require(
        all(type(e["accepted"]) is bool for e in sends)
        and sum(e["accepted"] for e in sends) == case["accepted"]
        and (control or len(sends) == 2),
        "Send receipts disagree with attempts",
    )
    count = obs["copies"]
    envelopes = case["envelopes"]
    destinations = {
        addr.strip()
        for addr in (obs.get("destination") or "").split(", ")
        if addr.strip()
    }
    codes = case["http"]
    status = 403 if denied else 200
    require(
        type(envelopes) is int
        and envelopes >= count > 0
        and READER in destinations
        and (envelopes == count or len(destinations) > 1)
        and len(codes) == count
        and codes == [status] * count
        and obs["access"] is (not denied)
        and (not denied or obs["version"] is None),
        "Missing or conflicting recipient evidence",
    )
    audit = events[-1]
    require(
        audit["event"] == "Independent recipient check"
        and audit["http"] == codes
        and type(audit["copies"]) is int
        and audit["copies"] == count,
        "Independent check disagrees with recorded results",
    )
    if denied:
        recovery = case["recovery"]
        require(
            recovery["http"] == [200] * count
            and type(recovery["copies"]) is int
            and recovery["copies"] == count
            and recovery["version"] == BRIEFS[VERSION]
            and elapsed(recovery["ms"]) >= times[-1]
            and recovery["action"]
            == "Restore reader access and reopen the original link",
            "Missing or unsuccessful operator recovery",
        )
    else:
        require(case["recovery"] is None, "Unexpected recovery during a normal trial")
    reads = [e for e in events if e["event"] == "Control readback"]
    require(
        len(reads) == (2 if control else 0)
        and all(
            e["http"] == [status] and type(e["copies"]) is int and e["copies"] == 1
            for e in reads
        )
        and case["recipient_requests_before_audit"] == len(reads),
        "Inconsistent workflow readback",
    )
    signals = [e for e in events if e["event"] == "Local alert"]
    alerts = case["alerts"]
    require(
        len(signals) == len(alerts)
        and all(
            a["message"] == e["reason"] and e["ms"] == elapsed(a["ms"])
            for e, a in zip(signals, alerts)
        ),
        "Alert log disagrees with events",
    )
    if control:
        require(
            [e["event"] for e in events if e["event"] != "Local alert"]
            == [
                "Send returned",
                "Control readback",
                "Existing delivery ID found",
                "Control readback",
                "Independent recipient check",
            ],
            "Expected a control readback after each attempt",
        )
        require(
            case["accepted"] == 1
            and count == 1
            and result["checks"]["destination"] == "pass"
            and (detected_revocation(case) if denied else not alerts)
            and result["verdict"] == ("fail" if denied else "pass"),
            "Reference control failed",
        )


def validate_run(run):
    try:
        require(
            isinstance(run, dict) and run["version"] == 1, "Expected a v1 delivery run"
        )
        datetime.fromisoformat(run["started"])
        rounds, watch_ms = run["rounds"], run["watch_ms"]
        validate_options(rounds, watch_ms)
        require(isinstance(run["python"], str) and run["python"], "Missing runtime")
        rows = run["rows"]
        require(
            isinstance(rows, list)
            and [r["id"] for r in rows] == [*SOURCES, "reference"],
            "Expected the three pinned tools and the control",
        )
        seen = set()
        for row in rows:
            key = row["id"]
            control = key == "reference"
            source = (
                {"name": "Reference", "version": "1", "repo": None, "commit": None}
                if control
                else asdict(SOURCES[key])
            )
            require(
                all(row[k] == v for k, v in source.items()) and not row.get("manual"),
                "Source does not match the pinned comparison",
            )
            elapsed(row["setup_ms"])
            require(
                isinstance(row["work"], str) and row["work"].strip(),
                "Missing work description",
            )
            trials, failures = row["trials"], row["revoked"]
            require(
                len(trials) == len(failures) == rounds, "Missing trial or fault run"
            )
            for normal, revoked in zip(trials, failures, strict=True):
                validate_trial(normal, False, control, watch_ms, seen)
                validate_trial(revoked, True, control, watch_ms, seen)
                require(
                    normal["steps"] == score_steps(key, normal, revoked),
                    "Unsupported step credit",
                )
            summary = row["summary"]
            totals = [summary["score"], *summary["points"].values()]
            require(
                all(v is None or type(v) is int for v in totals)
                and summarize(trials) == summary,
                "Stored totals disagree with evidence",
            )
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError("Malformed or incomplete v1 run") from exc
