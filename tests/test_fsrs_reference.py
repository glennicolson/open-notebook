"""Our FSRS scheduler against the reference implementation.

`open_notebook/study/fsrs.py` is a dependency-free port. The PyPI package
`fsrs` (py-fsrs, the reference implementation, a dev-only dependency) is the
authority: for the same parameters, with fuzzing off, every review must leave
the same state, step, stability, difficulty and due date in both, and both
must report the same retrievability.

The port mirrors the reference's arithmetic expression for expression, so the
floats agree to the last bit on one machine; the tolerance below only leaves
room for a libm that rounds `**` differently between the two call sites.
"""

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Sequence, Tuple

import fsrs as reference
import pytest

from open_notebook.study.fsrs import (
    AGAIN,
    EASY,
    FSRS6_PARAMETERS,
    GOOD,
    HARD,
    Memory,
    Scheduler,
)

START = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
REL = 1e-12

STATE_NAMES = {
    reference.State.Learning: "learning",
    reference.State.Review: "review",
    reference.State.Relearning: "relearning",
}

# Scheduler settings to compare under: the defaults, both ends of desired
# retention, and every shape of learning / relearning steps the scheduling
# code branches on.
CONFIGS: Dict[str, Dict[str, Any]] = {
    "defaults": {},
    "retention-0.80": {"desired_retention": 0.8},
    "retention-0.97": {"desired_retention": 0.97},
    "no-learning-steps": {"learning_steps": ()},
    "one-learning-step": {"learning_steps": (timedelta(minutes=5),)},
    "three-learning-steps": {
        "learning_steps": (
            timedelta(minutes=1),
            timedelta(minutes=10),
            timedelta(days=1),
        )
    },
    "no-relearning-steps": {"relearning_steps": ()},
    "two-relearning-steps": {
        "relearning_steps": (timedelta(minutes=10), timedelta(days=1))
    },
    "maximum-interval-30": {"maximum_interval": 30},
}

# What "when is the next review" means, relative to the previous one.
ON_TIME = "on_time"  # exactly when the card is due


def _both(config: Dict[str, Any]) -> Tuple[reference.Scheduler, Scheduler]:
    return reference.Scheduler(enable_fuzzing=False, **config), Scheduler(**config)


def _assert_same(card: reference.Card, memory: Memory, where: str) -> None:
    assert memory.state == STATE_NAMES[card.state], where
    assert memory.step == card.step, where
    assert memory.stability == pytest.approx(card.stability, rel=REL), where
    assert memory.difficulty == pytest.approx(card.difficulty, rel=REL), where
    assert memory.due == card.due, where
    assert memory.last_review == card.last_review, where


def _replay(config: Dict[str, Any], reviews: Sequence[Tuple[int, Any]]) -> List[Memory]:
    """Run `reviews` through both schedulers, comparing after every review.

    Each review is (rating, wait): `wait` is a timedelta since the previous
    review, or ON_TIME for "when the card came due".
    """
    ref, ours = _both(config)
    card = reference.Card(card_id=1)
    memory = Memory()
    now = START
    history = []
    for index, (rating, wait) in enumerate(reviews):
        if index:
            now = card.due if wait == ON_TIME else now + wait
        where = f"review {index} (rating {rating}) at {now.isoformat()}"

        assert ours.retrievability(memory, now) == pytest.approx(
            ref.get_card_retrievability(card, now), rel=REL
        ), where
        card, _ = ref.review_card(card, reference.Rating(rating), now)
        memory = ours.review(memory, rating, now)
        _assert_same(card, memory, where)
        history.append(memory)
    return history


def test_default_parameters_are_the_reference_defaults():
    assert FSRS6_PARAMETERS == tuple(reference.scheduler.DEFAULT_PARAMETERS)
    assert len(FSRS6_PARAMETERS) == 21


NAMED_SEQUENCES: Dict[str, List[Tuple[int, Any]]] = {
    "good-every-time-on-schedule": [(GOOD, ON_TIME)] * 12,
    "easy-first-then-on-schedule": [(EASY, ON_TIME)] + [(GOOD, ON_TIME)] * 8,
    "hard-through-the-learning-steps": [(HARD, ON_TIME)] * 4 + [(GOOD, ON_TIME)] * 4,
    "again-while-learning": [
        (AGAIN, ON_TIME),
        (AGAIN, ON_TIME),
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
    ],
    "lapse-and-relearn": [
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
        (AGAIN, ON_TIME),
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
        (AGAIN, ON_TIME),
        (HARD, ON_TIME),
        (EASY, ON_TIME),
    ],
    "reviews-long-overdue": [
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
        (GOOD, timedelta(days=30)),
        (HARD, timedelta(days=120)),
        (EASY, timedelta(days=400)),
        (AGAIN, timedelta(days=900)),
        (GOOD, ON_TIME),
    ],
    "reviewed-early-the-same-day": [
        (GOOD, ON_TIME),
        (GOOD, ON_TIME),
        (HARD, timedelta(minutes=5)),
        (GOOD, timedelta(hours=3)),
        (EASY, timedelta(hours=1)),
        (AGAIN, timedelta(minutes=30)),
        (HARD, timedelta(minutes=2)),
    ],
    "learning-step-answered-a-day-late": [
        (GOOD, ON_TIME),
        (HARD, timedelta(days=2)),
        (GOOD, timedelta(days=1, hours=5)),
        (GOOD, ON_TIME),
    ],
    "every-rating-in-turn": [
        (rating, ON_TIME) for rating in (AGAIN, HARD, GOOD, EASY) * 5
    ],
}


@pytest.mark.parametrize("config_name", CONFIGS)
@pytest.mark.parametrize("sequence_name", NAMED_SEQUENCES)
def test_named_sequences_match_the_reference(sequence_name, config_name):
    _replay(CONFIGS[config_name], NAMED_SEQUENCES[sequence_name])


def _random_reviews(seed: int, length: int) -> List[Tuple[int, Any]]:
    """A reproducible review history: mostly on time, sometimes minutes later
    (same day), sometimes days or years late."""
    rng = random.Random(seed)
    reviews: List[Tuple[int, Any]] = []
    for _ in range(length):
        rating = rng.choices((AGAIN, HARD, GOOD, EASY), weights=(2, 2, 5, 2))[0]
        kind = rng.random()
        wait: Any
        if kind < 0.5:
            wait = ON_TIME
        elif kind < 0.7:
            wait = timedelta(minutes=rng.randint(0, 600))
        elif kind < 0.9:
            wait = timedelta(days=rng.randint(1, 60), minutes=rng.randint(0, 1440))
        else:
            wait = timedelta(days=rng.randint(100, 1500))
        reviews.append((rating, wait))
    return reviews


@pytest.mark.parametrize("config_name", CONFIGS)
def test_random_histories_match_the_reference(config_name):
    """100 seeded histories of 40 reviews per configuration: 36,000 reviews in
    all, each compared field by field."""
    for seed in range(100):
        _replay(CONFIGS[config_name], _random_reviews(seed, 40))


def test_preview_intervals_match_the_reference():
    """The interval shown on each grade button is what the reference would
    schedule for that grade."""
    ref, ours = _both({})
    card = reference.Card(card_id=1)
    memory = Memory()
    now = START
    for rating in (GOOD, GOOD, GOOD, HARD, AGAIN, GOOD, EASY):
        expected = {
            option: ref.review_card(card, reference.Rating(option), now)[0].due - now
            for option in (AGAIN, HARD, GOOD, EASY)
        }
        assert ours.preview(memory, now) == expected

        card, _ = ref.review_card(card, reference.Rating(rating), now)
        memory = ours.review(memory, rating, now)
        now = card.due


def test_hard_on_the_same_day_does_not_lower_stability():
    """The one place the port had drifted from the reference.

    A same-day review multiplies stability by an increase that is floored at
    1.0 for every passing grade. The port floored it for Good and Easy only,
    so Hard a few minutes after Good cut stability from 2.3065 to about 1.33
    (factor e^(0.5425 * (0.0912 - 1)) * 2.3065^-0.0658 = 0.578) where the
    reference keeps 2.3065.
    """
    history = _replay({}, [(GOOD, ON_TIME), (HARD, timedelta(minutes=5))])

    first, second = history
    assert first.stability == pytest.approx(2.3065)
    assert second.stability == pytest.approx(2.3065)
