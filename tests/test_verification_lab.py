"""Known-good, planted failure, missing evidence, and scorecard checks."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import unittest

from verification_harness.lab import assess, evaluate, examples, render, summarize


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

    def test_reader_never_follows_unrecognized_link(self):
        from verification_harness.lab.benchmark import Portal, observe
        from verification_harness.lab.senders import READER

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
