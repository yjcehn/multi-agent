import unittest

from math_collab.answers import AnswerParser, MathEvaluator
from math_collab.backends.mock import MockModelBackend
from math_collab.methods import VanillaMultiAgentDebate
from math_collab.outcomes import analyze_outcomes
from math_collab.types import GenerationConfig


class VanillaDebateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = AnswerParser()
        self.config = GenerationConfig(max_tokens=64, seed=100)

    def test_rounds_traces_votes_and_transitions(self) -> None:
        backend = MockModelBackend(
            [
                r"agent-one-initial \boxed{1}",
                r"agent-two-initial \boxed{2}",
                r"agent-three-initial \boxed{3}",
                r"agent-one-final \boxed{2}",
                r"agent-two-final \boxed{2}",
                r"agent-three-final \boxed{2}",
            ]
        )
        method = VanillaMultiAgentDebate(
            self.parser,
            num_agents=3,
            debate_rounds=1,
            peer_max_chars=1000,
        )
        result = method.run("Find x.", backend, self.config)

        self.assertEqual(result.final_answer, "2")
        self.assertEqual(len(result.candidates), 6)
        self.assertEqual(result.voting["initial"]["counts"], {"1": 1, "2": 1, "3": 1})
        self.assertEqual(result.voting["initial"]["selected_agent_id"], "agent_1")
        self.assertEqual(result.voting["final"]["counts"], {"2": 3})
        self.assertFalse(result.voting["protocol"]["verifier_used"])
        self.assertEqual(
            result.generation_parameters["round_seeds"],
            {"0": [100, 101, 102], "1": [1100, 1101, 1102]},
        )

        agent_one_round_one_prompt = backend.calls[3]["prompt"]
        self.assertNotIn("agent-one-initial", agent_one_round_one_prompt)
        self.assertIn("agent-two-initial", agent_one_round_one_prompt)
        self.assertIn("agent-three-initial", agent_one_round_one_prompt)

        analysis = analyze_outcomes(result, "2", MathEvaluator())
        self.assertTrue(analysis["wrong_to_correct"])
        self.assertFalse(analysis["correct_to_wrong"])
        self.assertEqual(analysis["agent_wrong_to_correct"], 2)
        self.assertEqual(analysis["agent_correct_to_wrong"], 0)

    def test_peer_context_is_bounded_and_not_recursive(self) -> None:
        long_middle = "x" * 2000
        backend = MockModelBackend(
            [
                rf"start-a {long_middle} end-a \boxed{{1}}",
                rf"start-b {long_middle} end-b \boxed{{1}}",
                rf"start-c {long_middle} end-c \boxed{{1}}",
                r"\boxed{1}",
                r"\boxed{1}",
                r"\boxed{1}",
            ]
        )
        method = VanillaMultiAgentDebate(
            self.parser,
            num_agents=3,
            debate_rounds=1,
            peer_max_chars=256,
        )
        method.run("Bound the prompt.", backend, self.config)
        prompt = str(backend.calls[3]["prompt"])
        self.assertIn("[bounded context: middle omitted]", prompt)
        self.assertLess(len(prompt), 1400)

    def test_invalid_configuration_fails(self) -> None:
        with self.assertRaises(ValueError):
            VanillaMultiAgentDebate(self.parser, num_agents=1)
        with self.assertRaises(ValueError):
            VanillaMultiAgentDebate(self.parser, debate_rounds=-1)


if __name__ == "__main__":
    unittest.main()
