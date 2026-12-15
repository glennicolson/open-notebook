"""Pasted rich content: clipboard HTML or Markdown to clean Markdown.

Headings, lists, tables, emphasis, code and links are kept. Scripts, styles,
forms, embedded frames and images are dropped, and links keep only http(s)
and mailto targets, so a pasted page cannot carry ``javascript:`` URLs into a
note or a rendered source.
"""

import re
from typing import Optional, Tuple

from open_notebook.exceptions import InvalidInputError

MAX_PASTE_CHARS = 2_000_000
_DROP_BLOCKS_RE = re.compile(
    r"<(script|style|noscript|template|iframe|object|embed|svg|form|head)\b[^>]*>"
    r".*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_COMMENT_RE = re.compile(r"<!--.*?-->", flags=re.DOTALL)
_SAFE_LINK_RE = re.compile(r"^(https?:|mailto:|#)", flags=re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)(\s+\"[^\"]*\")?\)")


def _strip_unsafe_links(markdown: str) -> str:
    def replace(match: "re.Match[str]") -> str:
        text, target = match.group(1), match.group(2)
        if _SAFE_LINK_RE.match(target):
            return match.group(0)
        return text

    return _MD_LINK_RE.sub(replace, markdown)


def _first_heading(markdown: str) -> Optional[str]:
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            if title:
                return title[:200]
    return None


def html_to_markdown(html: str) -> str:
    from markdownify import markdownify

    cleaned = _COMMENT_RE.sub("", _DROP_BLOCKS_RE.sub("", html))
    markdown = markdownify(
        cleaned,
        heading_style="ATX",
        bullets="-",
        strip=["img", "picture", "video", "audio", "source", "button", "input"],
    )
    markdown = _strip_unsafe_links(markdown)
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    return re.sub(r"\n{3,}", "\n\n", markdown).strip()


def pasted_content_to_markdown(
    *, html: Optional[str] = None, markdown: Optional[str] = None
) -> Tuple[str, Optional[str]]:
    """Return (markdown, title guessed from the first heading)."""
    raw = html if html and html.strip() else markdown
    if not raw or not raw.strip():
        raise InvalidInputError("Nothing was pasted")
    if len(raw) > MAX_PASTE_CHARS:
        raise InvalidInputError("The pasted content is too large")
    text = (
        html_to_markdown(raw)
        if html and html.strip()
        else _strip_unsafe_links(raw.strip())
    )
    if not text:
        raise InvalidInputError("The pasted content has no text")
    return text, _first_heading(text)
