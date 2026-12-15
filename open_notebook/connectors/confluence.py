"""Confluence Cloud and Data Center/Server: spaces and pages.

Cloud signs in with an Atlassian account email and an API token (basic
auth); Data Center/Server with a personal access token (bearer). Pages are
read in their storage format (XHTML) and turned into Markdown. Attachments
and links inside pages are not fetched.
"""

import base64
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
from open_notebook.connectors.http import api_get
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.url_validation import validate_url

PURPOSE = "Confluence"
_SPACE_RE = re.compile(r"^~?[A-Za-z0-9_-]{1,255}$")
_ID_RE = re.compile(r"^\d{1,20}$")


def storage_to_markdown(storage: str) -> str:
    from markdownify import markdownify

    # Confluence macros (ac:*, ri:*) carry no readable text of their own
    # except their bodies; drop the tags and keep the text.
    cleaned = re.sub(r"</?(ac|ri):[^>]*>", "", storage or "")
    markdown = markdownify(cleaned, heading_style="ATX", strip=["img"])
    return re.sub(r"\n{3,}", "\n\n", markdown).strip()


class ConfluenceConnector(Connector):
    type = "confluence"
    label = "Confluence"
    docs_anchor = "confluence"
    config_fields = [
        FieldSpec(
            "base_url", "Confluence address", kind="url", required=True,
            help="Cloud: https://YOUR-SITE.atlassian.net/wiki · Server: its address",
        ),
        FieldSpec(
            "deployment", "Deployment", kind="select", options=["cloud", "server"],
            default="cloud",
        ),
    ]  # fmt: skip
    secret_fields = [
        FieldSpec("email", "Account email (Cloud)", help="Leave empty for Server"),
        FieldSpec(
            "token", "API token / personal access token", kind="password", required=True
        ),
    ]
    selection_fields = [
        FieldSpec("space_keys", "Spaces", kind="list", help="Space keys"),
        FieldSpec("page_ids", "Pages", kind="list", help="Page ids"),
        FieldSpec("include_children", "Include child pages", kind="bool", default=True),
    ]

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        clean = await super().validate_config(config)
        base = str(clean.get("base_url") or "").rstrip("/")
        try:
            await validate_url(base, PURPOSE)
        except ValueError as e:
            raise InvalidInputError(str(e)) from e
        if clean.get("deployment") not in ("cloud", "server"):
            clean["deployment"] = "cloud"
        clean["base_url"] = base
        return clean

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        for key in clean["space_keys"]:
            if not _SPACE_RE.match(key):
                raise InvalidInputError(f"'{key}' is not a space key")
        for page_id in clean["page_ids"]:
            if not _ID_RE.match(page_id):
                raise InvalidInputError(f"'{page_id}' is not a page id")
        if not clean["space_keys"] and not clean["page_ids"]:
            raise InvalidInputError("Pick at least one space or page")
        return clean

    def _headers(self) -> Dict[str, str]:
        token = str(self.secrets.get("token") or "")
        email = str(self.secrets.get("email") or "")
        if self.config.get("deployment") == "cloud" and email:
            raw = base64.b64encode(f"{email}:{token}".encode()).decode()
            return {"Authorization": f"Basic {raw}", "Accept": "application/json"}
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    async def _get(self, path: str, **params: Any) -> Any:
        response = await api_get(
            f"{str(self.config['base_url']).rstrip('/')}/rest/api{path}",
            PURPOSE,
            client=self.client,
            headers=self._headers(),
            params=params or None,
        )
        return response.json()

    async def test(self) -> str:
        user = await self._get("/user/current")
        return str(user.get("displayName") or user.get("username") or "Confluence")

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        if not parent:
            data = await self._get("/space", limit=100)
            return [
                RemoteEntry(
                    id=str(space.get("key")),
                    title=str(space.get("name") or space.get("key")),
                    kind="space",
                    has_children=True,
                    selectable_as="space_keys",
                )
                for space in data.get("results") or []
            ]
        if not _SPACE_RE.match(parent):
            raise InvalidInputError("Invalid space key")
        data = await self._get("/content", spaceKey=parent, type="page", limit=100)
        return [
            RemoteEntry(
                id=str(page.get("id")),
                title=str(page.get("title")),
                kind="page",
                selectable_as="page_ids",
            )
            for page in data.get("results") or []
        ]

    def _item(self, page: Dict[str, Any]) -> RemoteItem:
        return RemoteItem(
            external_id=str(page.get("id")),
            title=str(page.get("title") or "Untitled"),
            version=str((page.get("version") or {}).get("number") or ""),
        )

    async def _paged(self, path: str, **params: Any) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        start = 0
        while len(results) < MAX_ITEMS_PER_LISTING:
            data = await self._get(path, start=start, limit=100, **params)
            batch = data.get("results") or []
            results.extend(batch)
            if len(batch) < 100:
                break
            start += 100
        return results

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        items: Dict[str, RemoteItem] = {}
        for key in selection.get("space_keys") or []:
            for page in await self._paged(
                "/content", spaceKey=key, type="page", expand="version"
            ):
                items[str(page.get("id"))] = self._item(page)
        pending = list(selection.get("page_ids") or [])
        while pending and len(items) < MAX_ITEMS_PER_LISTING:
            page_id = pending.pop(0)
            page = await self._get(f"/content/{page_id}", expand="version")
            items[page_id] = self._item(page)
            if selection.get("include_children"):
                for child in await self._paged(
                    f"/content/{page_id}/child/page", expand="version"
                ):
                    child_id = str(child.get("id"))
                    if child_id not in items and _ID_RE.match(child_id):
                        pending.append(child_id)
        return list(items.values())

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        if not _ID_RE.match(item.external_id):
            raise InvalidInputError("Invalid page id")
        page = await self._get(
            f"/content/{item.external_id}", expand="body.storage,version"
        )
        title = str(page.get("title") or "Untitled")
        storage = ((page.get("body") or {}).get("storage") or {}).get("value") or ""
        text = f"# {title}\n\n{storage_to_markdown(storage)}"
        return FetchedContent(
            title=title,
            text=truncate_text(text),
            version=str((page.get("version") or {}).get("number") or ""),
        )

    async def item_version(self, external_id: str) -> Optional[str]:
        page = await self._get(f"/content/{external_id}", expand="version")
        return str((page.get("version") or {}).get("number") or "") or None
