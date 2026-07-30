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


def analyze_outcomes(
    result: ReasoningResult,
    reference: str,
    evaluator: MathEvaluator,
) -> dict[str, Any] | None:
    if result.method == "vanilla_debate":
        return _vanilla_debate_outcomes(result, reference, evaluator)
    return None
