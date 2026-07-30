"""Selective verification-guided collaboration with bounded orchestration."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from math_collab.answers import AnswerParser, normalize_answer
from math_collab.backends.base import ModelBackend
from math_collab.methods.base import ReasoningMethod
from math_collab.types import GenerationConfig, ReasoningResult


SOLVER_STANDARD_TEMPLATE = """You are {role}.
Solve the following mathematics problem carefully and show a clear step-by-step
derivation. End with exactly one final answer in the form \\boxed{{answer}}.

Problem:
{problem}"""

SOLVER_DIVERSE_TEMPLATE = """You are Solver-B.
Independently solve the following mathematics problem. Try to use a different
approach, derivation path, or checking strategy from the most obvious solution.
You cannot see Solver-A's work. End with exactly one final answer in the form
\\boxed{{answer}}.

Problem:
{problem}"""

LIGHT_VERIFIER_TEMPLATE = """You are a lightweight mathematical verifier.
Check whether Solution A and Solution B give the same answer and whether their shared
conclusion has an obvious critical error. Do not solve the whole problem unless needed.
Return exactly one JSON object and no Markdown:
{{
  "answers_consistent": true,
  "passed": true,
  "issue_a": "none or a concise concrete issue",
  "issue_b": "none or a concise concrete issue",
  "preferred_solution": "A, B, both, or neither",
  "confidence": 0.0
}}

Problem:
{problem}

Solution A:
{solution_a}

Solution B:
{solution_b}"""

FULL_VERIFIER_TEMPLATE = """You are a rigorous mathematical Verifier.
Compare the two proposed solutions. Do not use simple majority voting. Locate the
first key disagreement, check the reasoning steps, identify a concrete issue in each
solution when present, select the preferred solution, and report confidence. Keep every
field concise so the complete JSON object fits within the output limit.
Return exactly one JSON object and no Markdown:
{{
  "answers_consistent": false,
  "first_key_disagreement": "concise description",
  "reasoning_check": "concise step-level assessment",
  "issue_a": "specific issue or none",
  "issue_b": "specific issue or none",
  "preferred_solution": "A, B, both, or neither",
  "confidence": 0.0
}}

Problem:
{problem}

Solution A:
{solution_a}

Solution B:
{solution_b}"""

REVISION_TEMPLATE = """You are {role}.
Revisit your solution using the Verifier's critique below. Correct the specific issue
if it is valid, but do not blindly accept it. This is your only revision opportunity.
End with exactly one final answer in the form \\boxed{{answer}}.

Problem:
{problem}

Your previous solution:
{previous_solution}

Verifier critique for you:
{critique}"""

FINAL_JUDGE_TEMPLATE = """You are the Final Judge.
Using the original problem, the current Solution A and Solution B, and the Verifier
decision, select the best supported final answer. Do not vote by agent identity.
Be concise: check only the decisive step and make sure to output exactly one final
answer in the form \\boxed{{answer}} before reaching the output limit.

Problem:
{problem}

Current Solution A:
{solution_a}

Current Solution B:
{solution_b}

Verifier decision:
{verifier_decision}"""


def _bounded_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    marker = "\n...[bounded context: middle omitted]...\n"
    remaining = max_chars - len(marker)
    head = remaining // 2
    tail = remaining - head
    return f"{text[:head]}{marker}{text[-tail:]}"


def _json_object(text: str) -> tuple[dict[str, Any] | None, str | None]:
    decoder = json.JSONDecoder()
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value, None
    return None, "no valid JSON object found"


def _string(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _confidence(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return min(1.0, max(0.0, parsed))


def _structured_decision(text: str, *, mode: str) -> dict[str, Any]:
    payload, error = _json_object(text)
    if mode == "light":
        required_types: dict[str, type | tuple[type, ...]] = {
            "answers_consistent": bool,
            "passed": bool,
            "issue_a": str,
            "issue_b": str,
            "preferred_solution": str,
            "confidence": (int, float),
        }
    else:
        required_types = {
            "answers_consistent": bool,
            "first_key_disagreement": (str, type(None)),
            "reasoning_check": str,
            "issue_a": str,
            "issue_b": str,
            "preferred_solution": str,
            "confidence": (int, float),
        }
    valid = payload is not None and all(
        key in payload
        and isinstance(payload[key], expected_type)
        and not (
            key == "confidence"
            and isinstance(payload[key], bool)
        )
        for key, expected_type in required_types.items()
    )
    if payload is not None and not valid:
        error = "JSON object failed verifier schema validation"
    payload = payload or {}
    decision: dict[str, Any] = {
        "mode": mode,
        "structured_output_valid": valid,
        "parse_error": error,
        "answers_consistent": bool(payload.get("answers_consistent", False)),
        "issue_a": _string(payload.get("issue_a"), "unspecified"),
        "issue_b": _string(payload.get("issue_b"), "unspecified"),
        "preferred_solution": _string(payload.get("preferred_solution"), "neither"),
        "confidence": _confidence(payload.get("confidence")),
        "raw_json": payload,
    }
    if mode == "light":
        decision["passed"] = valid and bool(payload.get("passed", False))
    else:
        disagreement_default = "none" if decision["answers_consistent"] else "unspecified"
        decision["first_key_disagreement"] = _string(
            payload.get("first_key_disagreement"),
            disagreement_default,
        )
        decision["reasoning_check"] = _string(
            payload.get("reasoning_check"),
            "unspecified",
        )
    return decision


def _has_issue(value: Any) -> bool:
    normalized = _string(value).lower().strip(" .")
    no_issue = {
        "",
        "none",
        "no issue",
        "no issues",
        "no specific issue",
        "not applicable",
        "n/a",
    }
    no_issue_prefixes = (
        "none",
        "no issue",
        "no error",
        "no specific issue",
        "not applicable",
    )
    return normalized not in no_issue and not normalized.startswith(no_issue_prefixes)


def _aggregate(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [candidate for candidate in candidates if candidate["normalized_answer"]]
    counts = Counter(str(candidate["normalized_answer"]) for candidate in valid)
    first_indices = {
        answer: min(
            int(candidate["candidate_index"])
            for candidate in valid
            if candidate["normalized_answer"] == answer
        )
        for answer in counts
    }
    ranked = sorted(counts, key=lambda answer: (-counts[answer], first_indices[answer], answer))
    selected_key = ranked[0] if ranked else None
    selected = next(
        (
            candidate
            for candidate in candidates
            if candidate["normalized_answer"] == selected_key
        ),
        None,
    )
    return {
        "strategy": "majority_normalized_answer",
        "tie_break": "earliest_candidate_then_lexical",
        "counts": dict(counts),
        "ranked_answers": ranked,
        "selected_normalized_answer": selected_key,
        "selected_answer": selected["parsed_answer"] if selected else None,
        "selected_role": selected["role"] if selected else None,
        "parse_failures": sum(not candidate["normalized_answer"] for candidate in candidates),
    }


def _role_tokens(calls: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    totals: dict[str, dict[str, int]] = {}
    for call in calls:
        role = str(call["role"])
        usage = call["generation"]["token_usage"]
        counter = totals.setdefault(
            role,
            {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "generations": 0,
            },
        )
        counter["prompt_tokens"] += int(usage.get("prompt_tokens", 0))
        counter["completion_tokens"] += int(usage.get("completion_tokens", 0))
        counter["total_tokens"] += int(usage.get("total_tokens", 0))
        counter["generations"] += 1
    return totals


class _CallLedger:
    def __init__(
        self,
        *,
        backend: ModelBackend,
        parser: AnswerParser,
        base_config: GenerationConfig,
        max_total_tokens: int,
    ) -> None:
        self.backend = backend
        self.parser = parser
        self.base_config = base_config
        self.max_total_tokens = max_total_tokens
        self.calls: list[dict[str, Any]] = []
        self.total_tokens = 0
        self.blocked_stage: str | None = None

    def call(
        self,
        *,
        prompt: str,
        role: str,
        stage: str,
        seed_offset: int,
        max_tokens: int,
        parse_answer: bool,
    ) -> dict[str, Any] | None:
        config = self.base_config.with_overrides(
            seed=self.base_config.seed + seed_offset,
            max_tokens=min(self.base_config.max_tokens, max_tokens),
        )
        estimated_prompt_tokens = max(1, len(prompt) // 4)
        projected_total = self.total_tokens + estimated_prompt_tokens + config.max_tokens
        if projected_total > self.max_total_tokens:
            self.blocked_stage = stage
            return None
        generation = self.backend.generate(prompt, config)
        parsed = (
            self.parser.parse(generation.content or generation.raw_output)
            if parse_answer
            else None
        )
        call = {
            "candidate_index": len(self.calls),
            "role": role,
            "stage": stage,
            "parsed_answer": parsed,
            "normalized_answer": normalize_answer(parsed),
            "generation": generation.to_dict(),
        }
        self.calls.append(call)
        self.total_tokens += int(generation.token_usage.get("total_tokens", 0))
        if self.total_tokens >= self.max_total_tokens:
            self.blocked_stage = f"after_{stage}"
        return call


class SelectiveVerificationGuidedCollaboration(ReasoningMethod):
    """Two independent solvers with selective verification and one revision round."""

    name = "selective_verification"

    def __init__(
        self,
        parser: AnswerParser,
        *,
        max_context_chars: int = 6000,
        max_total_tokens: int = 16000,
        max_revision_rounds: int = 1,
        light_verifier_max_tokens: int = 384,
        full_verifier_max_tokens: int = 1024,
        final_judge_max_tokens: int = 1024,
        no_verifier: bool = False,
        always_debate: bool = False,
        same_solver_prompt: bool = False,
    ) -> None:
        super().__init__(parser)
        if max_context_chars < 256:
            raise ValueError("max_context_chars must be at least 256")
        if max_total_tokens < 1:
            raise ValueError("max_total_tokens must be positive")
        if max_revision_rounds not in (0, 1):
            raise ValueError("max_revision_rounds must be 0 or 1")
        if min(
            light_verifier_max_tokens,
            full_verifier_max_tokens,
            final_judge_max_tokens,
        ) < 1:
            raise ValueError("role-specific max_tokens values must be positive")
        self.max_context_chars = max_context_chars
        self.max_total_tokens = max_total_tokens
        self.max_revision_rounds = max_revision_rounds
        self.light_verifier_max_tokens = light_verifier_max_tokens
        self.full_verifier_max_tokens = full_verifier_max_tokens
        self.final_judge_max_tokens = final_judge_max_tokens
        self.no_verifier = no_verifier
        self.always_debate = always_debate
        self.same_solver_prompt = same_solver_prompt

    def run(
        self,
        problem: str,
        backend: ModelBackend,
        config: GenerationConfig,
    ) -> ReasoningResult:
        ledger = _CallLedger(
            backend=backend,
            parser=self.parser,
            base_config=config,
            max_total_tokens=self.max_total_tokens,
        )
        solver_a_prompt = SOLVER_STANDARD_TEMPLATE.format(role="Solver-A", problem=problem)
        if self.same_solver_prompt:
            solver_b_prompt = SOLVER_STANDARD_TEMPLATE.format(role="Solver-B", problem=problem)
        else:
            solver_b_prompt = SOLVER_DIVERSE_TEMPLATE.format(problem=problem)

        solver_a = ledger.call(
            prompt=solver_a_prompt,
            role="solver_a",
            stage="initial",
            seed_offset=0,
            max_tokens=config.max_tokens,
            parse_answer=True,
        )
        solver_b = ledger.call(
            prompt=solver_b_prompt,
            role="solver_b",
            stage="initial",
            seed_offset=1,
            max_tokens=config.max_tokens,
            parse_answer=True,
        )
        initial_solutions = [
            candidate for candidate in (solver_a, solver_b) if candidate is not None
        ]
        initial_aggregation = _aggregate(initial_solutions)
        current_a = solver_a
        current_b = solver_b
        revisions: list[dict[str, Any]] = []
        triggered_collaboration = False
        early_stop = False
        verifier_decision: dict[str, Any] = {
            "mode": "not_started",
            "light": None,
            "full": None,
            "structured_output_failures": 0,
        }
        termination_reason = "completed"
        final_source = "candidate_aggregation"
        final_answer = initial_aggregation["selected_answer"]

        if solver_a is None or solver_b is None:
            termination_reason = f"token_budget_before_{ledger.blocked_stage or 'initial_solver'}"
        else:
            same_answer = bool(solver_a["normalized_answer"]) and (
                solver_a["normalized_answer"] == solver_b["normalized_answer"]
            )
            full_decision: dict[str, Any] | None = None

            if self.no_verifier:
                verifier_decision["mode"] = "no_verifier"
                if same_answer and not self.always_debate:
                    early_stop = True
                    termination_reason = "early_stop_no_verifier_consensus"
                    final_source = "initial_consensus"
                    final_answer = solver_a["parsed_answer"]
                else:
                    triggered_collaboration = True
            elif same_answer and not self.always_debate:
                light_prompt = LIGHT_VERIFIER_TEMPLATE.format(
                    problem=problem,
                    solution_a=_bounded_text(
                        str(solver_a["generation"]["raw_output"]),
                        self.max_context_chars,
                    ),
                    solution_b=_bounded_text(
                        str(solver_b["generation"]["raw_output"]),
                        self.max_context_chars,
                    ),
                )
                light_call = ledger.call(
                    prompt=light_prompt,
                    role="verifier",
                    stage="light_verification",
                    seed_offset=10,
                    max_tokens=self.light_verifier_max_tokens,
                    parse_answer=False,
                )
                if light_call is None:
                    verifier_decision["mode"] = "token_budget"
                    termination_reason = (
                        f"token_budget_before_{ledger.blocked_stage or 'light_verification'}"
                    )
                else:
                    light_decision = _structured_decision(
                        str(light_call["generation"]["content"]),
                        mode="light",
                    )
                    light_call["structured_output"] = light_decision
                    verifier_decision["light"] = light_decision
                    verifier_decision["structured_output_failures"] += int(
                        not light_decision["structured_output_valid"]
                    )
                    light_passed = (
                        light_decision["passed"]
                        and not _has_issue(light_decision["issue_a"])
                        and not _has_issue(light_decision["issue_b"])
                    )
                    if light_passed:
                        verifier_decision["mode"] = "light_pass"
                        early_stop = True
                        termination_reason = "early_stop_light_verifier"
                        final_source = "verified_initial_consensus"
                        final_answer = solver_a["parsed_answer"]
                    else:
                        triggered_collaboration = True
            else:
                triggered_collaboration = True

            needs_full_verifier = (
                not self.no_verifier
                and not early_stop
                and termination_reason == "completed"
            )
            if needs_full_verifier:
                full_prompt = FULL_VERIFIER_TEMPLATE.format(
                    problem=problem,
                    solution_a=_bounded_text(
                        str(current_a["generation"]["raw_output"]),
                        self.max_context_chars,
                    ),
                    solution_b=_bounded_text(
                        str(current_b["generation"]["raw_output"]),
                        self.max_context_chars,
                    ),
                )
                full_call = ledger.call(
                    prompt=full_prompt,
                    role="verifier",
                    stage="full_verification",
                    seed_offset=20,
                    max_tokens=self.full_verifier_max_tokens,
                    parse_answer=False,
                )
                if full_call is None:
                    verifier_decision["mode"] = "token_budget"
                    termination_reason = (
                        f"token_budget_before_{ledger.blocked_stage or 'full_verification'}"
                    )
                else:
                    full_decision = _structured_decision(
                        str(full_call["generation"]["content"]),
                        mode="full",
                    )
                    full_call["structured_output"] = full_decision
                    verifier_decision["mode"] = "full"
                    verifier_decision["full"] = full_decision
                    verifier_decision["structured_output_failures"] += int(
                        not full_decision["structured_output_valid"]
                    )

            if (
                full_decision is not None
                and full_decision["structured_output_valid"]
                and self.max_revision_rounds == 1
                and termination_reason == "completed"
            ):
                revision_specs = (
                    ("solver_a", "Solver-A", current_a, full_decision["issue_a"], 30),
                    ("solver_b", "Solver-B", current_b, full_decision["issue_b"], 31),
                )
                for role, display_role, current, critique, seed_offset in revision_specs:
                    if not _has_issue(critique):
                        continue
                    revision_prompt = REVISION_TEMPLATE.format(
                        role=display_role,
                        problem=problem,
                        previous_solution=_bounded_text(
                            str(current["generation"]["raw_output"]),
                            self.max_context_chars,
                        ),
                        critique=_bounded_text(str(critique), self.max_context_chars),
                    )
                    revision = ledger.call(
                        prompt=revision_prompt,
                        role=role,
                        stage="revision_1",
                        seed_offset=seed_offset,
                        max_tokens=config.max_tokens,
                        parse_answer=True,
                    )
                    if revision is None:
                        termination_reason = (
                            f"token_budget_before_{ledger.blocked_stage or 'revision_1'}"
                        )
                        break
                    applied = bool(revision["normalized_answer"])
                    revision["revision_applied"] = applied
                    revision["critique"] = critique
                    revisions.append(revision)
                    if applied and role == "solver_a":
                        current_a = revision
                    elif applied and role == "solver_b":
                        current_b = revision

            current_solutions = [
                candidate for candidate in (current_a, current_b) if candidate is not None
            ]
            candidate_aggregation = _aggregate(current_solutions)
            if not early_stop and termination_reason == "completed":
                judge_prompt = FINAL_JUDGE_TEMPLATE.format(
                    problem=problem,
                    solution_a=_bounded_text(
                        str(current_a["generation"]["raw_output"]),
                        self.max_context_chars,
                    ),
                    solution_b=_bounded_text(
                        str(current_b["generation"]["raw_output"]),
                        self.max_context_chars,
                    ),
                    verifier_decision=_bounded_text(
                        json.dumps(verifier_decision, ensure_ascii=False, sort_keys=True),
                        self.max_context_chars,
                    ),
                )
                judge = ledger.call(
                    prompt=judge_prompt,
                    role="final_judge",
                    stage="final_judgment",
                    seed_offset=40,
                    max_tokens=self.final_judge_max_tokens,
                    parse_answer=True,
                )
                if judge is None:
                    termination_reason = (
                        f"token_budget_before_{ledger.blocked_stage or 'final_judgment'}"
                    )
                    final_source = "candidate_aggregation_after_budget_stop"
                    final_answer = candidate_aggregation["selected_answer"]
                elif judge["parsed_answer"]:
                    final_source = "final_judge"
                    final_answer = judge["parsed_answer"]
                else:
                    final_source = "candidate_aggregation_after_judge_parse_failure"
                    final_answer = candidate_aggregation["selected_answer"]
            elif not early_stop:
                final_source = "candidate_aggregation_after_termination"
                final_answer = candidate_aggregation["selected_answer"]

        current_solutions = [
            candidate for candidate in (current_a, current_b) if candidate is not None
        ]
        final_candidate_aggregation = _aggregate(current_solutions)
        role_tokens = _role_tokens(ledger.calls)
        parameters = config.to_dict()
        parameters["selective_verification"] = {
            "max_context_chars": self.max_context_chars,
            "max_total_tokens": self.max_total_tokens,
            "max_revision_rounds": self.max_revision_rounds,
            "light_verifier_max_tokens": self.light_verifier_max_tokens,
            "full_verifier_max_tokens": self.full_verifier_max_tokens,
            "final_judge_max_tokens": self.final_judge_max_tokens,
            "ablations": {
                "no_verifier": self.no_verifier,
                "always_debate": self.always_debate,
                "same_solver_prompt": self.same_solver_prompt,
            },
        }
        return ReasoningResult(
            method=self.name,
            final_answer=final_answer,
            candidates=ledger.calls,
            voting={
                "initial_aggregation": initial_aggregation,
                "final_candidate_aggregation": final_candidate_aggregation,
                "final_aggregation": {
                    "source": final_source,
                    "selected_answer": final_answer,
                    "selected_normalized_answer": normalize_answer(final_answer),
                },
                "triggered_collaboration": triggered_collaboration,
                "early_stop": early_stop,
                "verifier_decision": verifier_decision,
                "revision_count": len(revisions),
                "revisions": [
                    {
                        "role": revision["role"],
                        "stage": revision["stage"],
                        "critique": revision["critique"],
                        "revision_applied": revision["revision_applied"],
                        "parsed_answer": revision["parsed_answer"],
                    }
                    for revision in revisions
                ],
                "role_tokens": role_tokens,
                "total_tokens": sum(
                    tokens["total_tokens"] for tokens in role_tokens.values()
                ),
                "token_budget": self.max_total_tokens,
                "termination_reason": termination_reason,
            },
            generation_parameters=parameters,
        )
