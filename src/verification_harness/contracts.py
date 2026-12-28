"""Contract-first data models for the verification harness (stdlib only, zero dependencies)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import hashlib
import json
from typing import Any


class Verdict(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    UNEVALUABLE = "unevaluable"


class Severity(str, Enum):
    BLOCKING = "blocking"
    MAJOR = "major"
    ADVISORY = "advisory"


@dataclass(frozen=True)
class AuditItem:
    """Immutable snapshot of a single generated artifact and its source stimulus."""

    item_id: str
    domain: str  # e.g. "edtech", "fintech", "clinical"
    surface: str  # e.g. "multiple_choice", "extended_text", "compliance_memo", "discharge_note"
    source_text: str
    output_text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def content_hash(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class CriterionSpec:
    """A single isolated verification criterion (1 item x 1 criterion = 1 judge call)."""

    criterion_id: str
    name: str
    severity: Severity
    prompt_template: str
    requires_source: bool = True

    def prompt_hash(self) -> str:
        payload = json.dumps(
            {
                "criterion_id": self.criterion_id,
                "severity": self.severity.value,
                "prompt_template": self.prompt_template,
                "requires_source": self.requires_source,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class CriterionResult:
    """Result of evaluating one criterion on one item."""

    criterion_id: str
    layer: str  # "layer0_deterministic" or "layer1_isolated_judge"
    severity: Severity
    verdict: Verdict
    reason: str
    evidence: tuple[str, ...] = ()
    cache_key: str = ""
    cache_hit: bool = False
    cost_usd: float = 0.0
    latency_ms: float = 0.0


@dataclass(frozen=True)
class ItemAuditReceipt:
    """Binary release verdict for one item: any single blocking defect zeros release eligibility."""

    item_id: str
    domain: str
    surface: str
    item_hash: str
    verdict: Verdict
    blocking_failures: int
    major_failures: int
    unevaluable_count: int
    total_cost_usd: float
    total_latency_ms: float
    results: tuple[CriterionResult, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "domain": self.domain,
            "surface": self.surface,
            "item_hash": self.item_hash,
            "verdict": self.verdict.value,
            "blocking_failures": self.blocking_failures,
            "major_failures": self.major_failures,
            "unevaluable_count": self.unevaluable_count,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "total_latency_ms": round(self.total_latency_ms, 3),
            "results": [
                {
                    "criterion_id": r.criterion_id,
                    "layer": r.layer,
                    "severity": r.severity.value,
                    "verdict": r.verdict.value,
                    "reason": r.reason,
                    "evidence": list(r.evidence),
                    "cache_key": r.cache_key,
                    "cache_hit": r.cache_hit,
                    "cost_usd": round(r.cost_usd, 6),
                    "latency_ms": round(r.latency_ms, 3),
                }
                for r in self.results
            ],
        }


@dataclass(frozen=True)
class LabeledCalibrationCase:
    """A held-out calibration example with an independent ground-truth label."""

    item: AuditItem
    expected_verdict: Verdict  # PASS (known-good) or FAIL (known-bad) or UNEVALUABLE
    defect_category: str = "none"


@dataclass(frozen=True)
class RegressionLock:
    """Content-hashed lock file preventing silent prompt/schema weakening."""

    schema_version: str
    criteria_hashes: dict[str, str]
    min_good_acceptance_rate: float
    min_bad_rejection_rate: float
    max_unevaluable_rate_on_complete: float
