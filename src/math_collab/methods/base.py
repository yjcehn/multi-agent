"""Unified reasoning-method contract."""

from __future__ import annotations

from abc import ABC, abstractmethod

from math_collab.answers import AnswerParser
from math_collab.backends.base import ModelBackend
from math_collab.types import GenerationConfig, ReasoningResult


class ReasoningMethod(ABC):
    name: str

    def __init__(self, parser: AnswerParser) -> None:
        self.parser = parser

    @abstractmethod
    def run(
        self,
        problem: str,
        backend: ModelBackend,
        config: GenerationConfig,
    ) -> ReasoningResult:
        """Run a method without access to the reference answer."""
