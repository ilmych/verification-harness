"""Held-out calibration metrics (separate good-acceptance and bad-rejection rates,
Wilson 95% confidence intervals, surface-split reporting) and content-hashed regression locks.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

from .contracts import AuditItem, LabeledCalibrationCase, RegressionLock, Verdict
from .runner import VerificationRunner


def wilson_ci_95(successes: int, total: int) -> tuple[float, float]:
    """95% Wilson score interval (exact behavior even on small calibration samples n=15..50)."""
    if total <= 0:
        return (0.0, 0.0)
    z = 1.959963984540054
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


@dataclass(frozen=True)
class CalibrationSummary:
    total_cases: int
    known_good_count: int
    known_good_accepted: int
    good_acceptance_rate: float
    good_acceptance_ci95: tuple[float, float]
    known_bad_count: int
    known_bad_rejected: int
    bad_rejection_rate: float
    bad_rejection_ci95: tuple[float, float]
    expected_unevaluable_count: int
    expected_unevaluable_halted: int
    unexpected_unevaluable_on_complete: int
    layer0_short_circuit_count: int
    total_cost_usd: float
    projected_cost_per_10k_usd: float
    by_surface: dict[str, dict[str, Any]]
    by_domain: dict[str, dict[str, Any]]
    criteria_hashes: dict[str, str]
    mismatches: tuple[dict[str, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_cases": self.total_cases,
            "known_good": {
                "n": self.known_good_count,
                "accepted": self.known_good_accepted,
                "acceptance_rate": round(self.good_acceptance_rate, 4),
                "ci95": list(self.good_acceptance_ci95),
            },
            "known_bad": {
                "n": self.known_bad_count,
                "rejected": self.known_bad_rejected,
                "rejection_rate": round(self.bad_rejection_rate, 4),
                "ci95": list(self.bad_rejection_ci95),
            },
            "input_readiness_halts": {
                "expected": self.expected_unevaluable_count,
                "halted": self.expected_unevaluable_halted,
                "unexpected_on_complete_items": self.unexpected_unevaluable_on_complete,
            },
            "economics": {
                "layer0_short_circuited_bad_items": self.layer0_short_circuit_count,
                "calibration_run_cost_usd": round(self.total_cost_usd, 6),
                "projected_cost_per_10k_items_usd": round(self.projected_cost_per_10k_usd, 2),
            },
            "by_surface": self.by_surface,
            "by_domain": self.by_domain,
            "criteria_hashes": self.criteria_hashes,
            "mismatches": list(self.mismatches),
        }


def load_calibration_dataset(path: Path) -> list[LabeledCalibrationCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: list[LabeledCalibrationCase] = []
    for row in raw["cases"]:
        item = AuditItem(
            item_id=row["item_id"],
            domain=row["domain"],
            surface=row["surface"],
            source_text=row["source_text"],
            output_text=row["output_text"],
            metadata=row.get("metadata", {}),
        )
        cases.append(
            LabeledCalibrationCase(
                item=item,
                expected_verdict=Verdict(row["expected_verdict"]),
                defect_category=row.get("defect_category", "none"),
            )
        )
    return cases


def load_regression_lock(path: Path) -> RegressionLock:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return RegressionLock(
        schema_version=raw["schema_version"],
        criteria_hashes=dict(raw["criteria_hashes"]),
        min_good_acceptance_rate=float(raw["min_good_acceptance_rate"]),
        min_bad_rejection_rate=float(raw["min_bad_rejection_rate"]),
        max_unevaluable_rate_on_complete=float(raw["max_unevaluable_rate_on_complete"]),
    )


def evaluate_calibration(runner: VerificationRunner, cases: list[LabeledCalibrationCase]) -> CalibrationSummary:
    known_good_n = 0
    known_good_ok = 0
    known_bad_n = 0
    known_bad_caught = 0
    exp_uneval_n = 0
    exp_uneval_ok = 0
    unexpected_uneval = 0
    short_circuited = 0
    total_cost = 0.0
    mismatches: list[dict[str, str]] = []

    by_surface: dict[str, dict[str, int]] = {}
    by_domain: dict[str, dict[str, int]] = {}

    def _bucket(mapping: dict[str, dict[str, int]], key: str) -> dict[str, int]:
        if key not in mapping:
            mapping[key] = {"n": 0, "matched": 0, "good_n": 0, "good_accepted": 0, "bad_n": 0, "bad_rejected": 0}
        return mapping[key]

    for case in cases:
        receipt = runner.audit_item(case.item)
        total_cost += receipt.total_cost_usd
        matched = receipt.verdict == case.expected_verdict

        sb = _bucket(by_surface, case.item.surface)
        db = _bucket(by_domain, case.item.domain)
        sb["n"] += 1
        db["n"] += 1
        if matched:
            sb["matched"] += 1
            db["matched"] += 1
        else:
            mismatches.append(
                {
                    "item_id": case.item.item_id,
                    "expected": case.expected_verdict.value,
                    "got": receipt.verdict.value,
                    "defect_category": case.defect_category,
                }
            )

        used_layer1 = any(r.layer == "layer1_isolated_judge" for r in receipt.results)
        if case.expected_verdict == Verdict.FAIL and receipt.verdict == Verdict.FAIL and not used_layer1:
            short_circuited += 1

        if case.expected_verdict == Verdict.PASS:
            known_good_n += 1
            sb["good_n"] += 1
            db["good_n"] += 1
            if receipt.verdict == Verdict.PASS:
                known_good_ok += 1
                sb["good_accepted"] += 1
                db["good_accepted"] += 1
            elif receipt.verdict == Verdict.UNEVALUABLE:
                unexpected_uneval += 1
        elif case.expected_verdict == Verdict.FAIL:
            known_bad_n += 1
            sb["bad_n"] += 1
            db["bad_n"] += 1
            if receipt.verdict == Verdict.FAIL:
                known_bad_caught += 1
                sb["bad_rejected"] += 1
                db["bad_rejected"] += 1
            elif receipt.verdict == Verdict.UNEVALUABLE:
                unexpected_uneval += 1
        elif case.expected_verdict == Verdict.UNEVALUABLE:
            exp_uneval_n += 1
            if receipt.verdict == Verdict.UNEVALUABLE:
                exp_uneval_ok += 1

    good_rate = known_good_ok / known_good_n if known_good_n else 0.0
    bad_rate = known_bad_caught / known_bad_n if known_bad_n else 0.0
    per_item_cost = total_cost / len(cases) if cases else 0.0

    return CalibrationSummary(
        total_cases=len(cases),
        known_good_count=known_good_n,
        known_good_accepted=known_good_ok,
        good_acceptance_rate=good_rate,
        good_acceptance_ci95=wilson_ci_95(known_good_ok, known_good_n),
        known_bad_count=known_bad_n,
        known_bad_rejected=known_bad_caught,
        bad_rejection_rate=bad_rate,
        bad_rejection_ci95=wilson_ci_95(known_bad_caught, known_bad_n),
        expected_unevaluable_count=exp_uneval_n,
        expected_unevaluable_halted=exp_uneval_ok,
        unexpected_unevaluable_on_complete=unexpected_uneval,
        layer0_short_circuit_count=short_circuited,
        total_cost_usd=total_cost,
        projected_cost_per_10k_usd=per_item_cost * 10_000,
        by_surface=by_surface,
        by_domain=by_domain,
        criteria_hashes={c.criterion_id: c.prompt_hash() for c in runner.criteria},
        mismatches=tuple(mismatches),
    )


def verify_regression_lock(summary: CalibrationSummary, lock: RegressionLock) -> list[str]:
    """Return a list of lock violations (empty list = pass; non-empty = CI exits 1)."""
    violations: list[str] = []

    if summary.criteria_hashes != lock.criteria_hashes:
        violations.append(
            f"Prompt/schema hash drift detected: expected {lock.criteria_hashes}, got {summary.criteria_hashes}"
        )
    if summary.good_acceptance_rate < lock.min_good_acceptance_rate:
        violations.append(
            f"Good-acceptance rate {summary.good_acceptance_rate:.2%} fell below lock {lock.min_good_acceptance_rate:.2%}"
        )
    if summary.bad_rejection_rate < lock.min_bad_rejection_rate:
        violations.append(
            f"Bad-rejection rate {summary.bad_rejection_rate:.2%} fell below lock {lock.min_bad_rejection_rate:.2%}"
        )
    complete_n = summary.known_good_count + summary.known_bad_count
    uneval_rate = summary.unexpected_unevaluable_on_complete / complete_n if complete_n else 0.0
    if uneval_rate > lock.max_unevaluable_rate_on_complete:
        violations.append(
            f"Unexpected unevaluable rate {uneval_rate:.2%} exceeded lock {lock.max_unevaluable_rate_on_complete:.2%}"
        )
    return violations
