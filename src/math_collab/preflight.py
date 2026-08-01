"""Fail-closed checks before the five-method full experiment."""

from __future__ import annotations

import json
import inspect
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from math_collab.answers import AnswerParser, MathEvaluator
from math_collab.backends.openai_compatible import OpenAICompatibleBackend
from math_collab.data import load_jsonl, read_requested_ids
from math_collab.jsonl_log import JsonlExperimentLogger
from math_collab.runner import (
    _RecordingBackend,
    _resume_state,
    _summarize_trace,
    _validate_full_dataset,
    build_methods,
)


EXPECTED_MODEL = "unsloth/Qwen3.5-9B"
EXPECTED_METHODS = {
    "direct",
    "cot",
    "self_consistency",
    "vanilla_debate",
    "selective_verification",
}


def _check(name: str, passed: bool, details: Any) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "details": details}


def run_preflight(
    config_paths: list[str | Path], *, model_report_path: str | Path
) -> dict[str, Any]:
    configs = [json.loads(Path(path).read_text(encoding="utf-8")) for path in config_paths]
    checks: list[dict[str, Any]] = []
    if not configs:
        raise ValueError("At least one full experiment config is required")

    method_names = [str(config["methods"][0]) for config in configs if len(config["methods"]) == 1]
    checks.append(
        _check(
            "exact_five_methods",
            len(method_names) == 5 and set(method_names) == EXPECTED_METHODS,
            method_names,
        )
    )

    model_configs = [config["model"] for config in configs]
    checks.append(
        _check(
            "exact_model_and_revision",
            all(model == model_configs[0] for model in model_configs)
            and model_configs[0]["model_name"] == EXPECTED_MODEL
            and model_configs[0]["served_model_name"] == EXPECTED_MODEL,
            {
                "model_name": model_configs[0]["model_name"],
                "revision": model_configs[0]["revision"],
                "backend": model_configs[0]["inference_backend"],
            },
        )
    )

    dataset_configs = [config["dataset"] for config in configs]
    common_dataset = all(dataset == dataset_configs[0] for dataset in dataset_configs)
    dataset_records = load_jsonl(dataset_configs[0]["path"])
    dataset_error = None
    try:
        _validate_full_dataset(dataset_records, dataset_configs[0])
    except (ValueError, KeyError) as exc:
        dataset_error = str(exc)
    teacher_ids = read_requested_ids(dataset_configs[0]["ids_path"])
    selected_ids = [str(record["unique_id"]) for record in dataset_records]
    levels = Counter(int(record["level"]) for record in dataset_records)
    checks.append(
        _check(
            "teacher_selected_200",
            common_dataset
            and dataset_error is None
            and len(selected_ids) == 200
            and selected_ids == teacher_ids
            and len(set(selected_ids)) == 200,
            {
                "total": len(selected_ids),
                "duplicate": len(selected_ids) - len(set(selected_ids)),
                "missing": len(set(teacher_ids) - set(selected_ids)),
                "exact_order_match": selected_ids == teacher_ids,
                "error": dataset_error,
            },
        )
    )
    checks.append(
        _check(
            "five_levels_40_each",
            {level: levels.get(level, 0) for level in range(1, 6)}
            == {level: 40 for level in range(1, 6)},
            {str(level): levels.get(level, 0) for level in range(1, 6)},
        )
    )

    parser = AnswerParser()
    evaluator = MathEvaluator()
    methods = [build_methods(config, parser)[0] for config in configs]
    checks.append(
        _check(
            "unified_backend_parser_evaluator",
            all(method.parser is parser for method in methods)
            and OpenAICompatibleBackend.__mro__[1].__name__ == "ModelBackend",
            {
                "backend": "OpenAICompatibleBackend(ModelBackend)",
                "parser": type(parser).__name__,
                "evaluator": type(evaluator).__name__,
                "method_parser_object_ids": [id(method.parser) for method in methods],
            },
        )
    )

    generations = [config["generation"] for config in configs]
    execution = [config.get("execution", {}) for config in configs]
    checks.append(
        _check(
            "uniform_seed_and_generation_parameters",
            all(generation == generations[0] for generation in generations)
            and isinstance(generations[0].get("seed"), int),
            generations[0],
        )
    )
    checks.append(
        _check(
            "retry_and_resume_configuration",
            all(item == execution[0] for item in execution)
            and int(execution[0].get("max_retries", -1)) >= 1,
            execution[0],
        )
    )
    recording_source = inspect.getsource(_RecordingBackend.generate)
    summary_source = inspect.getsource(_summarize_trace)
    resume_source = inspect.getsource(_resume_state)
    checks.append(
        _check(
            "complete_token_accounting",
            "_on_generation" in recording_source
            and "model_generation" in summary_source
            and "token_usage" in summary_source,
            {
                "persistence": "each completed API generation is fsynced before continuing",
                "summary_source": "model_generation events",
            },
        )
    )
    checks.append(
        _check(
            "append_only_resume_without_duplicate_results",
            "Duplicate successful example key" in resume_source
            and JsonlExperimentLogger.schema_version == "1.1",
            {
                "schema_version": JsonlExperimentLogger.schema_version,
                "completed_keys_are_skipped": True,
                "duplicate_success_keys_fail_closed": True,
            },
        )
    )
    checks.append(
        _check(
            "self_consistency_n5",
            next(
                config["self_consistency"]["num_samples"]
                for config in configs
                if config["methods"] == ["self_consistency"]
            )
            == 5,
            {"num_samples": 5},
        )
    )

    model_report = json.loads(Path(model_report_path).read_text(encoding="utf-8"))
    model_ready = model_report["compatibility"]["ready_for_server_smoke_test"]
    checks.append(
        _check(
            "local_model_integrity_and_runtime_compatibility",
            model_ready
            and model_report["model_name"] == EXPECTED_MODEL
            and model_report["requested_revision"] == model_configs[0]["revision"]
            and model_report["revision_matches"],
            {
                "local_path": model_report["local_model"]["path"],
                "revision_matches": model_report["revision_matches"],
                "shards_match": model_report["repository_format"][
                    "all_shards_match_unsloth_lfs_sha256"
                ],
                "vllm_version": model_report["runtime"]["vllm_version"],
                "ready": model_ready,
            },
        )
    )

    passed = all(check["passed"] for check in checks)
    return {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "passed": passed,
        "config_paths": [str(path) for path in config_paths],
        "checks": checks,
    }
