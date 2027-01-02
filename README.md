# verification-harness

A zero-dependency Python reference implementation of the verification architecture behind my portfolio at **[ilmacohadzic.vercel.app](https://ilmacohadzic.vercel.app)** and essays on **[The Verification Layer](https://theverificationlayer.substack.com)**.

> **How this was built:** I work AI-first. I specified the architecture, contracts, failure modes, calibration rules, and lock boundaries; AI coding agents wrote the Python implementation under automated tests and CI regression locks. Every sample item in `data/` is 100% synthetic (no proprietary prompts, datasets, or employer code).

## Verification Lab

[Open the quick start](./docs/verification-lab.md) to try the interactive rubric, classify shuffled cases and compare four delivery workflows. The included [SMTP benchmark](./data/delivery/smtp-v1.json) records synthetic inbox observations for three open-source senders and a reference workflow. The verdict measures the recipient's outcome. A separate score measures which steps the tool automated.

```sh
PYTHONPATH=src python3 -m verification_harness scorecard "data/delivery/smtp-v1.json" --html "lab.html"
```

Open `lab.html` locally. Only a fresh SMTP collection requires the optional pinned packages.

## What It Demonstrates

1. **Input-readiness halt (`unevaluable != zero`)** — Missing or truncated source text halts evaluation as `unevaluable` before any model call so broken inputs are never silently scored as failed outputs.
2. **Layer 0 deterministic pre-screening (`$0`, sub-millisecond)** — Catches placeholders, negation-truncated verbatim quotes, and percentage/currency/dosage drift before spending judge tokens (short-circuiting known failures out of Layer 1).
3. **Isolated `1 item x 1 criterion` judges + content-hash idempotency** — Every criterion runs independently with a SHA-256 `(item_hash, criterion_id, prompt_hash)` cache key and binary blocking aggregation (one blocking defect zeros the release verdict; never averaged away).
4. **Held-out calibration with separate rates + Wilson 95% CIs** — Evaluates **30 known-good** items, **15 realistic planted failures**, and **3 missing-input items** across EdTech, Fintech, and Clinical surfaces. Reports **good-acceptance** and **bad-rejection** separately (never blended into one headline accuracy number) and breaks results down by surface and domain.
5. **Content-hashed regression locks in CI** — `verify-lock` exits non-zero if any judge prompt/schema hash drifts without re-calibration or if good-acceptance / bad-rejection falls below locked floors.

## Quick Start (Python 3.11+, zero pip installs)

```bash
# Run the full unit test suite
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Run held-out calibration and inspect JSON metrics (Wilson 95% CIs, surface breakdown, cost projection)
PYTHONPATH=src python3 -m verification_harness calibrate

# Enforce the content-hashed prompt/schema regression lock (exits 1 on drift or regression)
PYTHONPATH=src python3 -m verification_harness verify-lock
```

## Architecture

| Module | Responsibility |
|---|---|
| [`src/verification_harness/contracts.py`](./src/verification_harness/contracts.py) | Immutable `AuditItem`, `CriterionSpec`, `ItemAuditReceipt`, `RegressionLock`, strict `PASS` / `FAIL` / `UNEVALUABLE` enums |
| [`src/verification_harness/deterministic.py`](./src/verification_harness/deterministic.py) | Layer 0 gates: input readiness, placeholders, negation-aware quote grounding, percentage/currency/unit fidelity |
| [`src/verification_harness/runner.py`](./src/verification_harness/runner.py) | Layer 0 short-circuit + isolated 1-item x 1-criterion judge loop, SHA-256 idempotency cache, offline demo judge + `OpenAICompatibleJudge` HTTP adapter |
| [`src/verification_harness/calibration.py`](./src/verification_harness/calibration.py) | Separate good-acceptance / bad-rejection metrics, Wilson 95% CIs, surface-split reporting, cost projection, hash-lock verifier |
| [`src/verification_harness/cli.py`](./src/verification_harness/cli.py) | CLI for calibration and [Verification Lab](./docs/verification-lab.md) |
| [`data/calibration_set.json`](./data/calibration_set.json) | 48 synthetic labeled calibration items across EdTech, Fintech, and Clinical surfaces |
| [`data/regression_lock.json`](./data/regression_lock.json) | Locked prompt hashes and minimum acceptance/rejection floors enforced in [GitHub Actions CI](./.github/workflows/ci.yml) |

## License

[MIT](./LICENSE)
