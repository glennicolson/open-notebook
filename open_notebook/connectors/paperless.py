"""Paperless-ngx: documents by tag, search query or id.

Paperless has already OCRed every document, so its text (the ``content``
field) is imported as it is: no file is downloaded and nothing is OCRed
again. The ``modified`` time is the version.
"""

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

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

PURPOSE = "Paperless-ngx"
_ID_RE = re.compile(r"^\d{1,12}$")


class PaperlessConnector(Connector):
    type = "paperless"
    label = "Paperless-ngx"
    docs_anchor = "paperless-ngx"
    config_fields = [
        FieldSpec(
            "base_url", "Paperless address", kind="url", required=True,
            help="e.g. http://paperless.local:8000",
        )
    ]  # fmt: skip
    secret_fields = [
        FieldSpec(
            "token", "API token", kind="password", required=True,
            help="Paperless profile > API auth token",
        )
    ]  # fmt: skip
    selection_fields = [
        FieldSpec("tag_ids", "Tags", kind="list"),
        FieldSpec("query", "Search query", help="Paperless full-text query"),
        FieldSpec("document_ids", "Documents", kind="list"),
    ]

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        clean = await super().validate_config(config)
        base = str(clean.get("base_url") or "").rstrip("/")
        try:
            await validate_url(base, PURPOSE)
        except ValueError as e:
            raise InvalidInputError(str(e)) from e
        clean["base_url"] = base
        return clean

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        for value in clean["tag_ids"] + clean["document_ids"]:
            if not _ID_RE.match(value):
                raise InvalidInputError(f"'{value}' is not a Paperless id")
        clean["query"] = str(clean.get("query") or "")[:500]
        if not (clean["tag_ids"] or clean["query"] or clean["document_ids"]):
            raise InvalidInputError("Pick tags, documents or a search query")
        return clean

    @property
    def base(self) -> str:
        return str(self.config.get("base_url") or "").rstrip("/")

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Token {self.secrets.get('token', '')}",
            "Accept": "application/json; version=5",
        }

    async def _get(self, url: str, **params: Any) -> Any:
        response = await api_get(
            url,
            PURPOSE,
            client=self.client,
            headers=self._headers(),
            params=params or None,
        )
        return response.json()

    async def test(self) -> str:
        data = await self._get(f"{self.base}/api/documents/", page_size=1)
        return f"{data.get('count', 0)} documents"

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        if parent == "documents" or query:
            params: Dict[str, Any] = {"page_size": 50, "ordering": "-modified"}
            if query:
                params["query"] = query[:200]
            data = await self._get(f"{self.base}/api/documents/", **params)
            return [
                RemoteEntry(
                    id=str(doc.get("id")),
                    title=str(doc.get("title") or doc.get("id")),
                    kind="document",
                    selectable_as="document_ids",
                    detail=str(doc.get("created_date") or doc.get("created") or ""),
                )
                for doc in data.get("results") or []
            ]
        data = await self._get(f"{self.base}/api/tags/", page_size=100)
        return [
            RemoteEntry(
                id=str(tag.get("id")),
                title=str(tag.get("name")),
                kind="tag",
                selectable_as="tag_ids",
                detail=f"{tag.get('document_count', 0)} documents",
            )
            for tag in data.get("results") or []
        ]

    async def _documents(self, **params: Any) -> List[Dict[str, Any]]:
        """Follow ``next`` links, but only on the configured server."""
        results: List[Dict[str, Any]] = []
        url: Optional[str] = f"{self.base}/api/documents/"
        query: Optional[Dict[str, Any]] = {
            "page_size": 100,
            "fields": "id,title,modified,created",
            **params,
        }
        base_host = urlparse(self.base).netloc
        while url and len(results) < MAX_ITEMS_PER_LISTING:
            data = await self._get(url, **(query or {}))
            results.extend(data.get("results") or [])
            following = data.get("next")
            if not following or urlparse(str(following)).netloc != base_host:
                break
            url, query = str(following), None
        return results

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        documents: Dict[str, Dict[str, Any]] = {}
        if selection.get("tag_ids"):
            for doc in await self._documents(
                tags__id__in=",".join(selection["tag_ids"])
            ):
                documents[str(doc.get("id"))] = doc
        if selection.get("query"):
            for doc in await self._documents(query=selection["query"]):
                documents[str(doc.get("id"))] = doc
        for doc_id in selection.get("document_ids") or []:
            documents[doc_id] = await self._get(f"{self.base}/api/documents/{doc_id}/")
        return [
            RemoteItem(
                external_id=doc_id,
                title=str(doc.get("title") or f"Document {doc_id}"),
                version=str(doc.get("modified") or ""),
            )
            for doc_id, doc in documents.items()
        ]

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        if not _ID_RE.match(item.external_id):
            raise InvalidInputError("Invalid document id")
        doc = await self._get(f"{self.base}/api/documents/{item.external_id}/")
        title = str(doc.get("title") or f"Document {item.external_id}")
        content = str(doc.get("content") or "").strip()
        if not content:
            raise InvalidInputError(f"Paperless has no text for '{title}'")
        return FetchedContent(
            title=title,
            text=truncate_text(f"# {title}\n\n{content}"),
            version=str(doc.get("modified") or ""),
        )

    async def item_version(self, external_id: str) -> Optional[str]:
        doc = await self._get(
            f"{self.base}/api/documents/{external_id}/", fields="id,modified"
        )
        return str(doc.get("modified") or "") or None
