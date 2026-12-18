
from __future__ import annotations

import math
from dataclasses import dataclass

MIN_EASE = 1.3
INITIAL_EASE = 2.5


def round_half_up(value: float) -> float:
    return float(math.floor(value + 0.5)) if value >= 0 else float(math.ceil(value - 0.5))


@dataclass
class SM2State:

    ease: float = INITIAL_EASE
    interval_days: float = 0.0
    repetitions: int = 0

    def as_tuple(self) -> tuple[float, float, int]:
        return (round(self.ease, 10), self.interval_days, self.repetitions)


def update_ease(ease: float, quality: int) -> float:
    updated = ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    return max(MIN_EASE, updated)


def review(state: SM2State, quality: int) -> SM2State:
    if not 0 <= quality <= 5:
        raise ValueError(f"SM-2 quality must be 0..5, got {quality}")

    ease_before = state.ease

    if quality < 3:
        repetitions = 0
        interval = 1.0
    else:
        repetitions = state.repetitions + 1
        if repetitions == 1:
            interval = 1.0
        elif repetitions == 2:
            interval = 6.0
        else:
            interval = round_half_up(state.interval_days * ease_before)

    return SM2State(
        ease=update_ease(ease_before, quality),
        interval_days=interval,
        repetitions=repetitions,
    )


def replay(grades: list[int]) -> list[SM2State]:
    state = SM2State()
    history: list[SM2State] = []
    for quality in grades:
        state = review(state, quality)
        history.append(state)
    return history
