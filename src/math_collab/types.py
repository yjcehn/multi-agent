"""Shared immutable experiment data types."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any


@dataclass(frozen=True)
class GenerationConfig:
    max_tokens: int = 1024
    temperature: float = 0.0
    top_p: float = 1.0
    seed: int = 42
    enable_thinking: bool = False
    stop: tuple[str, ...] = ()

    def with_overrides(self, **changes: Any) -> "GenerationConfig":
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["stop"] = list(self.stop)
        return data


@dataclass(frozen=True)
class ModelMetadata:
    model_name: str
    revision: str
    dtype: str
    quantization: str | None
    inference_backend: str
    inference_backend_version: str | None
    gpu: dict[str, Any]
    generation_parameters: dict[str, Any]
    server_parameters: dict[str, Any] = field(default_factory=dict)
    served_model_name: str | None = None
    endpoint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GenerationResult:
    prompt: str
    content: str
    reasoning_content: str | None
    raw_output: str
    model: str
    seed: int
    finish_reason: str | None
    token_usage: dict[str, int]
    latency_seconds: float
    provider_response: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ReasoningResult:
    method: str
    final_answer: str | None
    candidates: list[dict[str, Any]]
    voting: dict[str, Any] | None
    generation_parameters: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
