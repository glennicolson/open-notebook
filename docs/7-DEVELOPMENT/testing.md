# Testing

How the test suites are laid out, how to run them, and the patterns to copy when you add a test.

## Running the tests

```bash
# Backend (repo root)
uv run pytest tests/                                   # what CI runs (plus coverage flags)
uv run pytest tests/test_sources_api.py                # one file
uv run pytest tests/test_sources_api.py -k retry       # tests matching a name
uv run pytest tests/ --cov=open_notebook --cov=api     # with coverage

# Frontend (inside frontend/)
npm run test              # vitest run, once
npm run test:watch        # watch mode
npm run test:coverage     # what CI runs
```

### Coverage floors

CI fails when total coverage drops below a floor, so a change cannot quietly remove tested code or add a large untested area:

| Suite | Floor | Where it is set |
|---|---|---|
| Backend (`open_notebook` + `api`) | 68% of statements | `--cov-fail-under` in `.github/workflows/test.yml` |
| Frontend | statements 56%, branches 55%, functions 45%, lines 56% | `coverage.thresholds` in `frontend/vitest.config.ts` |

The floors sit about two points under what the suites measured when they were set (backend 70%; frontend 58 / 57 / 47 / 59). They are a ratchet, not a target: when coverage has clearly grown, raise them; if your change trips one, add tests instead of lowering it. Frontend coverage counts only files that a test imports.

To check the backend floor locally, add `--cov-fail-under=68` to the coverage command above. `npm run test:coverage` applies the frontend floor by itself.

The backend suite needs **no running SurrealDB, worker or AI provider**. CI runs it with nothing but `uv sync`. SurrealDB access, models and HTTP requests are mocked; a few tests use in-memory substitutes instead (for example an in-memory `SqliteSaver` in `tests/test_empty_model_reply.py`).
The backend suite needs **no running SurrealDB, worker or AI provider**. CI runs it with nothing but `uv sync`. SurrealDB access, models and HTTP requests are mocked; a few tests use in-memory substitutes instead (for example an in-memory `SqliteSaver` in `tests/test_empty_model_reply.py`), or SurrealDB's embedded in-memory engine through `tests/memdb.py`).

## Backend layout (`tests/`)

`tests/` is flat: one `test_<topic>.py` per feature or regression (about 70 files), for example `test_sources_api.py`, `test_credentials_api.py`, `test_ask_graph.py`, `test_crud_404.py`. There are no `unit/` or `integration/` subfolders. Name a new file after what it covers, or add to the existing file for that area.

`tests/conftest.py` has no shared fixtures. It only:

- sets `OPEN_NOTEBOOK_PASSWORD=""` before anything is imported, so the auth middleware is disabled in tests;
- loads the repo's `.env` if it exists;
- puts the repo root on `sys.path`.

pytest-asyncio runs in its default (strict) mode, so async tests need `@pytest.mark.asyncio`.

## Backend patterns

**API tests** use FastAPI's `TestClient` with a per-file fixture, and patch the domain call the router makes:

```python
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@patch("api.routers.notebooks.Notebook.get", new_callable=AsyncMock)
def test_delete_notebook_missing_returns_404(mock_get, client):
    mock_get.side_effect = NotFoundError("not found")
    assert client.delete("/api/notebooks/notebook:gone").status_code == 404
```

(Adapted from `tests/test_crud_404.py`.) Paths include the `/api` prefix. To assert on a 500 instead of having the exception raised into the test, create the client with `TestClient(app, raise_server_exceptions=False)` (see `tests/test_typed_exceptions_reach_handlers.py`).

**Patch where the name is used**, not where it's defined: `api.routers.notebooks.Notebook.get`, `open_notebook.graphs.ask.provision_langchain_model`, and so on. Async functions need `new_callable=AsyncMock` (or an `AsyncMock` as the replacement).

**Graph tests** patch `provision_langchain_model` in the graph module and return a fake model, then call the node function or `await graph.ainvoke(...)` (see `tests/test_ask_graph.py`, `tests/test_graphs.py`).

**Command tests** call the command function directly with its `CommandInput` and patched dependencies (see `tests/test_source_deleted_before_processing.py`, `tests/test_embed_source_partial_cleanup.py`).

**Things that leak between tests:**

- `RecordModel` subclasses (`DefaultModels`, `ContentSettings`, …) are singletons. Call `clear_instance()` in setup/teardown when a test touches one (see `tests/test_domain.py`).
- `provision_provider_keys()` writes to `os.environ`. Use pytest's `monkeypatch.setenv` / `delenv` so environment changes are undone.

**Migrations** can be tested as text, without a database, by reading the `.surrealql` file (see `tests/test_insight_timestamps.py`).

## Frontend layout

Tests are colocated with the code as `*.test.ts` / `*.test.tsx` (for example `src/lib/locales/index.test.ts`, `src/components/common/ConfirmDialog.test.tsx`). `frontend/src/test/` holds only the shared setup (`setup.ts`: jest-dom matchers and mocks for `next/navigation`, `matchMedia` and `@/lib/hooks/use-translation`, whose `t()` returns the key itself, so assert on keys rather than English text).

Vitest runs in `jsdom` with globals enabled and the `@/` alias (`frontend/vitest.config.ts`). Use Testing Library to render components; mock API modules rather than the network.

## Embedded database tests (`tests/memdb.py`)

Tests that need real queries (migrations, cleanup events, grouped counts) use `memory_database()` from `tests/memdb.py`. It opens SurrealDB's embedded in-memory engine (`mem://`, bundled with the Python client), applies every migration, and routes the repository layer to that one connection. No server is needed and nothing is written to disk.

```python
async with memory_database():
    notebook = Notebook(name="n", description="")
    await notebook.save()
```

## Retrieval and citation evaluation (`evals/`)

`evals/` measures how well search finds the right source and how well the citation verifier ([ADR-022](decisions/ADR-022-verified-citations.md)) agrees with hand labels. It is a regression guard, not a benchmark: the corpus is small and written for this purpose.

```bash
make eval                                        # offline run, fails on a regression
uv run python -m evals.run                       # report only
uv run python -m evals.run --update-baseline     # accept the current numbers
uv run python -m evals.run --json report.json    # also write the report as JSON
```

**What is in it**

| File | Contents |
|------|----------|
| `evals/corpus/*.md` | 11 short documents written for this repository (invented places and figures, no third-party text). |
| `evals/golden.json` | 47 questions. Each has the question, a keyword form of it, the source(s) that answer it and, for single-source questions, the exact passage. |
| `evals/answers.json` | 12 canned answers, 50 cited sentences, each labelled `supported`, `unsupported` or `citation_not_found`. |
| `evals/baseline.json` | The offline metrics a run is compared with, and the tolerance. |

**What a run does**

1. Opens a throwaway database and applies every migration.
2. Stores each document as a source and embeds it with the `embed_source` command, so chunking, embedding and storage are the app's own.
3. Sends every question through `text_search` (keyword form, because full-text search matches all terms) and `vector_search` (question form), scoped to the corpus notebook.
4. Reports `recall@1/3/5`, `mrr` and `ndcg@5` at source level for `text`, `vector` and `combined`, plus `vector.passage_recall@5` (a returned chunk contains the expected passage). The app has no combined search of its own; `combined` is a reciprocal rank fusion of the two lists, computed in the harness.
5. Runs the citation verifier over the canned answers and reports `citations.precision` (of the sentences it calls supported, the share labelled supported), `citations.recall` and `citations.accuracy`.

**Offline by default.** The embedding model is a hashed bag of words (`evals/embedding.py`) and the database is the embedded in-memory engine, so a run needs no server, no provider and no network, and gives the same numbers every time. The hashed model only knows shared words: its vector scores are a floor, comparable only with their own baseline. One canned answer contradicts its source using the source's own words ("can be mixed" for "never mix"); a word-overlap check cannot see that and accepts it, which is why offline precision is below 1. The optional LLM tier exists for such cases and is not part of the offline run.

**Against a server or a real model**

```bash
# A throwaway SurrealDB server instead of the embedded engine.
EVAL_SURREAL_URL=ws://127.0.0.1:8024/rpc uv run python -m evals.run --check

# A real embedding model. The provider reads its key from its usual variable.
OPENAI_API_KEY=... uv run python -m evals.run \
    --embedding-provider openai --embedding-model text-embedding-3-small
```

A server run creates a namespace named `eval_<random>` and removes it at the end; credentials come from `EVAL_SURREAL_USER` and `EVAL_SURREAL_PASSWORD` (default `root`/`root`). Never point it at a database you care about. A run with a real model is report-only: the baseline holds offline numbers and is not compared.

**The gate.** `--check` exits 1 when any metric is more than the tolerance (0.02) below the baseline. If a change improves or legitimately changes the numbers, run `--update-baseline` and commit `evals/baseline.json` with the change, saying why in the pull request.

`tests/test_evals.py` runs the offline path as part of the normal suite (skipped when the embedded engine is unavailable) and checks that the gate fails when the embeddings are degraded.

## What to test

- A bug fix comes with a test that fails without the fix. Name it after the behavior (`test_delete_notebook_missing_returns_404`) and reference the issue in the docstring.
- API changes: status codes, validation errors and the error mapping, not only the happy path.
- Don't test third-party libraries (Esperanto, content-core, LangGraph) or make real provider calls.
