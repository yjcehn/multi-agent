import unittest

from math_collab.answers import AnswerParser
from math_collab.backends.mock import MockModelBackend
from math_collab.methods import ChainOfThought, Direct, SelfConsistency
from math_collab.types import GenerationConfig


class BaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = AnswerParser()
        self.config = GenerationConfig(max_tokens=64, seed=100)

    def test_direct_and_cot_share_backend_contract(self) -> None:
        backend = MockModelBackend([r"\boxed{4}", r"steps \boxed{4}"])
        direct = Direct(self.parser).run("2+2?", backend, self.config)
        cot = ChainOfThought(self.parser).run("2+2?", backend, self.config)
        self.assertEqual(direct.final_answer, "4")
        self.assertEqual(cot.final_answer, "4")
        self.assertEqual(len(backend.calls), 2)

    def test_self_consistency_retains_candidates_and_votes(self) -> None:
        backend = MockModelBackend(
            [r"\boxed{4}", r"\boxed{5}", r"\boxed{4}", "no answer", r"\boxed{5}"]
        )
        result = SelfConsistency(self.parser).run("2+2?", backend, self.config)
        self.assertEqual(result.final_answer, "4")
        self.assertEqual(len(result.candidates), 5)
        self.assertEqual(result.voting["counts"], {"4": 2, "5": 2})
        self.assertEqual(result.voting["selected_candidate_index"], 0)
        self.assertEqual(result.voting["parse_failures"], 1)
        self.assertEqual(
            result.generation_parameters["sample_seeds"],
            [100, 101, 102, 103, 104],
        )


if __name__ == "__main__":
    unittest.main()
