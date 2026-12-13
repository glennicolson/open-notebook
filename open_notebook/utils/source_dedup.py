"""Duplicate checks for sources added by watchers and source discovery.

Uses the same normalization as the "Duplicate source warning" in the Add
Source dialog, so the same link spelled two ways is recognized here too.
"""

from typing import Optional, Set, Tuple

from open_notebook.database.repository import ensure_record_id, repo_query


def normalize_url(url: str) -> str:
    """Normalize a link for comparison (see normalize_source_url)."""
    # Imported lazily: the function lives in the sources router, which pulls in
    # the whole API layer and must not be loaded just by importing this module.
    from api.routers.sources import normalize_source_url

    return normalize_source_url(url)


def normalize_title(title: Optional[str]) -> str:
    from api.routers.sources import normalize_filename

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
