"""Unified model backend contract."""

from __future__ import annotations

from abc import ABC, abstractmethod

from math_collab.types import GenerationConfig, GenerationResult, ModelMetadata


class ModelBackend(ABC):
    """One prompt in, one fully traced generation out."""

    @property
    @abstractmethod
    def metadata(self) -> ModelMetadata:
        """Return immutable provenance for this backend."""

    @abstractmethod
    def generate(self, prompt: str, config: GenerationConfig) -> GenerationResult:
        """Generate one response while retaining provider metadata and usage."""
