"""The three mailer adapters get identical preselected URLs and SMTP settings."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import distribution
from time import perf_counter
from typing import Callable

HOST = "127.0.0.1"
SENDER = "sender@example.org"
READER = "reader@example.org"


@dataclass(frozen=True)
class Source:
    name: str
    version: str
    repo: str
    commit: str
    files: dict[str, str]


# Each file digest was matched against the named upstream commit and installed wheel.
SOURCES = {
    "apprise": Source(
        "Apprise",
        "2.4.0",
        "caronc/apprise",
        "907757061745bbaf981923619f47dc3272b09735",
        {
            "apprise/plugins/email/base.py": "8ba8b86b0aa41197ebd924c3efd663fcbd4b8123abcd188561111c71ddae8b9c",
            "apprise/plugins/email/smtp.py": "f8ec0083bf8d29b430ab025d6593110d4bdc3a7be7080c105ce8500a30c7e61c",
        },
    ),
    "notifiers": Source(
        "Notifiers",
        "2.0.0",
        "liiight/notifiers",
        "0daf424ea9e89ff732d50134ae071d682abd9eb9",
        {
            "notifiers/providers/email.py": "cda028d148f7670b5d58dca07211583018d0f01b540fa0f9590f2b63413b264d",
        },
    ),
    "redmail": Source(
        "Red Mail",
        "0.6.0",
        "Miksus/red-mail",
        "8511afc4160723ea0440b6262a61fcb769229d02",
        {
            "redmail/email/sender.py": "232e8cdaf4a15f110d83f0655a77fbad1d01351f5180499d71b1fa527e8cd295",
        },
    ),
}


def verify_sources():
    for package, source in SOURCES.items():
        dist = distribution(package)
        if dist.version != source.version:
            raise ValueError(f"Install {package}=={source.version} for this comparison")
        for path, digest in source.files.items():
            data = dist.locate_file(path).read_bytes()
            if sha256(data).hexdigest() != digest:
                raise ValueError(
                    f"Source drift in {path}. Recheck upstream before comparing."
                )


def _apprise(port):
    from apprise.plugins.email import NotifyEmail

    client = NotifyEmail(
        host="example.org",
        port=port,
        smtp_host=HOST,
        from_addr=SENDER,
        targets=[READER],
        secure=False,
        format="text",
    )
    if (client.smtp_host, client.port) != (HOST, port):
        raise RuntimeError("Apprise did not select the local sink")

    def send(subject, link):
        return bool(client.notify(title=subject, body=link))

    return send, lambda: None


def _notifiers(port):
    from notifiers import get_notifier

    client = get_notifier("email")

    def send(subject, link):
        result = client.notify(
            subject=subject,
            message=link,
            host=HOST,
            port=port,
            to=READER,
            login=False,
            **{"from": SENDER},
        )
        return result.status == "Success"

    def close():
        if client.smtp_server:
            client.smtp_server.close()

    return send, close


def _redmail(port):
    from redmail import EmailSender

    client = EmailSender(host=HOST, port=port, use_starttls=False)

    def send(subject, link):
        client.send(subject=subject, text=link, receivers=[READER], sender=SENDER)
        return True

    return send, lambda: None


def _reference(port):
    from smtplib import SMTP
    from email.message import EmailMessage

    def send(subject, link):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = SENDER, READER, subject
        m.set_content(link)
        with SMTP(HOST, port, local_hostname="localhost", timeout=5) as c:
            return not c.send_message(m)

    return send, lambda: None


@dataclass
class Client:
    send: Callable[[str, str], bool]
    close: Callable[[], None]
    setup_ms: float


def configure(key: str, port: int) -> Client:
    factory = {
        "apprise": _apprise,
        "notifiers": _notifiers,
        "redmail": _redmail,
        "reference": _reference,
    }[key]
    start = perf_counter()
    send, close = factory(port)
    return Client(send, close, round(1000 * (perf_counter() - start), 3))
