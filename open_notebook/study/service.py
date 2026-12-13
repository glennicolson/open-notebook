"""Study mode: card sync, review scheduling, due counts, stats and quiz grading."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.artifact import GeneratedArtifact
from open_notebook.domain.study import Flashcard, FlashcardReview
from open_notebook.exceptions import InvalidInputError

from .fsrs import RATINGS, Scheduler

SCHEDULER = Scheduler()
#: New cards introduced per day, across all notebooks.
NEW_CARDS_PER_DAY = 20
MAX_TZ_OFFSET_MINUTES = 14 * 60


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_day(moment: datetime, tz_offset_minutes: int = 0) -> str:
    """The learner's calendar day at ``moment``; the offset is minutes east of UTC."""
    offset = max(-MAX_TZ_OFFSET_MINUTES, min(MAX_TZ_OFFSET_MINUTES, tz_offset_minutes))
    return (
        (moment.astimezone(timezone.utc) + timedelta(minutes=offset)).date().isoformat()
    )


# --- cards -------------------------------------------------------------------


async def sync_cards_from_artifact(artifact: GeneratedArtifact) -> int:
    """Turn a flashcards artifact into card records.

    Regenerating replaces the cards of this artifact that were never reviewed
    and keeps the ones with history, so progress is never thrown away.
    """
    data = artifact.data() or {}
    if not artifact.id:
        return 0
    await repo_query(
        "DELETE flashcard WHERE artifact = $artifact AND reps = 0",
        {"artifact": artifact.id},
    )
    kept = await Flashcard.query("artifact = $artifact", {"artifact": artifact.id})
    seen = {_normalize(card.front) for card in kept}
    created = 0
    for item in data.get("cards") or []:
        front, back = (
            str(item.get("front", "")).strip(),
            str(item.get("back", "")).strip(),
        )
        if not front or not back or _normalize(front) in seen:
            continue
        seen.add(_normalize(front))
        await Flashcard(
            notebook=str(artifact.notebook),
            artifact=artifact.id,
            front=front,
            back=back,
            tags=[str(tag) for tag in item.get("tags") or []][:10],
            source_id=item.get("source_id"),
            quote=item.get("quote"),
            char_start=item.get("char_start"),
            char_end=item.get("char_end"),
        ).save()
        created += 1
    return created


def intervals_for(card: Flashcard, now: datetime) -> Dict[str, float]:
    """Seconds until the card is next due, for each rating."""
    preview = SCHEDULER.preview(card.memory(), now)
    names = {1: "again", 2: "hard", 3: "good", 4: "easy"}
    return {names[rating]: preview[rating].total_seconds() for rating in RATINGS}


async def review_card(
    card: Flashcard,
    rating: int,
    *,
    now: Optional[datetime] = None,
    tz_offset_minutes: int = 0,
) -> Flashcard:
    if rating not in RATINGS:
        raise InvalidInputError(
            "rating must be 1 (again), 2 (hard), 3 (good) or 4 (easy)"
        )
    if card.suspended:
        raise InvalidInputError("This card is suspended; resume it to review it")
    now = now or utcnow()
    state_before = card.state
    memory = SCHEDULER.review(card.memory(), rating, now)
    card.apply(memory)
    await card.save()
    assert card.id and memory.due
    await FlashcardReview(
        card=card.id,
        notebook=str(card.notebook),
        rating=rating,
        state_before=state_before,
        reviewed_at=now,
        day=local_day(now, tz_offset_minutes),
        interval_seconds=(memory.due - now).total_seconds(),
    ).save()
    return card


def _scope(notebook_id: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    if notebook_id:
        return "notebook = $notebook AND ", {"notebook": ensure_record_id(notebook_id)}
    return "", {}


async def new_cards_left_today(today: str) -> int:
    rows = await repo_query(
        "SELECT count() AS n FROM flashcard_review WHERE day = $day AND state_before = 'new' GROUP ALL",
        {"day": today},
    )
    introduced = rows[0]["n"] if rows else 0
    return max(0, NEW_CARDS_PER_DAY - introduced)


async def review_queue(
    notebook_id: Optional[str],
    *,
    limit: int = 20,
    now: Optional[datetime] = None,
    tz_offset_minutes: int = 0,
) -> List[Flashcard]:
    """Cards to study now: (re)learning first, then due reviews, then new cards."""
    now = now or utcnow()
    scope, params = _scope(notebook_id)
    params["now"] = now
    cards = await Flashcard.query(
        f"{scope}suspended = false AND state IN ['learning', 'relearning'] AND due <= $now",
        params,
        f"ORDER BY due ASC LIMIT {int(limit)}",
    )
    if len(cards) < limit:
        cards += await Flashcard.query(
            f"{scope}suspended = false AND state = 'review' AND due <= $now",
            params,
            f"ORDER BY due ASC LIMIT {int(limit) - len(cards)}",
        )
    room = min(
        limit - len(cards),
        await new_cards_left_today(local_day(now, tz_offset_minutes)),
    )
    if room > 0:
        cards += await Flashcard.query(
            f"{scope}suspended = false AND state = 'new'",
            params,
            f"ORDER BY created ASC LIMIT {room}",
        )
    return cards


async def due_counts(*, now: Optional[datetime] = None) -> Dict[str, Dict[str, int]]:
    """Per notebook: cards due now, new cards waiting and cards in total."""
    now = now or utcnow()
    counts: Dict[str, Dict[str, int]] = {}

    def entry(notebook: Any) -> Dict[str, int]:
        return counts.setdefault(
            str(notebook), {"due": 0, "new": 0, "total": 0, "suspended": 0}
        )

    for row in await repo_query(
        "SELECT notebook, state, suspended, count() AS n FROM flashcard GROUP BY notebook, state, suspended"
    ):
        entry(row["notebook"])["total"] += row["n"]
        if row.get("suspended"):
            entry(row["notebook"])["suspended"] += row["n"]
        elif row["state"] == "new":
            entry(row["notebook"])["new"] += row["n"]
    for row in await repo_query(
        "SELECT notebook, count() AS n FROM flashcard "
        "WHERE suspended = false AND state != 'new' AND due <= $now GROUP BY notebook",
        {"now": now},
    ):
        entry(row["notebook"])["due"] += row["n"]
    return counts


# --- stats -------------------------------------------------------------------


def streak_from_days(days_studied: set[str], today: str) -> int:
    """Consecutive days studied, ending today or (if today has none yet) yesterday."""
    cursor = date.fromisoformat(today)
    if today not in days_studied:
        cursor -= timedelta(days=1)
    streak = 0
    while cursor.isoformat() in days_studied:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


async def study_stats(
    notebook_id: Optional[str],
    *,
    days: int = 30,
    now: Optional[datetime] = None,
    tz_offset_minutes: int = 0,
) -> Dict[str, Any]:
    now = now or utcnow()
    today = local_day(now, tz_offset_minutes)
    since = (date.fromisoformat(today) - timedelta(days=days - 1)).isoformat()
    scope, params = _scope(notebook_id)
    rows = await repo_query(
        f"SELECT day, rating, state_before, count() AS n FROM flashcard_review "
        f"WHERE {scope}day >= $since GROUP BY day, rating, state_before",
        {**params, "since": since},
    )
    per_day: Dict[str, Dict[str, int]] = {}
    mature_total = mature_recalled = 0
    for row in rows:
        entry = per_day.setdefault(
            row["day"], {"reviews": 0, "again": 0, "hard": 0, "good": 0, "easy": 0}
        )
        entry["reviews"] += row["n"]
        entry[{1: "again", 2: "hard", 3: "good", 4: "easy"}[row["rating"]]] += row["n"]
        if row["state_before"] == "review":
            mature_total += row["n"]
            mature_recalled += row["n"] if row["rating"] > 1 else 0
    # The streak is not scoped to a notebook: studying anything keeps it alive.
    studied = await repo_query("SELECT day FROM flashcard_review GROUP BY day")
    start = date.fromisoformat(since)
    daily = [
        {
            "day": day,
            **per_day.get(
                day, {"reviews": 0, "again": 0, "hard": 0, "good": 0, "easy": 0}
            ),
        }
        for day in (
            (start + timedelta(days=offset)).isoformat() for offset in range(days)
        )
    ]
    return {
        "today": today,
        "reviewed_today": per_day.get(today, {}).get("reviews", 0),
        "streak": streak_from_days({row["day"] for row in studied}, today),
        "retention": round(mature_recalled / mature_total, 4) if mature_total else None,
        "total_reviews": sum(entry["reviews"] for entry in per_day.values()),
        "daily": daily,
    }


# --- quizzes -----------------------------------------------------------------

_ARTICLES = {"a", "an", "the"}


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    folded = re.sub(r"[^\w\s]", " ", folded)
    words = [word for word in folded.split() if word not in _ARTICLES]
    return " ".join(words)


def answer_matches(question_type: str, expected: str, response: str) -> bool:
    """Lenient for typed answers (case, punctuation, articles, small typos);
    exact for multiple choice."""
    want, got = _normalize(expected), _normalize(response)
    if not got:
        return False
    if question_type == "multiple_choice" or want == got:
        return want == got
    if SequenceMatcher(None, want, got, autojunk=False).ratio() >= 0.85:
        return True
    want_words, got_words = want.split(), got.split()
    # The expected words appear in a response that is not a guess-everything essay.
    return (
        bool(want_words)
        and set(want_words) <= set(got_words)
        and len(got_words) <= 2 * len(want_words) + 3
    )


def grade_quiz(
    questions: List[Dict[str, Any]], responses: Dict[int, str]
) -> List[Dict[str, Any]]:
    results = []
    for index, question in enumerate(questions):
        response = (responses.get(index) or "").strip()
        results.append(
            {
                "index": index,
                "type": question.get("type"),
                "question": question.get("question"),
                "options": question.get("options") or [],
                "response": response,
                "answer": question.get("answer"),
                "correct": answer_matches(
                    str(question.get("type")), str(question.get("answer", "")), response
                ),
                "explanation": question.get("explanation"),
                "source_id": question.get("source_id"),
                "quote": question.get("quote"),
                "char_start": question.get("char_start"),
                "char_end": question.get("char_end"),
            }
        )
    return results
