"""Day 1 baseline reasoning methods."""

from __future__ import annotations

from collections import Counter

from math_collab.answers import AnswerParser, normalize_answer
from math_collab.backends.base import ModelBackend
from math_collab.methods.base import ReasoningMethod
from math_collab.types import GenerationConfig, ReasoningResult


DIRECT_TEMPLATE = """Solve the following mathematics problem.
Return only the final answer in the form \\boxed{{answer}}. Do not include an explanation.

Problem:
{problem}"""

COT_TEMPLATE = """Solve the following mathematics problem.
Reason carefully step by step. End with exactly one final answer in the form \\boxed{{answer}}.

Problem:
{problem}"""


def _candidate(result: object, parser: AnswerParser, index: int) -> dict[str, object]:
    generation = result
    parsed = parser.parse(generation.content or generation.raw_output)
    return {
        "candidate_index": index,
        "parsed_answer": parsed,
        "normalized_answer": normalize_answer(parsed),
        "generation": generation.to_dict(),
    }


class Direct(ReasoningMethod):
    name = "direct"

    def run(
        self,
        problem: str,
        backend: ModelBackend,
        config: GenerationConfig,
    ) -> ReasoningResult:
        generation = backend.generate(DIRECT_TEMPLATE.format(problem=problem), config)
        candidate = _candidate(generation, self.parser, 0)
        return ReasoningResult(
            method=self.name,
            final_answer=candidate["parsed_answer"],
            candidates=[candidate],
            voting=None,
            generation_parameters=config.to_dict(),
        )


class ChainOfThought(ReasoningMethod):
    name = "cot"

    def run(
        self,
        problem: str,
        backend: ModelBackend,
        config: GenerationConfig,
    ) -> ReasoningResult:
        generation = backend.generate(COT_TEMPLATE.format(problem=problem), config)
        candidate = _candidate(generation, self.parser, 0)
        return ReasoningResult(
            method=self.name,
            final_answer=candidate["parsed_answer"],
            candidates=[candidate],
            voting=None,
            generation_parameters=config.to_dict(),
        )


class SelfConsistency(ReasoningMethod):
    name = "self_consistency"

    def __init__(
        self,
        parser: AnswerParser,
        *,
        num_samples: int = 5,
        temperature: float = 0.7,
        top_p: float = 0.95,
    ) -> None:
        super().__init__(parser)
        if num_samples < 1:
            raise ValueError("num_samples must be positive")
        if temperature <= 0:
            raise ValueError("Self-Consistency requires temperature > 0")
        self.num_samples = num_samples
        self.temperature = temperature
        self.top_p = top_p

    def run(
        self,
        problem: str,
        backend: ModelBackend,
        config: GenerationConfig,
    ) -> ReasoningResult:
        sample_config = config.with_overrides(temperature=self.temperature, top_p=self.top_p)
        candidates: list[dict[str, object]] = []
        for index in range(self.num_samples):
            seeded_config = sample_config.with_overrides(seed=config.seed + index)
            generation = backend.generate(COT_TEMPLATE.format(problem=problem), seeded_config)
            candidates.append(_candidate(generation, self.parser, index))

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
            (candidate for candidate in candidates if candidate["normalized_answer"] == selected_key),
            None,
        )
        voting = {
            "strategy": "majority_normalized_answer",
            "tie_break": "earliest_candidate_then_lexical",
            "counts": dict(counts),
            "first_candidate_index": first_indices,
            "ranked_answers": ranked,
            "selected_normalized_answer": selected_key,
            "selected_candidate_index": selected["candidate_index"] if selected else None,
            "parse_failures": sum(not candidate["normalized_answer"] for candidate in candidates),
        }
        effective_parameters = sample_config.to_dict()
        effective_parameters["num_samples"] = self.num_samples
        effective_parameters["sample_seeds"] = [
            config.seed + index for index in range(self.num_samples)
        ]
        return ReasoningResult(
            method=self.name,
            final_answer=selected["parsed_answer"] if selected else None,
            candidates=candidates,
            voting=voting,
            generation_parameters=effective_parameters,
        )
