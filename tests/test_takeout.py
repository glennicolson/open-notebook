"""Google Takeout (NotebookLM / Gemini Notebook) import, from a fixture."""

import zipfile
from pathlib import Path
from typing import Any, Dict, List

import pytest

from open_notebook.exceptions import InvalidInputError
from open_notebook.takeout import (
    chat_to_markdown,
    import_takeout,
    metadata_links,
    plan_takeout,
    text_of,
)

FIXTURE = Path(__file__).parent / "fixtures" / "takeout"


def build_zip(tmp_path: Path, extra: Dict[str, bytes] | None = None) -> str:
    path = tmp_path / "takeout.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for file in sorted(FIXTURE.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(FIXTURE).as_posix())
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return str(path)


class Recorder:
    def __init__(self) -> None:
        self.notebooks: List[Dict[str, str]] = []
        self.sources: List[Dict[str, Any]] = []
        self.notes: List[Dict[str, str]] = []

    async def create_notebook(self, name: str, description: str) -> str:
        self.notebooks.append({"name": name, "description": description})
        return f"notebook:{len(self.notebooks)}"

    async def create_note(self, notebook_id: str, title: str, content: str) -> str:
        self.notes.append({"notebook": notebook_id, "title": title, "content": content})
        return f"note:{len(self.notes)}"

    async def ingest(self, notebook_id: str, **kwargs: Any) -> str:
        self.sources.append({"notebook": notebook_id, **kwargs})
        return f"source:{len(self.sources)}"


def test_plan_groups_files_by_notebook(tmp_path):
    path = build_zip(
        tmp_path, {"../evil.txt": b"x", "Takeout/archive_browser.html": b""}
    )
    with zipfile.ZipFile(path) as archive:
        plan = plan_takeout(archive)
    names = sorted(book.name for book in plan.notebooks)
    assert names == ["Climate research", "Reading list"]
    climate = [b for b in plan.notebooks if b.name == "Climate research"][0]
    roles = {entry.name: entry.role for entry in climate.entries}
    assert roles["Climate research.json"] == "metadata"
    assert roles["Ocean heat.html"] == "source"
    assert roles["Summary.html"] == "note"
    assert roles["chat.json"] == "chat"
    assert roles["Answer 1.md"] == "chat"
    assert roles["overview.wav"] == "audio"
    assert roles["settings.xyz"] == "unknown"
    assert any("unsafe path" in reason for reason in plan.skipped)


@pytest.mark.asyncio
async def test_import_creates_notebooks_sources_and_notes(tmp_path, monkeypatch):
    monkeypatch.setattr("open_notebook.takeout.UPLOADS_FOLDER", str(tmp_path / "up"))
    recorder = Recorder()
    summary = await import_takeout(
        build_zip(tmp_path),
        ingest=recorder.ingest,
        create_notebook=recorder.create_notebook,
        create_note=recorder.create_note,
    )
    assert [n["name"] for n in summary["notebooks"]] == [
        "Climate research",
        "Reading list",
    ]
    assert summary["sources"] == 5  # html, txt, pdf, linked report, book
    assert summary["notes"] == 3  # summary, chat, saved answer

    by_title = {s.get("title"): s for s in recorder.sources}
    ocean = by_title["Ocean heat content"]
    assert ocean["content"].startswith("# Ocean heat content")
    assert "[the data](https://data.example.org/ohc)" in ocean["content"]
    assert "tracking" not in ocean["content"]
    pdf = by_title["paper"]
    assert pdf["file_path"].startswith(str(tmp_path / "up"))
    assert Path(pdf["file_path"]).read_bytes().startswith(b"%PDF")
    link = [s for s in recorder.sources if s.get("url")][0]
    assert link["url"] == "https://report.example.org/ar6"
    assert link["public_only"] is True
    assert not any("file://" in str(s.get("url")) for s in recorder.sources)

    chat = [n for n in recorder.notes if n["title"] == "chat"][0]
    assert "**You:** How much did the ocean warm?" in chat["content"]
    assert "**NotebookLM:** About 0.4 degrees" in chat["content"]
    summary_note = [n for n in recorder.notes if n["title"] == "Summary"][0]
    assert "## Key points" in summary_note["content"]

    skipped = " ".join(summary["skipped"])
    assert "audio overview" in skipped and "unknown file type" in skipped


@pytest.mark.asyncio
async def test_not_a_takeout(tmp_path):
    bad = tmp_path / "x.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(InvalidInputError):
        await import_takeout(str(bad))
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w"):
        pass
    with pytest.raises(InvalidInputError, match="No NotebookLM"):
        await import_takeout(str(empty))


@pytest.mark.asyncio
async def test_failing_item_is_skipped_not_fatal(tmp_path, monkeypatch):
    monkeypatch.setattr("open_notebook.takeout.UPLOADS_FOLDER", str(tmp_path / "up"))
    recorder = Recorder()

    async def picky_ingest(notebook_id: str, **kwargs: Any) -> str:
        if kwargs.get("url"):
            raise InvalidInputError("URL not allowed")
        return await recorder.ingest(notebook_id, **kwargs)

    summary = await import_takeout(
        build_zip(tmp_path),
        ingest=picky_ingest,
        create_notebook=recorder.create_notebook,
        create_note=recorder.create_note,
    )
    assert summary["sources"] == 4
    assert any("report.example.org" in reason for reason in summary["skipped"])


def test_helpers():
    assert text_of("a.md", b"# Hi") == ("a", "# Hi")
    assert text_of("a.json", b'{"title": "T", "content": "Body"}') == ("T", "Body")
    assert text_of("a.json", b"[1, 2]") is None
    assert text_of("a.bin", b"\x00") is None
    assert chat_to_markdown({"nope": 1}) is None
    assert chat_to_markdown([{"author": "user", "message": "Q"}]) == "**You:** Q"
    assert metadata_links([]) == (None, [])
    assert metadata_links({"name": "N", "sources": [{"uri": "https://x.example"}]}) == (
        "N",
        ["https://x.example"],
    )
