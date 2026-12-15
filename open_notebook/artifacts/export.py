"""Export a generated artifact: Markdown, Word, PDF, self-contained HTML, CSV,
JSON, PPTX, and the files an output produced (SVG, PNG, MP4, Excalidraw,
an edited document)."""

from __future__ import annotations

import csv
import html
import io
import json
import re
from typing import Any, Dict, List, Tuple

from open_notebook.artifacts import files as artifact_files
from open_notebook.domain.artifact import GeneratedArtifact
from open_notebook.exceptions import InvalidInputError

#: format -> (media type, file extension)
MEDIA_TYPES: Dict[str, Tuple[str, str]] = {
    "markdown": ("text/markdown; charset=utf-8", "md"),
    "html": ("text/html; charset=utf-8", "html"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "json": ("application/json", "json"),
    "pptx": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "pptx",
    ),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "docx",
    ),
    "pdf": ("application/pdf", "pdf"),
    "svg": ("image/svg+xml", "svg"),
    "png": ("image/png", "png"),
    "mp4": ("video/mp4", "mp4"),
    "excalidraw": ("application/json", "excalidraw"),
}
#: Export formats served from a file the output produced: format -> role.
FILE_EXPORTS: Dict[str, Dict[str, str]] = {
    "infographic": {"svg": "svg"},
    "comic": {"png": "page", "pdf": "pdf"},
    "video": {"mp4": "video"},
    "diagram": {"excalidraw": "scene", "svg": "svg"},
    "analysis": {"png": "chart"},
    "file_edit": {"original": "output"},
}
ALL_EXPORT_FORMATS = (
    "markdown", "html", "csv", "json", "pptx", "docx", "pdf", "svg", "png", "mp4",
    "excalidraw", "original",
)  # fmt: skip
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def export_formats(artifact: GeneratedArtifact) -> List[str]:
    formats = ["markdown"]
    if artifact.renderer != "file_edit":
        # Every output reads as a document: briefings, guides, reports, but
        # also a comic's script or a video's narration.
        formats += ["docx", "pdf"]
    if artifact.output_format == "json":
        formats.append("json")
    if artifact.renderer in ("slides", "site"):
        formats.append("html")
    if artifact.renderer == "slides":
        formats.append("pptx")
    if artifact.renderer in ("table", "flashcards", "timeline") or (
        artifact.renderer == "analysis" and (artifact.data() or {}).get("table")
    ):
        formats.append("csv")
    for export_format, role in FILE_EXPORTS.get(artifact.renderer, {}).items():
        if artifact_files.file_by_role(artifact.files, role):
            if export_format not in formats:
                formats.append(export_format)
    return formats


def csv_cell(value: Any) -> str:
    """Neutralise spreadsheet formula injection: model output is untrusted."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_FORMULA_PREFIXES) else text


def _md_cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _slides(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [slide for slide in data.get("slides") or [] if isinstance(slide, dict)]


def to_markdown(artifact: GeneratedArtifact) -> str:
    content = artifact.content or ""
    if artifact.output_format == "markdown":
        return content
    if artifact.output_format == "html":
        text = re.sub(r"<(script|style)\b.*?</\1>", " ", content, flags=re.S | re.I)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        return f"# {artifact.title}\n\n" + re.sub(r"[ \t]+", " ", text).strip() + "\n"
    if artifact.output_format == "mermaid":
        return f"# {artifact.title}\n\n```mermaid\n{content}\n```\n"
    data = artifact.data() or {}
    title = data.get("title") or artifact.title
    lines = [f"# {title}", ""]
    if artifact.renderer == "slides":
        if data.get("subtitle"):
            lines += [str(data["subtitle"]), ""]
        for slide in _slides(data):
            lines += ["---", "", f"## {slide.get('title', '')}", ""]
            lines += [f"- {bullet}" for bullet in slide.get("bullets") or []]
            if slide.get("notes"):
                lines += ["", f"> {slide['notes']}"]
            lines.append("")
    elif artifact.renderer == "timeline":
        for event in data.get("events") or []:
            lines.append(f"- **{event.get('date', '')}**: {event.get('title', '')}")
            if event.get("description"):
                lines.append(f"  {event['description']}")
    elif artifact.renderer == "table":
        columns = data.get("columns") or []
        lines.append("| " + " | ".join(_md_cell(c) for c in columns) + " |")
        lines.append("|" + " --- |" * len(columns))
        lines += [
            "| " + " | ".join(_md_cell(c) for c in row) + " |"
            for row in data.get("rows") or []
        ]
    elif artifact.renderer == "flashcards":
        for card in data.get("cards") or []:
            lines += [
                f"**Q:** {card.get('front', '')}",
                "",
                f"**A:** {card.get('back', '')}",
                "",
            ]
    elif artifact.renderer == "quiz":
        questions = data.get("questions") or []
        for number, question in enumerate(questions, 1):
            lines.append(f"{number}. {question.get('question', '')}")
            lines += [f"   - {option}" for option in question.get("options") or []]
        lines += ["", "## Answers", ""]
        for number, question in enumerate(questions, 1):
            explanation = (
                f" ({question['explanation']})" if question.get("explanation") else ""
            )
            lines.append(f"{number}. {question.get('answer', '')}{explanation}")
    elif artifact.renderer in _EXTRA_MARKDOWN:
        lines += _EXTRA_MARKDOWN[artifact.renderer](data)
    else:
        lines += ["```json", json.dumps(data, indent=2, ensure_ascii=False), "```"]
    return "\n".join(lines).rstrip() + "\n"


def _infographic_md(data: Dict[str, Any]) -> List[str]:
    lines = [str(data["subtitle"]), ""] if data.get("subtitle") else []
    for number in data.get("key_numbers") or []:
        lines.append(f"- **{number.get('value', '')}** {number.get('label', '')}")
    for section in data.get("sections") or []:
        lines += [
            "",
            f"## {section.get('heading', '')}",
            "",
            str(section.get("text", "")),
        ]
    if data.get("takeaway"):
        lines += ["", f"> {data['takeaway']}"]
    return lines


def _comic_md(data: Dict[str, Any]) -> List[str]:
    lines = [f"*{data.get('style', '')}*", ""]
    for index, panel in enumerate(data.get("panels") or [], 1):
        lines += [f"## Panel {index}", "", str(panel.get("scene", ""))]
        if panel.get("caption"):
            lines += ["", f"> {panel['caption']}"]
        for line in panel.get("dialogue") or []:
            lines += ["", f"**{line.get('speaker', '')}:** {line.get('text', '')}"]
        lines.append("")
    return lines


def _video_md(data: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    for slide in _slides(data):
        lines += ["---", "", f"## {slide.get('title', '')}", ""]
        lines += [f"- {bullet}" for bullet in slide.get("bullets") or []]
        if slide.get("narration"):
            lines += ["", str(slide["narration"])]
        lines.append("")
    return lines


def _diagram_md(data: Dict[str, Any]) -> List[str]:
    labels = {str(n.get("id")): n.get("label", "") for n in data.get("nodes") or []}
    lines = [f"- {label}" for label in labels.values()]
    lines.append("")
    for edge in data.get("edges") or []:
        label = f" ({edge['label']})" if edge.get("label") else ""
        lines.append(
            f"- {labels.get(str(edge.get('from')), edge.get('from'))} → "
            f"{labels.get(str(edge.get('to')), edge.get('to'))}{label}"
        )
    return lines


def _analysis_md(data: Dict[str, Any]) -> List[str]:
    lines = [f"**Question:** {data.get('question', '')}", ""]
    lines += [str(data.get("explanation") or ""), ""]
    table = data.get("table") or {}
    columns = table.get("columns") or []
    if columns:
        lines.append("| " + " | ".join(_md_cell(c) for c in columns) + " |")
        lines.append("|" + " --- |" * len(columns))
        lines += [
            "| " + " | ".join(_md_cell(c) for c in row) + " |"
            for row in (table.get("rows") or [])[:200]
        ]
        lines.append("")
    lines += ["## Code", "", "```python", str(data.get("code") or ""), "```"]
    return lines


def _file_edit_md(data: Dict[str, Any]) -> List[str]:
    lines = [
        f"**File:** {data.get('input_name', '')}",
        "",
        str(data.get("summary") or ""),
    ]
    lines += ["", "| Where | Before | After | Status |", "| --- | --- | --- | --- |"]
    for change in data.get("changes") or []:
        lines.append(
            "| "
            + " | ".join(
                _md_cell(change.get(key))
                for key in ("where", "before", "after", "status")
            )
            + " |"
        )
    return lines


_EXTRA_MARKDOWN = {
    "infographic": _infographic_md,
    "comic": _comic_md,
    "video": _video_md,
    "diagram": _diagram_md,
    "analysis": _analysis_md,
    "file_edit": _file_edit_md,
}


def to_csv(artifact: GeneratedArtifact) -> str:
    data = artifact.data() or {}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    if artifact.renderer == "table":
        writer.writerow([csv_cell(c) for c in data.get("columns") or []])
        for row in data.get("rows") or []:
            writer.writerow([csv_cell(c) for c in row])
    elif artifact.renderer == "flashcards":
        writer.writerow(["front", "back", "tags", "source"])
        for card in data.get("cards") or []:
            writer.writerow(
                [
                    csv_cell(card.get("front")),
                    csv_cell(card.get("back")),
                    csv_cell(" ".join(card.get("tags") or [])),
                    csv_cell(card.get("source_id")),
                ]
            )
    elif artifact.renderer == "analysis":
        table = data.get("table") or {}
        writer.writerow([csv_cell(c) for c in table.get("columns") or []])
        for row in table.get("rows") or []:
            writer.writerow([csv_cell(c) for c in row])
    elif artifact.renderer == "timeline":
        writer.writerow(["date", "title", "description", "source"])
        for event in data.get("events") or []:
            writer.writerow(
                [
                    csv_cell(event.get(k))
                    for k in ("date", "title", "description", "source_id")
                ]
            )
    else:
        raise InvalidInputError("This artifact has no CSV export")
    return buffer.getvalue()


_SLIDES_CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#16181d;color:#f2f2f0}
.slide{display:none;min-height:100vh;padding:8vh 10vw;flex-direction:column;justify-content:center}
.slide.active{display:flex}h1{font-size:clamp(2rem,6vw,4rem);margin:0 0 .4em}h2{font-size:clamp(1.6rem,4.5vw,3rem);margin:0 0 .8em}
p.sub{font-size:1.4rem;opacity:.75}ul{font-size:clamp(1.1rem,2.4vw,1.8rem);line-height:1.5;padding-left:1.2em}li{margin-bottom:.5em}
aside{margin-top:2em;font-size:1rem;opacity:.65;border-top:1px solid #444;padding-top:1em}
nav{position:fixed;bottom:1rem;right:1.5rem;font-size:.9rem;opacity:.7}button{font:inherit;background:none;color:inherit;border:1px solid #666;border-radius:4px;padding:.2em .7em;cursor:pointer}
@media print{.slide{display:flex;page-break-after:always}nav{display:none}}
"""
_SLIDES_JS = """
var s=document.querySelectorAll('.slide'),i=0;
function show(n){i=Math.max(0,Math.min(s.length-1,n));s.forEach(function(e,k){e.classList.toggle('active',k===i)});document.getElementById('pos').textContent=(i+1)+' / '+s.length}
document.addEventListener('keydown',function(e){if(['ArrowRight','PageDown',' '].indexOf(e.key)>=0)show(i+1);if(['ArrowLeft','PageUp'].indexOf(e.key)>=0)show(i-1);if(e.key==='Home')show(0);if(e.key==='End')show(s.length-1)});
document.getElementById('prev').onclick=function(){show(i-1)};document.getElementById('next').onclick=function(){show(i+1)};show(0);
"""


def to_slides_html(artifact: GeneratedArtifact) -> str:
    """One self-contained file: inline CSS and script, no network requests."""
    if artifact.renderer != "slides":
        raise InvalidInputError("Only slide decks export to HTML")
    data = artifact.data() or {}
    esc = html.escape
    title = esc(str(data.get("title") or artifact.title))
    sections = [
        f'<section class="slide"><h1>{title}</h1><p class="sub">{esc(str(data.get("subtitle") or ""))}</p></section>'
    ]
    for slide in _slides(data):
        bullets = "".join(
            f"<li>{esc(str(bullet))}</li>" for bullet in slide.get("bullets") or []
        )
        notes = (
            f"<aside>{esc(str(slide['notes']))}</aside>" if slide.get("notes") else ""
        )
        sections.append(
            f'<section class="slide"><h2>{esc(str(slide.get("title", "")))}</h2><ul>{bullets}</ul>{notes}</section>'
        )
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{_SLIDES_CSS}</style></head><body>"
        + "".join(sections)
        + '<nav><button id="prev" aria-label="Previous slide">&larr;</button> <span id="pos"></span> '
        '<button id="next" aria-label="Next slide">&rarr;</button></nav>'
        f"<script>{_SLIDES_JS}</script></body></html>\n"
    )


def to_pptx(artifact: GeneratedArtifact) -> bytes:
    if artifact.renderer != "slides":
        raise InvalidInputError("Only slide decks export to PowerPoint")
    from pptx import Presentation

    data = artifact.data() or {}
    presentation = Presentation()
    cover = presentation.slides.add_slide(presentation.slide_layouts[0])
    cover.shapes.title.text = str(data.get("title") or artifact.title)
    if len(cover.placeholders) > 1:
        cover.placeholders[1].text = str(data.get("subtitle") or "")
    for slide_data in _slides(data):
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = str(slide_data.get("title", ""))
        frame = slide.placeholders[1].text_frame
        bullets = [str(bullet) for bullet in slide_data.get("bullets") or []]
        frame.text = bullets[0] if bullets else ""
        for bullet in bullets[1:]:
            frame.add_paragraph().text = bullet
        if slide_data.get("notes"):
            slide.notes_slide.notes_text_frame.text = str(slide_data["notes"])
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def export_artifact(
    artifact: GeneratedArtifact, export_format: str
) -> Tuple[bytes, str, str]:
    """Return ``(body, media type, file name)`` for a completed artifact."""
    if artifact.status != "completed" or not artifact.content:
        raise InvalidInputError("Only a completed artifact can be exported")
    if export_format not in export_formats(artifact):
        raise InvalidInputError(
            f"This artifact exports as: {', '.join(export_formats(artifact))}"
        )
    body: bytes
    stem = (
        re.sub(r"[^\w-]+", "-", artifact.title, flags=re.ASCII).strip("-")[:60]
        or "artifact"
    )
    role = FILE_EXPORTS.get(artifact.renderer, {}).get(export_format)
    if role:
        record = artifact_files.file_by_role(artifact.files, role)
        if record is None:
            raise InvalidInputError("This artifact has no such file")
        body = artifact_files.read_file(record)
        if export_format == "original":
            return body, str(record.get("media_type")), str(record.get("name"))
        media_type, extension = MEDIA_TYPES[export_format]
        return body, media_type, f"{stem}.{extension}"
    if export_format == "markdown":
        body = to_markdown(artifact).encode("utf-8")
    elif export_format == "json":
        body = json.dumps(artifact.data() or {}, indent=2, ensure_ascii=False).encode(
            "utf-8"
        )
    elif export_format == "csv":
        # A BOM makes Excel read the file as UTF-8.
        body = ("\ufeff" + to_csv(artifact)).encode("utf-8")
    elif export_format == "html":
        body = (
            (artifact.content or "").encode("utf-8")
            if artifact.renderer == "site"
            else to_slides_html(artifact).encode("utf-8")
        )
    elif export_format == "docx":
        from open_notebook.artifacts.documents import markdown_to_docx

        body = markdown_to_docx(to_markdown(artifact), artifact.title)
    elif export_format == "pdf":
        from open_notebook.artifacts.documents import markdown_to_pdf

        body = markdown_to_pdf(to_markdown(artifact), artifact.title)
    else:
        body = to_pptx(artifact)
    media_type, extension = MEDIA_TYPES[export_format]
    return body, media_type, f"{stem}.{extension}"
