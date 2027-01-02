"""CLI entrypoint for calibration reports and content-hashed regression lock checks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .calibration import evaluate_calibration, load_calibration_dataset, load_regression_lock, verify_regression_lock
from .runner import VerificationRunner
from .lab import commands

# Wheels carry the same two fixture files beside the CLI, even with pip --target.
_PACKAGE = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = _PACKAGE / "_fixtures"
if _PACKAGE.parent.name == "src" and not DEFAULT_DATA_DIR.is_dir():
    DEFAULT_DATA_DIR = _PACKAGE.parents[1] / "data"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verification-harness",
        description="Isolated 1-item x 1-criterion verification harness, held-out calibration, and hash locks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cal = sub.add_parser("calibrate", help="Run calibration set and print JSON summary.")
    p_cal.add_argument("--dataset", type=Path, default=DEFAULT_DATA_DIR / "calibration_set.json")

    p_lock = sub.add_parser("verify-lock", help="Verify prompt hashes and calibration floors (exits 1 on regression).")
    p_lock.add_argument("--dataset", type=Path, default=DEFAULT_DATA_DIR / "calibration_set.json")
    p_lock.add_argument("--lock", type=Path, default=DEFAULT_DATA_DIR / "regression_lock.json")

    commands.register(sub)
    args = parser.parse_args(argv)
    if args.command in commands.COMMANDS:
        try:
            return commands.execute(args)
        except (ValueError, ImportError, OSError, LookupError, RuntimeError, TypeError) as exc:
            parser.error(f"{args.command}: {exc}")
    runner = VerificationRunner()
    cases = load_calibration_dataset(args.dataset)
    summary = evaluate_calibration(runner, cases)

    if args.command == "calibrate":
        print(json.dumps(summary.to_dict(), indent=2))
        return 0

    lock = load_regression_lock(args.lock)
    violations = verify_regression_lock(summary, lock)
    output = {
        "lock_status": "pass" if not violations else "fail",
        "violations": violations,
        "summary": summary.to_dict(),
    }
    print(json.dumps(output, indent=2))
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
