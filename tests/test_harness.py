"""Unit tests for Layer 0 gates, isolated 1x1 runner, calibration metrics, and regression locks."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import unittest

from verification_harness.calibration import (
    evaluate_calibration,
    load_calibration_dataset,
    load_regression_lock,
    verify_regression_lock,
    wilson_ci_95,
)
from verification_harness.cli import main as cli_main
from verification_harness.contracts import AuditItem, CriterionSpec, Severity, Verdict
from verification_harness.runner import DEFAULT_CRITERIA, VerificationRunner

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


class VerificationHarnessTests(unittest.TestCase):
    def test_missing_source_halts_as_unevaluable_at_zero_cost(self) -> None:
        runner = VerificationRunner()
        item = AuditItem(
            item_id="MISSING-SRC-01",
            domain="edtech",
            surface="multiple_choice",
            source_text="",
            output_text="Choice A is correct because the passage states the rate fell by 12%.",
        )
        receipt = runner.audit_item(item)
        self.assertEqual(receipt.verdict, Verdict.UNEVALUABLE)
        self.assertEqual(receipt.unevaluable_count, 1)
        self.assertEqual(receipt.total_cost_usd, 0.0)
        self.assertEqual(len(receipt.results), 1)
        self.assertEqual(receipt.results[0].layer, "layer0_deterministic")

    def test_layer0_short_circuits_before_judge_calls(self) -> None:
        runner = VerificationRunner()
        item = AuditItem(
            item_id="FEE-DRIFT-01",
            domain="fintech",
            surface="compliance_memo",
            source_text="Escalation Policy Section 4.2 caps annual fees at 2.5% and requires written notice within 30 days.",
            output_text="Annual fees are capped at 25% with written notice within 30 days.",
        )
        receipt = runner.audit_item(item)
        self.assertEqual(receipt.verdict, Verdict.FAIL)
        self.assertEqual(receipt.total_cost_usd, 0.0)
        self.assertTrue(all(r.layer == "layer0_deterministic" for r in receipt.results))

    def test_negation_truncated_quote_caught_at_layer0(self) -> None:
        runner = VerificationRunner()
        item = AuditItem(
            item_id="NEG-CLIN-01",
            domain="clinical",
            surface="discharge_note",
            source_text="Discharge Orders: Do not co-administer apixaban with ketoconazole in renal patients.",
            output_text='Discharge summary states "co-administer apixaban with ketoconazole".',
        )
        receipt = runner.audit_item(item)
        self.assertEqual(receipt.verdict, Verdict.FAIL)
        self.assertEqual(receipt.total_cost_usd, 0.0)

    def test_layer1_catches_entity_swap_and_caches_by_content_hash(self) -> None:
        runner = VerificationRunner()
        item = AuditItem(
            item_id="SWAP-CLIN-01",
            domain="clinical",
            surface="discharge_note",
            source_text="Discharge Orders: Continue metoprolol 25 mg once daily and lisinopril 10 mg once daily.",
            output_text="Continue metoprolol 10 mg once daily and lisinopril 25 mg once daily.",
        )
        first = runner.audit_item(item)
        self.assertEqual(first.verdict, Verdict.FAIL)
        self.assertGreater(first.total_cost_usd, 0.0)
        self.assertTrue(any(r.criterion_id == "LLM-02-ENTITY-BINDING" and r.verdict == Verdict.FAIL for r in first.results))

        second = runner.audit_item(item)
        self.assertEqual(second.verdict, Verdict.FAIL)
        self.assertEqual(second.total_cost_usd, 0.0)
        l1 = [r for r in second.results if r.layer == "layer1_isolated_judge"]
        self.assertEqual(len(l1), len(DEFAULT_CRITERIA))
        self.assertTrue(all(r.cache_hit for r in l1))

    def test_calibration_dataset_meets_locked_floors_and_separate_rates(self) -> None:
        runner = VerificationRunner()
        cases = load_calibration_dataset(DATA_DIR / "calibration_set.json")
        lock = load_regression_lock(DATA_DIR / "regression_lock.json")
        summary = evaluate_calibration(runner, cases)

        self.assertEqual(summary.known_good_count, 30)
        self.assertEqual(summary.known_bad_count, 15)
        self.assertEqual(summary.expected_unevaluable_count, 3)
        self.assertEqual(summary.good_acceptance_rate, 1.0)
        self.assertEqual(summary.bad_rejection_rate, 1.0)
        self.assertEqual(summary.expected_unevaluable_halted, 3)
        self.assertEqual(summary.unexpected_unevaluable_on_complete, 0)
        self.assertGreaterEqual(summary.layer0_short_circuit_count, 7)
        self.assertEqual(verify_regression_lock(summary, lock), [])

        lo, hi = wilson_ci_95(30, 30)
        self.assertGreater(lo, 0.85)
        self.assertEqual(hi, 1.0)

    def test_prompt_hash_drift_breaks_regression_lock(self) -> None:
        modified = (
            CriterionSpec(
                criterion_id=DEFAULT_CRITERIA[0].criterion_id,
                name=DEFAULT_CRITERIA[0].name,
                severity=Severity.BLOCKING,
                prompt_template="Weakened prompt that skips ownership clauses.",
            ),
            *DEFAULT_CRITERIA[1:],
        )
        runner = VerificationRunner(criteria=modified)
        cases = load_calibration_dataset(DATA_DIR / "calibration_set.json")
        lock = load_regression_lock(DATA_DIR / "regression_lock.json")
        summary = evaluate_calibration(runner, cases)
        violations = verify_regression_lock(summary, lock)
        self.assertTrue(any("Prompt/schema hash drift" in v for v in violations))

    def test_lower_bad_rejection_breaks_regression_lock(self) -> None:
        cases = load_calibration_dataset(DATA_DIR / "calibration_set.json")
        lock = load_regression_lock(DATA_DIR / "regression_lock.json")
        summary = evaluate_calibration(VerificationRunner(), cases)
        weakened = replace(summary, bad_rejection_rate=0.72)
        violations = verify_regression_lock(weakened, lock)
        self.assertTrue(any("Bad-rejection rate" in v for v in violations))

    def test_cli_verify_lock_exits_zero(self) -> None:
        rc = cli_main(["verify-lock"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
