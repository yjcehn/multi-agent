#!/usr/bin/env python3
"""Validate and aggregate separately saved full-experiment summaries."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


EXPECTED_METHODS = {
    "direct",
    "cot",
    "self_consistency",
    "vanilla_debate",
    "selective_verification",
}


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_trace(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def aggregate(summary_paths: list[Path], preflight_path: Path) -> dict[str, Any]:
    if len(summary_paths) != 5:
        raise ValueError(f"Expected exactly five summary files, got {len(summary_paths)}")
    preflight = _load_json(preflight_path)
    if not preflight.get("passed"):
        raise ValueError("Preflight report did not pass")

    summaries = [_load_json(path) for path in summary_paths]
    selections = [summary["selection"] for summary in summaries]
    if not all(selection == selections[0] for selection in selections):
        raise ValueError("Method summaries do not use an identical selection")
    if selections[0]["count"] != 200 or selections[0]["mode"] != "full":
        raise ValueError("Selection is not an exact full 200-problem run")

    methods: dict[str, Any] = {}
    starts: list[dict[str, Any]] = []
    total_tokens = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for summary_path, summary in zip(summary_paths, summaries):
        if not summary.get("complete"):
            raise ValueError(f"Incomplete summary: {summary_path}")
        if len(summary["methods"]) != 1:
            raise ValueError(f"Summary must contain exactly one method: {summary_path}")
        method_name, metric = next(iter(summary["methods"].items()))
        if method_name in methods:
            raise ValueError(f"Duplicate method summary: {method_name}")
        trace_path = Path(summary["trace_path"])
        trace = _load_trace(trace_path)
        trace_starts = [item for item in trace if item["event_type"] == "run_start"]
        trace_summaries = [item for item in trace if item["event_type"] == "run_summary"]
        result_keys = {
            (item["problem_id"], item["method"])
            for item in trace
            if item["event_type"] == "example_result"
        }
        if len(trace_starts) != 1 or len(trace_summaries) != 1 or len(result_keys) != 200:
            raise ValueError(f"Trace terminal invariants failed: {trace_path}")
        if trace_summaries[0]["run_id"] != summary["run_id"]:
            raise ValueError(f"Trace/summary run_id mismatch: {summary_path}")
        starts.append(trace_starts[0])

        levels = {
            level: {
                "accuracy": value["accuracy"],
                "correct": value["correct"],
                "total": value["total"],
                "input_tokens": value["tokens"]["prompt_tokens"],
                "output_tokens": value["tokens"]["completion_tokens"],
                "total_tokens": value["tokens"]["total_tokens"],
                "failure_events": value["failure_events"],
            }
            for level, value in metric["levels"].items()
        }
        methods[method_name] = {
            "accuracy": metric["accuracy"],
            "correct": metric["correct"],
            "total": metric["total"],
            "input_tokens": metric["tokens"]["prompt_tokens"],
            "output_tokens": metric["tokens"]["completion_tokens"],
            "total_tokens": metric["tokens"]["total_tokens"],
            "generations": metric["tokens"]["generations"],
            "parse_failures": metric["parse_failures"],
            "failure_events": metric["failure_events"],
            "exhausted_failures": metric["exhausted_failures"],
            "interrupted_attempts": metric["interrupted_attempts"],
            "interrupted_overhead_tokens": metric[
                "retry_or_interrupted_overhead_tokens"
            ],
            "levels": levels,
            "trace_path": str(trace_path),
            "summary_path": str(summary_path),
        }
        for key, output_key in (
            ("prompt_tokens", "prompt_tokens"),
            ("completion_tokens", "completion_tokens"),
            ("total_tokens", "total_tokens"),
        ):
            total_tokens[output_key] += int(metric["tokens"][key])

    if set(methods) != EXPECTED_METHODS:
        raise ValueError(f"Expected methods {sorted(EXPECTED_METHODS)}, got {sorted(methods)}")
    common_fields = ("dataset", "generation")
    for field in common_fields:
        if not all(start[field] == starts[0][field] for start in starts):
            raise ValueError(f"Cross-method provenance mismatch: {field}")
    core_models = [
        {key: value for key, value in start["model"].items() if key != "generation_parameters"}
        for start in starts
    ]
    if not all(model == core_models[0] for model in core_models):
        raise ValueError("Cross-method provenance mismatch: core model backend")
    if any(start["environment"]["git"]["dirty"] for start in starts):
        raise ValueError("One or more runs used a dirty Git worktree")

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "preflight_path": str(preflight_path),
        "preflight_passed": True,
        "model": core_models[0],
        "dataset": starts[0]["dataset"],
        "generation": starts[0]["generation"],
        "git_commit": starts[0]["environment"]["git"]["commit"],
        "selection": selections[0],
        "methods": methods,
        "totals_across_five_methods": {
            "input_tokens": total_tokens["prompt_tokens"],
            "output_tokens": total_tokens["completion_tokens"],
            "total_tokens": total_tokens["total_tokens"],
            "failure_events": sum(item["failure_events"] for item in methods.values()),
            "exhausted_failures": sum(
                item["exhausted_failures"] for item in methods.values()
            ),
            "interrupted_attempts": sum(
                item["interrupted_attempts"] for item in methods.values()
            ),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summaries", nargs="+", type=Path, required=True)
    parser.add_argument("--preflight", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = aggregate(args.summaries, args.preflight)
    if args.output.exists():
        raise FileExistsError(f"Refusing to overwrite aggregate report: {args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
