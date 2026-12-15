"""Notion: pages and databases through an internal integration token.

Setup: create an internal integration at notion.so/my-integrations, copy its
token, and share the pages or databases to import with the integration
("Connections" in the page menu). Pages are exported to Markdown from their
blocks (nested blocks up to a depth limit); database rows become one source
each, with their properties listed at the top.

Links, embeds, bookmarks and files inside pages are kept as text: they are
never fetched.
"""

import re
from typing import Any, Dict, List, Optional

from open_notebook.connectors.base import (
    MAX_ITEMS_PER_LISTING,
    Connector,
    FetchedContent,
    FieldSpec,
    RemoteEntry,
    RemoteItem,
    truncate_text,
)
from open_notebook.connectors.http import api_get, api_post
from open_notebook.exceptions import InvalidInputError

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
PURPOSE = "Notion"
MAX_BLOCK_DEPTH = 4
MAX_BLOCKS = 5000
_ID_RE = re.compile(
    r"([0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12})"
)


def notion_id(value: str) -> str:
    """Accept a page/database id or a Notion URL; return the dashed id."""
    match = _ID_RE.search(value or "")
    if not match:
        raise InvalidInputError(f"'{value}' is not a Notion page or database id")
    raw = match.group(1).replace("-", "").lower()
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"


def rich_text(parts: List[Dict[str, Any]]) -> str:
    out = []
    for part in parts or []:
        text = str(part.get("plain_text") or "")
        annotations = part.get("annotations") or {}
        if annotations.get("code"):
            text = f"`{text}`"
        if annotations.get("bold"):
            text = f"**{text}**"
        if annotations.get("italic"):
            text = f"*{text}*"
        href = part.get("href")
        if href and str(href).startswith(("http://", "https://")):
            text = f"[{text}]({href})"
        out.append(text)
    return "".join(out)


def _title_of(record: Dict[str, Any]) -> str:
    if record.get("object") == "database":
        return rich_text(record.get("title") or []) or "Untitled database"
    for prop in (record.get("properties") or {}).values():
        if prop.get("type") == "title":
            return rich_text(prop.get("title") or []) or "Untitled"
    return "Untitled"


def property_text(prop: Dict[str, Any]) -> str:
    kind = prop.get("type")
    value = prop.get(kind) if kind else None
    if value is None:
        return ""
    if kind in ("title", "rich_text"):
        return rich_text(value)
    if kind in ("select", "status"):
        return str((value or {}).get("name") or "")
    if kind == "multi_select":
        return ", ".join(str(option.get("name")) for option in value)
    if kind == "date":
        start, end = value.get("start"), value.get("end")
        return f"{start} – {end}" if end else str(start or "")
    if kind in ("number", "checkbox", "url", "email", "phone_number"):
        return str(value)
    if kind in ("created_time", "last_edited_time"):
        return str(value)
    if kind == "people":
        return ", ".join(str(person.get("name") or "") for person in value)
    return ""


def block_to_markdown(block: Dict[str, Any], indent: str = "") -> str:
    kind = block.get("type") or ""
    data = block.get(kind) or {}
    text = rich_text(data.get("rich_text") or [])
    if kind == "paragraph":
        return f"{indent}{text}"
    if kind in ("heading_1", "heading_2", "heading_3"):
        return f"{'#' * int(kind[-1])} {text}"
    if kind == "bulleted_list_item":
        return f"{indent}- {text}"
    if kind == "numbered_list_item":
        return f"{indent}1. {text}"
    if kind == "to_do":
        return f"{indent}- [{'x' if data.get('checked') else ' '}] {text}"
    if kind == "toggle":
        return f"{indent}- {text}"
    if kind == "quote":
        return f"{indent}> {text}"
    if kind == "callout":
        return f"{indent}> {text}"
    if kind == "code":
        return f"```{data.get('language') or ''}\n{text}\n```"
    if kind == "equation":
        return f"$$ {data.get('expression') or ''} $$"
    if kind == "divider":
        return "---"
    if kind == "child_page":
        return f"{indent}- (page) {data.get('title') or ''}"
    if kind == "child_database":
        return f"{indent}- (database) {data.get('title') or ''}"
    if kind in ("bookmark", "embed", "link_preview", "video", "pdf", "file", "image"):
        url = data.get("url") or (data.get("external") or {}).get("url") or ""
        caption = rich_text(data.get("caption") or [])
        label = caption or kind
        return f"{indent}[{label}]({url})" if url.startswith("http") else ""
    if kind == "table_row":
        cells = [rich_text(cell) for cell in data.get("cells") or []]
        return f"| {' | '.join(cells)} |"
    return text and f"{indent}{text}"


class NotionConnector(Connector):
    type = "notion"
    label = "Notion"
    auth = "token"
    docs_anchor = "notion"
    secret_fields = [
        FieldSpec(
            "token",
            "Integration token",
            kind="password",
            required=True,
            help="From notion.so/my-integrations (starts with ntn_ or secret_)",
        )
    ]
    selection_fields = [
        FieldSpec("page_ids", "Pages", kind="list", help="Page ids or links"),
        FieldSpec(
            "database_ids", "Databases", kind="list", help="Database ids or links"
        ),
        FieldSpec("include_children", "Include child pages", kind="bool", default=True),
    ]

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.secrets.get('token', '')}",
            "Notion-Version": VERSION,
        }

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        clean["page_ids"] = [notion_id(value) for value in clean["page_ids"]]
        clean["database_ids"] = [notion_id(value) for value in clean["database_ids"]]
        if not clean["page_ids"] and not clean["database_ids"]:
            raise InvalidInputError("Pick at least one page or database")
        return clean

    async def test(self) -> str:
        response = await api_get(
            f"{API}/users/me", PURPOSE, client=self.client, headers=self._headers()
        )
        data = response.json()
        return str(
            data.get("name")
            or (data.get("bot") or {}).get("owner", {}).get("type")
            or "Notion"
        )

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        body: Dict[str, Any] = {"page_size": 50}
        if query:
            body["query"] = query[:200]
        response = await api_post(
            f"{API}/search",
            PURPOSE,
            client=self.client,
            headers=self._headers(),
            json=body,
        )
        entries = []
        for record in response.json().get("results") or []:
            is_db = record.get("object") == "database"
            entries.append(
                RemoteEntry(
                    id=str(record.get("id")),
                    title=_title_of(record),
                    kind="database" if is_db else "page",
                    selectable_as="database_ids" if is_db else "page_ids",
                    detail=str(record.get("last_edited_time") or ""),
                )
            )
        return entries

    async def _children(self, block_id: str) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        while True:
            params: Dict[str, Any] = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            response = await api_get(
                f"{API}/blocks/{block_id}/children",
                PURPOSE,
                client=self.client,
                headers=self._headers(),
                params=params,
            )
            data = response.json()
            results.extend(data.get("results") or [])
            if not data.get("has_more") or len(results) >= MAX_BLOCKS:
                return results
            cursor = data.get("next_cursor")

    async def _page(self, page_id: str) -> Dict[str, Any]:
        response = await api_get(
            f"{API}/pages/{page_id}",
            PURPOSE,
            client=self.client,
            headers=self._headers(),
        )
        return response.json()

    async def _query_database(self, database_id: str) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        while len(rows) < MAX_ITEMS_PER_LISTING:
            body: Dict[str, Any] = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            response = await api_post(
                f"{API}/databases/{database_id}/query",
                PURPOSE,
                client=self.client,
                headers=self._headers(),
                json=body,
            )
            data = response.json()
            rows.extend(data.get("results") or [])
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
        return rows

    def _item(self, record: Dict[str, Any]) -> RemoteItem:
        return RemoteItem(
            external_id=str(record.get("id")),
            title=_title_of(record),
            version=str(record.get("last_edited_time") or ""),
            web_url=record.get("url"),
        )

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        items: Dict[str, RemoteItem] = {}
        pending = list(selection.get("page_ids") or [])
        while pending and len(items) < MAX_ITEMS_PER_LISTING:
            page_id = pending.pop(0)
            if page_id in items:
                continue
            record = await self._page(page_id)
            if record.get("archived") or record.get("in_trash"):
                continue
            items[page_id] = self._item(record)
            if selection.get("include_children"):
                for block in await self._children(page_id):
                    if block.get("type") == "child_page":
                        pending.append(str(block.get("id")))
        for database_id in selection.get("database_ids") or []:
            for row in await self._query_database(database_id):
                if not row.get("archived"):
                    items[str(row.get("id"))] = self._item(row)
        return list(items.values())

    async def _render_blocks(
        self, block_id: str, depth: int, budget: List[int]
    ) -> List[str]:
        lines: List[str] = []
        for block in await self._children(block_id):
            budget[0] -= 1
            if budget[0] <= 0:
                break
            line = block_to_markdown(block, "  " * depth)
            if line:
                lines.append(line)
            if (
                block.get("has_children")
                and block.get("type") not in ("child_page", "child_database")
                and depth < MAX_BLOCK_DEPTH
            ):
                lines.extend(
                    await self._render_blocks(str(block["id"]), depth + 1, budget)
                )
        return lines

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        record = await self._page(item.external_id)
        title = _title_of(record)
        header: List[str] = [f"# {title}"]
        properties = record.get("properties") or {}
        if (record.get("parent") or {}).get("type") == "database_id":
            for name, prop in properties.items():
                if prop.get("type") == "title":
                    continue
                value = property_text(prop)
                if value:
                    header.append(f"- **{name}**: {value}")
        body = await self._render_blocks(item.external_id, 0, [MAX_BLOCKS])
        text = "\n\n".join(["\n".join(header)] + body)
        return FetchedContent(
            title=title,
            text=truncate_text(text),
            version=str(record.get("last_edited_time") or ""),
        )

    async def item_version(self, external_id: str) -> Optional[str]:
        record = await self._page(external_id)
        return str(record.get("last_edited_time") or "") or None
