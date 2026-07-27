"""Deterministic backend for unit and smoke testing."""

from __future__ import annotations

from collections.abc import Iterable
from time import perf_counter

from math_collab.backends.base import ModelBackend
from math_collab.types import GenerationConfig, GenerationResult, ModelMetadata


class MockModelBackend(ModelBackend):
    def __init__(self, responses: Iterable[str]) -> None:
        self._responses = iter(responses)
        self.calls: list[dict[str, object]] = []
        self._metadata = ModelMetadata(
            model_name="mock/testing-only",
            revision="deterministic",
            dtype="none",
            quantization=None,
            inference_backend="mock",
            inference_backend_version=None,
            gpu={"name": "none", "count": 0},
            generation_parameters={},
            server_parameters={},
            served_model_name="mock/testing-only",
        )

    @property
    def metadata(self) -> ModelMetadata:
        return self._metadata

    def generate(self, prompt: str, config: GenerationConfig) -> GenerationResult:
        started = perf_counter()
        try:
            content = next(self._responses)
        except StopIteration as exc:
            raise RuntimeError("MockModelBackend has no response left") from exc
        self.calls.append({"prompt": prompt, "config": config.to_dict()})
        prompt_tokens = len(prompt.split())
        completion_tokens = len(content.split())
        payload = {
            "id": f"mock-{len(self.calls)}",
            "model": self.metadata.model_name,
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }
        return GenerationResult(
            prompt=prompt,
            content=content,
            reasoning_content=None,
            raw_output=content,
            model=self.metadata.model_name,
            seed=config.seed,
            finish_reason="stop",
            token_usage=payload["usage"],
            latency_seconds=perf_counter() - started,
            provider_response=payload,
        )
