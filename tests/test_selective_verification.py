import json
import unittest

from math_collab.answers import AnswerParser, MathEvaluator
from math_collab.backends.mock import MockModelBackend
from math_collab.methods import SelectiveVerificationGuidedCollaboration
from math_collab.outcomes import analyze_outcomes
from math_collab.types import GenerationConfig


def verifier_json(**overrides: object) -> str:
    payload = {
        "answers_consistent": False,
        "first_key_disagreement": "A makes an arithmetic error.",
        "reasoning_check": "B checks the decisive step correctly.",
        "issue_a": "A adds 2 and 2 incorrectly.",
        "issue_b": "none",
        "preferred_solution": "B",
        "confidence": 0.9,
    }
    payload.update(overrides)
    return json.dumps(payload)


class SelectiveVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = AnswerParser()
        self.config = GenerationConfig(max_tokens=128, seed=200)

    def test_equal_answers_use_light_verifier_and_stop(self) -> None:
        backend = MockModelBackend(
            [
                r"A work \boxed{4}",
                r"B independent work \boxed{4}",
                json.dumps(
                    {
                        "answers_consistent": True,
                        "passed": True,
                        "issue_a": "none",
                        "issue_b": "none",
                        "preferred_solution": "both",
                        "confidence": 0.95,
                    }
                ),
            ]
        )
        method = SelectiveVerificationGuidedCollaboration(self.parser)
        result = method.run("2+2?", backend, self.config)

        self.assertEqual(result.final_answer, "4")
        self.assertEqual(len(result.candidates), 3)
        self.assertTrue(result.voting["early_stop"])
        self.assertFalse(result.voting["triggered_collaboration"])
        self.assertEqual(result.voting["verifier_decision"]["mode"], "light_pass")
        self.assertEqual(result.voting["revision_count"], 0)
        self.assertNotIn("A work", backend.calls[1]["prompt"])
        self.assertEqual(
            result.voting["total_tokens"],
            sum(
                tokens["total_tokens"]
                for tokens in result.voting["role_tokens"].values()
            ),
        )

        analysis = analyze_outcomes(result, "4", MathEvaluator())
        self.assertFalse(analysis["wrong_to_correct"])
        self.assertFalse(analysis["correct_to_wrong"])
        self.assertTrue(analysis["early_stop"])

    def test_disagreement_full_verifier_revision_and_final_judge(self) -> None:
        backend = MockModelBackend(
            [
                r"A wrong work \boxed{3}",
                r"B independent work \boxed{4}",
                verifier_json(),
                r"A corrected work \boxed{4}",
                r"Judge checks B and corrected A. \boxed{4}",
            ]
        )
        method = SelectiveVerificationGuidedCollaboration(self.parser)
        result = method.run("2+2?", backend, self.config)

        self.assertEqual(result.final_answer, "4")
        self.assertTrue(result.voting["triggered_collaboration"])
        self.assertFalse(result.voting["early_stop"])
        self.assertEqual(result.voting["verifier_decision"]["mode"], "full")
        self.assertTrue(
            result.voting["verifier_decision"]["full"]["structured_output_valid"]
        )
        self.assertEqual(result.voting["revision_count"], 1)
        self.assertEqual(result.voting["revisions"][0]["role"], "solver_a")
        self.assertEqual(result.voting["final_aggregation"]["source"], "final_judge")
        self.assertEqual(
            [candidate["role"] for candidate in result.candidates],
            ["solver_a", "solver_b", "verifier", "solver_a", "final_judge"],
        )
        self.assertIn("A adds 2 and 2 incorrectly", backend.calls[3]["prompt"])
        self.assertNotIn("A wrong work", backend.calls[1]["prompt"])

        analysis = analyze_outcomes(result, "4", MathEvaluator())
        self.assertTrue(analysis["wrong_to_correct"])
        self.assertFalse(analysis["correct_to_wrong"])
        self.assertTrue(analysis["solver_final"]["solver_a"]["evaluation"]["correct"])

    def test_no_verifier_ablation_skips_verifier(self) -> None:
        backend = MockModelBackend(
            [
                r"A \boxed{3}",
                r"B \boxed{4}",
                r"Judge \boxed{4}",
            ]
        )
        method = SelectiveVerificationGuidedCollaboration(
            self.parser,
            no_verifier=True,
        )
        result = method.run("2+2?", backend, self.config)
        self.assertEqual(result.voting["verifier_decision"]["mode"], "no_verifier")
        self.assertEqual(
            [candidate["role"] for candidate in result.candidates],
            ["solver_a", "solver_b", "final_judge"],
        )

    def test_invalid_verifier_json_never_drives_revision(self) -> None:
        backend = MockModelBackend(
            [
                r"A \boxed{3}",
                r"B \boxed{4}",
                '{"preferred_solution": "B"}',
                r"Judge \boxed{4}",
            ]
        )
        method = SelectiveVerificationGuidedCollaboration(self.parser)
        result = method.run("2+2?", backend, self.config)
        decision = result.voting["verifier_decision"]
        self.assertEqual(decision["structured_output_failures"], 1)
        self.assertFalse(decision["full"]["structured_output_valid"])
        self.assertEqual(result.voting["revision_count"], 0)
        self.assertEqual(
            [candidate["role"] for candidate in result.candidates],
            ["solver_a", "solver_b", "verifier", "final_judge"],
        )

    def test_always_debate_and_same_prompt_ablations(self) -> None:
        backend = MockModelBackend(
            [
                r"A \boxed{4}",
                r"B \boxed{4}",
                verifier_json(
                    answers_consistent=True,
                    first_key_disagreement=None,
                    issue_a="none",
                    issue_b="none",
                    preferred_solution="both",
                ),
                r"Judge \boxed{4}",
            ]
        )
        method = SelectiveVerificationGuidedCollaboration(
            self.parser,
            always_debate=True,
            same_solver_prompt=True,
        )
        result = method.run("2+2?", backend, self.config)
        self.assertFalse(result.voting["early_stop"])
        self.assertEqual(result.voting["verifier_decision"]["mode"], "full")
        self.assertTrue(
            result.voting["verifier_decision"]["full"]["structured_output_valid"]
        )
        self.assertNotIn("different approach", str(backend.calls[1]["prompt"]))

    def test_budget_stops_additional_calls(self) -> None:
        backend = MockModelBackend(
            [
                r"A \boxed{3}",
                r"B \boxed{4}",
                verifier_json(),
            ]
        )
        method = SelectiveVerificationGuidedCollaboration(
            self.parser,
            max_total_tokens=300,
            full_verifier_max_tokens=128,
            final_judge_max_tokens=128,
        )
        result = method.run("2+2?", backend, self.config)
        self.assertIn("token_budget", result.voting["termination_reason"])
        self.assertLessEqual(len(result.candidates), 3)

    def test_invalid_limits_fail(self) -> None:
        with self.assertRaises(ValueError):
            SelectiveVerificationGuidedCollaboration(
                self.parser,
                max_revision_rounds=2,
            )
        with self.assertRaises(ValueError):
            SelectiveVerificationGuidedCollaboration(
                self.parser,
                max_total_tokens=0,
            )


if __name__ == "__main__":
    unittest.main()
