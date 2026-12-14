"""Portable notebooks: bundle contents, id remapping on import, archive safety."""

import json
import os
import stat
import zipfile
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.portability import bundle


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture
def uploads(tmp_path, monkeypatch) -> str:
    folder = tmp_path / "uploads"
    folder.mkdir()
    monkeypatch.setattr(bundle, "UPLOADS_FOLDER", str(folder))
    return str(folder)


def _collected(upload_path: str) -> Dict[str, Any]:
    return {
        "format": bundle.BUNDLE_FORMAT,
        "format_version": bundle.BUNDLE_FORMAT_VERSION,
        "exported_at": "2026-12-13T12:00:00+00:00",
        "app_version": "1.16.0",
        "embeddings_included": False,
        "notebook": {
            "id": "notebook:old",
            "name": "Cell biology",
            "description": "Energy in cells",
            "archived": False,
            "created": "2026-01-01T00:00:00+00:00",
            "updated": "2026-01-02T00:00:00+00:00",
            "tags": ["biology"],
            "collections": ["Science"],
        },
        "sources": [
            {
                "id": "source:aaa",
                "title": "Photosynthesis: a review?",
                "topics": ["plants"],
                "full_text": "Light becomes sugar.",
                "url": None,
                "original_file_path": upload_path,
                "file": None,
                "created": "2026-01-01T00:00:00+00:00",
                "updated": None,
                "tags": ["energy"],
                "insights": [
                    {
                        "id": "source_insight:iii",
                        "insight_type": "summary",
                        "content": "See also [note:nnn].",
                        "created": None,
                    }
                ],
            },
            {
                "id": "source:bbb",
                "title": "Photosynthesis: a review?",
                "topics": [],
                "full_text": "A second source with the same title.",
                "url": "https://example.org/b",
                "original_file_path": "/etc/passwd",
                "file": None,
                "created": "2026-01-03T00:00:00+00:00",
                "updated": None,
                "tags": [],
                "insights": [],
            },
        ],
        "notes": [
            {
                "id": "note:nnn",
                "title": "Summary",
                "note_type": "human",
                "content": "Plants [source:aaa], web [source:bbb], gone [source:zzz].",
                "created": "2026-01-04T00:00:00+00:00",
                "updated": None,
                "tags": ["exam"],
            }
        ],
        "chat_sessions": [
            {
                "id": "chat_session:ccc",
                "title": "Q&A",
                "model_override": None,
                "created": "2026-01-05T00:00:00+00:00",
                "updated": None,
                "messages": [
                    {"type": "human", "content": "What is it?"},
                    {"type": "ai", "content": "Sugar [source:aaa] [insight:iii]."},
                ],
            }
        ],
    }


@pytest_asyncio.fixture
async def exported(tmp_path, uploads, monkeypatch) -> str:
    upload = os.path.join(uploads, "paper.pdf")
    with open(upload, "wb") as f:
        f.write(b"%PDF-1.4 original")
    monkeypatch.setattr(bundle, "_collect", AsyncMock(return_value=_collected(upload)))
    target = str(tmp_path / "bundle.zip")
    await bundle.export_notebook("notebook:old", target)
    return target


class Store:
    """Captures what an import writes."""

    def __init__(self, monkeypatch) -> None:
        self.created: List[Dict[str, Any]] = []
        self.edges: List[tuple] = []
        self.queued: List[tuple] = []
        self.updates: Dict[str, str] = {}
        self.tags: Dict[str, List[str]] = {}
        self.chats: Dict[str, List[Any]] = {}
        counter = {"n": 0}

        async def create(table, data):
            counter["n"] += 1
            new_id = f"{table}:new{counter['n']}"
            self.created.append({"table": table, "id": new_id, **data})
            return new_id

        async def relate(source, edge, target):
            self.edges.append((source, edge, target))

        async def queue(command, args):
            self.queued.append((command, args))
            return True

        async def repo_query(query, variables=None):
            record = str((variables or {}).get("id"))
            if query.startswith("UPDATE"):
                self.updates[record] = variables["content"]
                return []
            if "SELECT VALUE content" in query:
                row = next(c for c in self.created if c["id"] == record)
                return [row["content"]]
            return []

        async def set_tags(target, names):
            self.tags[target] = names
            return []

        async def aupdate_state(config, values, as_node=None):
            self.chats[config["configurable"]["thread_id"]] = values["messages"]

        from open_notebook.domain import organization
        from open_notebook.graphs import chat

        monkeypatch.setattr(bundle, "_create", create)
        monkeypatch.setattr(bundle, "_relate", relate)
        monkeypatch.setattr(bundle, "_queue", queue)
        monkeypatch.setattr(bundle, "repo_query", repo_query)
        monkeypatch.setattr(organization, "set_tags", set_tags)
        monkeypatch.setattr(chat.graph, "aupdate_state", aupdate_state)

    def of(self, table: str) -> List[Dict[str, Any]]:
        return [c for c in self.created if c["table"] == table]


@pytest.fixture
def store(monkeypatch) -> Store:
    return Store(monkeypatch)


# --- export -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bundle_has_json_original_files_and_a_markdown_tree(exported):
    with zipfile.ZipFile(exported) as z:
        names = set(z.namelist())
        data = json.loads(z.read("notebook.json"))
        note = z.read("notes/Summary.md").decode()
        source = z.read("sources/Photosynthesis a review.md").decode()
        readme = z.read("README.md").decode()
        original = z.read("files/paper.pdf")

    assert names == {
        "notebook.json",
        "README.md",
        "files/paper.pdf",
        "sources/Photosynthesis a review.md",
        "sources/Photosynthesis a review 2.md",  # same title, distinct page
        "notes/Summary.md",
        "chats/QA.md",
    }
    assert original == b"%PDF-1.4 original"
    assert data["format"] == "open-notebook-bundle" and data["format_version"] == 1
    assert data["embeddings_included"] is False
    assert data["sources"][0]["file"] == "files/paper.pdf"
    # A path outside the uploads folder is never read into the bundle.
    assert data["sources"][1]["file"] is None
    assert all("original_file_path" not in s for s in data["sources"])
    # notebook.json keeps raw ids; the Markdown uses wiki links.
    assert "[source:aaa]" in data["notes"][0]["content"]
    assert "[[sources/Photosynthesis a review|Photosynthesis: a review?]]" in note
    assert "[source:zzz]" in note  # unknown citation left as written
    assert "[[notes/Summary|Summary]]" in source and "Light becomes sugar." in source
    assert "- [[notes/Summary|Summary]]" in readme


@pytest.mark.asyncio
async def test_markdown_pages_carry_front_matter(exported):
    with zipfile.ZipFile(exported) as z:
        fields, body = bundle.parse_front_matter(
            z.read("sources/Photosynthesis a review.md").decode()
        )
    assert fields["title"] == "Photosynthesis: a review?"
    assert fields["id"] == "source:aaa" and fields["type"] == "source"
    assert fields["topics"] == ["plants"] and fields["tags"] == ["energy"]
    assert body.startswith("# Photosynthesis: a review?")


def test_front_matter_round_trips_awkward_values():
    text = bundle.front_matter(
        {"title": 'He said: "no" #1', "tags": ["a: b", "- c"], "empty": None}
    )
    fields, body = bundle.parse_front_matter(text + "Body")
    assert fields == {"title": 'He said: "no" #1', "tags": ["a: b", "- c"]}
    assert body == "Body"
    assert bundle.parse_front_matter("No front matter") == ({}, "No front matter")


def test_remap_only_touches_known_whole_ids():
    mapping = {"source:abc": "source:new", "note:n": "note:m"}
    text = "[source:abc] [source:abcd] [note:n], resource:abc"
    assert bundle.remap_ids(text, mapping) == (
        "[source:new] [source:abcd] [note:m], resource:abc"
    )


# --- import: bundle -----------------------------------------------------------


@pytest.mark.asyncio
async def test_import_recreates_everything_under_new_ids(exported, store, uploads):
    result = await bundle.import_archive(exported)

    assert result.kind == "bundle"
    assert (result.sources, result.notes, result.insights, result.chat_sessions) == (
        2,
        1,
        1,
        1,
    )
    (notebook,) = store.of("notebook")
    assert notebook["name"] == "Cell biology"
    first, second = store.of("source")
    assert first["full_text"] == "Light becomes sugar."
    assert second["asset"] == {"url": "https://example.org/b"}
    assert (first["id"], "reference", notebook["id"]) in store.edges
    # The original file is stored again under a fresh name; the first stays.
    assert first["asset"]["file_path"] == os.path.join(uploads, "paper (1).pdf")
    with open(first["asset"]["file_path"], "rb") as f:
        assert f.read() == b"%PDF-1.4 original"
    assert result.files == 1
    assert "embedding" not in json.dumps(store.created, default=str)


@pytest.mark.asyncio
async def test_import_remaps_citations_in_notes_insights_and_chats(exported, store):
    await bundle.import_archive(exported)

    first, second = store.of("source")
    (note,) = store.of("note")
    (insight,) = store.of("source_insight")
    (session,) = store.of("chat_session")
    assert store.updates[note["id"]] == (
        f"Plants [{first['id']}], web [{second['id']}], gone [source:zzz]."
    )
    assert store.updates[insight["id"]] == f"See also [{note['id']}]."
    human, ai = store.chats[session["id"]]
    assert human.content == "What is it?"
    assert ai.content == (
        f"Sugar [{first['id']}] [insight:{insight['id'].split(':', 1)[1]}]."
    )
    assert (session["id"], "refers_to", store.of("notebook")[0]["id"]) in store.edges


@pytest.mark.asyncio
async def test_import_requeues_embeddings_and_restores_tags(exported, store):
    result = await bundle.import_archive(exported, name="Copy")

    first, second = store.of("source")
    (note,) = store.of("note")
    (insight,) = store.of("source_insight")
    assert sorted(store.queued, key=str) == sorted(
        [
            ("embed_source", {"source_id": first["id"]}),
            ("embed_source", {"source_id": second["id"]}),
            ("embed_note", {"note_id": note["id"]}),
            ("embed_insight", {"insight_id": insight["id"]}),
        ],
        key=str,
    )
    assert result.queued_for_embedding == 4
    assert result.notebook_name == "Copy" and store.of("notebook")[0]["name"] == "Copy"
    assert store.tags[first["id"]] == ["energy"]
    assert store.tags[note["id"]] == ["exam"]
    assert store.tags[store.of("notebook")[0]["id"]] == ["biology"]


@pytest.mark.asyncio
async def test_importing_twice_makes_two_notebooks(exported, store):
    one = await bundle.import_archive(exported)
    two = await bundle.import_archive(exported)
    assert one.notebook_id != two.notebook_id and len(store.of("notebook")) == 2


@pytest.mark.asyncio
async def test_a_bundle_from_a_newer_format_is_refused(tmp_path, store):
    path = str(tmp_path / "newer.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "notebook.json",
            json.dumps({"format": bundle.BUNDLE_FORMAT, "format_version": 99}),
        )
    with pytest.raises(InvalidInputError, match="newer"):
        await bundle.import_archive(path)
    assert store.created == []


@pytest.mark.asyncio
async def test_a_failed_import_removes_what_it_had_created(
    exported, uploads, monkeypatch
):
    created: List[str] = []
    deleted: List[str] = []

    async def repo_query(query, variables=None):
        variables = variables or {}
        if query.startswith("CREATE note "):
            raise RuntimeError("database went away")
        if query.startswith("CREATE"):
            table = query.split()[1]
            created.append(f"{table}:rec{len(created)}")
            return [{"id": created[-1]}]
        if query == "DELETE $id":
            deleted.append(str(variables["id"]))
        return []

    monkeypatch.setattr(bundle, "repo_query", repo_query)
    monkeypatch.setattr(bundle, "_queue", AsyncMock(return_value=True))
    from open_notebook.domain import organization

    monkeypatch.setattr(organization, "set_tags", AsyncMock(return_value=[]))

    with pytest.raises(RuntimeError, match="went away"):
        await bundle.import_archive(exported)

    # The notebook and both sources existed when the note failed; all are gone,
    # and so is the copy of the uploaded file. The original upload is untouched.
    assert [c.split(":")[0] for c in created] == ["notebook", "source", "source"]
    assert sorted(deleted) == sorted(created)
    assert os.listdir(uploads) == ["paper.pdf"]


# --- import: files ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_zip_of_files_becomes_sources_and_notes(tmp_path, store, uploads):
    path = str(tmp_path / "My research.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "Export/Article.md",
            '---\ntitle: "Ribosomes"\nurl: https://example.org/r\n---\n\nThey build proteins.',
        )
        z.writestr("Export/plain.txt", "Enzymes speed up reactions.")
        z.writestr("Export/Notes/Study guide.md", "Revise ribosomes.")
        z.writestr("Export/paper.pdf", b"%PDF-1.4 x")
        z.writestr("Export/empty.txt", "   ")
        z.writestr("Export/notes/picture.png", b"png")
        z.writestr("__MACOSX/._paper.pdf", "junk")
        z.writestr("Export/.DS_Store", "junk")

    result = await bundle.import_archive(path, original_filename="My research.zip")

    assert result.kind == "files" and result.notebook_name == "My research"
    assert (result.sources, result.notes, result.files) == (3, 1, 1)
    sources = {s["title"]: s for s in store.of("source")}
    assert sources["Ribosomes"]["full_text"] == "They build proteins."
    assert sources["Ribosomes"]["asset"] == {"url": "https://example.org/r"}
    assert sources["plain"]["full_text"] == "Enzymes speed up reactions."
    # Anything that is not text goes through the normal source pipeline.
    assert sources["paper"]["asset"] == {
        "file_path": os.path.join(uploads, "paper.pdf")
    }
    (processing,) = [a for c, a in store.queued if c == "process_source"]
    assert processing["source_id"] == sources["paper"]["id"] and processing["embed"]
    (note,) = store.of("note")
    assert note["title"] == "Study guide" and note["content"] == "Revise ribosomes."
    assert sorted(result.skipped) == [
        "Export/empty.txt (empty)",
        "Export/notes/picture.png (notes must be Markdown or text)",
    ]


@pytest.mark.asyncio
async def test_an_archive_with_nothing_usable_is_rejected(tmp_path, store):
    path = str(tmp_path / "empty.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(".DS_Store", "junk")
    with pytest.raises(InvalidInputError, match="no files"):
        await bundle.import_archive(path)
    assert store.created == []


# --- archive safety -----------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/abs/evil.txt"])
async def test_path_traversal_entries_are_rejected(tmp_path, store, uploads, name):
    path = str(tmp_path / "evil.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(name, "x")
        z.writestr("ok.txt", "fine")

    with pytest.raises(InvalidInputError):
        await bundle.import_archive(path)

    assert store.created == [] and os.listdir(uploads) == []
    assert not (tmp_path / "evil.txt").exists()


@pytest.mark.asyncio
async def test_symlink_entries_are_rejected(tmp_path, store, uploads):
    path = str(tmp_path / "link.zip")
    info = zipfile.ZipInfo("files/passwd")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(info, "/etc/passwd")

    with pytest.raises(InvalidInputError, match="link"):
        await bundle.import_archive(path)
    assert store.created == [] and os.listdir(uploads) == []


@pytest.mark.asyncio
async def test_a_bundle_cannot_point_its_file_entry_outside_the_archive(
    tmp_path, store, uploads
):
    data = _collected("")
    data["sources"] = [dict(data["sources"][0], file="../../etc/passwd", insights=[])]
    data["notes"], data["chat_sessions"] = [], []
    path = str(tmp_path / "crafted.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("notebook.json", json.dumps(data))

    with pytest.raises(InvalidInputError):
        await bundle.import_archive(path)
    assert os.listdir(uploads) == []


@pytest.mark.asyncio
async def test_uploaded_names_cannot_leave_the_uploads_folder(tmp_path, store, uploads):
    target = bundle._claim_upload_path("..\\..\\evil.exe")
    assert os.path.dirname(target) == uploads and os.path.basename(target) == "evil.exe"


@pytest.mark.asyncio
async def test_oversized_and_non_zip_inputs_are_rejected(tmp_path, store, monkeypatch):
    garbage = tmp_path / "x.zip"
    garbage.write_bytes(b"not a zip")
    with pytest.raises(InvalidInputError, match="Not a readable zip"):
        await bundle.import_archive(str(garbage))

    path = str(tmp_path / "big.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a.txt", "x" * 100)
    monkeypatch.setattr(bundle, "MAX_TOTAL_BYTES", 50)
    with pytest.raises(InvalidInputError, match="too large"):
        await bundle.import_archive(path)


# --- API ----------------------------------------------------------------------


def test_export_endpoint_returns_a_zip_and_removes_its_temp_file(
    client, monkeypatch, tmp_path
):
    import api.routers.portability as router

    temp = str(tmp_path / "out.zip")
    monkeypatch.setattr(router, "new_temp_path", lambda suffix: temp)

    async def fake_export(notebook_id, path):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("notebook.json", "{}")
        return {"notebook": {"name": "Cell / biology: 101"}}

    monkeypatch.setattr(router, "export_notebook", fake_export)

    response = client.get("/api/notebooks/notebook:a/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "Cell%20biology%20101.zip" in response.headers["content-disposition"]
    assert zipfile.ZipFile(__import__("io").BytesIO(response.content)).namelist() == [
        "notebook.json"
    ]
    assert not os.path.exists(temp)


def test_export_of_a_missing_notebook_is_404_and_leaves_no_file(
    client, monkeypatch, tmp_path
):
    import api.routers.portability as router

    temp = str(tmp_path / "out.zip")
    monkeypatch.setattr(router, "new_temp_path", lambda suffix: temp)
    monkeypatch.setattr(
        router,
        "export_notebook",
        AsyncMock(side_effect=NotFoundError("Notebook not found")),
    )
    open(temp, "w").close()

    assert client.get("/api/notebooks/notebook:gone/export").status_code == 404
    assert not os.path.exists(temp)


def test_import_endpoint_passes_the_upload_through(client, monkeypatch):
    import api.routers.portability as router

    seen: Dict[str, Any] = {}

    async def fake_import(path, name=None, original_filename=""):
        with open(path, "rb") as f:
            seen.update(body=f.read(), name=name, filename=original_filename, path=path)
        return bundle.ImportResult(
            notebook_id="notebook:new", notebook_name="X", kind="files", sources=2
        )

    monkeypatch.setattr(router, "import_archive", fake_import)

    response = client.post(
        "/api/notebooks/import",
        files={"file": ("My export.zip", b"PK-bytes", "application/zip")},
        data={"name": "  "},
    )

    assert response.status_code == 200
    assert response.json()["notebook_id"] == "notebook:new"
    assert response.json()["sources"] == 2
    assert seen["body"] == b"PK-bytes" and seen["name"] is None
    assert seen["filename"] == "My export.zip"
    assert not os.path.exists(seen["path"])


def test_import_endpoint_rejects_a_bad_archive(client):
    response = client.post(
        "/api/notebooks/import",
        files={"file": ("x.zip", b"not a zip", "application/zip")},
    )
    assert response.status_code == 400


# --- Studio artifacts and flashcards (real queries, in-memory database) -------

STUDIO_SEED = """
CREATE notebook:old SET name = 'Canals', description = '';
CREATE source:s1 SET title = 'Canal history', full_text = 'The canal was dug in 1802.';
RELATE source:s1->reference->notebook:old;
CREATE artifact_type:local_map SET name = 'mind_map', title = 'Mind map';
CREATE generated_artifact:deck SET notebook = notebook:old, type_name = 'flashcards',
    type_title = 'Flashcards', title = 'Flashcards: Canals', status = 'completed',
    output_format = 'json', renderer = 'flashcards', source_ids = ['source:s1'],
    content = '{"title": "Canals", "cards": [{"front": "When?", "back": "1802", "source_id": "source:s1"}]}';
CREATE generated_artifact:map SET notebook = notebook:old, type_name = 'mind_map',
    type_title = 'Mind map', title = 'Mind map: Canals', status = 'completed',
    output_format = 'mermaid', renderer = 'mermaid', source_ids = ['source:s1'],
    content = 'mindmap\\n  root((Canals))';
CREATE generated_artifact:guide SET notebook = notebook:old, type_name = 'study_guide',
    type_title = 'Study guide', title = 'Study guide: Canals', status = 'completed',
    output_format = 'markdown', renderer = 'markdown', source_ids = ['source:s1'],
    content = 'Dug in 1802 [source:s1].';
CREATE generated_artifact:broken SET notebook = notebook:old, type_name = 'quiz',
    type_title = 'Quiz', title = 'Quiz: Canals', status = 'failed',
    output_format = 'json', renderer = 'quiz', source_ids = ['source:s1'];
CREATE flashcard:reviewed SET notebook = notebook:old, artifact = 'generated_artifact:deck',
    front = 'When?', back = '1802', tags = ['dates'], source_id = 'source:s1',
    quote = 'dug in 1802', char_start = 14, char_end = 25, suspended = false,
    state = 'review', step = NONE, stability = 4.5, difficulty = 5.1,
    due = d'2027-01-10T08:00:00Z', last_review = d'2027-01-01T08:00:00Z',
    reps = 3, lapses = 1, created = d'2026-12-01T00:00:00Z';
CREATE flashcard:fresh SET notebook = notebook:old, artifact = 'generated_artifact:deck',
    front = 'Why?', back = 'Slate', tags = [], suspended = true, state = 'new',
    reps = 0, lapses = 0, created = d'2026-12-02T00:00:00Z';
"""


@pytest.mark.asyncio
async def test_studio_artifacts_and_flashcards_survive_export_and_import(
    tmp_path, uploads, monkeypatch
):
    from tests.memdb import memory_database

    monkeypatch.setattr(bundle, "_queue", AsyncMock(return_value=True))
    target = str(tmp_path / "bundle.zip")
    async with memory_database() as db:
        await db.query(STUDIO_SEED)
        assert len(await db.query("SELECT VALUE id FROM flashcard")) == 2, "seed"
        assert len(await db.query("SELECT VALUE id FROM generated_artifact")) == 4

        exported = await bundle.export_notebook("notebook:old", target)
        result = await bundle.import_archive(target, name="Canals (copy)")

        new_notebook = result.notebook_id
        (new_source,) = [
            str(row)
            for row in await db.query(
                "SELECT VALUE in FROM reference WHERE out = $id",
                {"id": bundle.ensure_record_id(new_notebook)},
            )
        ]
        artifacts = await db.query(
            "SELECT * FROM generated_artifact WHERE notebook = $id ORDER BY type_name",
            {"id": bundle.ensure_record_id(new_notebook)},
        )
        cards = await db.query(
            "SELECT * FROM flashcard WHERE notebook = $id ORDER BY front",
            {"id": bundle.ensure_record_id(new_notebook)},
        )

    # The bundle: every finished artifact, both cards, text artifacts as pages.
    assert sorted(a["type_name"] for a in exported["artifacts"]) == [
        "flashcards",
        "mind_map",
        "study_guide",
    ]
    assert len(exported["flashcards"]) == 2
    with zipfile.ZipFile(target) as z:
        names = set(z.namelist())
        guide = z.read("studio/Study guide Canals.md").decode()
        mind_map = z.read("studio/Mind map Canals.md").decode()
        readme = z.read("README.md").decode()
    assert not any(name.startswith("studio/Flashcards") for name in names)
    assert "[[sources/Canal history|Canal history]]" in guide
    assert "```mermaid\nmindmap\n  root((Canals))\n```" in mind_map
    assert "## Studio" in readme and "[[studio/Study guide Canals|" in readme

    # The import: new records in the new notebook, citing the new source.
    assert (result.artifacts, result.flashcards, result.sources) == (3, 2, 1)
    assert new_source != "source:s1"
    deck, mind, guide_row = artifacts
    assert all(a["status"] == "completed" for a in artifacts)
    assert all(a["source_ids"] == [new_source] for a in artifacts)
    assert json.loads(deck["content"])["cards"][0]["source_id"] == new_source
    assert guide_row["content"] == f"Dug in 1802 [{new_source}]."
    assert mind["content"] == "mindmap\n  root((Canals))"

    # Listed like artifacts made here: dated, in their original order, and
    # tied to this instance's type of the same name when it has one.
    assert all(a["created"].tzinfo and a["updated"] == a["created"] for a in artifacts)
    assert mind["type_id"] == "artifact_type:local_map" and "type_id" not in deck
    by_age = sorted(artifacts, key=lambda a: a["created"])
    assert [a["type_name"] for a in by_age] == [
        a["type_name"] for a in exported["artifacts"]
    ]

    reviewed, fresh = cards
    # The study queue takes new cards oldest first.
    assert reviewed["created"] < fresh["created"]
    assert str(reviewed["artifact"]) == str(deck["id"]) == str(fresh["artifact"])
    assert reviewed["source_id"] == new_source and reviewed["quote"] == "dug in 1802"
    assert (reviewed["char_start"], reviewed["char_end"]) == (14, 25)
    # Study progress travels with the card.
    assert (reviewed["state"], reviewed["reps"], reviewed["lapses"]) == ("review", 3, 1)
    assert reviewed["stability"] == 4.5 and reviewed["due"].year == 2027
    assert (fresh["state"], fresh["suspended"], fresh["reps"]) == ("new", True, 0)
    assert fresh.get("source_id") is None and fresh.get("due") is None


@pytest.mark.asyncio
async def test_a_bundle_without_studio_data_still_imports(exported, store):
    """Bundles written before artifacts were exported have neither key."""
    result = await bundle.import_archive(exported, name=None)
    assert (result.artifacts, result.flashcards) == (0, 0)
    assert store.of("generated_artifact") == [] and store.of("flashcard") == []


@pytest.mark.asyncio
async def test_imported_cards_cannot_smuggle_a_schedule_or_foreign_ids(tmp_path, store):
    data = {
        "format": bundle.BUNDLE_FORMAT,
        "format_version": bundle.BUNDLE_FORMAT_VERSION,
        "notebook": {"name": "Hostile"},
        "sources": [],
        "artifacts": [
            {"id": "generated_artifact:x", "title": "No renderer", "content": "x",
             "output_format": "html"},
        ],
        "flashcards": [
            {
                "front": "Q",
                "back": "A",
                "artifact": "generated_artifact:someone-elses",
                "source_id": "source:someone-elses",
                "quote": "private text",
                "state": "review",
                "due": "not a date",
                "reps": -4,
                "stability": "high",
            },
            {"front": " ", "back": "no front"},
        ],
    }  # fmt: skip
    path = str(tmp_path / "hostile.zip")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("notebook.json", json.dumps(data))

    result = await bundle.import_archive(path, name=None)

    assert (result.artifacts, result.flashcards) == (0, 1)
    assert result.skipped == ["artifact of unknown kind: 'No renderer'"]
    (card,) = store.of("flashcard")
    # Nothing that points outside this import, and a clean schedule.
    assert card["artifact"] is None and card["source_id"] is None
    assert "quote" not in card and "due" not in card
    assert (card["state"], card["reps"], card["lapses"]) == ("new", 0, 0)
