"""Duplicate checks for sources: the normalization shared by the Add Source
dialog's "Duplicate source warning", watchers and source discovery.

The same link spelled two ways, or the same text with different whitespace,
normalizes to the same key here, wherever the comparison is made.
"""

import hashlib
import re
from typing import Optional, Set, Tuple
from urllib.parse import urlparse, urlunparse

from open_notebook.database.repository import ensure_record_id, repo_query

_PERCENT_ESCAPE_RE = re.compile(r"%([0-9A-Fa-f]{2})")

# RFC 3986 unreserved characters: the only percent-encodings safe to normalize.
_UNRESERVED_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)


def _decode_unreserved(text: str) -> str:
    """Percent-decode only unreserved characters.

    Decoding reserved characters (%2F, %3F, %23, ...) would conflate distinct
    resources, so those escapes are left intact (uppercased for stability).
    """

    def _repl(match: re.Match) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in _UNRESERVED_CHARS else match.group(0).upper()

    return _PERCENT_ESCAPE_RE.sub(_repl, text)


def normalize_source_url(url: str) -> str:
    """Normalize a link URL for duplicate comparison (Issue #257).

    Lowercases scheme/host, strips the default port (80 for http, 443 for
    https), trailing slashes, fragments, tracking query params (utm_*), and
    percent-encoding noise on unreserved characters so that
    trivially-different spellings of the same link still match. Never raises:
    unparsable input falls back to a lowercased strip so the duplicate probe
    stays fail-open.
    """
    raw = url.strip()
    try:
        parsed = urlparse(raw)
        scheme = (parsed.scheme or "http").lower()
        host = (parsed.hostname or "").lower()
        if not host:
            return raw.lower()
        try:
            port_number = parsed.port
        except ValueError:
            port_number = None
        is_default_port = (scheme == "http" and port_number == 80) or (
            scheme == "https" and port_number == 443
        )
        port = f":{port_number}" if port_number and not is_default_port else ""
        path = _decode_unreserved(parsed.path).rstrip("/") or ""
        query_parts = sorted(
            _decode_unreserved(p)
            for p in parsed.query.split("&")
            if p and not _decode_unreserved(p).lower().startswith("utm_")
        )
        return urlunparse(
            (scheme, f"{host}{port}", path, "", "&".join(query_parts), "")
        )
    except ValueError:
        # urlparse / .hostname reject malformed input (e.g. a bad IPv6 literal)
        return raw.lower()


def normalize_filename(name: Optional[str]) -> str:
    """Normalize a filename/title for weak duplicate matching."""
    return (name or "").strip().lower()


def content_hash(text: Optional[str]) -> Optional[str]:
    """SHA-256 of normalized extracted text; None when there is nothing to hash."""
    if not text or not text.strip():
        return None
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def normalize_url(url: str) -> str:
    """Normalize a link for comparison (see normalize_source_url)."""
    return normalize_source_url(url)


def normalize_title(title: Optional[str]) -> str:
    return normalize_filename(title)


async def notebook_source_keys(notebook_id: str) -> Tuple[Set[str], Set[str]]:
    """Normalized URLs and titles of the sources already in a notebook."""
    rows = await repo_query(
        "SELECT in.asset.url AS url, in.title AS title FROM reference "
        "WHERE out = $notebook",
        {"notebook": ensure_record_id(notebook_id)},
    )
    urls: Set[str] = set()
    titles: Set[str] = set()
    for row in rows:
        if row.get("url"):
            urls.add(normalize_url(str(row["url"])))
        title = normalize_title(row.get("title"))
        if title:
            titles.add(title)
    return urls, titles
