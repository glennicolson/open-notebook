"""Study mode: flashcards with spaced repetition, quizzes, stats and export."""

import csv
import io
import re
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from open_notebook.artifacts.export import csv_cell
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.artifact import GeneratedArtifact
from open_notebook.domain.notebook import Notebook
from open_notebook.domain.study import Flashcard, QuizAttempt
from open_notebook.exceptions import InvalidInputError
from open_notebook.study import service
from open_notebook.study.anki import AnkiNote, build_apkg

router = APIRouter()

TzOffset = Query(
    0, ge=-840, le=840, description="Minutes east of UTC, for day boundaries"
)


class CardResponse(BaseModel):
    id: str
    notebook_id: str
    artifact_id: Optional[str] = None
    front: str
    back: str
    tags: List[str] = []
    source_id: Optional[str] = None
    quote: Optional[str] = None
    char_start: Optional[int] = None
    char_end: Optional[int] = None
    suspended: bool
    state: str
    due: Optional[datetime] = None
    last_review: Optional[datetime] = None
    stability: Optional[float] = None
    difficulty: Optional[float] = None
    reps: int
    lapses: int
    #: Seconds until next due for again / hard / good / easy.
    intervals: Optional[Dict[str, float]] = None


class CardCreate(BaseModel):
    notebook_id: str
    front: str = Field(..., min_length=1, max_length=4000)
    back: str = Field(..., min_length=1, max_length=8000)
    tags: List[str] = Field(default_factory=list, max_length=10)


class CardUpdate(BaseModel):
    front: Optional[str] = Field(None, min_length=1, max_length=4000)
    back: Optional[str] = Field(None, min_length=1, max_length=8000)
    tags: Optional[List[str]] = Field(None, max_length=10)
    suspended: Optional[bool] = None


class ReviewRequest(BaseModel):
    rating: int = Field(..., ge=1, le=4, description="1 again, 2 hard, 3 good, 4 easy")
    tz_offset: int = Field(0, ge=-840, le=840)


class NotebookDue(BaseModel):
    notebook_id: str
    name: str
    due: int
    new: int
    total: int
    suspended: int


class StudySummary(BaseModel):
    due: int
    new: int
    total: int
    new_left_today: int
    reviewed_today: int
    streak: int
    notebooks: List[NotebookDue]


class DailyStat(BaseModel):
    day: str
    reviews: int
    again: int
    hard: int
    good: int
    easy: int


class StudyStats(BaseModel):
    today: str
    reviewed_today: int
    streak: int
    retention: Optional[float] = None
    total_reviews: int
    daily: List[DailyStat]


class QuizAnswer(BaseModel):
    index: int = Field(..., ge=0)
    response: str = Field("", max_length=2000)


class QuizAttemptRequest(BaseModel):
    artifact_id: str
    answers: List[QuizAnswer] = Field(default_factory=list, max_length=200)


class QuizQuestionResult(BaseModel):
    index: int
    type: Optional[str] = None
    question: Optional[str] = None
    options: List[str] = []
    response: str
    answer: Optional[str] = None
    correct: bool
    explanation: Optional[str] = None
    source_id: Optional[str] = None
    quote: Optional[str] = None
    char_start: Optional[int] = None
    char_end: Optional[int] = None


class QuizAttemptResponse(BaseModel):
    id: str
    artifact_id: str
    score: int
    total: int
    created: str
    results: List[QuizQuestionResult] = []


def _card_response(card: Flashcard, now: Optional[datetime] = None) -> CardResponse:
    return CardResponse(
        id=card.id or "",
        notebook_id=str(card.notebook),
        artifact_id=card.artifact,
        front=card.front,
        back=card.back,
        tags=card.tags,
        source_id=card.source_id,
        quote=card.quote,
        char_start=card.char_start,
        char_end=card.char_end,
        suspended=card.suspended,
        state=card.state,
        due=card.due,
        last_review=card.last_review,
        stability=card.stability,
        difficulty=card.difficulty,
        reps=card.reps,
        lapses=card.lapses,
        intervals=service.intervals_for(card, now) if now else None,
    )


# --- overview ----------------------------------------------------------------


@router.get("/study/summary", response_model=StudySummary)
async def get_study_summary(tz_offset: int = TzOffset):
    """Due and new counts per notebook and overall, with today's progress."""
    now = service.utcnow()
    counts = await service.due_counts(now=now)
    names = {
        str(row["id"]): row.get("name") or ""
        for row in await repo_query("SELECT id, name FROM notebook")
    }
    stats = await service.study_stats(
        None, days=1, now=now, tz_offset_minutes=tz_offset
    )
    notebooks = [
        NotebookDue(notebook_id=notebook_id, name=names.get(notebook_id, ""), **entry)
        for notebook_id, entry in counts.items()
    ]
    notebooks.sort(key=lambda item: (-item.due, item.name.casefold()))
    return StudySummary(
        due=sum(item.due for item in notebooks),
        new=sum(item.new for item in notebooks),
        total=sum(item.total for item in notebooks),
        new_left_today=await service.new_cards_left_today(stats["today"]),
        reviewed_today=stats["reviewed_today"],
        streak=stats["streak"],
        notebooks=notebooks,
    )


@router.get("/study/stats", response_model=StudyStats)
async def get_study_stats(
    notebook_id: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
    tz_offset: int = TzOffset,
):
    return await service.study_stats(
        notebook_id, days=days, tz_offset_minutes=tz_offset
    )


# --- cards -------------------------------------------------------------------


@router.get("/study/cards", response_model=List[CardResponse])
async def list_cards(
    notebook_id: Optional[str] = None,
    artifact_id: Optional[str] = None,
    limit: int = Query(500, ge=1, le=2000),
):
    clauses: List[str] = ["true"]
    params: Dict[str, Any] = {}
    if notebook_id:
        clauses.append("notebook = $notebook")
        params["notebook"] = ensure_record_id(notebook_id)
    if artifact_id:
        clauses.append("artifact = $artifact")
        params["artifact"] = artifact_id
    cards = await Flashcard.query(
        " AND ".join(clauses), params, f"ORDER BY created ASC LIMIT {limit}"
    )
    return [_card_response(card) for card in cards]


@router.get("/study/queue", response_model=List[CardResponse])
async def get_review_queue(
    notebook_id: Optional[str] = None,
    limit: int = Query(20, ge=1, le=100),
    tz_offset: int = TzOffset,
):
    """Cards to study now, each with the interval every grade would give."""
    now = service.utcnow()
    cards = await service.review_queue(
        notebook_id, limit=limit, now=now, tz_offset_minutes=tz_offset
    )
    return [_card_response(card, now) for card in cards]


@router.post("/study/cards", response_model=CardResponse, status_code=201)
async def create_card(body: CardCreate):
    notebook = await Notebook.get(body.notebook_id)
    card = Flashcard(
        notebook=str(notebook.id),
        front=body.front.strip(),
        back=body.back.strip(),
        tags=body.tags,
    )
    await card.save()
    return _card_response(card)


@router.put("/study/cards/{card_id}", response_model=CardResponse)
async def update_card(card_id: str, body: CardUpdate):
    card = await Flashcard.get(card_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(card, key, value.strip() if isinstance(value, str) else value)
    await card.save()
    return _card_response(card)


@router.delete("/study/cards/{card_id}")
async def delete_card(card_id: str):
    card = await Flashcard.get(card_id)
    await card.delete()
    return {"message": "Card deleted"}


@router.post("/study/cards/{card_id}/review", response_model=CardResponse)
async def review_card(card_id: str, body: ReviewRequest):
    """Grade a card; FSRS schedules when it comes back."""
    card = await Flashcard.get(card_id)
    now = service.utcnow()
    card = await service.review_card(
        card, body.rating, now=now, tz_offset_minutes=body.tz_offset
    )
    return _card_response(card, now)


# --- export ------------------------------------------------------------------


@router.get("/study/export")
async def export_cards(
    notebook_id: str = Query(...),
    format: Literal["apkg", "csv"] = Query("apkg"),
):
    """Download a notebook's cards as an Anki package or CSV."""
    notebook = await Notebook.get(notebook_id)
    cards = await Flashcard.query(
        "notebook = $notebook",
        {"notebook": ensure_record_id(notebook_id)},
        "ORDER BY created ASC",
    )
    if not cards:
        raise InvalidInputError("This notebook has no cards to export")
    stem = (
        re.sub(r"[^\w-]+", "-", notebook.name, flags=re.ASCII).strip("-")[:60]
        or "flashcards"
    )
    if format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(["front", "back", "tags", "source", "quote", "state", "due"])
        for card in cards:
            writer.writerow(
                [
                    csv_cell(card.front),
                    csv_cell(card.back),
                    csv_cell(" ".join(card.tags)),
                    csv_cell(card.source_id),
                    csv_cell(card.quote),
                    card.state,
                    card.due.isoformat() if card.due else "",
                ]
            )
        body, media_type, extension = (
            ("﻿" + buffer.getvalue()).encode("utf-8"),
            "text/csv; charset=utf-8",
            "csv",
        )
    else:
        notes = [
            AnkiNote(
                key=card.id or card.front,
                front=card.front,
                back=card.back,
                source=card.quote or "",
                tags=card.tags,
                suspended=card.suspended,
            )
            for card in cards
        ]
        body = build_apkg(
            notebook.name, notes, created_at=int(service.utcnow().timestamp())
        )
        media_type, extension = "application/octet-stream", "apkg"
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{stem}.{extension}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# --- quizzes -----------------------------------------------------------------


def _attempt_response(
    attempt: QuizAttempt, results: List[Dict[str, Any]]
) -> QuizAttemptResponse:
    return QuizAttemptResponse(
        id=attempt.id or "",
        artifact_id=str(attempt.artifact),
        score=attempt.score,
        total=attempt.total,
        created=str(attempt.created),
        results=[QuizQuestionResult(**result) for result in results],
    )


async def _quiz_questions(
    artifact_id: str,
) -> tuple[GeneratedArtifact, List[Dict[str, Any]]]:
    artifact = await GeneratedArtifact.get(artifact_id)
    questions = (
        (artifact.data() or {}).get("questions")
        if artifact.renderer == "quiz"
        else None
    )
    if artifact.status != "completed" or not questions:
        raise InvalidInputError("This artifact is not a finished quiz")
    return artifact, questions


@router.post(
    "/study/quiz-attempts", response_model=QuizAttemptResponse, status_code=201
)
async def submit_quiz_attempt(body: QuizAttemptRequest):
    """Score a quiz and keep the attempt. Grading happens here so its rules
    (case, punctuation, small typos) are the same for every client."""
    artifact, questions = await _quiz_questions(body.artifact_id)
    results = service.grade_quiz(
        questions, {answer.index: answer.response for answer in body.answers}
    )
    attempt = QuizAttempt(
        notebook=str(artifact.notebook),
        artifact=body.artifact_id,
        score=sum(1 for result in results if result["correct"]),
        total=len(results),
        answers=[
            {
                "index": result["index"],
                "response": result["response"],
                "correct": result["correct"],
            }
            for result in results
        ],
    )
    await attempt.save()
    return _attempt_response(attempt, results)


@router.get("/study/quiz-attempts", response_model=List[QuizAttemptResponse])
async def list_quiz_attempts(artifact_id: str = Query(...)):
    """Past attempts at a quiz, newest first, without per-question detail."""
    rows = await repo_query(
        "SELECT * FROM quiz_attempt WHERE artifact = $artifact ORDER BY created DESC LIMIT 50",
        {"artifact": ensure_record_id(artifact_id)},
    )
    return [_attempt_response(QuizAttempt(**row), []) for row in rows]
