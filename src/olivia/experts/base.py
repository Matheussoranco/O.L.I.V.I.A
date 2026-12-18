
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from olivia.llm.client import LLMClient


@dataclass
class ExpertAnswer:

    expert: str
    answer: str = ""
    confidence: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)


class Expert(abc.ABC):

    name: str = "base"
    description: str = ""

    @abc.abstractmethod
    def score(self, question: str) -> float:
        pass

    @abc.abstractmethod
    def answer(self, question: str, client: LLMClient | None = None) -> ExpertAnswer:
        pass


def keyword_score(
    question: str,
    keywords: list[str],
    base: float = 0.0,
    per_hit: float = 0.25,
    cap: float = 0.95,
) -> float:
    text = question.lower()
    hits = sum(1 for kw in keywords if kw in text)
    return min(base + per_hit * hits, cap)
