"""Aggregate the six full-run selective-collaboration ablations.

The script reads immutable run summaries and their JSONL traces. It refuses to
produce a report for an incomplete run, a mismatched configuration, a different
model/dataset, or a non-200 selection.
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from math_collab.runner import _config_sha256


EXPECTED_MODEL = "unsloth/Qwen3.5-9B"
EXPECTED_REVISION = "005429cee5cb648998cf2b70eebdd83175989c9a"
EXPECTED_DATASET = "HuggingFaceH4/MATH-500"
EXPECTED_DATASET_REVISION = "6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be"
CONFIG_DIR = Path("configs/ablations")

SPECIFICATIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "ablation1",
        "question": "Proposed vs no_verifier",
        "variants": (
            ("proposed", "ablation1_proposed", {"no_verifier": False, "always_debate": False, "same_solver_prompt": False}),
            ("no_verifier", "ablation1_no_verifier", {"no_verifier": True, "always_debate": False, "same_solver_prompt": False}),
        ),
    },
    {
        "id": "ablation2",
        "question": "Selective Collaboration vs always_debate",
        "variants": (
            ("proposed", "ablation2_proposed", {"no_verifier": False, "always_debate": False, "same_solver_prompt": False}),
            ("always_debate", "ablation2_always_debate", {"no_verifier": False, "always_debate": True, "same_solver_prompt": False}),
        ),
    },
    {
        "id": "ablation3",
        "question": "different_solver_prompt vs same_solver_prompt",
        "variants": (
            ("different_solver_prompt", "ablation3_different_solver_prompt", {"no_verifier": False, "always_debate": False, "same_solver_prompt": False}),
            ("same_solver_prompt", "ablation3_same_solver_prompt", {"no_verifier": False, "always_debate": False, "same_solver_prompt": True}),
        ),
    },
)

CSV_FIELDS = (
    "ablation",
    "question",
    "variant",
    "scope",
    "correct",
    "total",
    "expected_total",
    "accuracy",
    "accuracy_on_completed",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "generations",
    "parse_failures",
    "failure_events",
    "exhausted_failures",
    "interrupted_attempts",
    "triggered_collaboration",
    "early_stop",
    "revision_count",
    "structured_output_failures",
)


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Missing evidence file: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _parse_runs(values: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        label, separator, path = value.partition("=")
        if not separator or not label or not path:
            raise ValueError(f"Each --run must be LABEL=SUMMARY_PATH, got: {value!r}")
        if label in result:
            raise ValueError(f"Duplicate --run label: {label}")
        result[label] = Path(path)
    return result


def _expected_variants() -> dict[str, tuple[str, str, dict[str, bool]]]:
    result = {}
    for specification in SPECIFICATIONS:
        for variant, label, flags in specification["variants"]:
            result[label] = (specification["id"], variant, flags)
    return result


def _validate_config(
    label: str,
    config: dict[str, Any],
    expected_flags: dict[str, bool],
    common_config: dict[str, Any] | None,
) -> dict[str, Any]:
    model = config.get("model", {})
    dataset = config.get("dataset", {})
    if model.get("model_name") != EXPECTED_MODEL or model.get("revision") != EXPECTED_REVISION:
        raise ValueError(f"{label}: model or revision does not match the fixed experiment")
    if dataset.get("source") != EXPECTED_DATASET or dataset.get("revision") != EXPECTED_DATASET_REVISION:
        raise ValueError(f"{label}: dataset or revision does not match the fixed experiment")
    if config.get("methods") != ["selective_verification"]:
        raise ValueError(f"{label}: expected exactly selective_verification")
    ablations = config.get("selective_verification", {}).get("ablations")
    if ablations != expected_flags:
        raise ValueError(f"{label}: ablation flags do not match expected {expected_flags}")
    comparable = dict(config)
    comparable.pop("output_dir", None)
    selective = dict(comparable["selective_verification"])
    selective.pop("ablations", None)
    comparable["selective_verification"] = selective
    if common_config is not None and comparable != common_config:
        raise ValueError(f"{label}: non-ablation configuration differs from its paired control")
    return comparable


def _validate_trace(
    label: str,
    summary: dict[str, Any],
    config: dict[str, Any],
    summary_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if summary.get("complete") is not True:
        raise ValueError(f"{label}: summary is not complete")
    method = summary.get("methods", {}).get("selective_verification")
    if not isinstance(method, dict) or method.get("complete") is not True:
        raise ValueError(f"{label}: selective_verification method is not complete")
    selection = summary.get("selection", {})
    if (
        selection.get("mode") != "full"
        or selection.get("count") != 200
        or selection.get("level_counts") != {"1": 40, "2": 40, "3": 40, "4": 40, "5": 40}
    ):
        raise ValueError(f"{label}: summary is not for the exact 200-question selection")

    trace_path = Path(summary.get("trace_path", ""))
    if not trace_path.is_absolute():
        trace_path = Path.cwd() / trace_path
    trace = []
    try:
        with trace_path.open(encoding="utf-8") as handle:
            trace = [json.loads(line) for line in handle if line.strip()]
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label}: cannot read immutable trace {trace_path}") from exc
    starts = [record for record in trace if record.get("event_type") == "run_start"]
    summaries = [record for record in trace if record.get("event_type") == "run_summary"]
    results = [record for record in trace if record.get("event_type") == "example_result"]
    result_keys = [(str(record.get("problem_id")), str(record.get("method"))) for record in results]
    if len(starts) != 1 or len(summaries) != 1 or len(results) != 200 or len(set(result_keys)) != 200:
        raise ValueError(f"{label}: trace terminal invariants failed: {trace_path}")
    start = starts[0]
    if start.get("config_sha256") != _config_sha256(config):
        raise ValueError(f"{label}: trace config hash does not match {summary_path}")
    if start.get("run_id") != summary.get("run_id") or summaries[0].get("run_id") != summary.get("run_id"):
        raise ValueError(f"{label}: trace and summary run IDs do not match")
    if start.get("model", {}).get("model_name") != EXPECTED_MODEL:
        raise ValueError(f"{label}: trace model does not match the fixed model")
    if start.get("dataset", {}).get("source") != EXPECTED_DATASET:
        raise ValueError(f"{label}: trace dataset does not match the fixed dataset")
    return method, start


def _metric_row(
    *,
    ablation: str,
    question: str,
    variant: str,
    scope: str,
    metric: dict[str, Any],
) -> dict[str, Any]:
    tokens = metric.get("tokens", {})
    row = {
        "ablation": ablation,
        "question": question,
        "variant": variant,
        "scope": scope,
        "correct": metric.get("correct"),
        "total": metric.get("total"),
        "expected_total": metric.get("expected_total"),
        "accuracy": metric.get("accuracy"),
        "accuracy_on_completed": metric.get("accuracy_on_completed"),
        "input_tokens": tokens.get("prompt_tokens"),
        "output_tokens": tokens.get("completion_tokens"),
        "total_tokens": tokens.get("total_tokens"),
        "generations": tokens.get("generations"),
        "parse_failures": metric.get("parse_failures"),
        "failure_events": metric.get("failure_events"),
        "exhausted_failures": metric.get("exhausted_failures") if scope == "overall" else None,
        "interrupted_attempts": metric.get("interrupted_attempts") if scope == "overall" else None,
        "triggered_collaboration": metric.get("triggered_collaboration") if scope == "overall" else None,
        "early_stop": metric.get("early_stop") if scope == "overall" else None,
        "revision_count": metric.get("revision_count") if scope == "overall" else None,
        "structured_output_failures": metric.get("structured_output_failures") if scope == "overall" else None,
    }
    return row


def aggregate(run_paths: dict[str, Path]) -> dict[str, Any]:
    expected = _expected_variants()
    if set(run_paths) != set(expected):
        raise ValueError(f"Expected exactly these six labels: {sorted(expected)}")

    all_variants: dict[str, Any] = {}
    rows: list[dict[str, Any]] = []
    common_provenance: dict[str, Any] | None = None
    for specification in SPECIFICATIONS:
        ablation_id = specification["id"]
        pair: dict[str, Any] = {}
        pair_common_config: dict[str, Any] | None = None
        for variant, label, flags in specification["variants"]:
            config_path = CONFIG_DIR / f"{label}.json"
            config = _load_json(config_path)
            comparable = _validate_config(label, config, flags, pair_common_config)
            if pair_common_config is None:
                pair_common_config = comparable

            summary_path = run_paths[label]
            summary = _load_json(summary_path)
            metric, start = _validate_trace(label, summary, config, summary_path)
            model_provenance = dict(start["model"])
            model_provenance.pop("generation_parameters", None)
            provenance = {
                "model": model_provenance,
                "dataset": start["dataset"],
                "generation": start["generation"],
            }
            if common_provenance is None:
                common_provenance = provenance
            elif provenance != common_provenance:
                raise ValueError(f"{label}: cross-run provenance differs")

            levels = metric["levels"]
            pair[variant] = {
                "config_path": str(config_path),
                "summary_path": str(summary_path),
                "trace_path": str(summary["trace_path"]),
                "run_id": summary["run_id"],
                "flags": flags,
                "overall": _metric_row(
                    ablation=ablation_id,
                    question=specification["question"],
                    variant=variant,
                    scope="overall",
                    metric=metric,
                ),
                "levels": {
                    str(level): _metric_row(
                        ablation=ablation_id,
                        question=specification["question"],
                        variant=variant,
                        scope=f"level_{level}",
                        metric=levels[str(level)],
                    )
                    for level in range(1, 6)
                },
            }
            rows.append(pair[variant]["overall"])
            rows.extend(pair[variant]["levels"].values())
        all_variants[ablation_id] = {
            "question": specification["question"],
            "variants": pair,
        }

    return {
        "report_type": "full_200_ablation_summary",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "complete": True,
        "model": common_provenance["model"] if common_provenance else None,
        "dataset": common_provenance["dataset"] if common_provenance else None,
        "generation": common_provenance["generation"] if common_provenance else None,
        "ablations": all_variants,
        "csv_rows": rows,
    }


def _write_new(path: Path, content: str) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite report: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_csv(report: dict[str, Any], path: Path) -> None:
    from io import StringIO

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for row in report["csv_rows"]:
        writer.writerow(row)
    _write_new(path, buffer.getvalue())


def _display_accuracy(metric: dict[str, Any]) -> str:
    accuracy = metric["accuracy"]
    if accuracy is None:
        return "N/A"
    return f"{metric['correct']}/{metric['total']} ({accuracy:.1%})"


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Full 200-Question Ablation Summary",
        "",
        "All rows are regenerated from complete immutable JSONL traces and their summaries.",
        "",
        "## Overall results",
        "",
        "| Ablation | Variant | Accuracy | Input tokens | Output tokens | Total tokens | Generations |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for specification in SPECIFICATIONS:
        for variant, _, _ in specification["variants"]:
            item = report["ablations"][specification["id"]]["variants"][variant]
            metric = item["overall"]
            lines.append(
                f"| {specification['question']} | {variant} | {_display_accuracy(metric)} | "
                f"{metric['input_tokens']} | {metric['output_tokens']} | {metric['total_tokens']} | "
                f"{metric['generations']} |"
            )

    lines.extend(
        [
            "",
            "## Accuracy by level",
            "",
            "| Ablation | Variant | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for specification in SPECIFICATIONS:
        for variant, _, _ in specification["variants"]:
            item = report["ablations"][specification["id"]]["variants"][variant]
            values = [_display_accuracy(item["levels"][str(level)]) for level in range(1, 6)]
            lines.append(f"| {specification['question']} | {variant} | " + " | ".join(values) + " |")

    lines.extend(
        [
            "",
            "## Token cost by level",
            "",
            "| Ablation | Variant | Level 1 | Level 2 | Level 3 | Level 4 | Level 5 |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for specification in SPECIFICATIONS:
        for variant, _, _ in specification["variants"]:
            item = report["ablations"][specification["id"]]["variants"][variant]
            values = [str(item["levels"][str(level)]["total_tokens"]) for level in range(1, 6)]
            lines.append(f"| {specification['question']} | {variant} | " + " | ".join(values) + " |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, help="LABEL=SUMMARY_PATH; repeat six times")
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    parser.add_argument("--output-markdown", type=Path, required=True)
    args = parser.parse_args()
    report = aggregate(_parse_runs(args.run))
    _write_new(args.output_json, json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    write_csv(report, args.output_csv)
    _write_new(args.output_markdown, render_markdown(report))
    print(json.dumps({"json": str(args.output_json), "csv": str(args.output_csv), "markdown": str(args.output_markdown)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
