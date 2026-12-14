"""FSRS spaced-repetition scheduler (Free Spaced Repetition Scheduler).

A dependency-free implementation of FSRS-6 with the published default
parameters, following the reference scheduler's behaviour: short learning and
relearning steps in minutes, then day-granular review intervals derived from
memory stability at the desired retention.

Pure functions over a small state object: no clock, no database, no
randomness. Interval fuzzing is not implemented.

Checked against the reference implementation (the PyPI package ``fsrs``, a
dev-only dependency) in tests/test_fsrs_reference.py: same state, step,
stability, difficulty and due date after every review, with fuzzing off. The
formulas keep the reference's arithmetic (``math.e ** x``, the same grouping)
so the floats agree exactly; keep that when editing them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Dict, Literal, Optional, Sequence, Tuple

AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4
RATINGS: Tuple[int, ...] = (AGAIN, HARD, GOOD, EASY)
CardState = Literal["new", "learning", "review", "relearning"]

#: FSRS-6 default weights.
FSRS6_PARAMETERS: Tuple[float, ...] = (
    0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001, 1.8722, 0.1666, 0.796,
    1.4835, 0.0614, 0.2629, 1.6483, 0.6014, 1.8729, 0.5425, 0.0912, 0.0658, 0.1542,
)  # fmt: skip
STABILITY_MIN = 0.001


@dataclass(frozen=True)
class Memory:
    """What the scheduler knows about one card."""

    state: CardState = "new"
    step: Optional[int] = None
    stability: Optional[float] = None
    difficulty: Optional[float] = None
    due: Optional[datetime] = None
    last_review: Optional[datetime] = None
    reps: int = 0
    lapses: int = 0


class Scheduler:
    def __init__(
        self,
        parameters: Sequence[float] = FSRS6_PARAMETERS,
        desired_retention: float = 0.9,
        learning_steps: Sequence[timedelta] = (
            timedelta(minutes=1),
            timedelta(minutes=10),
        ),
        relearning_steps: Sequence[timedelta] = (timedelta(minutes=10),),
        maximum_interval: int = 36500,
    ):
        if len(parameters) != 21:
            raise ValueError("FSRS-6 needs 21 parameters")
        if not 0 < desired_retention < 1:
            raise ValueError("desired_retention must be between 0 and 1")
        self.w = tuple(parameters)
        self.desired_retention = desired_retention
        self.learning_steps = tuple(learning_steps)
        self.relearning_steps = tuple(relearning_steps)
        self.maximum_interval = maximum_interval
        self._decay = -self.w[20]
        self._factor = 0.9 ** (1 / self._decay) - 1

    # --- the memory model ---------------------------------------------------

    def retrievability(self, memory: Memory, now: datetime) -> float:
        """Probability of recall at ``now``; elapsed time counts whole days."""
        if memory.last_review is None or not memory.stability:
            return 0.0
        elapsed_days = max(0, (now - memory.last_review).days)
        return (1 + self._factor * elapsed_days / memory.stability) ** self._decay

    def _initial_stability(self, rating: int) -> float:
        return max(self.w[rating - 1], STABILITY_MIN)

    def _initial_difficulty(self, rating: int, clamp: bool = True) -> float:
        difficulty = self.w[4] - (math.e ** (self.w[5] * (rating - 1))) + 1
        return min(max(difficulty, 1.0), 10.0) if clamp else difficulty

    def _next_difficulty(self, difficulty: float, rating: int) -> float:
        delta = -(self.w[6] * (rating - 3))
        damped = difficulty + (10.0 - difficulty) * delta / 9.0
        # Mean reversion towards the difficulty of a card first rated Easy.
        target = self._initial_difficulty(EASY, clamp=False)
        return min(max(self.w[7] * target + (1 - self.w[7]) * damped, 1.0), 10.0)

    def _short_term_stability(self, stability: float, rating: int) -> float:
        """Stability after a review on the same day as the previous one.

        Any passing grade (Hard, Good, Easy) can only keep or raise stability;
        only Again lowers it. The reference floors Hard too, which the formula
        in the FSRS-6 write-up (Good and Easy only) does not say.
        """
        increase = (math.e ** (self.w[17] * (rating - 3 + self.w[18]))) * (
            stability ** -self.w[19]
        )
        if rating in (HARD, GOOD, EASY):
            increase = max(increase, 1.0)
        return max(stability * increase, STABILITY_MIN)

    def _next_stability(
        self, difficulty: float, stability: float, recall: float, rating: int
    ) -> float:
        w = self.w
        if rating == AGAIN:
            long_term = (
                w[11]
                * (difficulty ** -w[12])
                * (((stability + 1) ** w[13]) - 1)
                * (math.e ** ((1 - recall) * w[14]))
            )
            short_term = stability / (math.e ** (w[17] * w[18]))
            return max(min(long_term, short_term), STABILITY_MIN)
        hard_penalty = w[15] if rating == HARD else 1
        easy_bonus = w[16] if rating == EASY else 1
        growth = (
            (math.e ** w[8])
            * (11 - difficulty)
            * (stability ** -w[9])
            * ((math.e ** ((1 - recall) * w[10])) - 1)
            * hard_penalty
            * easy_bonus
        )
        return max(stability * (1 + growth), STABILITY_MIN)

    def interval_days(self, stability: float) -> int:
        """Days until recall probability falls to the desired retention."""
        days = (stability / self._factor) * (
            self.desired_retention ** (1 / self._decay) - 1
        )
        return min(max(round(days), 1), self.maximum_interval)

    # --- scheduling ---------------------------------------------------------

    def review(self, memory: Memory, rating: int, now: datetime) -> Memory:
        """The card's memory state after it is graded ``rating`` at ``now``."""
        if rating not in RATINGS:
            raise ValueError("rating must be 1 (again), 2 (hard), 3 (good) or 4 (easy)")
        state: CardState = "learning" if memory.state == "new" else memory.state
        step = memory.step if memory.step is not None else 0
        same_day = (
            memory.last_review is not None and (now - memory.last_review).days < 1
        )

        if memory.stability is None or memory.difficulty is None:
            stability = self._initial_stability(rating)
            difficulty = self._initial_difficulty(rating)
        else:
            if same_day:
                stability = self._short_term_stability(memory.stability, rating)
            else:
                stability = self._next_stability(
                    memory.difficulty,
                    memory.stability,
                    self.retrievability(memory, now),
                    rating,
                )
            difficulty = self._next_difficulty(memory.difficulty, rating)

        graduated = timedelta(days=self.interval_days(stability))
        lapses = memory.lapses
        next_step: Optional[int]
        if state == "review":
            if rating == AGAIN:
                lapses += 1
            if rating == AGAIN and self.relearning_steps:
                state, next_step, interval = "relearning", 0, self.relearning_steps[0]
            else:
                next_step, interval = None, graduated
        else:
            steps = (
                self.learning_steps if state == "learning" else self.relearning_steps
            )
            if not steps or (step >= len(steps) and rating != AGAIN):
                state, next_step, interval = "review", None, graduated
            elif rating == AGAIN:
                next_step, interval = 0, steps[0]
            elif rating == HARD:
                next_step = step
                if step == 0 and len(steps) == 1:
                    interval = steps[0] * 1.5
                elif step == 0:
                    interval = (steps[0] + steps[1]) / 2.0
                else:
                    interval = steps[step]
            elif rating == GOOD and step + 1 < len(steps):
                next_step, interval = step + 1, steps[step + 1]
            else:
                state, next_step, interval = "review", None, graduated

        return replace(
            memory,
            state=state,
            step=next_step,
            stability=stability,
            difficulty=difficulty,
            due=now + interval,
            last_review=now,
            reps=memory.reps + 1,
            lapses=lapses,
        )

    def preview(self, memory: Memory, now: datetime) -> Dict[int, timedelta]:
        """How long until the card is next due, for each possible rating."""
        intervals = {}
        for rating in RATINGS:
            due = self.review(memory, rating, now).due
            assert due is not None
            intervals[rating] = due - now
        return intervals
