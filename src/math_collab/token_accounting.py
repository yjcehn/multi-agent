"""Common token accounting for all reasoning methods."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TokenAccounting:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    generations: int = 0

    def add(self, usage: dict[str, int]) -> None:
        self.prompt_tokens += int(usage.get("prompt_tokens", 0))
        self.completion_tokens += int(usage.get("completion_tokens", 0))
        reported_total = int(usage.get("total_tokens", 0))
        self.total_tokens += reported_total or (
            int(usage.get("prompt_tokens", 0)) + int(usage.get("completion_tokens", 0))
        )
        self.generations += 1

    def to_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "generations": self.generations,
        }
