"""Experiment orchestration with complete per-example traces."""

from __future__ import annotations

import json
import platform
import subprocess
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from math_collab.answers import AnswerParser, MathEvaluator
from math_collab.backends.openai_compatible import OpenAICompatibleBackend
from math_collab.data import load_jsonl
from math_collab.jsonl_log import JsonlExperimentLogger
from math_collab.methods import ChainOfThought, Direct, ReasoningMethod, SelfConsistency
from math_collab.token_accounting import TokenAccounting
from math_collab.types import GenerationConfig, ModelMetadata


def _git_revision() -> dict[str, Any]:
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], text=True, stderr=subprocess.DEVNULL
            ).strip()
        )
        return {"commit": commit, "dirty": dirty}
    except subprocess.SubprocessError:
        return {"commit": None, "dirty": None}


def select_examples(
    records: list[dict[str, Any]], *, limit: int | None, per_level: int | None
) -> list[dict[str, Any]]:
    if limit is not None and per_level is not None:
        raise ValueError("--limit and --per-level are mutually exclusive")
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be positive")
        return records[:limit]
    if per_level is not None:
        if per_level < 1:
            raise ValueError("--per-level must be positive")
        counts: Counter[int] = Counter()
        selected = []
        for record in records:
            level = int(record["level"])
            if counts[level] < per_level:
                selected.append(record)
                counts[level] += 1
        expected = {level: per_level for level in range(1, 6)}
        actual = {level: counts[level] for level in range(1, 6)}
        if actual != expected:
            raise ValueError(f"Cannot construct stratified selection: expected {expected}, got {actual}")
        return selected
    raise ValueError("A staged run must specify --limit or --per-level; full runs are disabled")


def build_methods(config: dict[str, Any], parser: AnswerParser) -> list[ReasoningMethod]:
    available: dict[str, ReasoningMethod] = {
        "direct": Direct(parser),
        "cot": ChainOfThought(parser),
        "self_consistency": SelfConsistency(
            parser,
            num_samples=int(config["self_consistency"]["num_samples"]),
            temperature=float(config["self_consistency"]["temperature"]),
            top_p=float(config["self_consistency"]["top_p"]),
        ),
    }
    names = config["methods"]
    unknown = sorted(set(names) - set(available))
    if unknown:
        raise ValueError(f"Unknown reasoning methods: {unknown}")
    return [available[name] for name in names]


def run(
    config: dict[str, Any],
    *,
    limit: int | None,
    per_level: int | None,
    tag: str,
) -> tuple[Path, Path, dict[str, Any]]:
    records = load_jsonl(config["dataset"]["path"])
    selected = select_examples(records, limit=limit, per_level=per_level)
    generation = GenerationConfig(
        max_tokens=int(config["generation"]["max_tokens"]),
        temperature=float(config["generation"]["temperature"]),
        top_p=float(config["generation"]["top_p"]),
        seed=int(config["generation"]["seed"]),
        enable_thinking=bool(config["generation"]["enable_thinking"]),
    )
    model_config = config["model"]
    metadata = ModelMetadata(
        model_name=model_config["model_name"],
        revision=model_config["revision"],
        dtype=model_config["dtype"],
        quantization=model_config["quantization"],
        inference_backend=model_config["inference_backend"],
        inference_backend_version=model_config["inference_backend_version"],
        gpu=model_config["gpu"],
        generation_parameters={
            "base": generation.to_dict(),
            "self_consistency": config["self_consistency"],
        },
        server_parameters=model_config["server_parameters"],
        served_model_name=model_config["served_model_name"],
        endpoint=model_config["endpoint"],
    )
    backend = OpenAICompatibleBackend(
        endpoint=model_config["endpoint"],
        api_key=model_config["api_key"],
        metadata=metadata,
    )
    parser = AnswerParser()
    evaluator = MathEvaluator()
    methods = build_methods(config, parser)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{timestamp}-{tag}-{uuid.uuid4().hex[:8]}"
    output_dir = Path(config["output_dir"])
    trace_path = output_dir / f"{run_id}.jsonl"
    summary_path = output_dir / f"{run_id}.summary.json"
    logger = JsonlExperimentLogger(trace_path, run_id)
    selection = {
        "limit": limit,
        "per_level": per_level,
        "count": len(selected),
        "level_counts": dict(Counter(str(row["level"]) for row in selected)),
        "unique_ids": [row["unique_id"] for row in selected],
    }
    logger.write(
        "run_start",
        {
            "tag": tag,
            "model": metadata.to_dict(),
            "dataset": config["dataset"],
            "selection": selection,
            "methods": [method.name for method in methods],
            "generation": generation.to_dict(),
            "self_consistency": config["self_consistency"],
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "git": _git_revision(),
            },
        },
    )

    metrics: dict[str, dict[str, Any]] = {
        method.name: {
            "correct": 0,
            "total": 0,
            "parse_failures": 0,
            "tokens": TokenAccounting(),
        }
        for method in methods
    }
    for example_index, example in enumerate(selected):
        for method_index, method in enumerate(methods):
            example_config = generation.with_overrides(
                seed=generation.seed + example_index * 100 + method_index * 10
            )
            result = method.run(example["problem"], backend, example_config)
            evaluation = evaluator.evaluate(result.final_answer, example["answer"])
            method_metrics = metrics[method.name]
            method_metrics["total"] += 1
            method_metrics["correct"] += int(evaluation.correct)
            method_metrics["parse_failures"] += int(result.final_answer is None)
            for candidate in result.candidates:
                method_metrics["tokens"].add(candidate["generation"]["token_usage"])
            logger.write(
                "example_result",
                {
                    "example_index": example_index,
                    "teacher_order": example.get("teacher_order"),
                    "unique_id": example["unique_id"],
                    "level": example["level"],
                    "subject": example["subject"],
                    "problem": example["problem"],
                    "reference_answer": example["answer"],
                    "method": method.name,
                    "result": result.to_dict(),
                    "evaluation": evaluation.to_dict(),
                },
            )

    summary_methods = {}
    for name, values in metrics.items():
        total = values["total"]
        summary_methods[name] = {
            "correct": values["correct"],
            "total": total,
            "accuracy": values["correct"] / total if total else None,
            "parse_failures": values["parse_failures"],
            "tokens": values["tokens"].to_dict(),
        }
    summary = {
        "run_id": run_id,
        "tag": tag,
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "selection": selection,
        "methods": summary_methods,
        "trace_path": str(trace_path),
    }
    logger.write("run_summary", summary)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return trace_path, summary_path, summary
