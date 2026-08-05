"""Reference-aware outcome analysis kept outside reasoning methods."""

from __future__ import annotations

from typing import Any

from math_collab.answers import MathEvaluator
from math_collab.types import ReasoningResult


def _evaluation(evaluator: MathEvaluator, answer: str | None, reference: str) -> dict[str, Any]:
    return {
        "answer": answer,
        "evaluation": evaluator.evaluate(answer, reference).to_dict(),
    }


def _vanilla_debate_outcomes(
    result: ReasoningResult,
    reference: str,
    evaluator: MathEvaluator,
) -> dict[str, Any]:
    by_agent: dict[str, list[dict[str, Any]]] = {}
    for candidate in result.candidates:
        by_agent.setdefault(str(candidate["agent_id"]), []).append(candidate)

    agent_transitions = []
    for agent_id, candidates in sorted(by_agent.items()):
        ordered = sorted(candidates, key=lambda candidate: int(candidate["round_index"]))
        initial = _evaluation(evaluator, ordered[0]["parsed_answer"], reference)
        final = _evaluation(evaluator, ordered[-1]["parsed_answer"], reference)
        initial_correct = bool(initial["evaluation"]["correct"])
        final_correct = bool(final["evaluation"]["correct"])
        agent_transitions.append(
            {
                "agent_id": agent_id,
                "initial": initial,
                "final": final,
                "wrong_to_correct": not initial_correct and final_correct,
                "correct_to_wrong": initial_correct and not final_correct,
            }
        )

    voting = result.voting or {}
    initial_aggregate = _evaluation(
        evaluator,
        (voting.get("initial") or {}).get("selected_answer"),
        reference,
    )
    final_aggregate = _evaluation(evaluator, result.final_answer, reference)
    initial_correct = bool(initial_aggregate["evaluation"]["correct"])
    final_correct = bool(final_aggregate["evaluation"]["correct"])
    return {
        "unit": "normalized_aggregate_answer",
        "initial_aggregate": initial_aggregate,
        "final_aggregate": final_aggregate,
        "wrong_to_correct": not initial_correct and final_correct,
        "correct_to_wrong": initial_correct and not final_correct,
        "agent_transitions": agent_transitions,
        "agent_wrong_to_correct": sum(
            int(transition["wrong_to_correct"]) for transition in agent_transitions
        ),
        "agent_correct_to_wrong": sum(
            int(transition["correct_to_wrong"]) for transition in agent_transitions
        ),
    }


def _selective_verification_outcomes(
    result: ReasoningResult,
    reference: str,
    evaluator: MathEvaluator,
) -> dict[str, Any]:
    voting = result.voting or {}
    initial = _evaluation(
        evaluator,
        (voting.get("initial_aggregation") or {}).get("selected_answer"),
        reference,
    )
    final = _evaluation(evaluator, result.final_answer, reference)
    initial_correct = bool(initial["evaluation"]["correct"])
    final_correct = bool(final["evaluation"]["correct"])
    solver_initial = {}
    solver_final = {}
    for role in ("solver_a", "solver_b"):
        role_calls = [
            candidate
            for candidate in result.candidates
            if candidate.get("role") == role and candidate.get("stage") in {"initial", "revision_1"}
        ]
        initial_call = next(
            (candidate for candidate in role_calls if candidate.get("stage") == "initial"),
            None,
        )
        final_call = next(
            (
                candidate
                for candidate in reversed(role_calls)
                if candidate.get("stage") == "revision_1"
                and candidate.get("revision_applied")
            ),
            initial_call,
        )
        solver_initial[role] = _evaluation(
            evaluator,
            initial_call["parsed_answer"] if initial_call else None,
            reference,
        )
        solver_final[role] = _evaluation(
            evaluator,
            final_call["parsed_answer"] if final_call else None,
            reference,
        )
    return {
        "unit": "initial_normalized_aggregate_to_final_orchestrator_answer",
        "initial_aggregate": initial,
        "final_aggregate": final,
        "wrong_to_correct": not initial_correct and final_correct,
        "correct_to_wrong": initial_correct and not final_correct,
        "solver_initial": solver_initial,
        "solver_final": solver_final,
        "triggered_collaboration": bool(voting.get("triggered_collaboration")),
        "early_stop": bool(voting.get("early_stop")),
        "verifier_decision": voting.get("verifier_decision"),
        "revision_count": int(voting.get("revision_count", 0)),
        "role_tokens": voting.get("role_tokens", {}),
        "total_tokens": int(voting.get("total_tokens", 0)),
        "termination_reason": voting.get("termination_reason"),
    }


def analyze_outcomes(
    result: ReasoningResult,
    reference: str,
    evaluator: MathEvaluator,
) -> dict[str, Any] | None:
    if result.method == "vanilla_debate":
        return _vanilla_debate_outcomes(result, reference, evaluator)
    if result.method == "selective_verification":
        return _selective_verification_outcomes(result, reference, evaluator)
    return None
