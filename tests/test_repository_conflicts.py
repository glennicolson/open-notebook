"""SurrealDB refuses one of two conflicting writes and says it can be retried.

Adding a source while the worker was writing answered 500 "Error creating
source" for that reason. Nothing of a refused transaction is kept, so the
helpers that send one statement try again.
"""

from contextlib import asynccontextmanager

import pytest

from open_notebook.database import repository

CONFLICT = (
    "The query was not executed due to a failed transaction. Failed to commit "
    "transaction due to a read or write conflict. This transaction can be retried"
)


class Connection:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    async def _answer(self, *_args):
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    insert = query = _answer


@pytest.fixture
def connect(monkeypatch):
    monkeypatch.setattr(repository, "CONFLICT_DELAY_SECONDS", 0)

    def use(*answers):
        connection = Connection(answers)

        @asynccontextmanager
        async def db_connection():
            yield connection

        monkeypatch.setattr(repository, "db_connection", db_connection)
        return connection

    return use


WRITES = {
    "create": lambda: repository.repo_create("note", {"title": "a"}),
    "relate": lambda: repository.repo_relate("note:a", "artifact", "notebook:b"),
    "upsert": lambda: repository.repo_upsert("note", "note:a", {"title": "a"}),
    "update": lambda: repository.repo_update("note", "note:a", {"title": "a"}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("write", WRITES)
async def test_a_conflicting_write_is_tried_again(connect, write):
    connection = connect(CONFLICT, RuntimeError(CONFLICT), [{"id": "note:a"}])
    assert await WRITES[write]() == [{"id": "note:a"}]
    assert connection.calls == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("write", WRITES)
async def test_it_gives_up_in_the_end_and_says_why(connect, write):
    connection = connect(CONFLICT)
    with pytest.raises(RuntimeError, match="can be retried"):
        await WRITES[write]()
    assert connection.calls == repository.CONFLICT_ATTEMPTS


@pytest.mark.asyncio
async def test_other_errors_are_not_retried(connect):
    connection = connect("Database index `idx_name` already contains 'a'")
    with pytest.raises(RuntimeError, match="already contains"):
        await repository.repo_create("note", {"title": "a"})
    assert connection.calls == 1


@pytest.mark.asyncio
async def test_a_plain_query_is_left_to_its_caller(connect):
    """It may hold several statements, of which the first ones were kept."""
    connection = connect(CONFLICT)
    with pytest.raises(RuntimeError, match="can be retried"):
        await repository.repo_query("CREATE a; CREATE b;")
    assert connection.calls == 1
