"""CLI wiring kept separate so existing calibration needs no benchmark extras."""

import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from . import assess, examples, render

COMMANDS = ("assess", "benchmark", "scorecard", "sample")


def register(sub):
    p = sub.add_parser(
        "assess", help="Grade a JSON evidence case. Exit 0 pass, 1 fail, 2 unverified."
    )
    p.add_argument("case", type=Path)
    p = sub.add_parser("sample", help="Print an editable sample evidence case.")
    p.add_argument("name", choices=list(examples()))
    p = sub.add_parser("benchmark", help="Run pinned SMTP senders on loopback only.")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--watch-ms", type=int, default=1000)
    p = sub.add_parser(
        "scorecard", help="Render a saved run without sending any messages."
    )
    p.add_argument("run", type=Path)
    p.add_argument("--html", type=Path, required=True)


def save(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf8", delete=False
    ) as f:
        try:
            f.write(content)
            f.flush()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def execute(args):
    if args.command == "sample":
        print(json.dumps(examples()[args.name], indent=2))
    elif args.command == "assess":
        result = assess(json.loads(args.case.read_text(encoding="utf8")))
        print(json.dumps(result, indent=2))
        return {"pass": 0, "fail": 1, "unevaluable": 2}[result["verdict"]]
    elif args.command == "benchmark":
        from .benchmark import benchmark, restrict_connections

        sys.addaudithook(restrict_connections)
        from .receipts import validate_run

        result = benchmark(args.rounds, args.watch_ms)
        validate_run(result)
        save(args.output, json.dumps(result, indent=2, allow_nan=False) + "\n")
        for row in result["rows"]:
            summary = row["summary"]
            print(row["name"], summary["verdict"], summary["score"], "/ 4")
    else:
        if args.html.resolve() == args.run.resolve():
            raise ValueError("Choose a different file for HTML")
        run = json.loads(args.run.read_text(encoding="utf8"))
        if not isinstance(run, dict) or not run.get("rows"):
            raise ValueError("Refusing an empty scorecard")
        save(args.html, render(run))
        print(f"Rendered {len(run['rows'])} tools to {args.html}")
    return 0
