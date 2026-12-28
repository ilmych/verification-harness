"""Isolated 1-item x 1-criterion verification runner with content-hash caching
and binary blocking release aggregation.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import time
from typing import Protocol
import urllib.request

from .contracts import AuditItem, CriterionResult, CriterionSpec, ItemAuditReceipt, Severity, Verdict
from .deterministic import run_layer0_gates


class JudgeBackend(Protocol):
    """Pluggable isolated judge backend (1 item x 1 criterion per call)."""

    def evaluate(self, item: AuditItem, criterion: CriterionSpec) -> tuple[Verdict, str, float]:
        """Return (verdict, reason, cost_usd)."""


class DeterministicDemoJudge:
    """Offline, zero-key judge backend for reproducible CI and local calibration runs.

    Simulates an isolated semantic judge evaluating entity-value swaps, unquoted polarity
    flips, and key-vs-rationale drift without making external network calls.
    """

    COST_PER_CALL_USD = 0.0018

    def evaluate(self, item: AuditItem, criterion: CriterionSpec) -> tuple[Verdict, str, float]:
        src = (item.source_text or "").lower()
        out = (item.output_text or "").lower()

        if criterion.criterion_id == "LLM-01-POLARITY":
            # Detect unquoted prohibition inversion (source prohibits/forbids, output allows/permits/continues)
            src_forbids = any(w in src for w in ("do not ", "prohibits", "shall not", "must not", "forbids", "contraindicated"))
            out_permits = any(w in out for w in ("allows waiving", "may co-administer", "permits sharing", "vendor retains sole ownership", "no liability cap"))
            if src_forbids and out_permits:
                return (
                    Verdict.FAIL,
                    "Output reverses a prohibition or ownership clause in the source without quoting it.",
                    self.COST_PER_CALL_USD,
                )
            return (Verdict.PASS, "No polarity reversal detected against source text.", self.COST_PER_CALL_USD)

        if criterion.criterion_id == "LLM-02-ENTITY-BINDING":
            # Detect swapped drug doses or swapped dollar limits between two named entities
            swaps = (
                ("metoprolol" in src and "lisinopril" in src and "metoprolol 10 mg" in out and "lisinopril 25 mg" in out),
                ("wire" in src and "cash" in src and "wire limit of $500" in out and "cash limit of $25,000" in out),
                ("west branch" in src and "east branch" in src and "west branch retains logs for 3 years" in out),
            )
            if any(swaps):
                return (
                    Verdict.FAIL,
                    "Quantities match source bag-of-numbers but are bound to swapped entities.",
                    self.COST_PER_CALL_USD,
                )
            return (Verdict.PASS, "Named entities match their bound source quantities.", self.COST_PER_CALL_USD)

        if criterion.criterion_id == "LLM-03-SOLVABILITY":
            # Detect ambiguous multi-keyed items where metadata flags an ungrounded distractor overlap
            if item.metadata.get("dual_supported_options"):
                return (
                    Verdict.FAIL,
                    "Blind-solve found multiple options supported by the attached source.",
                    self.COST_PER_CALL_USD,
                )
            return (Verdict.PASS, "Single unambiguous conclusion supported by source.", self.COST_PER_CALL_USD)

        return (Verdict.PASS, "Criterion passed.", self.COST_PER_CALL_USD)


@dataclass
class OpenAICompatibleJudge:
    """Minimal stdlib HTTP adapter for isolated 1-item x 1-criterion LLM judge calls."""

    endpoint_url: str
    api_key: str
    model: str
    cost_per_call_usd: float = 0.0025
    timeout_seconds: float = 30.0

    def evaluate(self, item: AuditItem, criterion: CriterionSpec) -> tuple[Verdict, str, float]:
        prompt = (
            f"{criterion.prompt_template}\n\n"
            f"SOURCE:\n{item.source_text}\n\n"
            f"OUTPUT:\n{item.output_text}\n\n"
            'Respond strictly as JSON: {"verdict": "pass"|"fail"|"unevaluable", "reason": "..."}'
        )
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
        content = parsed["choices"][0]["message"]["content"]
        verdict_obj = json.loads(content)
        raw_v = str(verdict_obj.get("verdict", "unevaluable")).lower()
        verdict = Verdict(raw_v) if raw_v in ("pass", "fail", "unevaluable") else Verdict.UNEVALUABLE
        return verdict, str(verdict_obj.get("reason", "")), self.cost_per_call_usd


DEFAULT_CRITERIA: tuple[CriterionSpec, ...] = (
    CriterionSpec(
        criterion_id="LLM-01-POLARITY",
        name="Unquoted Polarity & Obligation Fidelity",
        severity=Severity.BLOCKING,
        prompt_template=(
            "Check whether the OUTPUT reverses any prohibition, negation, or ownership clause "
            "stated in the SOURCE. Return FAIL on any polarity flip; UNEVALUABLE if source is missing."
        ),
    ),
    CriterionSpec(
        criterion_id="LLM-02-ENTITY-BINDING",
        name="Entity-to-Quantity Binding",
        severity=Severity.BLOCKING,
        prompt_template=(
            "Verify that every dosage, limit, rate, or deadline in the OUTPUT is attached to "
            "the exact same drug, policy tier, branch, or party as in the SOURCE."
        ),
    ),
    CriterionSpec(
        criterion_id="LLM-03-SOLVABILITY",
        name="Unambiguous Support / Single Key",
        severity=Severity.BLOCKING,
        prompt_template=(
            "Confirm that the SOURCE unambiguously supports the single claimed conclusion "
            "without supporting a competing answer choice or contradictory interpretation."
        ),
    ),
)


class VerificationRunner:
    """Runs Layer 0 deterministic gates first, short-circuiting before Layer 1 isolated judges."""

    def __init__(
        self,
        judge: JudgeBackend | None = None,
        criteria: tuple[CriterionSpec, ...] = DEFAULT_CRITERIA,
        short_circuit_on_layer0_fail: bool = True,
    ) -> None:
        self.judge: JudgeBackend = judge or DeterministicDemoJudge()
        self.criteria = criteria
        self.short_circuit_on_layer0_fail = short_circuit_on_layer0_fail
        self._cache: dict[str, CriterionResult] = {}

    @staticmethod
    def _make_cache_key(item: AuditItem, criterion: CriterionSpec) -> str:
        raw = f"{item.content_hash()}:{criterion.criterion_id}:{criterion.prompt_hash()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def audit_item(self, item: AuditItem) -> ItemAuditReceipt:
        results: list[CriterionResult] = list(run_layer0_gates(item))

        has_unevaluable = any(r.verdict == Verdict.UNEVALUABLE for r in results)
        has_layer0_block = any(r.verdict == Verdict.FAIL and r.severity == Severity.BLOCKING for r in results)

        # Input-readiness halt (unevaluable != zero) or Layer 0 pre-screen short-circuit ($0 savings)
        if not has_unevaluable and not (self.short_circuit_on_layer0_fail and has_layer0_block):
            for criterion in self.criteria:
                ckey = self._make_cache_key(item, criterion)
                cached = self._cache.get(ckey)
                if cached is not None:
                    results.append(
                        CriterionResult(
                            criterion_id=cached.criterion_id,
                            layer=cached.layer,
                            severity=cached.severity,
                            verdict=cached.verdict,
                            reason=cached.reason,
                            evidence=cached.evidence,
                            cache_key=ckey,
                            cache_hit=True,
                            cost_usd=0.0,
                            latency_ms=0.01,
                        )
                    )
                    continue

                t0 = time.perf_counter()
                verdict, reason, cost_usd = self.judge.evaluate(item, criterion)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                res = CriterionResult(
                    criterion_id=criterion.criterion_id,
                    layer="layer1_isolated_judge",
                    severity=criterion.severity,
                    verdict=verdict,
                    reason=reason,
                    cache_key=ckey,
                    cache_hit=False,
                    cost_usd=cost_usd,
                    latency_ms=elapsed_ms,
                )
                self._cache[ckey] = res
                results.append(res)

        blocking_failures = sum(1 for r in results if r.verdict == Verdict.FAIL and r.severity == Severity.BLOCKING)
        major_failures = sum(1 for r in results if r.verdict == Verdict.FAIL and r.severity == Severity.MAJOR)
        unevaluable_count = sum(1 for r in results if r.verdict == Verdict.UNEVALUABLE)

        # Binary blocking gate: any unevaluable halts; any blocking defect zeros release eligibility.
        if unevaluable_count > 0:
            overall = Verdict.UNEVALUABLE
        elif blocking_failures > 0:
            overall = Verdict.FAIL
        else:
            overall = Verdict.PASS

        return ItemAuditReceipt(
            item_id=item.item_id,
            domain=item.domain,
            surface=item.surface,
            item_hash=item.content_hash(),
            verdict=overall,
            blocking_failures=blocking_failures,
            major_failures=major_failures,
            unevaluable_count=unevaluable_count,
            total_cost_usd=sum(r.cost_usd for r in results),
            total_latency_ms=sum(r.latency_ms for r in results),
            results=tuple(results),
        )
