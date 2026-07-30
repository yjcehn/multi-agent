"""Vanilla multi-agent debate with bounded peer context."""

from __future__ import annotations

from collections import Counter
from typing import Any

from math_collab.answers import AnswerParser, normalize_answer
from math_collab.backends.base import ModelBackend
from math_collab.methods.base import ReasoningMethod
from math_collab.types import GenerationConfig, ReasoningResult


INITIAL_TEMPLATE = """You are {agent_id}, working independently in Round 0.
Solve the following mathematics problem step by step.
You cannot see any other agent's work in this round.
End with exactly one final answer in the form \\boxed{{answer}}.

Problem:
{problem}"""

DEBATE_TEMPLATE = """You are {agent_id} in debate round {round_index}.
Reconsider the mathematics problem using the other agents' solutions from only the
immediately preceding round. Check their reasoning instead of merely voting. You may
keep or change your answer. End with exactly one final answer in the form
\\boxed{{answer}}.

Problem:
{problem}

Other agents' previous-round solutions:
{peer_solutions}"""


def _bounded_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    marker = "\n...[bounded context: middle omitted]...\n"
    remaining = max_chars - len(marker)
    head = remaining // 2
    tail = remaining - head
    return f"{text[:head]}{marker}{text[-tail:]}"


def _candidate(
    *,
    generation: Any,
    parser: AnswerParser,
    candidate_index: int,
    agent_index: int,
    round_index: int,
) -> dict[str, Any]:
    parsed = parser.parse(generation.content or generation.raw_output)
    return {
        "candidate_index": candidate_index,
        "agent_id": f"agent_{agent_index + 1}",
        "agent_index": agent_index,
        "round_index": round_index,
        "parsed_answer": parsed,
        "normalized_answer": normalize_answer(parsed),
        "generation": generation.to_dict(),
    }


def _aggregate(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [candidate for candidate in candidates if candidate["normalized_answer"]]
    counts = Counter(str(candidate["normalized_answer"]) for candidate in valid)
    first_agent_indices = {
        answer: min(
            int(candidate["agent_index"])
            for candidate in valid
            if candidate["normalized_answer"] == answer
        )
        for answer in counts
    }
    ranked = sorted(
        counts,
        key=lambda answer: (-counts[answer], first_agent_indices[answer], answer),
    )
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
        "tie_break": "earliest_agent_then_lexical",
        "counts": dict(counts),
        "first_agent_index": first_agent_indices,
        "ranked_answers": ranked,
        "selected_normalized_answer": selected_key,
        "selected_answer": selected["parsed_answer"] if selected else None,
        "selected_agent_id": selected["agent_id"] if selected else None,
        "selected_agent_index": selected["agent_index"] if selected else None,
        "parse_failures": sum(not candidate["normalized_answer"] for candidate in candidates),
    }


class VanillaMultiAgentDebate(ReasoningMethod):
    """Three-agent debate without a verifier or privileged judge."""

    name = "vanilla_debate"

    def __init__(
        self,
        parser: AnswerParser,
        *,
        num_agents: int = 3,
        debate_rounds: int = 1,
        peer_max_chars: int = 6000,
    ) -> None:
        super().__init__(parser)
        if num_agents < 2:
            raise ValueError("Vanilla debate requires at least two agents")
        if debate_rounds < 0:
            raise ValueError("debate_rounds cannot be negative")
        if peer_max_chars < 256:
            raise ValueError("peer_max_chars must be at least 256")
        self.num_agents = num_agents
        self.debate_rounds = debate_rounds
        self.peer_max_chars = peer_max_chars

    def run(
        self,
        problem: str,
        backend: ModelBackend,
        config: GenerationConfig,
    ) -> ReasoningResult:
        all_candidates: list[dict[str, Any]] = []
        rounds: list[list[dict[str, Any]]] = []
        round_seeds: dict[str, list[int]] = {}

        for round_index in range(self.debate_rounds + 1):
            current_round: list[dict[str, Any]] = []
            seeds: list[int] = []
            for agent_index in range(self.num_agents):
                seed = config.seed + round_index * 1000 + agent_index
                seeds.append(seed)
                if round_index == 0:
                    prompt = INITIAL_TEMPLATE.format(
                        agent_id=f"Agent-{agent_index + 1}",
                        problem=problem,
                    )
                else:
                    peer_blocks = []
                    for peer in rounds[-1]:
                        if int(peer["agent_index"]) == agent_index:
                            continue
                        peer_output = str(peer["generation"]["raw_output"])
                        peer_blocks.append(
                            f"{peer['agent_id']}:\n"
                            f"{_bounded_text(peer_output, self.peer_max_chars)}"
                        )
                    prompt = DEBATE_TEMPLATE.format(
                        agent_id=f"Agent-{agent_index + 1}",
                        round_index=round_index,
                        problem=problem,
                        peer_solutions="\n\n".join(peer_blocks),
                    )
                generation = backend.generate(
                    prompt,
                    config.with_overrides(seed=seed),
                )
                candidate = _candidate(
                    generation=generation,
                    parser=self.parser,
                    candidate_index=len(all_candidates),
                    agent_index=agent_index,
                    round_index=round_index,
                )
                current_round.append(candidate)
                all_candidates.append(candidate)
            rounds.append(current_round)
            round_seeds[str(round_index)] = seeds

        initial_voting = _aggregate(rounds[0])
        final_voting = _aggregate(rounds[-1])
        parameters = config.to_dict()
        parameters.update(
            {
                "num_agents": self.num_agents,
                "debate_rounds": self.debate_rounds,
                "peer_max_chars": self.peer_max_chars,
                "round_seeds": round_seeds,
            }
        )
        return ReasoningResult(
            method=self.name,
            final_answer=final_voting["selected_answer"],
            candidates=all_candidates,
            voting={
                "protocol": {
                    "num_agents": self.num_agents,
                    "initial_round": 0,
                    "debate_rounds": self.debate_rounds,
                    "final_round": self.debate_rounds,
                    "peer_context": "immediately_previous_round_only",
                    "peer_max_chars": self.peer_max_chars,
                    "verifier_used": False,
                },
                "initial": initial_voting,
                "final": final_voting,
            },
            generation_parameters=parameters,
        )
