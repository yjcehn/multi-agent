"""One shared answer parser and evaluator for every method."""

from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any


def _balanced_braced(text: str, opening: int) -> tuple[str | None, int]:
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[opening + 1 : index], index
    return None, opening


class AnswerParser:
    _fallbacks = (
        re.compile(
            r"(?:final\s+answer|answer)\s*(?:is\s*[:=]?|[:=])\s*(.+)",
            re.IGNORECASE,
        ),
        re.compile(r"therefore[,\s]+(.+)", re.IGNORECASE),
    )

    def parse(self, output: str) -> str | None:
        boxed: list[str] = []
        for marker in (r"\boxed{", r"\fbox{"):
            start = 0
            while True:
                marker_index = output.find(marker, start)
                if marker_index < 0:
                    break
                value, end = _balanced_braced(output, marker_index + len(marker) - 1)
                if value is not None:
                    boxed.append(value.strip())
                    start = end + 1
                else:
                    break
        if boxed:
            return self._clean(boxed[-1])

        lines = [line.strip() for line in output.splitlines() if line.strip()]
        for line in reversed(lines):
            for pattern in self._fallbacks:
                match = pattern.search(line)
                if match:
                    return self._clean(match.group(1))
        return None

    @staticmethod
    def _clean(value: str) -> str | None:
        value = value.strip()
        value = re.sub(r"^[\s$]+|[\s$]+$", "", value)
        value = re.sub(r"(?:\\?\.|[.!])+$", "", value).strip()
        value = value.strip("$").strip()
        return value or None


def normalize_answer(value: str | None) -> str:
    if value is None:
        return ""
    normalized = value.strip()
    normalized = normalized.replace(r"\left", "").replace(r"\right", "")
    normalized = normalized.replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac")
    normalized = normalized.replace(r"\!", "").replace(r"\,", "")
    normalized = normalized.replace("−", "-").replace("–", "-")
    normalized = normalized.replace("$", "")
    normalized = re.sub(r"\\text\s*\{([^{}]*)\}", r"\1", normalized)
    normalized = re.sub(r"\s+", "", normalized)
    normalized = normalized.rstrip(".,")
    if normalized.startswith("+"):
        normalized = normalized[1:]
    return normalized


_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _safe_number(expression: str) -> float | Fraction | None:
    expression = expression.replace("^", "**")
    expression = re.sub(r"\\frac\{(-?\d+)\}\{(-?\d+)\}", r"(\1/\2)", expression)
    expression = expression.replace(r"\pi", f"({math.pi})")
    if not re.fullmatch(r"[0-9eE.+\-*/()]+", expression):
        return None

    def evaluate(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
            return _BINARY_OPERATORS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
            return _UNARY_OPERATORS[type(node.op)](evaluate(node.operand))
        raise ValueError("unsafe numeric expression")

    try:
        return evaluate(ast.parse(expression, mode="eval"))
    except (SyntaxError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None


@dataclass(frozen=True)
class Evaluation:
    correct: bool
    prediction_normalized: str
    reference_normalized: str
    comparison: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "correct": self.correct,
            "prediction_normalized": self.prediction_normalized,
            "reference_normalized": self.reference_normalized,
            "comparison": self.comparison,
        }


class MathEvaluator:
    def evaluate(self, prediction: str | None, reference: str) -> Evaluation:
        predicted = normalize_answer(prediction)
        expected = normalize_answer(reference)
        if predicted and predicted == expected:
            return Evaluation(True, predicted, expected, "normalized_exact")

        predicted_number = _safe_number(predicted)
        expected_number = _safe_number(expected)
        if predicted_number is not None and expected_number is not None:
            try:
                is_equal = math.isclose(
                    float(predicted_number),
                    float(expected_number),
                    rel_tol=1e-9,
                    abs_tol=1e-12,
                )
            except (TypeError, ValueError, OverflowError):
                is_equal = False
            return Evaluation(is_equal, predicted, expected, "numeric")
        return Evaluation(False, predicted, expected, "normalized_mismatch")
