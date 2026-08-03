"""Select deterministic, representative failure-analysis cases from full traces.

This report is intentionally heuristic. The labels are derived from recorded
evaluations and trace fields; no LLM is asked to adjudicate the labels.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any, Iterable

from math_collab.answers import MathEvaluator, normalize_answer


MAIN_LABELS = {
    "direct": "Direct",
    "cot": "CoT",
    "self_consistency": "Self-Consistency",
    "vanilla_debate": "Vanilla Debate",
    "proposed": "Proposed",
}

CATEGORY_TITLES = {
    "A": "Direct 错，Self-Consistency 对",
    "B": "Self-Consistency 错，Proposed 对",
    "C": "初始至少一个 Solver 正确，但 Vanilla Debate 最终变错",
    "D": "初始错误，协作后变正确",
    "E": "两个 Solver 初始都错，最终仍错",
    "F": "Solver 初始正确，但 Verifier 可能错误否定",
    "G": "Verifier 成功发现具体错误并纠正",
    "H": "可能存在 answer parser / 格式边界问题",
}

CATEGORY_ORDER = tuple(CATEGORY_TITLES)


@dataclass
class Run:
    label: str
    summary_path: Path
    trace_path: Path
    summary: dict[str, Any]
    records: dict[str, dict[str, Any]]


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Missing result file: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _parse_inputs(values: list[str]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for value in values:
        label, separator, path = value.partition("=")
        if not separator or not label or not path:
            raise ValueError(f"Each --summary must be LABEL=SUMMARY_PATH, got {value!r}")
        if label in result:
            raise ValueError(f"Duplicate summary label: {label}")
        result[label] = Path(path)
    return result


def _read_trace(summary: dict[str, Any], summary_path: Path) -> tuple[Path, list[dict[str, Any]]]:
    trace_path = Path(str(summary.get("trace_path", "")))
    if not trace_path.is_absolute():
        trace_path = Path.cwd() / trace_path
    try:
        with trace_path.open(encoding="utf-8") as handle:
            records = [json.loads(line) for line in handle if line.strip()]
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read trace for {summary_path}: {trace_path}") from exc
    return trace_path, records


def _load_run(label: str, summary_path: Path) -> Run:
    summary = _load_json(summary_path)
    if summary.get("complete") is not True:
        raise ValueError(f"{label}: summary is incomplete")
    trace_path, trace = _read_trace(summary, summary_path)
    result_records = [record for record in trace if record.get("event_type") == "example_result"]
    records: dict[str, dict[str, Any]] = {}
    for record in result_records:
        problem_id = str(record.get("problem_id"))
        if problem_id in records:
            raise ValueError(f"{label}: duplicate example_result for {problem_id}")
        records[problem_id] = record
    if len(records) != 200:
        raise ValueError(f"{label}: expected 200 completed examples, got {len(records)}")
    return Run(label, summary_path, trace_path, summary, records)


def _evaluation_correct(value: Any) -> bool:
    return bool(isinstance(value, dict) and value.get("correct"))


def _method_metric(run: Run) -> dict[str, Any]:
    methods = run.summary.get("methods", {})
    if len(methods) != 1:
        raise ValueError(f"{run.label}: expected one method in summary")
    return next(iter(methods.values()))


def _token_cost(record: dict[str, Any]) -> dict[str, int]:
    cost = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "generations": 0}
    result = record.get("result", {})
    for candidate in result.get("candidates", []):
        usage = candidate.get("generation", {}).get("token_usage", {})
        cost["input_tokens"] += int(usage.get("prompt_tokens", 0))
        cost["output_tokens"] += int(usage.get("completion_tokens", 0))
        cost["total_tokens"] += int(usage.get("total_tokens", 0))
        cost["generations"] += 1
    return cost


def _raw_excerpt(value: Any, limit: int = 420) -> str:
    text = str(value or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _has_issue(value: Any) -> bool:
    normalized = str(value or "").lower().strip(" .")
    no_issue_prefixes = (
        "none",
        "no issue",
        "no issues",
        "no error",
        "no specific issue",
        "not applicable",
        "n/a",
    )
    return bool(normalized) and not any(
        normalized == prefix or normalized.startswith(prefix) for prefix in no_issue_prefixes
    )


def _solver_states(record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    outcome = record.get("outcome_analysis") or {}
    return outcome.get("solver_initial") or {}, outcome.get("solver_final") or {}


def _proposed_verifier(record: dict[str, Any]) -> dict[str, Any] | None:
    outcome = record.get("outcome_analysis") or {}
    decision = outcome.get("verifier_decision") or {}
    full = decision.get("full")
    return full if isinstance(full, dict) else None


def _is_full_verifier_valid(record: dict[str, Any]) -> bool:
    full = _proposed_verifier(record)
    return bool(full and full.get("structured_output_valid"))


def _select(candidates: Iterable[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    candidates = list(candidates)
    candidates.sort(
        key=lambda item: (
            int(item.get("level", 0)),
            int(item.get("representative_score", 0)),
            int(item.get("total_tokens", 0)),
            str(item.get("problem_id")),
        ),
        reverse=True,
    )
    selected: list[dict[str, Any]] = []
    levels: set[int] = set()
    for item in candidates:
        level = int(item.get("level", 0))
        if level not in levels and len(selected) < limit:
            selected.append(item)
            levels.add(level)
    for item in candidates:
        if len(selected) >= limit:
            break
        if item not in selected:
            selected.append(item)
    return selected


def _base_case(problem_id: str, runs: dict[str, Run]) -> dict[str, Any]:
    record = next(iter(runs.values())).records[problem_id]
    return {
        "problem_id": problem_id,
        "level": record.get("level"),
        "problem": record.get("problem"),
        "gold_answer": record.get("reference_answer"),
        "representative_score": 0,
    }


def _select_categories(runs: dict[str, Run]) -> dict[str, list[dict[str, Any]]]:
    required = {"direct", "self_consistency", "vanilla_debate", "proposed"}
    missing = sorted(required - set(runs))
    if missing:
        raise ValueError(f"Failure analysis requires main runs: {missing}")
    ids = set.intersection(*(set(run.records) for run in runs.values()))
    cases: dict[str, list[dict[str, Any]]] = {category: [] for category in CATEGORY_ORDER}
    for problem_id in sorted(ids):
        direct = runs["direct"].records[problem_id]
        sc = runs["self_consistency"].records[problem_id]
        vanilla = runs["vanilla_debate"].records[problem_id]
        proposed = runs["proposed"].records[problem_id]

        if not _evaluation_correct(direct.get("evaluation")) and _evaluation_correct(sc.get("evaluation")):
            case = _base_case(problem_id, runs)
            case["representative_score"] = int(_token_cost(sc)["total_tokens"] > 1000)
            case["transition"] = "Direct wrong → Self-Consistency correct"
            cases["A"].append(case)

        if not _evaluation_correct(sc.get("evaluation")) and _evaluation_correct(proposed.get("evaluation")):
            case = _base_case(problem_id, runs)
            case["representative_score"] = int(bool((proposed.get("outcome_analysis") or {}).get("triggered_collaboration")))
            case["transition"] = "Self-Consistency wrong → Proposed correct"
            cases["B"].append(case)

        vanilla_outcome = vanilla.get("outcome_analysis") or {}
        transitions = vanilla_outcome.get("agent_transitions") or []
        initial_agent_correct = any(_evaluation_correct(item.get("initial", {}).get("evaluation")) for item in transitions)
        final_vanilla_correct = _evaluation_correct((vanilla_outcome.get("final_aggregate") or {}).get("evaluation"))
        if initial_agent_correct and not final_vanilla_correct:
            case = _base_case(problem_id, runs)
            case["representative_score"] = sum(
                int(item.get("correct_to_wrong", False)) for item in transitions
            )
            case["transition"] = "Vanilla initial agent correct → final aggregate wrong"
            cases["C"].append(case)

        proposed_outcome = proposed.get("outcome_analysis") or {}
        if bool(proposed_outcome.get("wrong_to_correct")):
            case = _base_case(problem_id, runs)
            case["representative_score"] = int(proposed_outcome.get("revision_count", 0)) + int(
                bool(proposed_outcome.get("triggered_collaboration"))
            )
            case["transition"] = "Proposed initial wrong → final correct"
            cases["D"].append(case)

        initial, final = _solver_states(proposed)
        both_initial_wrong = all(
            not _evaluation_correct(initial.get(role, {}).get("evaluation"))
            for role in ("solver_a", "solver_b")
        )
        final_wrong = not _evaluation_correct((proposed_outcome.get("final_aggregate") or {}).get("evaluation"))
        if both_initial_wrong and final_wrong:
            case = _base_case(problem_id, runs)
            case["representative_score"] = int(proposed_outcome.get("revision_count", 0))
            case["transition"] = "Both Solver initial wrong → final still wrong"
            cases["E"].append(case)

        full = _proposed_verifier(proposed)
        if full and full.get("structured_output_valid"):
            false_negations = []
            successful_corrections = []
            for role in ("solver_a", "solver_b"):
                initial_correct = _evaluation_correct(initial.get(role, {}).get("evaluation"))
                final_correct = _evaluation_correct(final.get(role, {}).get("evaluation"))
                issue = full.get("issue_a" if role == "solver_a" else "issue_b")
                if initial_correct and _has_issue(issue) and not final_correct:
                    false_negations.append(role)
                if not initial_correct and _has_issue(issue) and final_correct:
                    successful_corrections.append(role)
            if false_negations:
                case = _base_case(problem_id, runs)
                case["representative_score"] = len(false_negations) + int(
                    not _evaluation_correct(proposed.get("evaluation"))
                )
                case["transition"] = "Verifier flagged initially correct Solver; Solver final became wrong"
                case["roles"] = false_negations
                cases["F"].append(case)
            if successful_corrections:
                case = _base_case(problem_id, runs)
                case["representative_score"] = len(successful_corrections) + int(proposed_outcome.get("revision_count", 0))
                case["transition"] = "Verifier issue + revision corrected an initially wrong Solver"
                case["roles"] = successful_corrections
                cases["G"].append(case)

    parser_candidates: list[dict[str, Any]] = []
    evaluator = MathEvaluator()
    for label, run in runs.items():
        for problem_id, record in run.records.items():
            for candidate in (record.get("result") or {}).get("candidates", []):
                generation = candidate.get("generation") or {}
                raw = str(generation.get("raw_output") or generation.get("content") or "")
                parsed = candidate.get("parsed_answer")
                flags: list[str] = []
                if parsed is None and r"\boxed{" in raw:
                    flags.append("boxed_marker_but_no_parsed_answer")
                if parsed is None and generation.get("finish_reason") == "length":
                    flags.append("likely_truncated_output")
                candidate_eval = evaluator.evaluate(parsed, str(record.get("reference_answer", "")))
                gold = normalize_answer(str(record.get("reference_answer", "")))
                predicted = normalize_answer(parsed)
                if (
                    parsed is not None
                    and not candidate_eval.correct
                    and candidate_eval.comparison == "normalized_mismatch"
                    and predicted.replace(".", "", 1).isdigit()
                    and re.search(r"\\(?:text|mbox|mathrm)\s*\{|[A-Za-z]", gold)
                ):
                    flags.append("possible_unit_or_format_mismatch")
                if raw.count(r"\boxed{") > 1:
                    flags.append("multiple_boxed_answers_last_boxed_policy")
                if not flags:
                    continue
                case = _base_case(problem_id, runs)
                case["representative_score"] = len(flags) * 10 + int(generation.get("finish_reason") == "length")
                case["transition"] = "; ".join(flags)
                case["parser_evidence"] = {
                    "source_label": label,
                    "role": candidate.get("role"),
                    "stage": candidate.get("stage"),
                    "flags": flags,
                }
                parser_candidates.append(case)
    best_by_problem: dict[str, dict[str, Any]] = {}
    for candidate in parser_candidates:
        problem_id = str(candidate["problem_id"])
        previous = best_by_problem.get(problem_id)
        if previous is None or candidate["representative_score"] > previous["representative_score"]:
            best_by_problem[problem_id] = candidate
    cases["H"] = _select(best_by_problem.values(), limit=3)
    return {category: _select(items, limit=3) for category, items in cases.items() if category != "H"} | {"H": cases["H"]}


def _method_answer_table(problem_id: str, runs: dict[str, Run]) -> list[dict[str, Any]]:
    rows = []
    for label, run in runs.items():
        record = run.records[problem_id]
        result = record.get("result", {})
        rows.append(
            {
                "label": label,
                "display": MAIN_LABELS.get(label, label),
                "answer": result.get("final_answer"),
                "correct": bool((record.get("evaluation") or {}).get("correct")),
                "tokens": _token_cost(record),
            }
        )
    return rows


def _trace_rows(problem_id: str, runs: dict[str, Run], category: str, case: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    selected_labels = list(runs)
    if category == "A":
        selected_labels = [label for label in ("direct", "self_consistency") if label in runs]
    elif category == "B":
        selected_labels = [label for label in ("self_consistency", "proposed") if label in runs]
    elif category == "C":
        selected_labels = ["vanilla_debate"]
    elif category in {"D", "E", "F", "G"}:
        selected_labels = ["proposed"]
    elif category == "H":
        selected_labels = [case.get("parser_evidence", {}).get("source_label", "")]
    for label in selected_labels:
        if label not in runs:
            continue
        record = runs[label].records[problem_id]
        for candidate in (record.get("result") or {}).get("candidates", []):
            generation = candidate.get("generation") or {}
            rows.append(
                {
                    "source": label,
                    "role": candidate.get("role", "candidate"),
                    "stage": candidate.get("stage", "final"),
                    "parsed": candidate.get("parsed_answer"),
                    "finish": generation.get("finish_reason"),
                    "tokens": (generation.get("token_usage") or {}).get("total_tokens", 0),
                    "raw": _raw_excerpt(generation.get("raw_output") or generation.get("content")),
                }
            )
    return rows


def _md(value: Any) -> str:
    return str(value if value is not None else "—").replace("|", "\\|").replace("\n", " ")


def _json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def render_markdown(cases: dict[str, list[dict[str, Any]]], runs: dict[str, Run]) -> str:
    lines = [
        "# Failure Analysis",
        "",
        "本报告由完整 200 题 JSONL trace 自动筛选生成。A–G 使用记录中的 evaluator、Solver 初末评估、Vanilla/Selective outcome analysis 和 Verifier schema 字段；H 使用 raw output、finish reason 与 parser/evaluator 边界启发式。failure label 只是分析辅助，不是绝对真值，也不是新的实验结果。",
        "",
        "## 输入实验",
        "",
        "| Label | Summary | Trace |",
        "|---|---|---|",
    ]
    for label, run in runs.items():
        lines.append(f"| {_md(label)} | `{_md(run.summary_path)}` | `{_md(run.trace_path)}` |")

    for category in CATEGORY_ORDER:
        selected = cases.get(category, [])
        lines.extend(["", f"## {category}. {CATEGORY_TITLES[category]}", ""])
        if not selected:
            lines.append("未自动找到满足条件且证据完整的案例。")
            continue
        lines.append(f"自动筛选 {len(selected)} 个案例（目标 2–3 个；数量不足时不补造案例）。")
        for index, case in enumerate(selected, 1):
            problem_id = case["problem_id"]
            lines.extend(
                [
                    "",
                    f"### Case {index}: `{_md(problem_id)}`",
                    "",
                    f"- Level: `{_md(case['level'])}`",
                    f"- Gold answer: `{_md(case['gold_answer'])}`",
                    f"- 初步 failure label: `{_md(case.get('transition'))}`（辅助判断）",
                ]
            )
            if case.get("roles"):
                lines.append(f"- 涉及角色: `{_md(', '.join(case['roles']))}`")
            if case.get("parser_evidence"):
                lines.append(f"- Parser evidence: `{_md(_json_compact(case['parser_evidence']))}`")
            lines.extend(["", "**Problem**", "", "```text", str(case["problem"]), "```", "", "**各方法最终答案与成本**", "", "| Method | Answer | Correct | Input | Output | Total | Calls |", "|---|---|---:|---:|---:|---:|---:|"])
            for row in _method_answer_table(problem_id, runs):
                tokens = row["tokens"]
                lines.append(
                    f"| {_md(row['display'])} | `{_md(row['answer'])}` | "
                    f"{'yes' if row['correct'] else 'no'} | {tokens['input_tokens']} | "
                    f"{tokens['output_tokens']} | {tokens['total_tokens']} | {tokens['generations']} |"
                )
            lines.extend(["", "**wrong→correct / correct→wrong**", "", f"`{_md(case.get('transition'))}`", "", "**关键 trace（raw output 为截断展示，完整内容在 JSONL）**", "", "| Source | Role | Stage | Parsed | Finish | Tokens | Raw excerpt |", "|---|---|---|---|---|---:|---|"])
            for row in _trace_rows(problem_id, runs, category, case):
                lines.append(
                    f"| {_md(row['source'])} | {_md(row['role'])} | {_md(row['stage'])} | "
                    f"`{_md(row['parsed'])}` | {_md(row['finish'])} | {row['tokens']} | {_md(row['raw'])} |"
                )
            if category in {"C", "D", "E", "F", "G"}:
                source = runs["vanilla_debate"].records[problem_id] if category == "C" else runs["proposed"].records[problem_id]
                outcome = source.get("outcome_analysis") or {}
                lines.extend(["", "**结构化转移证据**", "", "```json", json.dumps(outcome, ensure_ascii=False, indent=2, sort_keys=True), "```"])
    lines.append("")
    return "\n".join(lines)


CSV_FIELDS = (
    "category",
    "case_rank",
    "problem_id",
    "level",
    "failure_label",
    "wrong_to_correct",
    "correct_to_wrong",
    "gold_answer",
    "method_answers",
    "token_costs",
    "trace_paths",
)


def csv_rows(cases: dict[str, list[dict[str, Any]]], runs: dict[str, Run]) -> list[dict[str, Any]]:
    rows = []
    for category in CATEGORY_ORDER:
        for rank, case in enumerate(cases.get(category, []), 1):
            problem_id = case["problem_id"]
            wrong_to_correct = category in {"D", "G"}
            correct_to_wrong = category in {"C", "F"}
            rows.append(
                {
                    "category": category,
                    "case_rank": rank,
                    "problem_id": problem_id,
                    "level": case["level"],
                    "failure_label": case.get("transition"),
                    "wrong_to_correct": wrong_to_correct,
                    "correct_to_wrong": correct_to_wrong,
                    "gold_answer": case["gold_answer"],
                    "method_answers": _json_compact({
                        row["label"]: {"answer": row["answer"], "correct": row["correct"]}
                        for row in _method_answer_table(problem_id, runs)
                    }),
                    "token_costs": _json_compact({
                        label: _token_cost(run.records[problem_id]) for label, run in runs.items()
                    }),
                    "trace_paths": _json_compact({label: str(run.trace_path) for label, run in runs.items()}),
                }
            )
    return rows


def _write_new(path: Path, content: str) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite analysis output: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="append", required=True, help="LABEL=SUMMARY_PATH; include direct, self_consistency, vanilla_debate, proposed")
    parser.add_argument("--output-markdown", type=Path, default=Path("analysis/failure_cases.md"))
    parser.add_argument("--output-csv", type=Path, default=Path("analysis/summary.csv"))
    args = parser.parse_args()
    inputs = _parse_inputs(args.summary)
    runs = {label: _load_run(label, path) for label, path in inputs.items()}
    cases = _select_categories(runs)
    _write_new(args.output_markdown, render_markdown(cases, runs))
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS)
    writer.writeheader()
    writer.writerows(csv_rows(cases, runs))
    _write_new(args.output_csv, buffer.getvalue())
    print(json.dumps({category: len(cases.get(category, [])) for category in CATEGORY_ORDER}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
