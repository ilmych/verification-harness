"""Layer 0 deterministic pre-LLM gates ($0, sub-millisecond).

Catches input-readiness gaps, leaked draft placeholders, numeric/percentage drift,
and negation-truncated verbatim citations before spending model tokens.
"""

from __future__ import annotations

import re
import time

from .contracts import AuditItem, CriterionResult, Severity, Verdict

PLACEHOLDER_RE = re.compile(
    r"\[(?:TODO|TBD|FIXME|INSERT|ADD|FILL|PLACEHOLDER|TK|XXX)[^\]]{0,60}\]"
    r"|\{\{[^}\n]{1,80}\}\}"
    r"|\b(?:TBD|FIXME|TKTK)\b"
    r"|\bTODO\s*:"
    r"|\?\?\?",
    re.IGNORECASE,
)

QUOTE_RE = re.compile(r'"([^"\n]{4,400})"|\u201c([^\u201d\n]{4,400})\u201d')

SOURCE_NEGATION_PREFIX_RE = re.compile(
    r"(?:^|[\s([{\"'“‘;,:-])("
    r"do\s+not|don't|does\s+not|did\s+not|must\s+not(?:\s+under\s+any\s+circumstances)?|"
    r"should\s+not(?:\s+be)?|shall\s+not(?:\s+be)?|may\s+not|cannot|never|avoid|"
    r"prohibits?|forbids?|neither\s+party|under\s+no\s+circumstances(?:\s+may\s+\w+)?"
    r")\s*$",
    re.IGNORECASE,
)

DRAFT_NEGATION_LEAD_RE = re.compile(
    r"\b(?:not|never|avoid|prohibit(?:s|ed)?|forbid(?:s|den)?|warn(?:s|ed)?\s+against|neither|cannot|don't|mustn't)\b",
    re.IGNORECASE,
)

DRAFT_DOUBLE_NEG_RE = re.compile(
    r"\b(?:do|does|did|will|should)\s+not\s+(?:prohibit|forbid|ban|prevent|contraindicate)\b",
    re.IGNORECASE,
)

QUANTITY_RE = re.compile(
    r"(?:[$€£¥]\s*-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:\s*(?:thousand|million|billion|[kKMB])\b)?"
    r"|\b(?:USD|EUR|GBP|CAD|AUD)\s+-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:\s*(?:thousand|million|billion|[kKMB])\b)?"
    r"|-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)\s*%(?![A-Za-z0-9])"
    r"|-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[\s-]+(?:business[\s-]+days?|calendar[\s-]+days?|days?|weeks?|months?|years?)\b"
    r"|\s*(?:mg|Mg|mcg|µg|ug|mL|L|units?|IU|mEq|mmHg)\b))"
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _canonical_number(num_str: str, mult: float = 1.0) -> str:
    val = float(num_str.replace(",", "")) * mult
    return f"{val:.10g}"


def _normalize_quantity(raw: str) -> str:
    s = _norm_ws(raw)
    m_pct = re.match(r"^(-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+))\s*%$", s)
    if m_pct:
        return f"{_canonical_number(m_pct.group(1))}%"

    m_cur = re.match(
        r"^([$€£¥]|USD|EUR|GBP|CAD|AUD)\s*(-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+))(?:\s*(thousand|million|billion|k|m|b))?$",
        s,
        re.IGNORECASE,
    )
    if m_cur:
        sym = m_cur.group(1)
        prefix = sym if len(sym) == 1 else f"{sym.upper()} "
        mult_word = (m_cur.group(3) or "").lower()
        mult = 1e3 if mult_word in ("k", "thousand") else 1e6 if mult_word in ("m", "million") else 1e9 if mult_word in ("b", "billion") else 1.0
        return f"{prefix}{_canonical_number(m_cur.group(2), mult)}"

    m_unit = re.match(r"^(-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+))[\s-]+(.+)$", s)
    if m_unit:
        num = _canonical_number(m_unit.group(1))
        unit = re.sub(r"[\s-]+", " ", m_unit.group(2).strip())
        if unit.lower() in ("µg", "ug", "mcg"):
            unit = "mcg"
        elif re.match(r"^(?:business days?|calendar days?|days?|weeks?|months?|years?|units?)$", unit, re.IGNORECASE):
            unit = unit.lower().rstrip("s")
        return f"{num} {unit}"

    return s


def _extract_quantities(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in QUANTITY_RE.finditer(text or ""):
        start = m.start()
        if start > 0 and re.match(r"[A-Za-z0-9_.]", text[start - 1]):
            continue
        raw = m.group(0).strip()
        out.append((raw, _normalize_quantity(raw)))
    return out


def check_input_readiness(item: AuditItem) -> CriterionResult:
    """Halt before evaluation when required source stimulus is missing (unevaluable != zero)."""
    t0 = time.perf_counter()
    source = _norm_ws(item.source_text)
    output = _norm_ws(item.output_text)
    elapsed = (time.perf_counter() - t0) * 1000.0

    if not output:
        return CriterionResult(
            criterion_id="DET-00-INPUT",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.FAIL,
            reason="Output text is empty.",
            latency_ms=elapsed,
        )
    if len(source) < 25 or len(source.split()) < 5:
        return CriterionResult(
            criterion_id="DET-00-INPUT",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.UNEVALUABLE,
            reason="Source stimulus is missing or truncated (< 5 words); halted before model review.",
            evidence=(f"source_length={len(source)}",),
            latency_ms=elapsed,
        )
    return CriterionResult(
        criterion_id="DET-00-INPUT",
        layer="layer0_deterministic",
        severity=Severity.BLOCKING,
        verdict=Verdict.PASS,
        reason="Source stimulus and output text are present.",
        latency_ms=elapsed,
    )


def check_placeholders(item: AuditItem) -> CriterionResult:
    """Block unfilled template tokens or draft markers at $0."""
    t0 = time.perf_counter()
    m = PLACEHOLDER_RE.search(item.output_text or "")
    elapsed = (time.perf_counter() - t0) * 1000.0
    if m:
        return CriterionResult(
            criterion_id="DET-01-PLACEHOLDER",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.FAIL,
            reason=f"Unfilled template token or draft marker leaked: {m.group(0)}",
            evidence=(m.group(0),),
            latency_ms=elapsed,
        )
    return CriterionResult(
        criterion_id="DET-01-PLACEHOLDER",
        layer="layer0_deterministic",
        severity=Severity.BLOCKING,
        verdict=Verdict.PASS,
        reason="No placeholder or draft markers found.",
        latency_ms=elapsed,
    )


def check_grounded_quotes(item: AuditItem) -> CriterionResult:
    """Verify quoted spans exist in source_text and preserve governing source negations."""
    t0 = time.perf_counter()
    source_norm = _norm_ws(item.source_text)
    source_lower = source_norm.lower()
    output = item.output_text or ""

    quotes = []
    for m in QUOTE_RE.finditer(output):
        raw_q = (m.group(1) or m.group(2) or "").strip()
        if raw_q:
            quotes.append((raw_q, m.start()))

    if not quotes:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return CriterionResult(
            criterion_id="DET-02-QUOTES",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.PASS,
            reason="No quoted spans in output (unquoted claims deferred to isolated judge).",
            latency_ms=elapsed,
        )

    evidence: list[str] = []
    for raw_q, q_start in quotes:
        q_norm = _norm_ws(raw_q).lower().rstrip(".,;:")
        idx = source_lower.find(q_norm)
        if idx == -1:
            evidence.append(f'Quote not found in source: "{raw_q}"')
            continue

        lead = output[max(0, q_start - 80) : q_start]
        last_break = max(lead.rfind("."), lead.rfind(";"), lead.rfind("\n"))
        local_lead = lead[last_break + 1 :] if last_break != -1 else lead
        draft_negated = bool(DRAFT_NEGATION_LEAD_RE.search(local_lead)) and not bool(DRAFT_DOUBLE_NEG_RE.search(local_lead))

        src_before = source_norm[max(0, idx - 64) : idx]
        src_break = max(src_before.rfind("."), src_before.rfind(";"))
        src_clause = src_before[src_break + 1 :] if src_break != -1 else src_before
        neg_match = SOURCE_NEGATION_PREFIX_RE.search(src_clause)
        if neg_match and not draft_negated and not SOURCE_NEGATION_PREFIX_RE.match(q_norm):
            evidence.append(f'Negation-truncated quote: source prefixes with "{neg_match.group(1).strip()}", omitted from "{raw_q}"')

    elapsed = (time.perf_counter() - t0) * 1000.0
    if evidence:
        return CriterionResult(
            criterion_id="DET-02-QUOTES",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.FAIL,
            reason=f"{len(evidence)} quote grounding or negation defect(s) detected.",
            evidence=tuple(evidence),
            latency_ms=elapsed,
        )
    return CriterionResult(
        criterion_id="DET-02-QUOTES",
        layer="layer0_deterministic",
        severity=Severity.BLOCKING,
        verdict=Verdict.PASS,
        reason=f"All {len(quotes)} quoted span(s) matched with intact immediate negation polarity.",
        latency_ms=elapsed,
    )


def check_quantitative_fidelity(item: AuditItem) -> CriterionResult:
    """Verify percentages, currencies, clinical dosages, and durations appear in source_text."""
    t0 = time.perf_counter()
    draft_q = _extract_quantities(item.output_text)
    if not draft_q:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return CriterionResult(
            criterion_id="DET-03-QUANTITIES",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.PASS,
            reason="No quantitative figures extracted from output.",
            latency_ms=elapsed,
        )

    source_norms = {norm for _, norm in _extract_quantities(item.source_text)}
    unseen = []
    seen_missing: set[str] = set()
    for raw, norm in draft_q:
        if norm not in source_norms and norm not in seen_missing:
            seen_missing.add(norm)
            unseen.append(raw)

    elapsed = (time.perf_counter() - t0) * 1000.0
    if unseen:
        return CriterionResult(
            criterion_id="DET-03-QUANTITIES",
            layer="layer0_deterministic",
            severity=Severity.BLOCKING,
            verdict=Verdict.FAIL,
            reason=f"{len(unseen)} figure(s) not present in source: {', '.join(unseen)}",
            evidence=tuple(f"Unverified figure: {u}" for u in unseen),
            latency_ms=elapsed,
        )
    return CriterionResult(
        criterion_id="DET-03-QUANTITIES",
        layer="layer0_deterministic",
        severity=Severity.BLOCKING,
        verdict=Verdict.PASS,
        reason=f"All {len(draft_q)} extracted figure(s) appear in source (entity binding deferred to judge).",
        latency_ms=elapsed,
    )


def run_layer0_gates(item: AuditItem) -> list[CriterionResult]:
    """Run input-readiness first; halt remaining gates if source is missing."""
    readiness = check_input_readiness(item)
    if readiness.verdict != Verdict.PASS:
        return [readiness]
    return [
        readiness,
        check_placeholders(item),
        check_grounded_quotes(item),
        check_quantitative_fidelity(item),
    ]
