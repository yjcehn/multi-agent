"""Command-line entry points for Day 1."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from math_collab.data import DatasetValidationError, prepare_dataset
from math_collab.model_probe import probe
from math_collab.runner import run


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="math-collab")
    commands = parser.add_subparsers(dest="command", required=True)

    prepare = commands.add_parser("prepare-data", help="download and select exact MATH-500 IDs")
    prepare.add_argument("--ids", default="docs/math500_selected_ids.txt")
    prepare.add_argument("--output", default="data/math500_selected_200.jsonl")
    prepare.add_argument("--raw", default="data/raw/math500_test.jsonl")

    model = commands.add_parser("probe-model", help="capture local model compatibility evidence")
    model.add_argument("--model-dir", required=True)
    model.add_argument("--output", default="artifacts/environment/model_compatibility.json")

    experiment = commands.add_parser("run", help="run a staged experiment, never full 200")
    experiment.add_argument("--config", default="configs/day1.json")
    selection = experiment.add_mutually_exclusive_group(required=True)
    selection.add_argument("--limit", type=int)
    selection.add_argument("--per-level", type=int)
    experiment.add_argument("--tag", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "prepare-data":
            report = prepare_dataset(
                ids_path=args.ids,
                output_path=args.output,
                raw_path=args.raw,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.command == "probe-model":
            report = probe(args.model_dir)
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["compatibility"]["ready_for_server_smoke_test"] else 2
        if args.command == "run":
            config = json.loads(Path(args.config).read_text(encoding="utf-8"))
            trace, summary_path, summary = run(
                config,
                limit=args.limit,
                per_level=args.per_level,
                tag=args.tag,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
            print(f"trace={trace}")
            print(f"summary={summary_path}")
            return 0
    except (DatasetValidationError, FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
