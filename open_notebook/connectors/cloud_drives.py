"""Google Drive, Dropbox and OneDrive, through OAuth with the owner's own app.

All three work the same way: pick folders (and/or single files); every file
inside (recursively, if asked) becomes a source. Google Docs, Sheets and
Slides are exported to text (Markdown, CSV and plain text); other files are
downloaded into the uploads folder and processed like an upload. Each file's
version (Drive ``version``, Dropbox ``rev``, OneDrive ``eTag``) is what the
auto-sync compares to find changed files.
"""

import json
import re
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from open_notebook.connectors.base import (
    MAX_ITEMS_PER_LISTING,
    Connector,
    FetchedContent,
    FieldSpec,
    RemoteEntry,
    RemoteItem,
    truncate_text,
)
from open_notebook.connectors.http import (
    api_get,
    api_post,
    download_into_uploads,
    download_public,
    upload_destination,
)
from open_notebook.connectors.oauth import OAuthConnectorMixin, OAuthProvider
from open_notebook.exceptions import ExternalServiceError, InvalidInputError

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_FOLDER_DEPTH = 8
OAUTH_SECRET_FIELDS = [
    FieldSpec("client_id", "OAuth client ID", required=True),
    FieldSpec("client_secret", "OAuth client secret", kind="password", required=True),
]
DRIVE_SELECTION_FIELDS = [
    FieldSpec("folder_ids", "Folders", kind="list"),
    FieldSpec("file_ids", "Files", kind="list"),
    FieldSpec("recursive", "Include subfolders", kind="bool", default=True),
]
# Documents the source pipeline can read; other files are skipped.
SUPPORTED_SUFFIXES = {
    ".pdf", ".txt", ".md", ".markdown", ".html", ".htm", ".docx", ".doc",
    ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".ods", ".odp", ".epub", ".csv",
    ".rtf", ".png", ".jpg", ".jpeg", ".webp", ".heic", ".gif", ".tif",
    ".tiff", ".mobi", ".azw3", ".mp3", ".m4a", ".wav", ".mp4", ".mov",
}  # fmt: skip


def _supported(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() in SUPPORTED_SUFFIXES


# --- Google Drive -------------------------------------------------------------

DRIVE_API = "https://www.googleapis.com/drive/v3"
GOOGLE_PROVIDER = OAuthProvider(
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",
    scopes="https://www.googleapis.com/auth/drive.readonly",
    extra_authorize_params={"access_type": "offline", "prompt": "consent"},
)
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
FOLDER_MIME = "application/vnd.google-apps.folder"
EXPORTS = {
    "application/vnd.google-apps.document": ("text/markdown", "text/plain"),
    "application/vnd.google-apps.spreadsheet": ("text/csv",),
    "application/vnd.google-apps.presentation": ("text/plain",),
}
_FILE_FIELDS = "id,name,mimeType,modifiedTime,version,size,trashed"


def drive_id(value: str) -> str:
    """Accept a Drive id or a Drive/Docs link."""
    text = (value or "").strip()
    match = re.search(r"/(?:folders|d)/([A-Za-z0-9_-]+)", text) or re.search(
        r"[?&]id=([A-Za-z0-9_-]+)", text
    )
    candidate = match.group(1) if match else text
    if not _DRIVE_ID_RE.match(candidate):
        raise InvalidInputError(f"'{value}' is not a Google Drive id or link")
    return candidate


class GoogleDriveConnector(Connector, OAuthConnectorMixin):
    type = "google_drive"
    label = "Google Drive"
    auth = "oauth"
    docs_anchor = "google-drive"
    secret_fields = OAUTH_SECRET_FIELDS
    selection_fields = DRIVE_SELECTION_FIELDS

    def oauth_provider(self) -> OAuthProvider:
        return GOOGLE_PROVIDER

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        clean["folder_ids"] = [drive_id(v) for v in clean["folder_ids"]]
        clean["file_ids"] = [drive_id(v) for v in clean["file_ids"]]
        if not clean["folder_ids"] and not clean["file_ids"]:
            raise InvalidInputError("Pick at least one folder or file")
        return clean

    async def _get(self, path: str, **params: Any) -> Any:
        response = await api_get(
            f"{DRIVE_API}{path}",
            "Google Drive",
            client=self.client,
            headers=await self.bearer_headers(),
            params=params or None,
        )
        return response.json()

    async def test(self) -> str:
        about = await self._get("/about", fields="user")
        user = about.get("user") or {}
        return str(
            user.get("emailAddress") or user.get("displayName") or "Google Drive"
        )

    async def _children(self, folder_id: str) -> List[Dict[str, Any]]:
        files: List[Dict[str, Any]] = []
        token: Optional[str] = None
        while len(files) < MAX_ITEMS_PER_LISTING:
            params: Dict[str, Any] = {
                "q": f"'{drive_id(folder_id) if folder_id != 'root' else 'root'}' in parents and trashed = false",
                "fields": f"nextPageToken,files({_FILE_FIELDS})",
                "pageSize": 200,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if token:
                params["pageToken"] = token
            data = await self._get("/files", **params)
            files.extend(data.get("files") or [])
            token = data.get("nextPageToken")
            if not token:
                break
        return files

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        children = await self._children(parent or "root")
        entries = []
        for f in children:
            is_folder = f.get("mimeType") == FOLDER_MIME
            if (
                not is_folder
                and f.get("mimeType") not in EXPORTS
                and not _supported(str(f.get("name")))
            ):
                continue
            entries.append(
                RemoteEntry(
                    id=str(f.get("id")),
                    title=str(f.get("name")),
                    kind="folder" if is_folder else "file",
                    has_children=is_folder,
                    selectable_as="folder_ids" if is_folder else "file_ids",
                    detail=str(f.get("modifiedTime") or ""),
                )
            )
        if query:
            entries = [e for e in entries if query.lower() in e.title.lower()]
        return entries

    def _item(self, f: Dict[str, Any]) -> RemoteItem:
        return RemoteItem(
            external_id=str(f.get("id")),
            title=str(f.get("name") or "Untitled"),
            version=str(f.get("version") or f.get("modifiedTime") or ""),
            extra={"mime": f.get("mimeType"), "name": f.get("name")},
        )

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        items: Dict[str, RemoteItem] = {}
        pending = [(folder, 0) for folder in selection.get("folder_ids") or []]
        while pending and len(items) < MAX_ITEMS_PER_LISTING:
            folder, depth = pending.pop(0)
            for f in await self._children(folder):
                if f.get("mimeType") == FOLDER_MIME:
                    if selection.get("recursive") and depth < MAX_FOLDER_DEPTH:
                        pending.append((str(f.get("id")), depth + 1))
                elif f.get("mimeType") in EXPORTS or _supported(str(f.get("name"))):
                    items[str(f.get("id"))] = self._item(f)
        for file_id in selection.get("file_ids") or []:
            f = await self._get(
                f"/files/{file_id}", fields=_FILE_FIELDS, supportsAllDrives="true"
            )
            if not f.get("trashed"):
                items[file_id] = self._item(f)
        return list(items.values())

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        file_id = drive_id(item.external_id)
        meta = await self._get(
            f"/files/{file_id}", fields=_FILE_FIELDS, supportsAllDrives="true"
        )
        name = str(meta.get("name") or "Untitled")
        mime = str(meta.get("mimeType") or "")
        version = str(meta.get("version") or meta.get("modifiedTime") or "")
        if mime in EXPORTS:
            last_error: Optional[Exception] = None
            for export_type in EXPORTS[mime]:
                try:
                    response = await api_get(
                        f"{DRIVE_API}/files/{file_id}/export",
                        "Google Drive",
                        client=self.client,
                        headers=await self.bearer_headers(),
                        params={"mimeType": export_type},
                        max_bytes=MAX_FILE_BYTES,
                    )
                except ExternalServiceError as e:
                    last_error = e
                    continue
                text = response.content.decode("utf-8", "replace")
                if export_type == "text/csv":
                    text = f"# {name}\n\n```csv\n{text}\n```"
                return FetchedContent(
                    title=name, text=truncate_text(text), version=version
                )
            raise last_error or ExternalServiceError("Google Drive export failed")
        if int(meta.get("size") or 0) > MAX_FILE_BYTES:
            raise InvalidInputError(f"'{name}' is larger than the import limit")
        file_path = await download_into_uploads(
            f"{DRIVE_API}/files/{file_id}?alt=media&supportsAllDrives=true",
            "Google Drive",
            name,
            prefix="gdrive",
            client=self.client,
            headers=await self.bearer_headers(),
        )
        return FetchedContent(title=name, file_path=file_path, version=version)

    async def item_version(self, external_id: str) -> Optional[str]:
        meta = await self._get(
            f"/files/{drive_id(external_id)}",
            fields="version,modifiedTime,trashed",
            supportsAllDrives="true",
        )
        if meta.get("trashed"):
            return None
        return str(meta.get("version") or meta.get("modifiedTime") or "") or None


# --- Dropbox ------------------------------------------------------------------

DROPBOX_API = "https://api.dropboxapi.com/2"
DROPBOX_CONTENT = "https://content.dropboxapi.com/2"
DROPBOX_PROVIDER = OAuthProvider(
    authorize_url="https://www.dropbox.com/oauth2/authorize",
    token_url="https://api.dropboxapi.com/oauth2/token",
    scopes="account_info.read files.metadata.read files.content.read",
    extra_authorize_params={"token_access_type": "offline"},
)


def dropbox_path(value: str) -> str:
    text = (value or "").strip()
    if text.startswith("id:"):
        return text
    if not text.startswith("/") or "\x00" in text or "/../" in f"{text}/":
        raise InvalidInputError(f"'{value}' is not a Dropbox path (/Folder/...)")
    return text.rstrip("/") or ""


class DropboxConnector(Connector, OAuthConnectorMixin):
    type = "dropbox"
    label = "Dropbox"
    auth = "oauth"
    docs_anchor = "dropbox"
    secret_fields = [
        FieldSpec("client_id", "App key", required=True),
        FieldSpec("client_secret", "App secret", kind="password", required=True),
    ]
    selection_fields = [
        FieldSpec(
            "paths", "Folders or files", kind="list", help="/Folder or /Folder/file.pdf"
        ),
        FieldSpec("recursive", "Include subfolders", kind="bool", default=True),
    ]

    def oauth_provider(self) -> OAuthProvider:
        return DROPBOX_PROVIDER

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        clean["paths"] = [dropbox_path(v) for v in clean["paths"]]
        if not clean["paths"]:
            raise InvalidInputError("Pick at least one folder or file")
        return clean

    async def _post(self, path: str, body: Any) -> Any:
        response = await api_post(
            f"{DROPBOX_API}{path}",
            "Dropbox",
            client=self.client,
            headers=await self.bearer_headers(),
            json=body,
        )
        return response.json()

    async def test(self) -> str:
        account = await self._post("/users/get_current_account", None)
        return str(account.get("email") or "Dropbox")

    async def _list(self, path: str, recursive: bool) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        data = await self._post(
            "/files/list_folder",
            {"path": path, "recursive": recursive, "limit": 2000},
        )
        entries.extend(data.get("entries") or [])
        while data.get("has_more") and len(entries) < MAX_ITEMS_PER_LISTING:
            data = await self._post(
                "/files/list_folder/continue", {"cursor": data["cursor"]}
            )
            entries.extend(data.get("entries") or [])
        return entries

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        entries = await self._list(dropbox_path(parent) if parent else "", False)
        result = []
        for entry in entries:
            is_folder = entry.get(".tag") == "folder"
            if not is_folder and not _supported(str(entry.get("name"))):
                continue
            result.append(
                RemoteEntry(
                    id=str(entry.get("path_display") or entry.get("path_lower")),
                    title=str(entry.get("name")),
                    kind="folder" if is_folder else "file",
                    has_children=is_folder,
                    selectable_as="paths",
                )
            )
        return result

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        items: Dict[str, RemoteItem] = {}
        for path in selection.get("paths") or []:
            meta = await self._post("/files/get_metadata", {"path": path})
            if meta.get(".tag") == "file":
                entries = [meta]
            else:
                entries = await self._list(path, bool(selection.get("recursive")))
            for entry in entries:
                if entry.get(".tag") != "file" or not _supported(
                    str(entry.get("name"))
                ):
                    continue
                if int(entry.get("size") or 0) > MAX_FILE_BYTES:
                    continue
                items[str(entry.get("id"))] = RemoteItem(
                    external_id=str(entry.get("id")),
                    title=str(entry.get("name")),
                    version=str(entry.get("rev") or entry.get("content_hash") or ""),
                )
        return list(items.values())

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        meta = await self._post("/files/get_metadata", {"path": item.external_id})
        name = str(meta.get("name") or "file")
        destination = upload_destination("dropbox", name)
        response = await api_post(
            f"{DROPBOX_CONTENT}/files/download",
            "Dropbox",
            client=self.client,
            headers={
                **(await self.bearer_headers()),
                "Dropbox-API-Arg": json.dumps({"path": item.external_id}),
                "Content-Type": "text/plain",
            },
            content=b"",
            max_bytes=MAX_FILE_BYTES,
        )
        destination.write_bytes(response.content)
        return FetchedContent(
            title=name,
            file_path=str(destination),
            version=str(meta.get("rev") or ""),
        )

    async def item_version(self, external_id: str) -> Optional[str]:
        meta = await self._post("/files/get_metadata", {"path": external_id})
        return str(meta.get("rev") or "") or None


# --- OneDrive -----------------------------------------------------------------

GRAPH_API = "https://graph.microsoft.com/v1.0"
_GRAPH_ID_RE = re.compile(r"^[A-Za-z0-9!._-]{1,200}$")


def graph_id(value: str) -> str:
    text = (value or "").strip()
    if not _GRAPH_ID_RE.match(text):
        raise InvalidInputError(f"'{value}' is not a OneDrive item id")
    return text


class OneDriveConnector(Connector, OAuthConnectorMixin):
    type = "onedrive"
    label = "OneDrive"
    auth = "oauth"
    docs_anchor = "onedrive"
    config_fields = [
        FieldSpec(
            "tenant", "Tenant", default="common",
            help="'common' for personal and work accounts, or your tenant id",
        )
    ]  # fmt: skip
    secret_fields = [
        FieldSpec("client_id", "Application (client) ID", required=True),
        FieldSpec("client_secret", "Client secret", kind="password", required=True),
    ]
    selection_fields = DRIVE_SELECTION_FIELDS

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        clean = await super().validate_config(config)
        tenant = str(clean.get("tenant") or "common")
        if not re.match(r"^[A-Za-z0-9.-]{1,100}$", tenant):
            raise InvalidInputError("Invalid tenant")
        clean["tenant"] = tenant
        return clean

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        clean = super().validate_selection(selection)
        clean["folder_ids"] = [graph_id(v) for v in clean["folder_ids"]]
        clean["file_ids"] = [graph_id(v) for v in clean["file_ids"]]
        if not clean["folder_ids"] and not clean["file_ids"]:
            raise InvalidInputError("Pick at least one folder or file")
        return clean

    def oauth_provider(self) -> OAuthProvider:
        tenant = quote(str(self.config.get("tenant") or "common"), safe="")
        base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        return OAuthProvider(
            authorize_url=f"{base}/authorize",
            token_url=f"{base}/token",
            scopes="offline_access User.Read Files.Read",
        )

    async def _get(self, path: str, **params: Any) -> Any:
        response = await api_get(
            f"{GRAPH_API}{path}",
            "OneDrive",
            client=self.client,
            headers=await self.bearer_headers(),
            params=params or None,
        )
        return response.json()

    async def test(self) -> str:
        me = await self._get("/me")
        return str(me.get("userPrincipalName") or me.get("displayName") or "OneDrive")

    async def _children(self, item_id: Optional[str]) -> List[Dict[str, Any]]:
        path = (
            f"/me/drive/items/{graph_id(item_id)}/children"
            if item_id
            else "/me/drive/root/children"
        )
        data = await self._get(path, **{"$top": 200})
        children = list(data.get("value") or [])
        # @odata.nextLink is followed only on the Graph host.
        following = data.get("@odata.nextLink")
        while (
            following
            and str(following).startswith(GRAPH_API)
            and len(children) < MAX_ITEMS_PER_LISTING
        ):
            response = await api_get(
                str(following),
                "OneDrive",
                client=self.client,
                headers=await self.bearer_headers(),
            )
            data = response.json()
            children.extend(data.get("value") or [])
            following = data.get("@odata.nextLink")
        return children

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        entries = []
        for child in await self._children(parent):
            is_folder = "folder" in child
            if not is_folder and not _supported(str(child.get("name"))):
                continue
            entries.append(
                RemoteEntry(
                    id=str(child.get("id")),
                    title=str(child.get("name")),
                    kind="folder" if is_folder else "file",
                    has_children=is_folder,
                    selectable_as="folder_ids" if is_folder else "file_ids",
                )
            )
        return entries

    def _item(self, child: Dict[str, Any]) -> RemoteItem:
        return RemoteItem(
            external_id=str(child.get("id")),
            title=str(child.get("name") or "Untitled"),
            version=str(child.get("eTag") or child.get("lastModifiedDateTime") or ""),
        )

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        items: Dict[str, RemoteItem] = {}
        pending = [(folder, 0) for folder in selection.get("folder_ids") or []]
        while pending and len(items) < MAX_ITEMS_PER_LISTING:
            folder, depth = pending.pop(0)
            for child in await self._children(folder):
                if "folder" in child:
                    if selection.get("recursive") and depth < MAX_FOLDER_DEPTH:
                        pending.append((str(child.get("id")), depth + 1))
                elif (
                    _supported(str(child.get("name")))
                    and int(child.get("size") or 0) <= MAX_FILE_BYTES
                ):
                    items[str(child.get("id"))] = self._item(child)
        for file_id in selection.get("file_ids") or []:
            items[file_id] = self._item(await self._get(f"/me/drive/items/{file_id}"))
        return list(items.values())

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        meta = await self._get(f"/me/drive/items/{graph_id(item.external_id)}")
        name = str(meta.get("name") or "file")
        download_url = meta.get("@microsoft.graph.downloadUrl")
        if download_url:
            # A pre-authenticated link chosen by Microsoft: public only, and
            # no bearer token is sent with it.
            file_path = await download_public(
                str(download_url),
                "OneDrive",
                name,
                prefix="onedrive",
                client=self.client,
            )
        else:
            file_path = await download_into_uploads(
                f"{GRAPH_API}/me/drive/items/{graph_id(item.external_id)}/content",
                "OneDrive",
                name,
                prefix="onedrive",
                client=self.client,
                headers=await self.bearer_headers(),
            )
        return FetchedContent(
            title=name,
            file_path=file_path,
            version=str(meta.get("eTag") or meta.get("lastModifiedDateTime") or ""),
        )

    async def item_version(self, external_id: str) -> Optional[str]:
        meta = await self._get(f"/me/drive/items/{graph_id(external_id)}")
        return str(meta.get("eTag") or "") or None
