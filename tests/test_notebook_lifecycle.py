"""What happens to everything that hangs off a notebook when it is merged or
deleted, against a real (in-memory) database with the full schema.

The features that arrived together (Studio artifacts, flashcards, feeds,
briefings, discovery, podcast feeds) each point at a notebook by a `notebook`
field. The merge and the delete predate them, so a merge lost the merged
notebook's artifacts and cards, and a delete left watchers, briefings and their
schedules behind.
"""

from typing import Any, AsyncIterator

import pytest
import pytest_asyncio

from open_notebook.domain import organization
from tests.memdb import memory_database

SEED = """
CREATE notebook:a SET name = 'Target', description = '';
CREATE notebook:b SET name = 'Merged', description = '';
CREATE source:sb SET title = 'From B', full_text = 'Text.';
RELATE source:sb->reference->notebook:b;

CREATE generated_artifact:ga SET notebook = notebook:b, type_name = 'flashcards',
    title = 'Deck', status = 'completed', source_ids = ['source:sb'];
CREATE flashcard:f1 SET notebook = notebook:b, artifact = generated_artifact:ga,
    front = 'Q', back = 'A', state = 'new';
CREATE flashcard_review:r1 SET notebook = notebook:b, card = flashcard:f1, rating = 3;
CREATE quiz_attempt:q1 SET notebook = notebook:b, artifact = generated_artifact:ga,
    score = 1, total = 1, answers = [];

CREATE watcher:w1 SET notebook = notebook:b, kind = 'folder', name = 'Inbox',
    config = { path: '/tmp/inbox' };
CREATE watcher_item:i1 SET watcher = watcher:w1, external_id = 'one';
CREATE schedule:sw SET kind = 'watcher', target = 'watcher:w1',
    spec = { kind: 'interval', minutes: 60 }, next_run_at = time::now();

CREATE briefing:b1 SET notebook = notebook:b;
CREATE schedule:sb SET kind = 'briefing', target = 'briefing:b1',
    spec = { kind: 'daily', time: '07:00' }, next_run_at = time::now();

CREATE discovery_run:d1 SET notebook = notebook:b, question = 'topic',
    providers = ['searxng'];
CREATE podcast_feed:pf SET scope = 'notebook:b', notebook = notebook:b,
    token_hash = 'hash-b', token_hint = 'abcd';
CREATE episode:e1 SET name = 'Episode', notebook = notebook:b,
    episode_profile = { name: 'p' }, speaker_profile = { name: 's' };
"""

TABLES = (
    "generated_artifact",
    "flashcard",
    "flashcard_review",
    "quiz_attempt",
    "watcher",
    "briefing",
    "discovery_run",
    "podcast_feed",
    "episode",
)


@pytest_asyncio.fixture
async def db() -> AsyncIterator[Any]:
    async with memory_database() as database:
        await database.query(SEED)
        # A statement the schema rejects fails quietly in a multi-statement
        # query, so check that every row of the seed is really there.
        for table in (*TABLES, "watcher_item"):
            assert await count(database, table) == 1, f"seed: {table}"
        assert await count(database, "schedule") == 2
        yield database


async def notebooks_of(db: Any, table: str) -> list[str]:
    rows = await db.query(f"SELECT VALUE notebook FROM {table}")
    return [str(row) if row is not None else "none" for row in rows]


async def count(db: Any, table: str) -> int:
    return len(await db.query(f"SELECT VALUE id FROM {table}"))


@pytest.mark.asyncio
async def test_merge_moves_what_hangs_off_the_merged_notebook(db):
    await organization.merge_notebooks("notebook:a", "notebook:b", delete_merged=True)

    assert await db.query("SELECT VALUE id FROM notebook:b") == []
    for table in TABLES:
        assert await notebooks_of(db, table) == ["notebook:a"], table
    # The feed keeps its token and now serves the target notebook.
    feed = (await db.query("SELECT scope, token_hash FROM podcast_feed"))[0]
    assert feed == {"scope": "notebook:a", "token_hash": "hash-b"}
    # Feeds keep their bookkeeping and their schedule.
    assert await count(db, "watcher_item") == 1
    assert await count(db, "schedule") == 2


@pytest.mark.asyncio
async def test_merge_without_delete_moves_the_same_things(db):
    await organization.merge_notebooks("notebook:a", "notebook:b", delete_merged=False)

    assert len(await db.query("SELECT VALUE id FROM notebook:b")) == 1
    for table in TABLES:
        assert await notebooks_of(db, table) == ["notebook:a"], table


@pytest.mark.asyncio
async def test_merge_keeps_the_targets_own_briefing_and_feed(db):
    await db.query(
        """
        CREATE briefing:ba SET notebook = notebook:a;
        CREATE schedule:sa SET kind = 'briefing', target = 'briefing:ba',
            spec = { kind: 'daily', time: '08:00' }, next_run_at = time::now();
        CREATE podcast_feed:pa SET scope = 'notebook:a', notebook = notebook:a,
            token_hash = 'hash-a', token_hint = 'wxyz';
        """
    )

    await organization.merge_notebooks("notebook:a", "notebook:b", delete_merged=True)

    assert [str(r) for r in await db.query("SELECT VALUE id FROM briefing")] == [
        "briefing:ba"
    ]
    assert await db.query("SELECT VALUE token_hash FROM podcast_feed") == ["hash-a"]
    # The merged notebook's briefing went with it, and so did its schedule.
    targets = await db.query("SELECT VALUE target FROM schedule ORDER BY target")
    assert targets == ["briefing:ba", "watcher:w1"]


@pytest.mark.asyncio
async def test_deleting_a_notebook_leaves_nothing_pointing_at_it(db):
    await db.query("DELETE notebook:b")

    for table in TABLES:
        if table == "episode":
            continue
        assert await count(db, table) == 0, table
    assert await count(db, "watcher_item") == 0
    assert await count(db, "schedule") == 0
    # Episodes are library-wide: kept, without the dangling link.
    assert await notebooks_of(db, "episode") == ["none"]


@pytest.mark.asyncio
async def test_deleting_one_notebook_leaves_the_others_alone(db):
    await db.query(
        """
        CREATE watcher:wa SET notebook = notebook:a, kind = 'folder', name = 'Mine',
            config = { path: '/tmp/a' };
        CREATE schedule:swa SET kind = 'watcher', target = 'watcher:wa',
            spec = { kind: 'interval', minutes: 60 }, next_run_at = time::now();
        CREATE podcast_feed:all SET scope = 'all', token_hash = 'hash-all',
            token_hint = 'aaaa';
        """
    )

    await db.query("DELETE notebook:b")

    assert [str(r) for r in await db.query("SELECT VALUE id FROM watcher")] == [
        "watcher:wa"
    ]
    assert await db.query("SELECT VALUE target FROM schedule") == ["watcher:wa"]
    assert await db.query("SELECT VALUE scope FROM podcast_feed") == ["all"]


@pytest.mark.asyncio
async def test_the_migration_clears_rows_orphaned_before_it(db):
    from open_notebook.database.async_migrate import AsyncMigrationManager

    # Orphans as an older version left them: the notebook goes, nothing follows.
    for event in (
        "watcher_cleanup",
        "briefing_cleanup",
        "discovery_run_cleanup",
        "podcast_feed_cleanup",
        "episode_notebook_cleanup",
    ):
        await db.query(f"REMOVE EVENT {event} ON TABLE notebook")
    await db.query(
        """
        CREATE watcher:wa SET notebook = notebook:a, kind = 'folder', name = 'Mine',
            config = { path: '/tmp/a' };
        CREATE podcast_feed:all SET scope = 'all', token_hash = 'hash-all',
            token_hint = 'aaaa';
        DELETE notebook:b;
        """
    )
    assert await count(db, "watcher") == 2 and await count(db, "briefing") == 1

    await db.query(AsyncMigrationManager().up_migrations[39].sql)

    assert [str(r) for r in await db.query("SELECT VALUE id FROM watcher")] == [
        "watcher:wa"
    ]
    for table in ("watcher_item", "briefing", "discovery_run", "schedule"):
        assert await count(db, table) == 0, table
    assert await db.query("SELECT VALUE scope FROM podcast_feed") == ["all"]
    assert await notebooks_of(db, "episode") == ["none"]
