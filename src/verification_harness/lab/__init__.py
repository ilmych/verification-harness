"""Evidence contracts and deterministic scoring. No network or optional dependencies."""

from __future__ import annotations

from collections.abc import Mapping
from importlib.resources import files
import json

from ..contracts import Verdict

PACK = json.loads(files(__package__).joinpath("pack.json").read_text(encoding="utf8"))
CHECKS = ("destination", "access", "version", "copies")
STEPS = ("select", "send", "verify", "deduplicate")
NEEDS = dict(
    select=("version",),
    send=("destination",),
    verify=("access", "version"),
    deduplicate=("copies",),
)
YES, NO, UNKNOWN = Verdict.PASS.value, Verdict.FAIL.value, Verdict.UNEVALUABLE.value


def examples() -> dict:
    """Synthetic fixtures. The benchmark uses independently observed SMTP messages."""

    def sample(
        key="delivery", address="reader@example.org", marker="brief-v3", **updates
    ):
        expected = {"destination": address, "version": marker}
        observed = {
            **expected,
            "copies": 1,
            "attempts": 2,
            "window_closed": True,
            "access": True,
            **updates,
        }
        return {"rubric": key, "expected": expected, "observed": observed}

    return {
        "clean": sample(),
        "stale": sample(version="brief-v2"),
        "duplicate": sample(copies=2),
        "receipt": sample() | {"observed": {}},
        "denied": sample(access=False, version=None),
        "artifact": sample("artifact", "shared/reports", "release-12"),
        "record": sample("record", "workspace-beta", "revision-17"),
    }


def _fields(obj, allowed):
    if not isinstance(obj, Mapping) or set(obj).difference(allowed):
        raise ValueError(f"Expected an object with fields from {sorted(allowed)}")
    return obj


def _present(v):
    return isinstance(v, str) and bool(v.strip())


def _combine(statuses):
    return (
        NO
        if NO in statuses
        else YES
        if statuses and all(x == YES for x in statuses)
        else UNKNOWN
    )


def _nonnegative_integer(value):
    return type(value) is int and 0 <= value <= 9007199254740991


def validate_case(case: dict):
    if not isinstance(case, Mapping) or str(case.get("rubric")) not in PACK:
        raise ValueError("Unknown or missing rubric")
    exp = _fields(case.get("expected", {}), {"destination", "version"})
    obs = _fields(case.get("observed", {}), {*CHECKS, "attempts", "window_closed"})
    for key, value in list(exp.items()) + list(obs.items()):
        if value is None:
            continue
        if key in ("attempts", "copies"):
            valid = _nonnegative_integer(value)
        elif key in ("access", "window_closed"):
            valid = isinstance(value, bool)
        else:
            valid = isinstance(value, str)
        if not valid:
            raise ValueError(f"Invalid type or range for {key}")
    codes = case.get("http")
    if codes is not None and (
        not isinstance(codes, list) or not all(map(_nonnegative_integer, codes))
    ):
        raise ValueError("Invalid type or range for http")
    return exp, obs


def evaluate(case: dict) -> dict:
    """A direct observation can fail a partial run. Passing needs complete evidence."""
    exp, obs = validate_case(case)

    def match(key):
        if not _present(exp.get(key)) or not _present(obs.get(key)):
            return UNKNOWN
        return YES if exp[key] == obs[key] else NO

    access = obs.get("access")
    codes = case.get("http")
    if codes is not None:
        if any(code != 200 for code in codes):
            access = False
        elif not codes and access is not False:
            access = None
    count = obs.get("copies")
    copies = UNKNOWN
    if count is not None:
        if count > 1:
            copies = NO
        elif obs.get("window_closed") and (obs.get("attempts") or 0) >= 2:
            copies = YES if count == 1 else NO
    checks = {
        "destination": match("destination"),
        "access": UNKNOWN if access is None else YES if access else NO,
        "version": match("version") if access else UNKNOWN,
        "copies": copies,
    }
    return {"checks": checks, "verdict": _combine(list(checks.values()))}


def assess(case: dict) -> dict:
    """Evaluate outcomes and evidence-backed automation independently."""
    assessment = evaluate(case)
    values = {}
    steps = _fields(case.get("steps", {}), STEPS)
    for key in STEPS:
        row = _fields(steps.get(key, {}), ("state", "evidence"))
        state = row.get("state", "unknown")
        if state not in ("unknown", "auto", "manual", "failed"):
            raise ValueError(f"Invalid step state for {key}")
        if not _present(row.get("evidence")) or state == "unknown":
            value = None
        elif state != "auto":
            value = 0
        else:
            status = _combine([assessment["checks"][k] for k in NEEDS[key]])
            value = None if status == UNKNOWN else int(status == YES)
        values[key] = value
    return {
        **assessment,
        "points": values,
        "score": None if None in values.values() else sum(values.values()),
    }


def summarize(cases: list[dict]) -> dict:
    """A step gets credit only if all repeated trials establish it."""
    if not cases:
        raise ValueError("At least one trial is required")
    outcomes = [assess(c) for c in cases]
    if len({c["rubric"] for c in cases}) != 1:
        raise ValueError("Cannot combine different rubrics")
    checks = {k: _combine([r["checks"][k] for r in outcomes]) for k in CHECKS}
    points = {}
    for key in STEPS:
        sequence = [o["points"][key] for o in outcomes]
        points[key] = None if None in sequence else min(sequence)
    return {
        "checks": checks,
        "verdict": _combine(list(checks.values())),
        "points": points,
        "score": None if None in points.values() else sum(points.values()),
    }


def render(run: dict) -> str:
    """Build a standalone file. Never interpolate observations into HTML or JS."""
    from .benchmark import ACCESS_DENIED
    from .receipts import validate_run

    validate_run(run)
    content = json.dumps(
        {
            "run": run,
            "pack": PACK,
            "examples": examples(),
            "needs": NEEDS,
            "accessDenied": ACCESS_DENIED,
        },
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    content = (
        content.replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("--", r"\u002d\u002d")
        .replace("DATA:END", r"DATA\u003aEND")
        .replace("DATA:BEGIN", r"DATA\u003aBEGIN")
    )

    def resource(name):
        return files(__package__).joinpath(name).read_text(encoding="utf8")

    return (
        resource("app.html")
        .replace("/*STYLE*/", resource("app.css"))
        .replace("/*LOGIC*/", resource("app.js"))
        .replace("__DATA__", content)
    )
