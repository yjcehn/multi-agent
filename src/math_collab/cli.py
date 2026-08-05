"""Command-line entry points for reproducible experiments."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from math_collab.data import DatasetValidationError, prepare_dataset
from math_collab.model_probe import probe
from math_collab.preflight import run_preflight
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

    preflight = commands.add_parser("preflight", help="validate the full experiment gate")
    preflight.add_argument("--configs", nargs="+", required=True)
    preflight.add_argument("--model-report", required=True)
    preflight.add_argument("--output", required=True)

    experiment = commands.add_parser("run", help="run or safely resume an experiment")
    experiment.add_argument("--config", default="configs/full/direct.json")
    selection = experiment.add_mutually_exclusive_group(required=True)
    selection.add_argument("--limit", type=int)
    selection.add_argument("--per-level", type=int)
    selection.add_argument("--full", action="store_true")
    experiment.add_argument("--tag", required=True)
    experiment.add_argument(
        "--resume",
        help="append only missing results to an incomplete JSONL trace",
    )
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
        if args.command == "preflight":
            report = run_preflight(args.configs, model_report_path=args.model_report)
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            if output.exists():
                raise FileExistsError(f"Refusing to overwrite preflight evidence: {output}")
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["passed"] else 2
        if args.command == "run":
            config = json.loads(Path(args.config).read_text(encoding="utf-8"))
            trace, summary_path, summary = run(
                config,
                limit=args.limit,
                per_level=args.per_level,
                tag=args.tag,
                full=args.full,
                resume_path=args.resume,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
            print(f"trace={trace}")
            print(f"summary={summary_path or 'not-written-incomplete-run'}")
            return 0 if summary["complete"] else 3
    except (DatasetValidationError, FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
