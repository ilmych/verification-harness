"""Known-good, planted failure, missing evidence, and scorecard checks."""

from __future__ import annotations

import asyncio
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from email.message import EmailMessage
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from verification_harness.cli import main
from verification_harness.lab import assess, evaluate, examples, render, summarize
from verification_harness.lab.benchmark import (
    Inbox,
    Portal,
    observe,
    score_steps,
    trial,
)
from verification_harness.lab.receipts import validate_trial
from verification_harness.lab.senders import READER


def recorded():
    path = Path(__file__).parents[1] / "data/delivery/smtp-v1.json"
    return json.loads(path.read_text(encoding="utf8"))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.good = deepcopy(examples()["clean"])

    def test_four_cases_use_same_evaluator(self):
        cases = examples()
        targets = {
            "clean": "pass",
            "stale": "fail",
            "duplicate": "fail",
            "receipt": "unevaluable",
        }
        self.assertEqual({k: evaluate(cases[k])["verdict"] for k in targets}, targets)
        self.assertEqual(evaluate(cases["stale"])["checks"]["version"], "fail")
        self.assertEqual(evaluate(cases["duplicate"])["checks"]["copies"], "fail")
        self.assertEqual(
            set(evaluate(cases["receipt"])["checks"].values()), {"unevaluable"}
        )

    def test_no_false_green_with_partial_or_contradictory_inputs(self):
        for key in (
            "destination",
            "access",
            "version",
            "copies",
            "attempts",
            "window_closed",
        ):
            with self.subTest(key=key):
                row = deepcopy(self.good)
                del row["observed"][key]
                self.assertEqual(evaluate(row)["verdict"], "unevaluable")
        self.good["observed"]["access"] = False
        self.good["observed"].pop("version")
        self.assertEqual(evaluate(self.good)["verdict"], "fail")

    def test_marker_without_confirmed_access_is_not_a_readback(self):
        stale = examples()["stale"]
        del stale["observed"]["access"]
        result = assess(stale)
        self.assertEqual(result["checks"]["version"], "unevaluable")
        self.assertEqual(result["verdict"], "unevaluable")
        stale["observed"]["access"] = True
        self.assertEqual(assess(stale)["verdict"], "fail")

    def test_retry_and_window(self):
        for partial in [dict(attempts=1), dict(window_closed=False), dict(attempts=0)]:
            obs = self.good["observed"] | partial
            self.assertEqual(
                evaluate(self.good | {"observed": obs})["checks"]["copies"],
                "unevaluable",
            )
        self.good["observed"]["copies"] = 0
        self.assertEqual(evaluate(self.good)["verdict"], "fail")
        self.good["observed"].update(window_closed=False, copies=2)
        self.assertEqual(evaluate(self.good)["verdict"], "fail")

    def test_strict_types_and_wrong_destination(self):
        for key, value in [
            ("access", "true"),
            ("copies", True),
            ("copies", -1),
            ("copies", 1.5),
            ("attempts", "2"),
            ("window_closed", 1),
            ("wrong_key", True),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                evaluate(self.good | {"observed": {key: value}})
        self.good["observed"]["destination"] = "elsewhere@example.org"
        self.assertEqual(evaluate(self.good)["checks"]["destination"], "fail")

    def test_other_rubrics_cannot_pass_on_missing_values(self):
        for key in ("artifact", "record"):
            case = examples()[key]
            self.assertEqual(evaluate(case)["verdict"], "pass")
            self.assertEqual(
                evaluate(case | {"expected": {}})["verdict"], "unevaluable"
            )
            self.assertEqual(
                evaluate(case | {"observed": {}})["verdict"], "unevaluable"
            )

    def test_outcome_separate_from_automation(self):
        steps = {
            key: {"state": "auto", "evidence": "local test trace"}
            for key in ("select", "send", "verify", "deduplicate")
        }
        steps["verify"]["state"] = "manual"
        result = assess(self.good | {"steps": steps})
        self.assertEqual((result["verdict"], result["score"]), ("pass", 3))
        steps["send"]["evidence"] = ""
        self.assertIsNone(assess(self.good | {"steps": steps})["score"])
        self.assertIsNone(assess(self.good | {"steps": {}})["score"])
        steps["send"]["evidence"] = "message in inbox"
        self.assertEqual(assess(examples()["duplicate"] | {"steps": steps})["score"], 2)

    def test_mixed_trials_never_average_away_failure(self):
        with self.assertRaises(ValueError):
            summarize([])
        result = summarize([self.good, examples()["duplicate"], examples()["receipt"]])
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["checks"]["copies"], "fail")
        self.assertIsNone(result["score"])

    def test_unsafe_json_cannot_end_data_block(self):
        tag = "--><script>alert(7)</script><!--"
        doc = render(recorded() | {"label": tag})
        self.assertNotIn(tag, doc)
        data = json.loads(doc.split("DATA:BEGIN", 1)[1].split("DATA:END", 1)[0])
        self.assertEqual(data["run"]["label"], tag)
        self.assertNotIn("innerHTML", doc)

    def test_no_missing_or_conflicting_benchmark_data(self):
        for field, bad in [("rounds", 1), ("rows", []), ("watch_ms", 0)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                render(recorded() | {field: bad})
        for kind in (
            "no retry",
            "source",
            "fault",
            "summary",
            "zero",
            "step",
            "alert",
            "timer",
            "id",
            "recovery",
        ):
            run = recorded()
            row = run["rows"][0]
            first = row["trials"][0]
            if kind == "no retry":
                first["events"].pop(1)
            elif kind == "source":
                row["commit"] = "0" * 40
            elif kind == "fault":
                row["revoked"][0]["http"] = [200, 200]
            elif kind == "summary":
                row["summary"]["score"] = 4
            elif kind == "zero":
                row["revoked"] = []
            elif kind == "step":
                first["steps"]["select"]["state"] = "auto"
                row["summary"] = summarize(row["trials"])
            elif kind == "alert":
                run["rows"][-1]["revoked"][0]["alerts"].clear()
            elif kind == "timer":
                first["window_ms"] = 1
            elif kind == "recovery":
                row["revoked"][0]["recovery"] = None
            elif kind == "id":
                first["id"] = row["revoked"][0]["id"]
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                render(run)

    def test_benchmark_recipient_and_fault_observations(self):
        run = recorded()
        self.assertEqual((run["rounds"], run["watch_ms"]), (3, 1000))
        self.assertEqual(
            [r["id"] for r in run["rows"]],
            ["apprise", "notifiers", "redmail", "reference"],
        )
        for row in run["rows"]:
            control = row["id"] == "reference"
            count = 1 if control else 2
            self.assertEqual(row["summary"]["score"], 4 if control else 1)
            self.assertEqual(row["summary"]["verdict"], "pass" if control else "fail")
            for normal, revoked in zip(row["trials"], row["revoked"], strict=True):
                self.assertEqual(normal["http"], [200] * count)
                self.assertEqual(normal["observed"]["version"], "weekly-brief-v3")
                self.assertEqual(revoked["http"], [403] * count)
                self.assertEqual(bool(revoked["alerts"]), control)
                self.assertEqual(revoked["recovery"]["http"], [200] * count)
                for case in (normal, revoked):
                    self.assertEqual(
                        case["observed"]["destination"], "reader@example.org"
                    )
                    self.assertEqual(case["observed"]["copies"], count)
                    self.assertEqual(case["accepted"], count)
                    self.assertEqual(
                        case["recipient_requests_before_audit"], 2 if control else 0
                    )

    def test_changed_subject_retry_is_still_a_duplicate(self):
        inbox = Inbox()

        def send(subject, link):
            title, body = next(attempts)
            message = EmailMessage()
            message["Subject"] = title.format(subject)
            message.set_content(body.format(link))
            envelope = SimpleNamespace(content=message.as_bytes(), rcpt_tos=[READER])
            asyncio.run(inbox.handle_DATA(None, None, envelope))
            return True

        with Portal() as portal:
            for title, body, status in [
                ("Re: {}", "{}", 200),
                ("Entirely different subject", "{}", 200),
                ("Re: {}", "unrecognized link", 0),
            ]:
                with self.subTest(subject=title, body=body):
                    attempts = iter([("{}", "{}"), (title, body)])
                    case = trial(
                        "mailer",
                        SimpleNamespace(send=send),
                        inbox,
                        portal,
                        denied=False,
                        watch_ms=0,
                    )
                    self.assertEqual(case["envelopes"], 2)
                    self.assertEqual(case["http"], [200, status])
                    self.assertEqual(assess(case)["checks"]["copies"], "fail")

    def test_unrelated_alert_cannot_verify_revoked_access(self):
        run = recorded()
        row = run["rows"][-1]
        normal, revoked = row["trials"][0], row["revoked"][0]
        for alert in revoked["alerts"]:
            alert["message"] = "Sender returned failure"
        for event in revoked["events"]:
            if event["event"] == "Local alert":
                event["reason"] = "Sender returned failure"
        with self.subTest(check="credit"):
            self.assertEqual(
                score_steps("reference", normal, revoked)["verify"]["state"], "manual"
            )
        with self.subTest(check="receipt"), self.assertRaises(ValueError):
            validate_trial(revoked, True, True, run["watch_ms"], set())

    def test_revocation_alert_requires_a_denied_workflow_read(self):
        row = recorded()["rows"][-1]
        revoked = row["revoked"][0]
        for event in revoked["events"]:
            if event["event"] == "Control readback":
                event["http"] = [200]
        steps = score_steps("reference", row["trials"][0], revoked)
        self.assertEqual(steps["verify"]["state"], "manual")

    def test_control_reads_must_follow_their_own_attempts(self):
        for order in ((1, 0, 2, 3), (0, 2, 1, 3), (0, 1, 3, 2)):
            run = recorded()
            events = run["rows"][-1]["trials"][0]["events"]
            # Keep all timestamps monotonic, including the quiet window.
            events[:-1] = [
                events[i] | {"ms": slot["ms"]}
                for i, slot in zip(order, events[:-1], strict=True)
            ]
            with self.subTest(order=order), self.assertRaises(ValueError):
                render(run)

    def test_summary_does_not_accept_booleans_as_numbers(self):
        for key in ("score", "send", "verify"):
            run = recorded()
            summary = run["rows"][0]["summary"]
            totals = summary if key == "score" else summary["points"]
            totals[key] = bool(totals[key])
            with self.subTest(key=key), self.assertRaises(ValueError):
                render(run)

    def test_invalid_benchmark_options_leave_audit_hooks_untouched(self):
        for option, value in [
            ("--rounds", "0"),
            ("--rounds", "21"),
            ("--watch-ms", "99"),
            ("--watch-ms", "10001"),
        ]:
            with (
                self.subTest(option=option, value=value),
                patch("sys.addaudithook") as install,
            ):
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                    main(["benchmark", "--output", "unused.json", option, value])
                self.assertEqual(exc.exception.code, 2)
                install.assert_not_called()

    def test_scorecard_cli_renders_saved_run_and_rejects_empty_rows(self):
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            source = Path(folder) / "run.json"
            html = Path(folder) / "lab.html"
            args = ["scorecard", str(source), "--html", str(html)]
            source.write_text(json.dumps(recorded() | {"rows": []}), encoding="utf8")
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                main(args)
            self.assertEqual(exc.exception.code, 2)
            self.assertFalse(html.exists())
            source.write_text(json.dumps(recorded()), encoding="utf8")
            self.assertEqual(main(args), 0)
            self.assertEqual(html.read_text(encoding="utf8"), render(recorded()))

    def test_reader_never_follows_unrecognized_link(self):
        with Portal() as portal:
            targets = portal.create("case", False)
            for dest, link in (
                (READER, "https://example.org"),
                ("wrong@example.org", targets["v3"]),
            ):
                observed, statuses = observe([((dest,), link)], portal, targets)
                self.assertNotIn(200, statuses)
                self.assertIsNone(observed["version"])
            self.assertEqual(portal.requests, [])
