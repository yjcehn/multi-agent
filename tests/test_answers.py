import unittest

from math_collab.answers import AnswerParser, MathEvaluator, normalize_answer


class AnswerParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = AnswerParser()

    def test_last_nested_boxed_answer(self) -> None:
        output = r"Work \boxed{1}. Finally \boxed{\frac{14}{3}}."
        self.assertEqual(self.parser.parse(output), r"\frac{14}{3}")

    def test_fallback(self) -> None:
        self.assertEqual(self.parser.parse("The final answer is: $7$."), "7")

    def test_parse_failure(self) -> None:
        self.assertIsNone(self.parser.parse("No conclusion was produced"))

    def test_normalization(self) -> None:
        self.assertEqual(normalize_answer(r"$\left(\frac{1}{2}\right)$"), r"(\frac{1}{2})")


class MathEvaluatorTests(unittest.TestCase):
    def test_exact_tex(self) -> None:
        result = MathEvaluator().evaluate(r"\dfrac{14}{3}", r"\frac{14}{3}")
        self.assertTrue(result.correct)

    def test_numeric_fraction(self) -> None:
        result = MathEvaluator().evaluate(r"\frac{1}{2}", "0.5")
        self.assertTrue(result.correct)

    def test_incorrect(self) -> None:
        self.assertFalse(MathEvaluator().evaluate("2", "3").correct)


if __name__ == "__main__":
    unittest.main()
