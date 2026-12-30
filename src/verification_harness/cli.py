"""CLI entrypoint for calibration reports and content-hashed regression lock checks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import sysconfig

from .calibration import evaluate_calibration, load_calibration_dataset, load_regression_lock, verify_regression_lock
from .runner import VerificationRunner
from .lab import commands

# Keep source runs pinned to their checkout, including when a fixture goes missing.
_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = (
    _PACKAGE_ROOT.parent / "data"
    if _PACKAGE_ROOT.name == "src"
    else Path(sysconfig.get_path("data")) / "share" / "verification-harness"
)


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
