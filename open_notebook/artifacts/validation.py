"""Turn raw model output into valid artifact content, or say exactly why not."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from open_notebook.exceptions import InvalidInputError

OUTPUT_FORMATS = ("markdown", "mermaid", "json", "html")
RENDERERS_BY_FORMAT: Dict[str, Tuple[str, ...]] = {
    "markdown": ("markdown",),
    "mermaid": ("mermaid",),
    "json": (
        "timeline", "slides", "table", "flashcards", "quiz", "json",
        # Produced on the server after validation (producers.py, ADR-033).
        "infographic", "comic", "video", "diagram", "analysis", "file_edit",
    ),
    "html": ("site",),
}  # fmt: skip
MAX_SITE_CHARS = 400_000
MAX_SCHEMA_CHARS = 20_000

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*\s*\n(.*?)\n?```", re.S)
_MERMAID_KEYWORDS = (
    "mindmap", "flowchart", "graph", "timeline", "sequenceDiagram", "classDiagram",
    "stateDiagram", "erDiagram", "gantt", "pie", "journey", "quadrantChart", "gitGraph",
)  # fmt: skip


def check_type_definition(
    output_format: str, renderer: str, json_schema: Optional[Dict[str, Any]]
) -> None:
    """Validate an artifact type's format, renderer and schema (400 on failure)."""
    if output_format not in OUTPUT_FORMATS:
        raise InvalidInputError(
            f"output_format must be one of: {', '.join(OUTPUT_FORMATS)}"
        )
    allowed = RENDERERS_BY_FORMAT[output_format]
    if renderer not in allowed:
        raise InvalidInputError(
            f"renderer '{renderer}' cannot draw {output_format} output; use one of: {', '.join(allowed)}"
        )
    if output_format != "json":
        if json_schema:
            raise InvalidInputError(
                "json_schema is only used with the json output format"
            )
        return
    if not isinstance(json_schema, dict) or not json_schema:
        raise InvalidInputError("A json artifact type needs a json_schema")
    if json_schema.get("type") != "object":
        raise InvalidInputError(
            'json_schema must describe an object at the top level ("type": "object")'
        )
    if len(json.dumps(json_schema)) > MAX_SCHEMA_CHARS:
        raise InvalidInputError("json_schema is too large")
    try:
        Draft202012Validator.check_schema(json_schema)
    except SchemaError as e:
        raise InvalidInputError(
            f"json_schema is not a valid JSON Schema: {e.message}"
        ) from e


def strip_fences(raw: str) -> str:
    match = _FENCE_RE.search(raw)
    return (match.group(1) if match else raw).strip()


def parse_json_output(raw: str) -> Tuple[Optional[Any], List[str]]:
    """Parse a model reply as JSON, tolerating code fences and stray prose."""
    text = strip_fences(raw)
    try:
        return json.loads(text), []
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            return json.loads(text[start : end + 1]), []
        except json.JSONDecodeError as e:
            return None, [f"The reply is not valid JSON ({e.msg} at character {e.pos})"]
    return None, ["The reply is not a JSON object"]


def schema_errors(data: Any, json_schema: Dict[str, Any], limit: int = 8) -> List[str]:
    validator = Draft202012Validator(json_schema)
    problems = []
    for error in sorted(
        validator.iter_errors(data), key=lambda e: list(e.absolute_path)
    ):
        where = "/".join(str(part) for part in error.absolute_path) or "(root)"
        problems.append(f"{where}: {error.message[:300]}")
        if len(problems) >= limit:
            break
    return problems


_PLACEHOLDER_RE = re.compile(r"^[\s.…<>_-]*$|^<[^<>]{0,40}>$|^(?:string|text)$", re.I)


def _string_leaves(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [leaf for item in value.values() for leaf in _string_leaves(item)]
    if isinstance(value, list):
        return [leaf for item in value for leaf in _string_leaves(item)]
    return []


def placeholder_errors(data: Any) -> List[str]:
    """A reply that fills the shape with "..." is valid JSON and says nothing.

    Models that copy the format instead of writing content pass a JSON Schema,
    so this is checked separately: it fails when most text values are empty or
    a placeholder (`...`, `<title>`, `string`).
    """
    leaves = _string_leaves(data)
    if not leaves:
        return []
    blank = sum(1 for leaf in leaves if _PLACEHOLDER_RE.match(leaf.strip()))
    if blank * 2 >= len(leaves):
        return [
            'The reply repeats the format\'s placeholders (such as "...") instead of '
            "content written from the sources"
        ]
    return []


def _table_errors(data: Dict[str, Any]) -> List[str]:
    columns = data.get("columns") or []
    return [
        f"rows/{index}: has {len(row)} cells but the table has {len(columns)} columns"
        for index, row in enumerate(data.get("rows") or [])
        if isinstance(row, list) and len(row) != len(columns)
    ][:5]


def _quiz_errors(data: Dict[str, Any]) -> List[str]:
    problems = []
    for index, question in enumerate(data.get("questions") or []):
        if not isinstance(question, dict):
            continue
        kind, answer = question.get("type"), str(question.get("answer", "")).strip()
        options = [str(option).strip() for option in question.get("options") or []]
        if kind == "multiple_choice":
            if len(set(options)) < 2:
                problems.append(
                    f"questions/{index}: a multiple_choice question needs at least two distinct options"
                )
            elif answer not in options:
                problems.append(
                    f"questions/{index}: answer must be exactly one of the options"
                )
        elif kind == "fill_blank" and "___" not in str(question.get("question", "")):
            problems.append(
                f"questions/{index}: a fill_blank question must mark the blank with ___"
            )
    return problems[:5]


#: Checks a JSON Schema cannot express, by renderer.
SEMANTIC_CHECKS: Dict[str, Callable[[Dict[str, Any]], List[str]]] = {
    "table": _table_errors,
    "quiz": _quiz_errors,
}


def validate_json_output(
    raw: str, json_schema: Dict[str, Any], renderer: str
) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    data, problems = parse_json_output(raw)
    if problems:
        return None, problems
    if not isinstance(data, dict):
        return None, ["The reply must be a JSON object"]
    problems = schema_errors(data, json_schema)
    if not problems:
        problems = placeholder_errors(data)
    if not problems and renderer in SEMANTIC_CHECKS:
        problems = SEMANTIC_CHECKS[renderer](data)
    return (data if not problems else None), problems


def sanitize_mindmap(source: str) -> str:
    """Make a model-written Mermaid mindmap parse: plain node text only.

    Mindmap nodes are indentation-sensitive and any bracket, parenthesis or
    brace starts a node shape, so a stray one breaks the whole diagram.
    """
    lines = [
        line.rstrip().expandtabs(4) for line in source.splitlines() if line.strip()
    ]
    cleaned = ["mindmap"]
    ancestors: List[int] = []
    for line in lines[1:]:
        indent = len(line) - len(line.lstrip(" "))
        text = re.sub(r"^[-*+]\s+", "", line.strip())
        shaped = re.fullmatch(
            r"(?:\w+)?\(\((.+)\)\)|(?:\w+)?\[(.+)\]|(?:\w+)?\((.+)\)", text
        )
        if shaped:
            text = next(group for group in shaped.groups() if group)
        text = re.sub(r"[()\[\]{}\"`]", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if len(cleaned) == 1:
            # Mermaid allows one root: everything else hangs off it.
            cleaned.append(f"  root(({text}))")
            ancestors = [-1]
            continue
        while len(ancestors) > 1 and ancestors[-1] >= indent:
            ancestors.pop()
        cleaned.append(f"{'  ' * (len(ancestors) + 1)}{text}")
        ancestors.append(indent)
    return "\n".join(cleaned)


def validate_mermaid_output(raw: str) -> Tuple[Optional[str], List[str]]:
    source = strip_fences(raw)
    first = source.split("\n", 1)[0].strip() if source else ""
    if not first or not first.startswith(_MERMAID_KEYWORDS):
        return None, [
            "The reply must start with a Mermaid diagram keyword such as 'mindmap'"
        ]
    if first.startswith("mindmap"):
        source = sanitize_mindmap(source)
        if len(source.splitlines()) < 3:
            return None, ["The mind map needs a root and at least one branch"]
    return source, []


_HTML_START_RE = re.compile(r"<(?:!doctype|html|head|body|main|div|section)\b", re.I)
_META_REFRESH_RE = re.compile(r"<meta[^>]*http-equiv\s*=\s*[\"']?refresh[^>]*>", re.I)
_BASE_RE = re.compile(r"<base\b[^>]*>", re.I)


def validate_html_output(raw: str) -> Tuple[Optional[str], List[str]]:
    """A single-file page: the security policy is added later (site.py)."""
    text = strip_fences(raw)
    start = _HTML_START_RE.search(text)
    if not start:
        return None, [
            "The reply must be an HTML document starting with <!DOCTYPE html>"
        ]
    text = text[start.start() :]
    end = text.lower().rfind("</html>")
    if end >= 0:
        text = text[: end + len("</html>")]
    if len(text) > MAX_SITE_CHARS:
        return None, [f"The page is longer than {MAX_SITE_CHARS} characters"]
    # A refresh or <base> could point the sandboxed frame at another site.
    text = _BASE_RE.sub("", _META_REFRESH_RE.sub("", text))
    return text, []
