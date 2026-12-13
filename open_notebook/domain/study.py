"""Flashcards, their review log and quiz attempts."""

from datetime import datetime, timezone
from typing import Any, ClassVar, Dict, List, Literal, Optional

from pydantic import field_validator

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import ObjectModel
from open_notebook.study.fsrs import Memory

CardState = Literal["new", "learning", "review", "relearning"]


def _aware(value: Any) -> Any:
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class Flashcard(ObjectModel):
    table_name: ClassVar[str] = "flashcard"
    nullable_fields: ClassVar[set[str]] = {
        "artifact", "source_id", "quote", "char_start", "char_end",
        "step", "stability", "difficulty", "due", "last_review",
    }  # fmt: skip
    notebook: str
    artifact: Optional[str] = None
    front: str
    back: str
    tags: List[str] = []
    source_id: Optional[str] = None
    quote: Optional[str] = None
    char_start: Optional[int] = None
    char_end: Optional[int] = None
    suspended: bool = False
    # Scheduling (FSRS memory state)
    state: CardState = "new"
    step: Optional[int] = None
    stability: Optional[float] = None
    difficulty: Optional[float] = None
    due: Optional[datetime] = None
    last_review: Optional[datetime] = None
    reps: int = 0
    lapses: int = 0

    _utc = field_validator("due", "last_review", mode="after")(_aware)

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["notebook"] = ensure_record_id(data["notebook"])
        return data

    def memory(self) -> Memory:
        return Memory(
            state=self.state,
            step=self.step,
            stability=self.stability,
            difficulty=self.difficulty,
            due=self.due,
            last_review=self.last_review,
            reps=self.reps,
            lapses=self.lapses,
        )

    def apply(self, memory: Memory) -> None:
        self.state = memory.state
        self.step = memory.step
        self.stability = memory.stability
        self.difficulty = memory.difficulty
        self.due = memory.due
        self.last_review = memory.last_review
        self.reps = memory.reps
        self.lapses = memory.lapses

    @classmethod
    async def query(
        cls, where: str, params: Dict[str, Any], tail: str = ""
    ) -> List["Flashcard"]:
        rows = await repo_query(f"SELECT * FROM flashcard WHERE {where} {tail}", params)
        return [cls(**row) for row in rows]


class FlashcardReview(ObjectModel):
    table_name: ClassVar[str] = "flashcard_review"
    card: str
    notebook: str
    rating: int
    state_before: CardState
    reviewed_at: datetime
    #: The learner's local calendar day (YYYY-MM-DD), for daily stats and streaks.
    day: str
    interval_seconds: float = 0

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["card"] = ensure_record_id(data["card"])
        data["notebook"] = ensure_record_id(data["notebook"])
        return data


class QuizAttempt(ObjectModel):
    table_name: ClassVar[str] = "quiz_attempt"
    notebook: str
    artifact: str
    score: int
    total: int
    #: One entry per question: index, response, correct.
    answers: List[Dict[str, Any]] = []

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["notebook"] = ensure_record_id(data["notebook"])
        data["artifact"] = ensure_record_id(data["artifact"])
        return data
