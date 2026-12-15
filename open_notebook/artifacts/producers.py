"""Producers: what happens after the model's output for a Studio type.

Text types stop at the validated model output. The types added in ADR-033
go further on the server: the producer for their renderer draws an
infographic, generates comic panels with the image model, narrates and
renders a video, lays out an Excalidraw diagram, locks down an interactive
page, runs analysis code in the sandbox, or applies edits to a copy of a
document. Every producer returns the content plus the files it wrote for
this version (``open_notebook/artifacts/files.py``).

The renderer id picks the producer, so a user-made type with renderer
``comic`` is produced exactly like the built-in one.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import html as html_lib
import io
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from ai_prompter import Prompter
from langchain_core.messages import HumanMessage
from loguru import logger

from open_notebook.artifacts import files as artifact_files
from open_notebook.artifacts.generate import SourceText, generate_content
from open_notebook.citations import locate_quote
from open_notebook.domain.artifact import (
    ArtifactType,
    ArtifactVersion,
    GeneratedArtifact,
)
from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    OpenNotebookError,
)

ProgressFn = Callable[[str, int, int], Awaitable[None]]

#: The policy every interactive page runs under: inline code only, no
#: network of any kind. The page is also shown in an iframe sandboxed with
#: ``allow-scripts`` only (no same origin), so it cannot read the app.
SITE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'; "
    "form-action 'none'; base-uri 'none'; frame-src 'none'; worker-src 'none'; "
    "object-src 'none'"
)
_MAX_CONTEXT_CHARS = 60_000
_SAMPLE_ROWS = 15


@dataclass
class Produced:
    content: str
    files: List[Dict[str, Any]] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProduceContext:
    artifact: GeneratedArtifact
    artifact_type: ArtifactType
    sources: List[SourceText]
    #: Number of the version being produced.
    version: int
    #: The current version before this run, when there is one.
    previous: Optional[ArtifactVersion]
    progress: ProgressFn

    @property
    def options(self) -> Dict[str, Any]:
        return self.artifact.options or {}

    async def generate(
        self, *, context: Optional[str] = None, require_sources: bool = True
    ) -> str:
        """The model's validated output, as a revision when one is pending."""
        revision = self.artifact.revision_instruction
        return await generate_content(
            self.artifact_type,
            self.sources,
            instructions=self.artifact.instructions,
            model_id=self.artifact.model_id,
            previous=self.previous.content if revision and self.previous else None,
            revision=revision,
            context=context,
            require_sources=require_sources,
        )

    def write(self, name: str, data: bytes, role: str) -> Dict[str, Any]:
        return artifact_files.write_file(
            str(self.artifact.id), self.version, name, data, role
        )

    def previous_file(self, name: str) -> Optional[bytes]:
        """A file of the previous version, to reuse instead of regenerating."""
        if not self.previous:
            return None
        for record in self.previous.files or []:
            if record.get("name") == name:
                path = artifact_files.resolve_file(record)
                return path.read_bytes() if path else None
        return None


Producer = Callable[[ProduceContext], Awaitable[Produced]]


# --- text, Mermaid and plain JSON -------------------------------------------


async def produce_document(ctx: ProduceContext) -> Produced:
    return Produced(content=await ctx.generate())


# --- interactive page ---------------------------------------------------------

_HEAD_RE = re.compile(r"<head\b[^>]*>", re.I)
_DOCTYPE_RE = re.compile(r"^\s*<!doctype[^>]*>", re.I)
_QUOTE_RE = re.compile(
    r"<blockquote\b[^>]*data-source-id\s*=\s*[\"']([^\"']{1,200})[\"'][^>]*>(.*?)</blockquote>",
    re.I | re.S,
)
_TAG_RE = re.compile(r"<[^>]+>")


def lock_down_site(page: str) -> str:
    """Put the no-network policy first in the page's head.

    A policy in a ``<meta>`` element applies to everything parsed after it,
    and a second policy the page adds itself can only narrow it, never widen
    it, so the page cannot opt out.
    """
    meta = f'<meta http-equiv="Content-Security-Policy" content="{SITE_CSP}">'
    head = _HEAD_RE.search(page)
    if head:
        return page[: head.end()] + meta + page[head.end() :]
    doctype = _DOCTYPE_RE.match(page)
    if doctype:
        return page[: doctype.end()] + meta + page[doctype.end() :]
    return meta + page


def site_passages(page: str, sources: Sequence[SourceText]) -> List[Dict[str, Any]]:
    """The quoted passages of a page that are really in the sources."""
    by_id = {source.id: source for source in sources}
    found: List[Dict[str, Any]] = []
    for source_id, inner in _QUOTE_RE.findall(page)[:50]:
        quote = html_lib.unescape(_TAG_RE.sub("", inner)).strip()
        source = by_id.get(source_id.strip())
        candidates = [source] if source else list(sources)
        for candidate in candidates:
            span = locate_quote(candidate.text, quote) if quote else None
            if span:
                found.append(
                    {
                        "source_id": candidate.id,
                        "quote": quote[:500],
                        "char_start": span[0],
                        "char_end": span[1],
                    }
                )
                break
    return found


async def produce_site(ctx: ProduceContext) -> Produced:
    page = lock_down_site(await ctx.generate())
    return Produced(content=page, meta={"passages": site_passages(page, ctx.sources)})


# --- infographic --------------------------------------------------------------


async def _image_options(ctx: ProduceContext) -> Tuple[str, str]:
    from open_notebook.artifacts.settings import load_output_settings

    settings = await load_output_settings()
    size = str(ctx.options.get("image_size") or settings.image_size or "1024x1024")
    quality = str(ctx.options.get("image_quality") or settings.image_quality or "auto")
    return size, quality


async def produce_infographic(ctx: ProduceContext) -> Produced:
    from open_notebook.ai.image_generation import get_image_model, sniff_image_type
    from open_notebook.artifacts.render.infographic import render_infographic_svg

    content = await ctx.generate()
    data = json.loads(content)
    files: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    illustration: Optional[Tuple[bytes, str]] = None
    prompt = str(data.get("illustration_prompt") or "").strip()
    wants_image = ctx.options.get("illustrate", True) is not False
    if prompt and wants_image:
        image_model = await get_image_model(ctx.options.get("image_model_id"))
        if image_model is None:
            meta["note"] = "no_image_model"
        else:
            await ctx.progress("illustration", 0, 1)
            name = f"illustration-{_digest(prompt)}"
            reused = next(
                (
                    raw
                    for ext in ("png", "jpg", "webp")
                    if (raw := ctx.previous_file(f"{name}.{ext}"))
                ),
                None,
            )
            if reused and sniff_image_type(reused):
                illustration = (reused, sniff_image_type(reused) or "image/png")
            else:
                size, quality = await _image_options(ctx)
                image = await image_model.generate(
                    f"{prompt}. Flat editorial illustration, no text, no letters.",
                    size="1536x1024" if size == "1024x1024" else size,
                    quality=quality,
                )
                illustration = (image.data, image.media_type)
            extension = {"image/jpeg": "jpg", "image/webp": "webp"}.get(
                illustration[1], "png"
            )
            files.append(
                ctx.write(f"{name}.{extension}", illustration[0], "illustration")
            )
    svg = render_infographic_svg(data, illustration)
    files.append(ctx.write("infographic.svg", svg.encode("utf-8"), "svg"))
    return Produced(content=content, files=files, meta=meta)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# --- comic --------------------------------------------------------------------


async def produce_comic(ctx: ProduceContext) -> Produced:
    from open_notebook.ai.image_generation import require_image_model
    from open_notebook.artifacts.render.comic import (
        MAX_PANELS,
        panel_prompt,
        render_comic,
    )

    # Checked first: without an image model the script alone is not a comic.
    image_model = await require_image_model(ctx.options.get("image_model_id"))
    content = await ctx.generate()
    data = json.loads(content)
    panels = [p for p in (data.get("panels") or [])][:MAX_PANELS]
    size, quality = await _image_options(ctx)
    images: List[Optional[bytes]] = []
    files: List[Dict[str, Any]] = []
    failures = 0
    for index, panel in enumerate(panels, start=1):
        await ctx.progress("panels", index - 1, len(panels))
        prompt = panel_prompt(data, panel if isinstance(panel, dict) else {})
        name = f"panel-{index:02d}-{_digest(prompt)}.png"
        raw = ctx.previous_file(name)
        if raw is None:
            try:
                image = await image_model.generate(prompt, size=size, quality=quality)
                raw = image.data
            except OpenNotebookError as e:
                # One refused panel (a safety filter) should not lose the rest;
                # it is drawn as a placeholder. A configuration error is fatal.
                if isinstance(e, ConfigurationError):
                    raise
                logger.warning(f"Comic panel {index} failed: {e}")
                failures += 1
                if failures > max(1, len(panels) // 2):
                    raise
                images.append(None)
                continue
        images.append(raw)
        files.append(ctx.write(name, raw, "panel"))
    await ctx.progress("page", len(panels), len(panels))
    png, pdf = await asyncio.to_thread(render_comic, data, images)
    files.append(ctx.write("comic.png", png, "page"))
    files.append(ctx.write("comic.pdf", pdf, "pdf"))
    return Produced(content=content, files=files, meta={"failed_panels": failures})


# --- video overview -----------------------------------------------------------

_VIDEO_FORMAT_PROMPTS = {
    "explainer": (
        "Format: an explainer of about 3 to 6 minutes: 8 to 14 slides, each with "
        "40 to 70 words of narration."
    ),
    "short": (
        "Format: a short vertical video under one minute: 4 to 6 slides, each with "
        "one or two short sentences of narration (at most 25 words), punchy and clear."
    ),
}


async def _tts_model(ctx: ProduceContext) -> Tuple[Any, str]:
    from esperanto import TextToSpeechModel

    from open_notebook.ai.connection_tester import DEFAULT_TEST_VOICES
    from open_notebook.ai.models import DefaultModels, Model, model_manager

    model_id = ctx.options.get("tts_model_id")
    if not model_id:
        defaults = await DefaultModels.get_instance()
        model_id = defaults.default_text_to_speech_model
    if not model_id:
        raise ConfigurationError(
            "A video overview needs a text-to-speech model for the narration. Set a "
            "default text-to-speech model under Settings → Models."
        )
    record = await Model.get(model_id)
    tts = await model_manager.get_model(model_id)
    if not isinstance(tts, TextToSpeechModel):
        raise ConfigurationError(f"Model '{record.name}' is not a text-to-speech model")
    voice = str(
        ctx.options.get("voice") or DEFAULT_TEST_VOICES.get(record.provider) or "alloy"
    )
    return tts, voice


def _audio_extension(content_type: str) -> str:
    return {
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/wave": "wav",
        "audio/ogg": "ogg",
        "audio/opus": "opus",
        "audio/flac": "flac",
        "audio/aac": "aac",
        "audio/pcm": "wav",
    }.get((content_type or "").split(";")[0].strip().lower(), "mp3")


async def produce_video(ctx: ProduceContext) -> Produced:
    from open_notebook.artifacts.render.video import (
        FORMATS,
        build_video,
        ffmpeg_path,
        render_slide_frame,
        render_title_frame,
    )

    video_format = str(ctx.options.get("format") or "explainer")
    if video_format not in FORMATS:
        raise InvalidInputError(f"Unknown video format: {video_format}")
    if ffmpeg_path() is None:
        raise ConfigurationError(
            "Video rendering needs ffmpeg, which comes with the imageio-ffmpeg "
            "package. Reinstall the app's Python dependencies."
        )
    tts, voice = await _tts_model(ctx)
    content = await ctx.generate(context=_VIDEO_FORMAT_PROMPTS[video_format])
    data = json.loads(content)
    slides = [s for s in data.get("slides") or [] if isinstance(s, dict)]
    size = FORMATS[video_format]
    total_steps = len(slides) + 1
    files: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="on-video-") as work:
        work_dir = Path(work)
        frames: List[Path] = []
        audios: List[Optional[Path]] = []
        title_frame = work_dir / "frame-000.png"
        title_frame.write_bytes(await asyncio.to_thread(render_title_frame, data, size))
        frames.append(title_frame)
        intro = str(data.get("subtitle") or data.get("title") or "").strip()
        audios.append(await _speak(tts, voice, intro, work_dir / "audio-000"))
        for index, slide in enumerate(slides, start=1):
            await ctx.progress("narration", index, total_steps)
            frame = work_dir / f"frame-{index:03d}.png"
            frame.write_bytes(
                await asyncio.to_thread(
                    render_slide_frame,
                    slide,
                    index,
                    len(slides),
                    str(data.get("title") or ""),
                    size,
                )
            )
            frames.append(frame)
            narration = str(slide.get("narration") or "").strip()
            audios.append(
                await _speak(tts, voice, narration, work_dir / f"audio-{index:03d}")
            )

        async def on_progress(done: int, total: int) -> None:
            await ctx.progress("render", done, total)

        output = work_dir / "video.mp4"
        duration = await build_video(
            frames, audios, output, size=size, on_progress=on_progress
        )
        files.append(ctx.write("video.mp4", output.read_bytes(), "video"))
        files.append(ctx.write("poster.png", title_frame.read_bytes(), "poster"))
    return Produced(
        content=content,
        files=files,
        meta={"duration": round(duration, 1), "format": video_format, "voice": voice},
    )


async def _speak(tts: Any, voice: str, text: str, stem: Path) -> Optional[Path]:
    if not text:
        return None
    response = await tts.agenerate_speech(text=text[:4000], voice=voice)
    audio = getattr(response, "audio_data", None)
    if not audio:
        return None
    path = stem.with_suffix(
        "." + _audio_extension(getattr(response, "content_type", ""))
    )
    path.write_bytes(audio)
    return path


# --- diagram ------------------------------------------------------------------


async def produce_diagram(ctx: ProduceContext) -> Produced:
    from open_notebook.artifacts.render.diagram import scene_to_svg, to_excalidraw

    content = await ctx.generate()
    data = json.loads(content)
    scene = to_excalidraw(data)
    svg = scene_to_svg(scene)
    return Produced(
        content=content,
        files=[
            ctx.write(
                "diagram.excalidraw",
                json.dumps(scene, ensure_ascii=False).encode("utf-8"),
                "scene",
            ),
            ctx.write("diagram.svg", svg.encode("utf-8"), "svg"),
        ],
    )


# --- inputs: a source's original file or an uploaded one ------------------------


async def input_file(ctx: ProduceContext) -> Tuple[str, Path]:
    """The file a data analysis or file edit works on: (display name, path)."""
    record = ctx.options.get("input_file")
    if isinstance(record, dict):
        path = artifact_files.resolve_file(record)
        if path is None:
            raise InvalidInputError("The uploaded file is no longer available")
        return str(record.get("original_name") or record.get("name")), path
    source_id = ctx.options.get("input_source_id")
    if not source_id:
        raise InvalidInputError("Choose a source or upload a file to work on")
    from open_notebook.backup.archive import is_contained
    from open_notebook.config import UPLOADS_FOLDER
    from open_notebook.database.repository import ensure_record_id, repo_query

    rows = await repo_query(
        "SELECT title, asset, full_text FROM $id", {"id": ensure_record_id(source_id)}
    )
    if not rows:
        raise InvalidInputError("The chosen source no longer exists")
    row = rows[0]
    stored = str((row.get("asset") or {}).get("file_path") or "")
    if stored and os.path.isfile(stored) and is_contained(UPLOADS_FOLDER, stored):
        return os.path.basename(stored), Path(stored)
    if ctx.artifact.renderer == "analysis" and row.get("full_text"):
        # The upload was deleted after processing (the default): its text
        # is kept, which for a CSV is the data itself.
        text = str(row["full_text"])
        name = artifact_files.safe_name(str(row.get("title") or "data"), "data")
        if not name.lower().endswith((".csv", ".tsv", ".txt")):
            name += ".csv"
        path = artifact_files.version_dir(str(ctx.artifact.id), ctx.version) / name
        path.write_text(text, encoding="utf-8")
        return name, path
    raise InvalidInputError(
        "The original file of this source is no longer kept (uploads are deleted "
        "after processing unless that setting is off). Upload the file instead."
    )


def _cut(text: str, limit: int = 200) -> str:
    text = str(text if text is not None else "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe_table_file(name: str, path: Path) -> str:
    """Columns and the first rows of a CSV/TSV or Excel file, for the model."""
    lower = name.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
        except Exception as e:
            raise InvalidInputError(f"Could not read the spreadsheet: {e}") from e
        parts = []
        try:
            for sheet in workbook.worksheets[:10]:
                rows = []
                for row in sheet.iter_rows(max_row=_SAMPLE_ROWS + 1, values_only=True):
                    rows.append(" | ".join(_cut(cell, 60) for cell in row))
                parts.append(
                    f"Sheet '{sheet.title}' ({sheet.max_row} rows x {sheet.max_column} columns), "
                    f"first rows:\n" + "\n".join(rows)
                )
        finally:
            workbook.close()
        return "\n\n".join(parts)
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        head = handle.read(200_000)
    try:
        dialect: Any = csv.Sniffer().sniff(head[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(head), dialect)
    rows = []
    for index, row in enumerate(reader):
        if index > _SAMPLE_ROWS:
            break
        rows.append(" | ".join(_cut(cell, 60) for cell in row))
    delimiter = getattr(dialect, "delimiter", ",")
    return (
        f"Delimiter: {delimiter!r}. First rows (the first is usually the header):\n"
        + "\n".join(rows)
    )


# --- data analysis ------------------------------------------------------------

MAX_ANALYSIS_INPUT_BYTES = 20 * 1024 * 1024
# A Studio analysis runs as a background job, so it queues behind another
# sandbox run (one at a time) for up to this long instead of failing.
ANALYSIS_QUEUE_WAIT_S = 600.0


async def produce_analysis(ctx: ProduceContext) -> Produced:
    from open_notebook.artifacts.settings import load_output_settings
    from open_notebook.sandbox import run_python

    if not (await load_output_settings()).sandbox_enabled:
        raise ConfigurationError(
            "Data analysis runs AI-written code in a sandbox, which is off. Turn it on "
            "under Settings → Studio outputs (Docker is required)."
        )
    question = (ctx.artifact.instructions or "").strip()
    if not question:
        raise InvalidInputError("Ask a question about the data")
    name, path = await input_file(ctx)
    if path.stat().st_size > MAX_ANALYSIS_INPUT_BYTES:
        raise InvalidInputError("The data file is larger than 20 MB")
    if not name.lower().endswith((".csv", ".tsv", ".txt", ".xlsx")):
        raise InvalidInputError(
            "Data analysis works on CSV, TSV and Excel (.xlsx) files"
        )
    description = await asyncio.to_thread(describe_table_file, name, path)
    context = (
        f"The data file is at `input/{name}` (relative to the working directory).\n"
        f"Question: {question}\n\n{description}"
    )[:_MAX_CONTEXT_CHARS]
    payload = {name: path.read_bytes()}

    await ctx.progress("code", 0, 2)
    code_json = json.loads(await ctx.generate(context=context, require_sources=False))
    result = await run_python(
        str(code_json.get("code") or ""), payload, wait_s=ANALYSIS_QUEUE_WAIT_S
    )
    attempts = 1
    if not result.ok and not result.timed_out:
        # One repair: the model sees its code and what went wrong.
        await ctx.progress("repair", 1, 2)
        error_text = (result.error or result.stderr or "")[-2000:]
        repaired = await generate_content(
            ctx.artifact_type,
            [],
            instructions=ctx.artifact.instructions,
            model_id=ctx.artifact.model_id,
            previous=json.dumps(code_json),
            revision=f"The code failed. Fix it. The error was:\n{error_text}",
            context=context,
            require_sources=False,
        )
        code_json = json.loads(repaired)
        result = await run_python(
            str(code_json.get("code") or ""), payload, wait_s=ANALYSIS_QUEUE_WAIT_S
        )
        attempts = 2
    await ctx.progress("explain", 2, 2)
    explanation = await _explain(ctx, question, result)
    files: List[Dict[str, Any]] = []
    for image_name, image in list(result.images.items())[:4]:
        files.append(ctx.write(image_name, image, "chart"))
    source_id = ctx.options.get("input_source_id")
    data = {
        "question": question,
        "input_name": name,
        "source_id": source_id,
        "code": code_json.get("code") or "",
        "approach": code_json.get("approach") or "",
        "stdout": (result.stdout or "")[-8000:],
        "error": None if result.ok else (result.error or "The code failed"),
        "table": result.table,
        "explanation": explanation,
        "attempts": attempts,
    }
    return Produced(content=json.dumps(data, ensure_ascii=False), files=files)


async def _explain(ctx: ProduceContext, question: str, result: Any) -> str:
    from open_notebook.ai.provision import provision_langchain_model
    from open_notebook.utils import clean_thinking_content
    from open_notebook.utils.error_classifier import classify_error
    from open_notebook.utils.text_utils import extract_text_content

    table = result.table or {}
    rows = [table.get("columns") or [], *(table.get("rows") or [])[:20]]
    prompt = Prompter(prompt_template="artifacts/explain_analysis").render(
        data={
            "question": question,
            "stdout": (result.stdout or "")[-6000:],
            "table": "\n".join(" | ".join(str(c) for c in row) for row in rows),
            "error": None if result.ok else (result.error or "")[-1500:],
        }
    )
    try:
        model = await provision_langchain_model(
            prompt, ctx.artifact.model_id, "transformation", max_tokens=1200
        )
        response = await model.ainvoke([HumanMessage(content=prompt)])
        return clean_thinking_content(extract_text_content(response.content)).strip()
    except OpenNotebookError:
        raise
    except Exception as e:
        error_class, message = classify_error(e)
        raise error_class(message) from e


# --- editing a file -------------------------------------------------------------

_EDIT_FORMATS = {
    "docx": (
        "The document's paragraphs follow as `[index] (style) text`. Return edits as "
        'objects: {"index": N, "new_text": "..."} to rewrite paragraph N, '
        '{"index": N, "delete": true} to remove it, or {"after_index": N, '
        '"insert_text": "..."} to add a paragraph after N. The changes are shown to '
        "the reader as tracked changes."
    ),
    "xlsx": (
        "The workbook's non-empty cells follow, per sheet, as `CELL = value` (and the "
        'formula when there is one). Return edits as objects: {"sheet": "Sheet1", '
        '"cell": "B3", "value": ...}. A value starting with "=" is a formula; use JSON '
        "numbers for numbers. Do not overwrite cells that hold formulas unless asked "
        '(then add "replace_formula": true).'
    ),
    "pdf": (
        "The PDF form's fields follow as `name (type) = current value [options]`. Return "
        'edits as objects: {"field": "name", "value": ...}; checkboxes take true or '
        "false, choice fields one of their options. Only fill fields the request asks for."
    ),
}


def describe_document(kind: str, path: Path) -> str:
    from open_notebook.fileedit import describe_docx, describe_pdf_form, describe_xlsx

    if kind == "docx":
        lines = [
            f"[{p['index']}] ({p.get('style') or 'Normal'}) {p.get('text', '')}"
            for p in describe_docx(str(path))
        ]
    elif kind == "xlsx":
        lines = []
        for sheet in describe_xlsx(str(path)).get("sheets") or []:
            lines.append(f"Sheet '{sheet.get('name')}':")
            for cell in sheet.get("cells") or []:
                formula = (
                    f"  (formula {cell['formula']})" if cell.get("formula") else ""
                )
                lines.append(f"  {cell.get('cell')} = {cell.get('value')}{formula}")
    else:
        lines = []
        for item in describe_pdf_form(str(path)):
            options = f" {item['options']}" if item.get("options") else ""
            tooltip = f" — {item['tooltip']}" if item.get("tooltip") else ""
            lines.append(
                f"{item.get('name')} ({item.get('type')}) = {item.get('value')!r}{options}{tooltip}"
            )
    return "\n".join(lines)


async def produce_file_edit(ctx: ProduceContext) -> Produced:
    from open_notebook.fileedit import (
        SUPPORTED_EXTENSIONS,
        apply_docx_edits,
        apply_xlsx_edits,
        fill_pdf_form,
    )

    instruction = (ctx.artifact.instructions or "").strip()
    if not instruction:
        raise InvalidInputError("Say what to change in the file")
    name, path = await input_file(ctx)
    extension = os.path.splitext(name)[1].lower()
    kind = SUPPORTED_EXTENSIONS.get(extension)
    if kind is None:
        raise InvalidInputError(
            "Only Word (.docx), Excel (.xlsx) and PDF forms can be edited"
        )
    description = await asyncio.to_thread(describe_document, kind, path)
    context = (
        f"File: {name}\nRequest: {instruction}\n\n{_EDIT_FORMATS[kind]}\n\n{description}"
    )[:_MAX_CONTEXT_CHARS]
    plan = json.loads(await ctx.generate(context=context, require_sources=False))
    edits = [e for e in plan.get("edits") or [] if isinstance(e, dict)]
    stem = os.path.splitext(artifact_files.safe_name(name))[0]
    target = artifact_files.version_dir(str(ctx.artifact.id), ctx.version) / (
        f"{stem}-edited{extension}"
    )
    if kind == "docx":
        changes = await asyncio.to_thread(
            apply_docx_edits, str(path), str(target), edits
        )
    elif kind == "xlsx":
        changes = await asyncio.to_thread(
            apply_xlsx_edits, str(path), str(target), edits
        )
    else:
        values = {str(e.get("field")): e.get("value") for e in edits if e.get("field")}
        changes = await asyncio.to_thread(fill_pdf_form, str(path), str(target), values)
    data = {
        "instruction": instruction,
        "kind": kind,
        "input_name": name,
        "source_id": ctx.options.get("input_source_id"),
        "summary": plan.get("summary") or "",
        "changes": changes[:500],
    }
    return Produced(
        content=json.dumps(data, ensure_ascii=False),
        files=[artifact_files.file_record(target, "output")],
    )


PRODUCERS: Dict[str, Producer] = {
    "site": produce_site,
    "infographic": produce_infographic,
    "comic": produce_comic,
    "video": produce_video,
    "diagram": produce_diagram,
    "analysis": produce_analysis,
    "file_edit": produce_file_edit,
}

#: Renderers whose types work on one file instead of the notebook's sources.
FILE_RENDERERS = ("analysis", "file_edit")


def producer_for(renderer: str) -> Producer:
    return PRODUCERS.get(renderer, produce_document)
