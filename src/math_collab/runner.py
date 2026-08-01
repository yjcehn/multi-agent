"""Experiment orchestration with append-only traces and safe resumption."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from math_collab.answers import AnswerParser, MathEvaluator
from math_collab.backends.base import ModelBackend
from math_collab.backends.openai_compatible import OpenAICompatibleBackend
from math_collab.data import DatasetValidationError, load_jsonl, read_requested_ids
from math_collab.jsonl_log import JsonlExperimentLogger
from math_collab.methods import (
    ChainOfThought,
    Direct,
    ReasoningMethod,
    SelectiveVerificationGuidedCollaboration,
    SelfConsistency,
    VanillaMultiAgentDebate,
)
from math_collab.outcomes import analyze_outcomes
from math_collab.token_accounting import TokenAccounting
from math_collab.types import GenerationConfig, GenerationResult, ModelMetadata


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


def _config_sha256(config: dict[str, Any]) -> str:
    canonical = json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_full_dataset(
    records: list[dict[str, Any]], dataset_config: dict[str, Any]
) -> None:
    identifiers = [str(record.get("unique_id")) for record in records]
    level_counts = Counter(int(record["level"]) for record in records)
    problems: list[str] = []
    if len(records) != 200:
        problems.append(f"selected total is {len(records)}, expected 200")
    if len(set(identifiers)) != 200:
        problems.append(f"unique ID total is {len(set(identifiers))}, expected 200")
    expected_levels = {level: 40 for level in range(1, 6)}
    actual_levels = {level: level_counts.get(level, 0) for level in range(1, 6)}
    if actual_levels != expected_levels:
        problems.append(f"level counts must be {expected_levels}, got {actual_levels}")

    expected_source = dataset_config.get("source")
    expected_revision = dataset_config.get("revision")
    if any(record.get("source_dataset") != expected_source for record in records):
        problems.append("one or more rows have an unexpected source_dataset")
    if any(record.get("source_revision") != expected_revision for record in records):
        problems.append("one or more rows have an unexpected source_revision")

    teacher_orders = [record.get("teacher_order") for record in records]
    if teacher_orders != list(range(200)):
        problems.append("teacher_order is not exactly 0..199 in file order")
    ids_path = dataset_config.get("ids_path")
    if ids_path:
        requested_ids = read_requested_ids(ids_path)
        if identifiers != requested_ids:
            problems.append("selected IDs/order do not exactly match the teacher ID file")
    if problems:
        raise DatasetValidationError("; ".join(problems))


def select_examples(
    records: list[dict[str, Any]],
    *,
    limit: int | None,
    per_level: int | None,
    full: bool = False,
    dataset_config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    selectors = int(limit is not None) + int(per_level is not None) + int(full)
    if selectors != 1:
        raise ValueError("Exactly one of --limit, --per-level, or --full is required")
    if full:
        if dataset_config is None:
            raise ValueError("Full selection requires dataset provenance configuration")
        _validate_full_dataset(records, dataset_config)
        return records
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be positive")
        return records[:limit]
    if per_level is None or per_level < 1:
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


def build_methods(config: dict[str, Any], parser: AnswerParser) -> list[ReasoningMethod]:
    names = config["methods"]
    known = {
        "direct",
        "cot",
        "self_consistency",
        "vanilla_debate",
        "selective_verification",
    }
    unknown = sorted(set(names) - known)
    if unknown:
        raise ValueError(f"Unknown reasoning methods: {unknown}")
    methods: list[ReasoningMethod] = []
    for name in names:
        if name == "direct":
            methods.append(Direct(parser))
        elif name == "cot":
            methods.append(ChainOfThought(parser))
        elif name == "self_consistency":
            sc = config["self_consistency"]
            methods.append(
                SelfConsistency(
                    parser,
                    num_samples=int(sc["num_samples"]),
                    temperature=float(sc["temperature"]),
                    top_p=float(sc["top_p"]),
                )
            )
        elif name == "vanilla_debate":
            debate = config["vanilla_debate"]
            methods.append(
                VanillaMultiAgentDebate(
                    parser,
                    num_agents=int(debate["num_agents"]),
                    debate_rounds=int(debate["debate_rounds"]),
                    peer_max_chars=int(debate["peer_max_chars"]),
                )
            )
        elif name == "selective_verification":
            collaboration = config["selective_verification"]
            ablations = collaboration["ablations"]
            methods.append(
                SelectiveVerificationGuidedCollaboration(
                    parser,
                    max_context_chars=int(collaboration["max_context_chars"]),
                    max_total_tokens=int(collaboration["max_total_tokens"]),
                    max_revision_rounds=int(collaboration["max_revision_rounds"]),
                    light_verifier_max_tokens=int(
                        collaboration["light_verifier_max_tokens"]
                    ),
                    full_verifier_max_tokens=int(
                        collaboration["full_verifier_max_tokens"]
                    ),
                    final_judge_max_tokens=int(
                        collaboration["final_judge_max_tokens"]
                    ),
                    no_verifier=bool(ablations["no_verifier"]),
                    always_debate=bool(ablations["always_debate"]),
                    same_solver_prompt=bool(ablations["same_solver_prompt"]),
                )
            )
    return methods


def _load_trace(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid resume trace JSON on line {line_number}: {exc}"
                ) from exc
    return records


def _resume_state(
    trace_path: Path,
    *,
    config_sha256: str,
    tag: str,
    selection: dict[str, Any],
    method_names: list[str],
) -> tuple[str, set[tuple[str, str]], dict[tuple[str, str], int]]:
    trace = _load_trace(trace_path)
    starts = [record for record in trace if record.get("event_type") == "run_start"]
    if len(starts) != 1:
        raise ValueError(f"Resume trace must contain exactly one run_start, got {len(starts)}")
    if any(record.get("event_type") == "run_summary" for record in trace):
        raise ValueError("Refusing to resume a completed trace")
    start = starts[0]
    expected = {
        "config_sha256": config_sha256,
        "tag": tag,
        "selection": selection,
        "methods": method_names,
    }
    actual = {key: start.get(key) for key in expected}
    if actual != expected:
        raise ValueError(
            "Resume parameters do not match run_start: "
            f"expected {expected}, got {actual}"
        )

    completed: set[tuple[str, str]] = set()
    max_attempts: dict[tuple[str, str], int] = Counter()
    for record in trace:
        event_type = record.get("event_type")
        if event_type not in {"attempt_start", "example_result"}:
            continue
        key = (str(record.get("problem_id")), str(record.get("method")))
        if event_type == "attempt_start":
            max_attempts[key] = max(max_attempts[key], int(record.get("attempt_number", 0)))
        else:
            if key in completed:
                raise ValueError(f"Duplicate successful example key in trace: {key}")
            completed.add(key)
    return str(start["run_id"]), completed, dict(max_attempts)


class _RecordingBackend(ModelBackend):
    """Persist every completed model response before method-level processing continues."""

    def __init__(
        self,
        backend: ModelBackend,
        on_generation: Callable[[int, GenerationResult], None],
    ) -> None:
        self._backend = backend
        self._on_generation = on_generation
        self.calls = 0

    @property
    def metadata(self) -> ModelMetadata:
        return self._backend.metadata

    def generate(self, prompt: str, config: GenerationConfig) -> GenerationResult:
        result = self._backend.generate(prompt, config)
        call_index = self.calls
        self.calls += 1
        self._on_generation(call_index, result)
        return result


def _new_metrics(expected_total: int, expected_levels: Counter[int]) -> dict[str, Any]:
    return {
        "correct": 0,
        "total": 0,
        "expected_total": expected_total,
        "parse_failures": 0,
        "tokens": TokenAccounting(),
        "successful_result_tokens": TokenAccounting(),
        "wrong_to_correct": 0,
        "correct_to_wrong": 0,
        "agent_wrong_to_correct": 0,
        "agent_correct_to_wrong": 0,
        "triggered_collaboration": 0,
        "early_stop": 0,
        "revision_count": 0,
        "verifier_decisions": Counter(),
        "termination_reasons": Counter(),
        "structured_output_failures": 0,
        "role_tokens": {},
        "failure_events": 0,
        "interrupted_attempts": 0,
        "exhausted_problem_ids": set(),
        "levels": {
            level: {
                "correct": 0,
                "total": 0,
                "expected_total": expected_levels.get(level, 0),
                "parse_failures": 0,
                "tokens": TokenAccounting(),
                "failure_events": 0,
            }
            for level in range(1, 6)
        },
    }


def _summarize_trace(
    trace_path: Path,
    *,
    run_id: str,
    tag: str,
    selection: dict[str, Any],
    method_names: list[str],
) -> dict[str, Any]:
    trace = _load_trace(trace_path)
    expected_levels = Counter(
        int(record["level"])
        for record in trace
        if record.get("event_type") == "example_result"
    )
    configured_counts = selection["level_counts"]
    expected_levels = Counter(
        {int(level): int(count) for level, count in configured_counts.items()}
    )
    metrics = {
        name: _new_metrics(int(selection["count"]), expected_levels)
        for name in method_names
    }
    completed_keys: set[tuple[str, str]] = set()
    last_terminal: dict[tuple[str, str], str] = {}

    for record in trace:
        event_type = record.get("event_type")
        method_name = record.get("method")
        if method_name not in metrics:
            continue
        values = metrics[str(method_name)]
        level = int(record.get("level", 0))
        level_values = values["levels"].get(level)
        key = (str(record.get("problem_id")), str(method_name))

        if event_type == "model_generation":
            usage = record["generation"]["token_usage"]
            values["tokens"].add(usage)
            if level_values is not None:
                level_values["tokens"].add(usage)
            continue
        if event_type == "example_failure":
            values["failure_events"] += 1
            if level_values is not None:
                level_values["failure_events"] += 1
            last_terminal[key] = "failure"
            continue
        if event_type == "example_interrupted":
            values["interrupted_attempts"] += 1
            last_terminal[key] = "interrupted"
            continue
        if event_type == "example_exhausted":
            last_terminal[key] = "exhausted"
            continue
        if event_type != "example_result":
            continue
        if key in completed_keys:
            raise ValueError(f"Duplicate successful example key while summarizing: {key}")
        completed_keys.add(key)
        last_terminal[key] = "result"
        result = record["result"]
        evaluation = record["evaluation"]
        outcome_analysis = record.get("outcome_analysis")
        values["total"] += 1
        values["correct"] += int(evaluation["correct"])
        values["parse_failures"] += int(result["final_answer"] is None)
        if level_values is not None:
            level_values["total"] += 1
            level_values["correct"] += int(evaluation["correct"])
            level_values["parse_failures"] += int(result["final_answer"] is None)
        for candidate in result["candidates"]:
            usage = candidate["generation"]["token_usage"]
            values["successful_result_tokens"].add(usage)
            role = candidate.get("role")
            if role:
                role_counter = values["role_tokens"].setdefault(
                    str(role), TokenAccounting()
                )
                role_counter.add(usage)
        if outcome_analysis:
            values["wrong_to_correct"] += int(outcome_analysis["wrong_to_correct"])
            values["correct_to_wrong"] += int(outcome_analysis["correct_to_wrong"])
            values["agent_wrong_to_correct"] += int(
                outcome_analysis.get("agent_wrong_to_correct", 0)
            )
            values["agent_correct_to_wrong"] += int(
                outcome_analysis.get("agent_correct_to_wrong", 0)
            )
            values["triggered_collaboration"] += int(
                outcome_analysis.get("triggered_collaboration", False)
            )
            values["early_stop"] += int(outcome_analysis.get("early_stop", False))
            values["revision_count"] += int(outcome_analysis.get("revision_count", 0))
            verifier = outcome_analysis.get("verifier_decision") or {}
            if verifier:
                values["verifier_decisions"][str(verifier.get("mode"))] += 1
                values["structured_output_failures"] += int(
                    verifier.get("structured_output_failures", 0)
                )
            termination = outcome_analysis.get("termination_reason")
            if termination:
                values["termination_reasons"][str(termination)] += 1

    for key, terminal in last_terminal.items():
        if terminal == "exhausted" and key not in completed_keys:
            metrics[key[1]]["exhausted_problem_ids"].add(key[0])

    summary_methods: dict[str, Any] = {}
    for name, values in metrics.items():
        total = values["total"]
        expected_total = values["expected_total"]
        complete = total == expected_total and not values["exhausted_problem_ids"]
        all_tokens = values["tokens"].to_dict()
        result_tokens = values["successful_result_tokens"].to_dict()
        summary_methods[name] = {
            "correct": values["correct"],
            "total": total,
            "expected_total": expected_total,
            "complete": complete,
            "accuracy": values["correct"] / expected_total if complete else None,
            "accuracy_on_completed": values["correct"] / total if total else None,
            "parse_failures": values["parse_failures"],
            "tokens": all_tokens,
            "successful_result_tokens": result_tokens,
            "retry_or_interrupted_overhead_tokens": {
                key: all_tokens[key] - result_tokens[key]
                for key in ("prompt_tokens", "completion_tokens", "total_tokens", "generations")
            },
            "wrong_to_correct": values["wrong_to_correct"],
            "correct_to_wrong": values["correct_to_wrong"],
            "agent_wrong_to_correct": values["agent_wrong_to_correct"],
            "agent_correct_to_wrong": values["agent_correct_to_wrong"],
            "triggered_collaboration": values["triggered_collaboration"],
            "early_stop": values["early_stop"],
            "revision_count": values["revision_count"],
            "verifier_decisions": dict(values["verifier_decisions"]),
            "termination_reasons": dict(values["termination_reasons"]),
            "structured_output_failures": values["structured_output_failures"],
            "role_tokens": {
                role: counter.to_dict()
                for role, counter in sorted(values["role_tokens"].items())
            },
            "failure_events": values["failure_events"],
            "interrupted_attempts": values["interrupted_attempts"],
            "exhausted_failures": len(values["exhausted_problem_ids"]),
            "exhausted_problem_ids": sorted(values["exhausted_problem_ids"]),
            "levels": {
                str(level): {
                    "correct": item["correct"],
                    "total": item["total"],
                    "expected_total": item["expected_total"],
                    "accuracy": (
                        item["correct"] / item["expected_total"]
                        if item["expected_total"] > 0
                        and item["total"] == item["expected_total"]
                        else None
                    ),
                    "accuracy_on_completed": (
                        item["correct"] / item["total"] if item["total"] else None
                    ),
                    "parse_failures": item["parse_failures"],
                    "tokens": item["tokens"].to_dict(),
                    "failure_events": item["failure_events"],
                }
                for level, item in values["levels"].items()
            },
        }
    complete = all(method["complete"] for method in summary_methods.values())
    return {
        "run_id": run_id,
        "tag": tag,
        "complete": complete,
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "selection": selection,
        "methods": summary_methods,
        "trace_path": str(trace_path),
    }


def run(
    config: dict[str, Any],
    *,
    limit: int | None,
    per_level: int | None,
    tag: str,
    full: bool = False,
    resume_path: str | Path | None = None,
    backend_override: ModelBackend | None = None,
) -> tuple[Path, Path | None, dict[str, Any]]:
    records = load_jsonl(config["dataset"]["path"])
    selected = select_examples(
        records,
        limit=limit,
        per_level=per_level,
        full=full,
        dataset_config=config["dataset"],
    )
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
            **{
                key: config[key]
                for key in (
                    "self_consistency",
                    "vanilla_debate",
                    "selective_verification",
                )
                if key in config
            },
        },
        server_parameters=model_config["server_parameters"],
        served_model_name=model_config["served_model_name"],
        endpoint=model_config["endpoint"],
    )
    backend = backend_override or OpenAICompatibleBackend(
        endpoint=model_config["endpoint"],
        api_key=model_config["api_key"],
        metadata=metadata,
    )
    parser = AnswerParser()
    evaluator = MathEvaluator()
    methods = build_methods(config, parser)
    method_names = [method.name for method in methods]
    selection = {
        "mode": "full" if full else ("limit" if limit is not None else "per_level"),
        "limit": limit,
        "per_level": per_level,
        "count": len(selected),
        "level_counts": dict(Counter(str(row["level"]) for row in selected)),
        "unique_ids": [row["unique_id"] for row in selected],
    }
    config_sha256 = _config_sha256(config)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if resume_path is None:
        run_id = f"{timestamp}-{tag}-{uuid.uuid4().hex[:8]}"
        output_dir = Path(config["output_dir"])
        trace_path = output_dir / f"{run_id}.jsonl"
        logger = JsonlExperimentLogger(trace_path, run_id)
        completed: set[tuple[str, str]] = set()
        max_attempts: dict[tuple[str, str], int] = {}
        logger.write(
            "run_start",
            {
                "tag": tag,
                "config_sha256": config_sha256,
                "model": metadata.to_dict(),
                "dataset": config["dataset"],
                "selection": selection,
                "methods": method_names,
                "generation": generation.to_dict(),
                "method_parameters": {
                    key: config[key]
                    for key in (
                        "self_consistency",
                        "vanilla_debate",
                        "selective_verification",
                    )
                    if key in config
                },
                "retry_policy": config.get("execution", {"max_retries": 0}),
                "environment": {
                    "python": platform.python_version(),
                    "platform": platform.platform(),
                    "git": _git_revision(),
                },
            },
        )
    else:
        trace_path = Path(resume_path)
        run_id, completed, max_attempts = _resume_state(
            trace_path,
            config_sha256=config_sha256,
            tag=tag,
            selection=selection,
            method_names=method_names,
        )
        logger = JsonlExperimentLogger(trace_path, run_id, resume=True)
        trace = _load_trace(trace_path)
        terminal_attempts = {
            (
                str(record.get("problem_id")),
                str(record.get("method")),
                int(record.get("attempt_number", 0)),
            )
            for record in trace
            if record.get("event_type")
            in {"example_result", "example_failure", "example_interrupted"}
        }
        for key, attempt_number in sorted(max_attempts.items()):
            if key in completed:
                continue
            if (key[0], key[1], attempt_number) not in terminal_attempts:
                example = next(row for row in selected if str(row["unique_id"]) == key[0])
                logger.write(
                    "example_interrupted",
                    {
                        "problem_id": key[0],
                        "method": key[1],
                        "level": example["level"],
                        "attempt_number": attempt_number,
                        "reason": "attempt_start had no terminal event before resume",
                    },
                )
        logger.write(
            "run_resume",
            {
                "resumed_at_utc": datetime.now(timezone.utc).isoformat(),
                "completed_keys_before_resume": len(completed),
            },
        )

    execution = config.get("execution", {})
    max_retries = int(execution.get("max_retries", 0))
    retry_delay_seconds = float(execution.get("retry_delay_seconds", 0))
    if max_retries < 0 or retry_delay_seconds < 0:
        raise ValueError("Retry settings cannot be negative")

    for example_index, example in enumerate(selected):
        for method_index, method in enumerate(methods):
            key = (str(example["unique_id"]), method.name)
            if key in completed:
                continue
            example_config = generation.with_overrides(
                seed=generation.seed + example_index * 100 + method_index * 10
            )
            succeeded = False
            for retry_index in range(max_retries + 1):
                attempt_number = max_attempts.get(key, 0) + 1
                max_attempts[key] = attempt_number
                logger.write(
                    "attempt_start",
                    {
                        "example_index": example_index,
                        "problem_id": example["unique_id"],
                        "method": method.name,
                        "level": example["level"],
                        "attempt_number": attempt_number,
                        "retry_index": retry_index,
                        "generation": example_config.to_dict(),
                    },
                )

                def record_generation(
                    call_index: int,
                    result: GenerationResult,
                    *,
                    _attempt_number: int = attempt_number,
                ) -> None:
                    logger.write(
                        "model_generation",
                        {
                            "example_index": example_index,
                            "problem_id": example["unique_id"],
                            "method": method.name,
                            "level": example["level"],
                            "attempt_number": _attempt_number,
                            "call_index": call_index,
                            "generation": result.to_dict(),
                        },
                    )

                recording_backend = _RecordingBackend(backend, record_generation)
                try:
                    result = method.run(example["problem"], recording_backend, example_config)
                except RuntimeError as exc:
                    will_retry = retry_index < max_retries
                    logger.write(
                        "example_failure",
                        {
                            "example_index": example_index,
                            "problem_id": example["unique_id"],
                            "method": method.name,
                            "level": example["level"],
                            "attempt_number": attempt_number,
                            "retry_index": retry_index,
                            "completed_generation_count": recording_backend.calls,
                            "error_type": type(exc).__name__,
                            "error_message": str(exc),
                            "will_retry": will_retry,
                        },
                    )
                    if will_retry and retry_delay_seconds:
                        time.sleep(retry_delay_seconds)
                    continue

                evaluation = evaluator.evaluate(result.final_answer, example["answer"])
                outcome_analysis = analyze_outcomes(result, example["answer"], evaluator)
                logger.write(
                    "example_result",
                    {
                        "example_index": example_index,
                        "teacher_order": example.get("teacher_order"),
                        "problem_id": example["unique_id"],
                        "unique_id": example["unique_id"],
                        "level": example["level"],
                        "subject": example["subject"],
                        "problem": example["problem"],
                        "reference_answer": example["answer"],
                        "method": method.name,
                        "attempt_number": attempt_number,
                        "result": result.to_dict(),
                        "evaluation": evaluation.to_dict(),
                        "outcome_analysis": outcome_analysis,
                    },
                )
                completed.add(key)
                succeeded = True
                break
            if not succeeded:
                logger.write(
                    "example_exhausted",
                    {
                        "example_index": example_index,
                        "problem_id": example["unique_id"],
                        "method": method.name,
                        "level": example["level"],
                        "attempt_number": max_attempts[key],
                        "max_retries": max_retries,
                    },
                )

    summary = _summarize_trace(
        trace_path,
        run_id=run_id,
        tag=tag,
        selection=selection,
        method_names=method_names,
    )
    if not summary["complete"]:
        logger.write("run_incomplete", summary)
        return trace_path, None, summary

    logger.write("run_summary", summary)
    summary_path = trace_path.with_suffix(".summary.json")
    if summary_path.exists():
        raise FileExistsError(f"Refusing to overwrite experiment summary: {summary_path}")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return trace_path, summary_path, summary
