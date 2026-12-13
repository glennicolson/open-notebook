"""Zotero libraries and collections (Zotero Web API v3).

Sync is incremental by library version, the way the API is designed to be
used: ``?since=<version>&format=versions`` lists every top-level item changed
after the version the watcher stored, the watcher takes the oldest changes
first (up to its cap), and stores the version it has fully caught up to.

For each item the watcher prefers the attached PDF (downloaded into the
uploads folder and processed like an uploaded file). When there is no stored
attachment it falls back to the item's URL, then to its DOI.

The API key is sent only to the Zotero API host; the file download redirects
to Zotero's storage host and ``safe_get`` drops the key on that hop.
"""

import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from open_notebook.config import UPLOADS_FOLDER
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.safe_http import download_to_file, safe_get
from open_notebook.watchers.types import Collected, SeenChecker, WatchItem

ZOTERO_API_URL = "https://api.zotero.org"
_LIBRARY_ID_RE = re.compile(r"^\d{1,12}$")
_KEY_RE = re.compile(r"^[A-Z0-9]{8}$")
# Child and non-document item types never become sources on their own.
_SKIPPED_TYPES = {"note", "annotation"}
_PDF = "application/pdf"
_KEYS_PER_REQUEST = 50
PURPOSE = "Zotero"


def validate_zotero_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Return a normalized Zotero config or raise InvalidInputError."""
    library_type = str(config.get("library_type") or "user").strip().lower()
    if library_type not in ("user", "group"):
        raise InvalidInputError("Zotero library type must be 'user' or 'group'")
    library_id = str(config.get("library_id") or "").strip()
    if not _LIBRARY_ID_RE.match(library_id):
        raise InvalidInputError("Zotero library ID must be a number")
    collection = str(config.get("collection_key") or "").strip().upper()
    if collection and not _KEY_RE.match(collection):
        raise InvalidInputError(
            "Zotero collection key must be 8 letters and digits (it is the last "
            "part of the collection's URL)"
        )
    return {
        "library_type": library_type,
        "library_id": library_id,
        "collection_key": collection or None,
    }


def _library_url(config: Dict[str, Any]) -> str:
    prefix = "users" if config["library_type"] == "user" else "groups"
    return f"{ZOTERO_API_URL}/{prefix}/{config['library_id']}"


def _headers(api_key: str) -> Dict[str, str]:
    return {"Zotero-API-Key": api_key, "Zotero-API-Version": "3"}


def _pick_attachment(children: List[Dict[str, Any]]) -> Optional[str]:
    """Key of the first stored PDF attachment among an item's children."""
    for child in children:
        data = child.get("data") or {}
        if (
            data.get("itemType") == "attachment"
            and data.get("contentType") == _PDF
            and data.get("linkMode") in ("imported_file", "imported_url")
        ):
            return str(child.get("key") or data.get("key") or "") or None
    return None


def _item_url(data: Dict[str, Any]) -> Optional[str]:
    url = str(data.get("url") or "").strip()
    if url.startswith(("http://", "https://")):
        return url
    doi = str(data.get("DOI") or "").strip()
    if doi:
        doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi, flags=re.I)
        return f"https://doi.org/{doi}"
    return None


async def collect_zotero(
    config: Dict[str, Any],
    state: Dict[str, Any],
    max_items: int,
    seen: SeenChecker,
    client: Optional[httpx.AsyncClient] = None,
    api_key: str = "",
) -> Collected:
    config = validate_zotero_config(config)
    if not api_key:
        raise InvalidInputError(
            "The Zotero API key is missing. Edit the feed to set it."
        )
    base = _library_url(config)
    headers = _headers(api_key)
    items_path = (
        f"{base}/collections/{config['collection_key']}/items/top"
        if config["collection_key"]
        else f"{base}/items/top"
    )
    since = int(state.get("version") or 0)

    # 1. Which top-level items changed since the stored version?
    response = await safe_get(
        items_path,
        PURPOSE,
        client=client,
        headers=headers,
        params={"since": since, "format": "versions"},
    )
    library_version = int(response.headers.get("Last-Modified-Version") or since)
    versions: Dict[str, int] = {
        str(key): int(version) for key, version in (response.json() or {}).items()
    }
    if not versions:
        return Collected(state={**state, "version": library_version})

    # 2. Oldest changes first; drop what was already handled (an item that was
    #    only edited since is not added twice).
    ordered = sorted(versions, key=lambda key: (versions[key], key))
    already = await seen(ordered)
    pending = [key for key in ordered if key not in already]
    selected = pending[:max_items]
    leftover = pending[max_items:]
    # Caught up only when nothing is left over; otherwise stop just before the
    # oldest item that still has to be fetched.
    new_version = (
        min(versions[key] for key in leftover) - 1 if leftover else library_version
    )
    new_state = {**state, "version": max(since, new_version)}
    if not selected:
        return Collected(state=new_state)

    # 3. Load the selected items' metadata.
    records: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(selected), _KEYS_PER_REQUEST):
        batch = selected[start : start + _KEYS_PER_REQUEST]
        page = await safe_get(
            f"{base}/items",
            PURPOSE,
            client=client,
            headers=headers,
            params={"itemKey": ",".join(batch), "format": "json"},
        )
        for record in page.json() or []:
            records[str(record.get("key"))] = record

    items: List[WatchItem] = []
    mark_seen: List[WatchItem] = []
    for key in selected:
        record = records.get(key)
        data = (record or {}).get("data") or {}
        item_type = data.get("itemType")
        title = str(data.get("title") or data.get("filename") or "").strip() or None
        if record is None or item_type in _SKIPPED_TYPES:
            mark_seen.append(WatchItem(external_id=key, title=title))
            continue
        item = WatchItem(external_id=key, title=title, url=_item_url(data))
        item.fetch = _make_fetcher(base, headers, record, client)
        items.append(item)
    return Collected(items=items, mark_seen=mark_seen, state=new_state)


def _make_fetcher(
    base: str,
    headers: Dict[str, str],
    record: Dict[str, Any],
    client: Optional[httpx.AsyncClient],
):
    """Build the coroutine that downloads an item's PDF into uploads.

    Returns None from the coroutine when the item has no stored PDF (linked
    file, WebDAV storage, snapshot only): the caller then uses the item URL.
    """

    async def fetch() -> Optional[str]:
        data = record.get("data") or {}
        key = str(record.get("key"))
        attachment_key: Optional[str] = None
        if data.get("itemType") == "attachment":
            if data.get("contentType") == _PDF and data.get("linkMode") in (
                "imported_file",
                "imported_url",
            ):
                attachment_key = key
        else:
            best = ((record.get("links") or {}).get("attachment")) or {}
            href = str(best.get("href") or "")
            if best.get("attachmentType") == _PDF and href:
                attachment_key = href.rstrip("/").rsplit("/", 1)[-1]
            else:
                children = await safe_get(
                    f"{base}/items/{key}/children",
                    PURPOSE,
                    client=client,
                    headers=headers,
                    params={"format": "json"},
                )
                attachment_key = _pick_attachment(children.json() or [])
        if not attachment_key or not _KEY_RE.match(attachment_key):
            return None

        destination = (
            Path(UPLOADS_FOLDER) / f"zotero-{attachment_key}-{uuid.uuid4().hex[:8]}.pdf"
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        content_type = await download_to_file(
            f"{base}/items/{attachment_key}/file",
            destination,
            PURPOSE,
            client=client,
            headers=headers,
        )
        if content_type is None:
            return None  # 404: the file is not in Zotero storage
        return str(destination)

    return fetch
