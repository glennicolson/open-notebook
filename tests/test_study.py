"""Study mode: FSRS scheduling, cards, review queue, stats, quizzes, Anki export."""

import csv
import io
import json
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio

from open_notebook.domain.artifact import GeneratedArtifact, reset_seed_state
from open_notebook.study import service
from open_notebook.study.anki import MODEL_ID, AnkiNote, build_apkg
from open_notebook.study.fsrs import AGAIN, EASY, GOOD, HARD, Memory, Scheduler
from tests.memdb import memory_database

START = datetime(2022, 11, 29, 12, 30, tzinfo=timezone.utc)


class TestFsrs:
    """Reference values are the ones the FSRS reference implementation's own
    test suite asserts for FSRS-6 with default parameters and fuzzing off."""

    def test_interval_history_matches_the_reference(self):
        scheduler, memory, now, intervals = Scheduler(), Memory(), START, []
        ratings = (
            GOOD,
            GOOD,
            GOOD,
            GOOD,
            GOOD,
            GOOD,
            AGAIN,
            AGAIN,
            GOOD,
            GOOD,
            GOOD,
            GOOD,
            GOOD,
        )
        for rating in ratings:
            memory = scheduler.review(memory, rating, now)
            assert memory.due and memory.last_review
            intervals.append((memory.due - memory.last_review).days)
            now = memory.due
        assert intervals == [0, 2, 11, 46, 163, 498, 0, 0, 2, 4, 7, 12, 21]
        assert memory.lapses == 1 and memory.reps == 13

    def test_memory_state_matches_the_reference(self):
        scheduler, memory, now = Scheduler(), Memory(), START
        for rating, days in zip(
            (AGAIN, GOOD, GOOD, GOOD, GOOD, GOOD), (0, 0, 1, 3, 8, 21)
        ):
            now += timedelta(days=days)
            memory = scheduler.review(memory, rating, now)
        assert memory.stability == pytest.approx(53.62691, abs=1e-4)
        assert memory.difficulty == pytest.approx(6.3574867, abs=1e-4)

    def test_new_card_walks_the_learning_steps(self):
        scheduler = Scheduler()
        first = scheduler.review(Memory(), GOOD, START)
        assert (first.state, first.step, first.due) == (
            "learning",
            1,
            START + timedelta(minutes=10),
        )
        again = scheduler.review(Memory(), AGAIN, START)
        assert (again.state, again.step, again.due) == (
            "learning",
            0,
            START + timedelta(minutes=1),
        )
        hard = scheduler.review(Memory(), HARD, START)
        assert hard.due == START + timedelta(minutes=5, seconds=30)
        easy = scheduler.review(Memory(), EASY, START)
        assert easy.state == "review" and easy.due == START + timedelta(days=8)
        graduated = scheduler.review(first, GOOD, START + timedelta(minutes=10))
        assert graduated.state == "review" and graduated.step is None

    def test_lapse_goes_to_relearning_and_back(self):
        scheduler, memory, now = Scheduler(), Memory(), START
        for _ in range(3):
            memory = scheduler.review(memory, GOOD, now)
            assert memory.due
            now = memory.due
        assert memory.state == "review"
        lapsed = scheduler.review(memory, AGAIN, now)
        assert (lapsed.state, lapsed.lapses, lapsed.due) == (
            "relearning",
            1,
            now + timedelta(minutes=10),
        )
        assert lapsed.stability is not None and memory.stability is not None
        assert lapsed.stability < memory.stability
        back = scheduler.review(lapsed, GOOD, now + timedelta(minutes=10))
        assert back.state == "review"

    def test_harder_grades_never_give_longer_intervals(self):
        scheduler, memory, now = Scheduler(), Memory(), START
        for _ in range(5):
            preview = scheduler.preview(memory, now)
            assert preview[AGAIN] <= preview[HARD] <= preview[GOOD] <= preview[EASY]
            memory = scheduler.review(memory, GOOD, now)
            assert memory.due
            now = memory.due

    def test_retention_target_changes_intervals_and_retrievability_decays(self):
        relaxed, strict = (
            Scheduler(desired_retention=0.8),
            Scheduler(desired_retention=0.95),
        )
        assert (
            relaxed.interval_days(30)
            > Scheduler().interval_days(30)
            > strict.interval_days(30)
        )
        assert Scheduler().interval_days(30) == 30  # by definition of stability
        memory = Memory(
            state="review", stability=30.0, difficulty=5.0, last_review=START
        )
        scheduler = Scheduler()
        assert scheduler.retrievability(memory, START) == 1.0
        assert scheduler.retrievability(
            memory, START + timedelta(days=30)
        ) == pytest.approx(0.9, abs=1e-9)
        assert scheduler.interval_days(1e9) == 36500

    def test_bad_input_is_rejected(self):
        with pytest.raises(ValueError):
            Scheduler(parameters=(1.0, 2.0))
        with pytest.raises(ValueError):
            Scheduler().review(Memory(), 5, START)


class TestAnki:
    def test_package_reads_back_as_an_anki_collection(self, tmp_path):
        notes = [
            AnkiNote(
                "flashcard:a",
                "What is <b>2 + 2</b>?",
                "4\nfour",
                "Arithmetic says so",
                ["maths", "easy one"],
            ),
            AnkiNote("flashcard:b", "Capital of France?", "Paris", suspended=True),
        ]
        package = build_apkg('Space :: "Moon"', notes, created_at=1_700_000_000)
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            assert sorted(archive.namelist()) == ["collection.anki2", "media"]
            assert archive.read("media") == b"{}"
            (tmp_path / "collection.anki2").write_bytes(
                archive.read("collection.anki2")
            )

        db = sqlite3.connect(tmp_path / "collection.anki2")
        version, models, decks = db.execute(
            "SELECT ver, models, decks FROM col"
        ).fetchone()
        assert version == 11
        model = json.loads(models)[str(MODEL_ID)]
        assert [f["name"] for f in model["flds"]] == ["Front", "Back", "Source"]
        assert model["tmpls"][0]["qfmt"] == "{{Front}}"
        deck_names = {deck["name"] for deck in json.loads(decks).values()}
        assert deck_names == {"Default", "Space :  'Moon'"}

        rows = db.execute(
            "SELECT id, guid, mid, tags, flds, sfld FROM notes ORDER BY sfld DESC"
        ).fetchall()
        assert len(rows) == 2
        note_id, guid, mid, tags, fields, sort_field = rows[0]
        assert (
            mid == MODEL_ID
            and tags == " maths easy_one "
            and sort_field == "What is <b>2 + 2</b>?"
        )
        assert fields.split("\x1f") == [
            "What is &lt;b&gt;2 + 2&lt;/b&gt;?",
            "4<br>four",
            "Arithmetic says so",
        ]
        cards = db.execute(
            "SELECT nid, did, type, queue, due FROM cards ORDER BY due"
        ).fetchall()
        assert [(card[2], card[3], card[4]) for card in cards] == [
            (0, 0, 0),
            (0, -1, 1),
        ]
        assert cards[0][0] == note_id and str(cards[0][1]) in json.loads(decks)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        db.close()

        # Same cards, same ids: importing again updates and does not duplicate.
        again = build_apkg('Space :: "Moon"', notes, created_at=1_800_000_000)
        with zipfile.ZipFile(io.BytesIO(again)) as archive:
            (tmp_path / "second.anki2").write_bytes(archive.read("collection.anki2"))
        second = sqlite3.connect(tmp_path / "second.anki2")
        assert second.execute(
            "SELECT guid FROM notes WHERE id = ?", (note_id,)
        ).fetchone() == (guid,)
        second.close()


class TestGrading:
    @pytest.mark.parametrize(
        "kind, expected, response, correct",
        [
            ("multiple_choice", "Paris", "paris", True),
            ("multiple_choice", "Paris", "Paris, France", False),
            ("short_answer", "The Eiffel Tower", "eiffel tower!", True),
            ("short_answer", "photosynthesis", "photosynthesys", True),
            ("short_answer", "Neil Armstrong", "It was Neil Armstrong", True),
            ("short_answer", "1969", "1968", False),
            ("fill_blank", "mitochondria", "", False),
            (
                "short_answer",
                "Paris",
                "Paris London Berlin Rome Madrid Lisbon Vienna",
                False,
            ),
        ],
    )
    def test_answers(self, kind, expected, response, correct):
        assert service.answer_matches(kind, expected, response) is correct

    def test_streak(self):
        days = {"2026-01-10", "2026-01-09", "2026-01-08", "2026-01-05"}
        assert service.streak_from_days(days, "2026-01-10") == 3
        assert (
            service.streak_from_days(days, "2026-01-11") == 3
        )  # today not studied yet
        assert service.streak_from_days(days, "2026-01-12") == 0
        assert (
            service.local_day(datetime(2026, 1, 10, 23, 30, tzinfo=timezone.utc), 60)
            == "2026-01-11"
        )
        assert (
            service.local_day(datetime(2026, 1, 10, 0, 30, tzinfo=timezone.utc), -300)
            == "2026-01-09"
        )


SOURCE_TEXT = (
    "Apollo 11 landed on the Moon on 20 July 1969. Neil Armstrong walked first."
)
CARDS = {
    "cards": [
        {"front": "When did Apollo 11 land?", "back": "20 July 1969", "source_id": "source:moon",
         "quote": "Apollo 11 landed on the Moon on 20 July 1969", "char_start": 0, "char_end": 44, "tags": ["apollo"]},
        {"front": "Who walked first?", "back": "Neil Armstrong", "source_id": "source:moon"},
    ]
}  # fmt: skip
QUIZ = {
    "questions": [
        {"type": "multiple_choice", "question": "Which mission landed first?", "options": ["Apollo 8", "Apollo 11"],
         "answer": "Apollo 11", "explanation": "It landed in 1969.", "source_id": "source:moon",
         "quote": "Apollo 11 landed", "char_start": 0, "char_end": 16},
        {"type": "short_answer", "question": "Who walked first?", "answer": "Neil Armstrong"},
        {"type": "fill_blank", "question": "It landed on 20 ___ 1969.", "answer": "July"},
    ]
}  # fmt: skip


async def make_artifact(renderer: str, data: dict) -> GeneratedArtifact:
    artifact = GeneratedArtifact(
        notebook="notebook:nb",
        type_name=renderer,
        type_title=renderer.title(),
        title=renderer.title(),
        status="completed",
        output_format="json",
        renderer=renderer,
        content=json.dumps(data),
        source_ids=["source:moon"],
    )
    await artifact.save()
    return artifact


@pytest_asyncio.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    reset_seed_state()
    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:nb SET name = 'Space', description = '';
            CREATE notebook:empty SET name = 'Empty', description = '';
            CREATE source:moon SET title = 'Moon landings', full_text = $text;
            RELATE source:moon->reference->notebook:nb;
            """,
            {"text": SOURCE_TEXT},
        )
        from api.main import app

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            yield http
    reset_seed_state()


def at(moment: datetime):
    return patch("open_notebook.study.service.utcnow", lambda: moment)


@pytest.mark.asyncio
async def test_cards_come_from_the_artifact_and_regeneration_keeps_progress(
    client: httpx.AsyncClient,
):
    artifact = await make_artifact("flashcards", CARDS)
    assert await service.sync_cards_from_artifact(artifact) == 2
    cards = (
        await client.get("/api/study/cards", params={"notebook_id": "notebook:nb"})
    ).json()
    assert [c["front"] for c in cards] == [
        "When did Apollo 11 land?",
        "Who walked first?",
    ]
    assert (
        cards[0]["state"] == "new"
        and cards[0]["char_end"] == 44
        and cards[0]["tags"] == ["apollo"]
    )

    with at(START):
        reviewed = await client.post(
            f"/api/study/cards/{cards[0]['id']}/review", json={"rating": 3}
        )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["state"] == "learning" and reviewed.json()["reps"] == 1

    artifact.content = json.dumps(
        {"cards": [CARDS["cards"][0], {"front": "New question?", "back": "New answer"}]}
    )
    await artifact.save()
    assert await service.sync_cards_from_artifact(artifact) == 1
    fronts = {
        c["front"]: c
        for c in (
            await client.get("/api/study/cards", params={"artifact_id": artifact.id})
        ).json()
    }
    assert set(fronts) == {"When did Apollo 11 land?", "New question?"}
    assert fronts["When did Apollo 11 land?"]["reps"] == 1  # the reviewed card survived


@pytest.mark.asyncio
async def test_review_flow_due_counts_stats_and_streak(client: httpx.AsyncClient):
    await service.sync_cards_from_artifact(await make_artifact("flashcards", CARDS))
    manual = await client.post(
        "/api/study/cards",
        json={"notebook_id": "notebook:nb", "front": " Manual? ", "back": "Yes"},
    )
    assert manual.status_code == 201 and manual.json()["front"] == "Manual?"

    with at(START):
        summary = (await client.get("/api/study/summary")).json()
        assert (
            summary["due"],
            summary["new"],
            summary["total"],
            summary["streak"],
        ) == (0, 3, 3, 0)
        assert summary["notebooks"] == [
            {
                "notebook_id": "notebook:nb",
                "name": "Space",
                "due": 0,
                "new": 3,
                "total": 3,
                "suspended": 0,
            }
        ]
        queue = (
            await client.get("/api/study/queue", params={"notebook_id": "notebook:nb"})
        ).json()
        assert len(queue) == 3
        assert queue[0]["intervals"] == {
            "again": 60.0,
            "hard": 330.0,
            "good": 600.0,
            "easy": 8 * 86400.0,
        }
        first, second, third = (card["id"] for card in queue)
        easy = (
            await client.post(f"/api/study/cards/{first}/review", json={"rating": 4})
        ).json()
        assert easy["state"] == "review" and easy["due"].startswith("2022-12-07")
        await client.post(f"/api/study/cards/{second}/review", json={"rating": 1})
        suspended = await client.put(
            f"/api/study/cards/{third}", json={"suspended": True, "back": "Yes!"}
        )
        assert (
            suspended.json()["suspended"] is True and suspended.json()["back"] == "Yes!"
        )
        assert (
            await client.post(f"/api/study/cards/{third}/review", json={"rating": 3})
        ).status_code == 400
        assert (
            await client.post(f"/api/study/cards/{first}/review", json={"rating": 9})
        ).status_code == 422

    with at(START + timedelta(minutes=2)):
        queue = (await client.get("/api/study/queue")).json()
        assert [card["id"] for card in queue] == [
            second
        ]  # learning card is due; suspended one is hidden
        summary = (await client.get("/api/study/summary")).json()
        assert (
            summary["due"],
            summary["new"],
            summary["reviewed_today"],
            summary["streak"],
        ) == (1, 0, 2, 1)
        assert summary["new_left_today"] == service.NEW_CARDS_PER_DAY - 2
        assert summary["notebooks"][0]["suspended"] == 1

    with at(START + timedelta(days=9)):
        queue = (await client.get("/api/study/queue")).json()
        assert [card["id"] for card in queue] == [second, first]
        await client.post(
            f"/api/study/cards/{first}/review", json={"rating": 3, "tz_offset": 120}
        )
        stats = (
            await client.get(
                "/api/study/stats", params={"days": 10, "notebook_id": "notebook:nb"}
            )
        ).json()
        assert (
            stats["today"] == "2022-12-08"
            and stats["streak"] == 1
            and stats["total_reviews"] == 3
        )
        assert stats["retention"] == 1.0 and len(stats["daily"]) == 10
        assert stats["daily"][0] == {
            "day": "2022-11-29",
            "reviews": 2,
            "again": 1,
            "hard": 0,
            "good": 0,
            "easy": 1,
        }
        assert stats["daily"][-1]["good"] == 1

    assert (await client.delete(f"/api/study/cards/{second}")).status_code == 200
    assert (
        await client.get("/api/study/stats", params={"days": 400})
    ).status_code == 422


@pytest.mark.asyncio
async def test_new_cards_are_capped_per_day(client: httpx.AsyncClient):
    for number in range(service.NEW_CARDS_PER_DAY + 5):
        await client.post(
            "/api/study/cards",
            json={"notebook_id": "notebook:nb", "front": f"Q{number}", "back": "A"},
        )
    with at(START):
        queue = (await client.get("/api/study/queue", params={"limit": 100})).json()
        assert len(queue) == service.NEW_CARDS_PER_DAY
        for card in queue[:3]:
            await client.post(
                f"/api/study/cards/{card['id']}/review", json={"rating": 4}
            )
        assert (
            len((await client.get("/api/study/queue", params={"limit": 100})).json())
            == service.NEW_CARDS_PER_DAY - 3
        )
    with at(START + timedelta(days=1)):
        assert (
            len((await client.get("/api/study/queue", params={"limit": 100})).json())
            == service.NEW_CARDS_PER_DAY
        )


@pytest.mark.asyncio
async def test_export_csv_and_anki(client: httpx.AsyncClient, tmp_path):
    await service.sync_cards_from_artifact(await make_artifact("flashcards", CARDS))
    await client.post(
        "/api/study/cards",
        json={"notebook_id": "notebook:nb", "front": "=1+1", "back": "2"},
    )
    exported = await client.get(
        "/api/study/export", params={"notebook_id": "notebook:nb", "format": "csv"}
    )
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert rows[0] == ["front", "back", "tags", "source", "quote", "state", "due"]
    assert rows[1][:5] == [
        "When did Apollo 11 land?",
        "20 July 1969",
        "apollo",
        "source:moon",
        "Apollo 11 landed on the Moon on 20 July 1969",
    ]
    assert rows[3][0] == "'=1+1"

    package = await client.get(
        "/api/study/export", params={"notebook_id": "notebook:nb"}
    )
    assert package.headers["content-disposition"] == 'attachment; filename="Space.apkg"'
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        (tmp_path / "c.anki2").write_bytes(archive.read("collection.anki2"))
    db = sqlite3.connect(tmp_path / "c.anki2")
    assert db.execute("SELECT count(*) FROM notes").fetchone() == (3,)
    assert db.execute("SELECT count(*) FROM cards").fetchone() == (3,)
    db.close()
    assert (
        await client.get("/api/study/export", params={"notebook_id": "notebook:empty"})
    ).status_code == 400


@pytest.mark.asyncio
async def test_quiz_is_scored_on_the_server_and_attempts_are_kept(
    client: httpx.AsyncClient,
):
    quiz = await make_artifact("quiz", QUIZ)
    attempt = await client.post(
        "/api/study/quiz-attempts",
        json={
            "artifact_id": quiz.id,
            "answers": [
                {"index": 0, "response": "Apollo 8"},
                {"index": 1, "response": "neil armstrong"},
                {"index": 2, "response": "july"},
            ],
        },
    )
    assert attempt.status_code == 201, attempt.text
    body = attempt.json()
    assert (body["score"], body["total"]) == (2, 3)
    wrong = body["results"][0]
    assert (
        wrong["correct"] is False
        and wrong["answer"] == "Apollo 11"
        and wrong["explanation"] == "It landed in 1969."
    )
    assert (wrong["source_id"], wrong["char_start"], wrong["char_end"]) == (
        "source:moon",
        0,
        16,
    )

    blank = (
        await client.post(
            "/api/study/quiz-attempts", json={"artifact_id": quiz.id, "answers": []}
        )
    ).json()
    assert blank["score"] == 0
    history = (
        await client.get("/api/study/quiz-attempts", params={"artifact_id": quiz.id})
    ).json()
    assert (
        sorted(item["score"] for item in history) == [0, 2]
        and history[0]["results"] == []
    )

    cards = await make_artifact("flashcards", CARDS)
    assert (
        await client.post(
            "/api/study/quiz-attempts", json={"artifact_id": cards.id, "answers": []}
        )
    ).status_code == 400

    from open_notebook.database.repository import ensure_record_id, repo_query

    assert quiz.id
    await repo_query("DELETE $id", {"id": ensure_record_id(quiz.id)})
    assert await repo_query("SELECT * FROM quiz_attempt") == []


@pytest.mark.asyncio
async def test_finished_flashcards_artifact_creates_cards_and_notebook_delete_cleans_up(
    client: httpx.AsyncClient,
):
    from commands.artifact_commands import run_artifact_generation
    from open_notebook.database.repository import repo_query
    from tests.test_artifacts import FakeModel, provisioned

    with patch(
        "api.routers.artifacts.CommandService.submit_command_job",
        return_value="command:x",
    ):
        queued = await client.post(
            "/api/artifacts",
            json={"notebook_id": "notebook:nb", "type_id": "flashcards"},
        )
    reply = {
        "cards": [
            {
                "front": "When did Apollo 11 land?",
                "back": "20 July 1969",
                "source_id": "source:moon",
                "quote": "landed on the Moon on 20 July 1969",
            }
        ]
    }
    with provisioned(FakeModel([json.dumps(reply)])):
        await run_artifact_generation(queued.json()["id"])
    cards = (
        await client.get("/api/study/cards", params={"notebook_id": "notebook:nb"})
    ).json()
    assert len(cards) == 1
    assert (
        SOURCE_TEXT[cards[0]["char_start"] : cards[0]["char_end"]]
        == "landed on the Moon on 20 July 1969"
    )

    with at(START):
        await client.post(
            f"/api/study/cards/{cards[0]['id']}/review", json={"rating": 3}
        )
    await repo_query("DELETE notebook:nb")
    assert await repo_query("SELECT * FROM flashcard") == []
    assert await repo_query("SELECT * FROM flashcard_review") == []
