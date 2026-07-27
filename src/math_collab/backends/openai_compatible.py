"""OpenAI-compatible HTTP adapter used for the local vLLM server."""

from __future__ import annotations

import json
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from math_collab.backends.base import ModelBackend
from math_collab.types import GenerationConfig, GenerationResult, ModelMetadata


class OpenAICompatibleBackend(ModelBackend):
    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        metadata: ModelMetadata,
        timeout_seconds: int = 1800,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self._metadata = metadata
        self.timeout_seconds = timeout_seconds

    @property
    def metadata(self) -> ModelMetadata:
        return self._metadata

    def generate(self, prompt: str, config: GenerationConfig) -> GenerationResult:
        payload: dict[str, object] = {
            "model": self.metadata.served_model_name or self.metadata.model_name,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": config.max_tokens,
            "temperature": config.temperature,
            "top_p": config.top_p,
            "seed": config.seed,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": config.enable_thinking},
        }
        if config.stop:
            payload["stop"] = list(config.stop)
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            f"{self.endpoint}/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        started = perf_counter()
        try:
            local_opener = build_opener(ProxyHandler({}))
            with local_opener.open(request, timeout=self.timeout_seconds) as response:
                provider_response = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Model server returned HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"Cannot reach model server at {self.endpoint}: {exc}") from exc

        latency = perf_counter() - started
        choices = provider_response.get("choices") or []
        if not choices:
            raise RuntimeError(f"Model server returned no choices: {provider_response}")
        choice = choices[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
        reasoning = message.get("reasoning_content")
        if reasoning:
            raw_output = f"<think>\n{reasoning}\n</think>\n{content}"
        else:
            raw_output = content
        usage = provider_response.get("usage") or {}
        token_usage = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        }
        return GenerationResult(
            prompt=prompt,
            content=content,
            reasoning_content=reasoning,
            raw_output=raw_output,
            model=str(provider_response.get("model") or self.metadata.model_name),
            seed=config.seed,
            finish_reason=choice.get("finish_reason"),
            token_usage=token_usage,
            latency_seconds=latency,
            provider_response=provider_response,
        )
