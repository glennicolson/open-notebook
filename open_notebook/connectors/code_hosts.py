"""GitHub and GitLab: repository files by glob, the README, and issues.

Both use a personal access token with read access. A selection names one
repository (``owner/name`` on GitHub, ``group/project`` on GitLab), an
optional branch (default: the repository's default branch), glob patterns for
the files to import (default ``**/*.md``), and whether to add the README and
the issues.

Text files become text sources. Other matching files (PDF, DOCX...) are
downloaded into the uploads folder and processed like an upload. Files over
the size cap are skipped. Links in READMEs and issues are never fetched.
"""

import fnmatch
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
from open_notebook.connectors.http import api_get, download_into_uploads
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.url_validation import validate_url

MAX_FILE_BYTES = 20 * 1024 * 1024
TEXT_EXTENSIONS = {
    ".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc", ".org", ".py", ".js",
    ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".rb", ".php", ".c", ".h",
    ".cpp", ".hpp", ".cs", ".swift", ".kt", ".scala", ".sh", ".sql", ".yaml",
    ".yml", ".toml", ".json", ".ini", ".cfg", ".html", ".htm", ".css", ".tex",
    ".ipynb", ".csv",
}  # fmt: skip
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9_./-]{1,200}$")

CODE_SELECTION_FIELDS = [
    FieldSpec("repo", "Repository", required=True, help="owner/name"),
    FieldSpec("branch", "Branch", help="Empty: the default branch"),
    FieldSpec(
        "paths", "File patterns", kind="list", default=["**/*.md"],
        help="Glob patterns, e.g. docs/**/*.md",
    ),
    FieldSpec("include_readme", "Add the README", kind="bool", default=True),
    FieldSpec("include_issues", "Add issues", kind="bool", default=False),
    FieldSpec("max_issues", "Issues (most recent)", kind="number", default=50),
]  # fmt: skip


def glob_match(path: str, patterns: List[str]) -> bool:
    """``**`` matches any number of folders, including none."""
    for pattern in patterns:
        if fnmatch.fnmatch(path, pattern):
            return True
        if pattern.startswith("**/") and fnmatch.fnmatch(path, pattern[3:]):
            return True
        if "/**/" in pattern:
            collapsed = pattern.replace("/**/", "/")
            if fnmatch.fnmatch(path, collapsed):
                return True
    return False


def validate_code_selection(selection: Dict[str, Any]) -> Dict[str, Any]:
    repo = str(selection.get("repo") or "").strip().strip("/")
    if not _REPO_RE.match(repo) or ".." in repo:
        raise InvalidInputError("Repository must look like owner/name")
    branch = str(selection.get("branch") or "").strip()
    if branch and (not _BRANCH_RE.match(branch) or ".." in branch):
        raise InvalidInputError("Invalid branch name")
    selection = {**selection, "repo": repo, "branch": branch}
    if not selection.get("paths"):
        selection["paths"] = []
    max_issues = int(selection.get("max_issues") or 50)
    selection["max_issues"] = max(1, min(max_issues, 500))
    return selection


def _is_text(path: str) -> bool:
    suffix = PurePosixPath(path).suffix.lower()
    return suffix in TEXT_EXTENSIONS or PurePosixPath(path).name.lower() in (
        "readme",
        "license",
        "changelog",
    )


def _fence(path: str, text: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in (".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc", ".org"):
        return text
    return f"```{suffix.lstrip('.')}\n{text}\n```"


def _issue_markdown(title: str, number: Any, body: str, comments: List[str]) -> str:
    parts = [f"# #{number} {title}", body or ""]
    for index, comment in enumerate(comments, 1):
        parts.append(f"## Comment {index}\n\n{comment}")
    return "\n\n".join(parts)


class GitHubConnector(Connector):
    type = "github"
    label = "GitHub"
    docs_anchor = "github-and-gitlab"
    config_fields = [
        FieldSpec(
            "api_url", "API address", kind="url", default="https://api.github.com",
            help="Change only for GitHub Enterprise Server (https://HOST/api/v3)",
        )
    ]  # fmt: skip
    secret_fields = [
        FieldSpec(
            "token", "Personal access token", kind="password", required=True,
            help="Fine-grained token with read access to contents (and issues)",
        )
    ]  # fmt: skip
    selection_fields = CODE_SELECTION_FIELDS

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        clean = await super().validate_config(config)
        api_url = (clean.get("api_url") or "https://api.github.com").rstrip("/")
        try:
            await validate_url(api_url, "GitHub")
        except ValueError as e:
            raise InvalidInputError(str(e)) from e
        clean["api_url"] = api_url
        return clean

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        return validate_code_selection(super().validate_selection(selection))

    @property
    def api(self) -> str:
        return str(self.config.get("api_url") or "https://api.github.com").rstrip("/")

    def _headers(self, raw: bool = False) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.secrets.get('token', '')}",
            "Accept": "application/vnd.github.raw+json"
            if raw
            else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def _get(self, path: str, **kwargs: Any) -> Any:
        response = await api_get(
            f"{self.api}{path}",
            "GitHub",
            client=self.client,
            headers=self._headers(),
            **kwargs,
        )
        return response.json()

    async def test(self) -> str:
        return str((await self._get("/user")).get("login") or "GitHub")

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        repos = await self._get(
            "/user/repos", params={"per_page": 100, "sort": "updated"}
        )
        entries = [
            RemoteEntry(
                id=str(repo.get("full_name")),
                title=str(repo.get("full_name")),
                kind="repo",
                selectable_as="repo",
                detail=str(repo.get("description") or ""),
            )
            for repo in repos
        ]
        if query:
            entries = [e for e in entries if query.lower() in e.title.lower()]
        return entries

    async def _branch(self, selection: Dict[str, Any]) -> str:
        if selection.get("branch"):
            return str(selection["branch"])
        repo = await self._get(f"/repos/{selection['repo']}")
        return str(repo.get("default_branch") or "main")

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        repo = selection["repo"]
        branch = await self._branch(selection)
        items: List[RemoteItem] = []
        if selection.get("paths"):
            tree = await self._get(
                f"/repos/{repo}/git/trees/{quote(branch, safe='')}",
                params={"recursive": 1},
            )
            for entry in tree.get("tree") or []:
                path = str(entry.get("path") or "")
                if entry.get("type") != "blob" or not glob_match(
                    path, selection["paths"]
                ):
                    continue
                if int(entry.get("size") or 0) > MAX_FILE_BYTES:
                    continue
                items.append(
                    RemoteItem(
                        external_id=f"file:{branch}:{path}",
                        title=f"{repo}/{path}",
                        version=str(entry.get("sha") or ""),
                    )
                )
                if len(items) >= MAX_ITEMS_PER_LISTING:
                    break
        if selection.get("include_readme") and not any(
            PurePosixPath(i.external_id.split(":", 2)[-1]).stem.lower() == "readme"
            and "/" not in i.external_id.split(":", 2)[-1]
            for i in items
        ):
            readme = await api_get(
                f"{self.api}/repos/{repo}/readme",
                "GitHub",
                client=self.client,
                headers=self._headers(),
                allow_statuses=(404,),
            )
            if readme.status_code != 404:
                data = readme.json()
                items.append(
                    RemoteItem(
                        external_id=f"file:{branch}:{data.get('path') or 'README.md'}",
                        title=f"{repo} README",
                        version=str(data.get("sha") or ""),
                    )
                )
        if selection.get("include_issues"):
            issues = await self._get(
                f"/repos/{repo}/issues",
                params={
                    "state": "all",
                    "per_page": min(int(selection.get("max_issues") or 50), 100),
                    "sort": "updated",
                },
            )
            for issue in issues:
                if "pull_request" in issue:
                    continue
                items.append(
                    RemoteItem(
                        external_id=f"issue:{issue.get('number')}",
                        title=f"{repo}#{issue.get('number')} {issue.get('title') or ''}",
                        version=str(issue.get("updated_at") or ""),
                    )
                )
        for item in items:
            item.extra["repo"] = repo
        return items

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        repo = str(item.extra.get("repo") or self.selection.get("repo") or "")
        if not repo:
            raise InvalidInputError("The repository of this item is unknown")
        kind, _, rest = item.external_id.partition(":")
        if kind == "issue":
            number = int(rest)
            issue = await self._get(f"/repos/{repo}/issues/{number}")
            comments = await self._get(
                f"/repos/{repo}/issues/{number}/comments", params={"per_page": 100}
            )
            title = str(issue.get("title") or f"Issue {number}")
            return FetchedContent(
                title=f"{repo}#{number} {title}",
                text=truncate_text(
                    _issue_markdown(
                        title,
                        number,
                        str(issue.get("body") or ""),
                        [str(c.get("body") or "") for c in comments],
                    )
                ),
                version=str(issue.get("updated_at") or ""),
            )
        branch, _, path = rest.partition(":")
        url = f"{self.api}/repos/{repo}/contents/{quote(path)}"
        title = f"{repo}/{path}"
        if _is_text(path):
            response = await api_get(
                url,
                "GitHub",
                client=self.client,
                headers=self._headers(raw=True),
                params={"ref": branch},
                max_bytes=MAX_FILE_BYTES,
            )
            text = response.content.decode("utf-8", "replace")
            return FetchedContent(
                title=title,
                text=truncate_text(_fence(path, text)),
                version=item.version,
            )
        file_path = await download_into_uploads(
            f"{url}?ref={quote(branch)}",
            "GitHub",
            PurePosixPath(path).name,
            prefix="github",
            client=self.client,
            headers=self._headers(raw=True),
        )
        return FetchedContent(title=title, file_path=file_path, version=item.version)


class GitLabConnector(Connector):
    type = "gitlab"
    label = "GitLab"
    docs_anchor = "github-and-gitlab"
    config_fields = [
        FieldSpec(
            "base_url", "GitLab address", kind="url", default="https://gitlab.com",
            help="Your self-managed GitLab's address, or gitlab.com",
        )
    ]  # fmt: skip
    secret_fields = [
        FieldSpec(
            "token", "Personal access token", kind="password", required=True,
            help="Scope read_api (or read_repository + read_api)",
        )
    ]  # fmt: skip
    selection_fields = CODE_SELECTION_FIELDS

    @classmethod
    async def validate_config(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        clean = await super().validate_config(config)
        base = (clean.get("base_url") or "https://gitlab.com").rstrip("/")
        try:
            await validate_url(base, "GitLab")
        except ValueError as e:
            raise InvalidInputError(str(e)) from e
        clean["base_url"] = base
        return clean

    @classmethod
    def validate_selection(cls, selection: Dict[str, Any]) -> Dict[str, Any]:
        return validate_code_selection(super().validate_selection(selection))

    @property
    def api(self) -> str:
        return (
            str(self.config.get("base_url") or "https://gitlab.com").rstrip("/")
            + "/api/v4"
        )

    def _headers(self) -> Dict[str, str]:
        return {"PRIVATE-TOKEN": str(self.secrets.get("token", ""))}

    async def _get(self, path: str, **kwargs: Any) -> Any:
        response = await api_get(
            f"{self.api}{path}",
            "GitLab",
            client=self.client,
            headers=self._headers(),
            **kwargs,
        )
        return response.json()

    async def test(self) -> str:
        return str((await self._get("/user")).get("username") or "GitLab")

    async def browse(
        self, parent: Optional[str] = None, query: Optional[str] = None
    ) -> List[RemoteEntry]:
        params: Dict[str, Any] = {
            "membership": "true",
            "per_page": 100,
            "order_by": "last_activity_at",
        }
        if query:
            params["search"] = query[:100]
        projects = await self._get("/projects", params=params)
        return [
            RemoteEntry(
                id=str(project.get("path_with_namespace")),
                title=str(project.get("path_with_namespace")),
                kind="repo",
                selectable_as="repo",
                detail=str(project.get("description") or ""),
            )
            for project in projects
        ]

    async def list_items(self, selection: Dict[str, Any]) -> List[RemoteItem]:
        repo = selection["repo"]
        project = quote(repo, safe="")
        branch = selection.get("branch") or str(
            (await self._get(f"/projects/{project}")).get("default_branch") or "main"
        )
        items: List[RemoteItem] = []
        tree: List[Dict[str, Any]] = []
        page = 1
        while page <= 50 and len(tree) < MAX_ITEMS_PER_LISTING * 5:
            batch = await self._get(
                f"/projects/{project}/repository/tree",
                params={
                    "recursive": "true",
                    "per_page": 100,
                    "ref": branch,
                    "page": page,
                },
            )
            tree.extend(batch or [])
            if len(batch or []) < 100:
                break
            page += 1
        for entry in tree:
            path = str(entry.get("path") or "")
            if entry.get("type") != "blob":
                continue
            is_readme = "/" not in path and PurePosixPath(path).stem.lower() == "readme"
            wanted = glob_match(path, selection.get("paths") or []) or (
                is_readme and selection.get("include_readme")
            )
            if not wanted:
                continue
            items.append(
                RemoteItem(
                    external_id=f"file:{branch}:{path}",
                    title=f"{repo}/{path}",
                    version=str(entry.get("id") or ""),
                )
            )
            if len(items) >= MAX_ITEMS_PER_LISTING:
                break
        if selection.get("include_issues"):
            issues = await self._get(
                f"/projects/{project}/issues",
                params={
                    "per_page": min(int(selection.get("max_issues") or 50), 100),
                    "order_by": "updated_at",
                },
            )
            for issue in issues:
                items.append(
                    RemoteItem(
                        external_id=f"issue:{issue.get('iid')}",
                        title=f"{repo}#{issue.get('iid')} {issue.get('title') or ''}",
                        version=str(issue.get("updated_at") or ""),
                    )
                )
        for item in items:
            item.extra["repo"] = repo
        return items

    async def fetch(self, item: RemoteItem) -> FetchedContent:
        repo = str(item.extra.get("repo") or self.selection.get("repo") or "")
        if not repo:
            raise InvalidInputError("The repository of this item is unknown")
        project = quote(repo, safe="")
        kind, _, rest = item.external_id.partition(":")
        if kind == "issue":
            iid = int(rest)
            issue = await self._get(f"/projects/{project}/issues/{iid}")
            notes = await self._get(
                f"/projects/{project}/issues/{iid}/notes",
                params={"per_page": 100, "sort": "asc"},
            )
            title = str(issue.get("title") or f"Issue {iid}")
            return FetchedContent(
                title=f"{repo}#{iid} {title}",
                text=truncate_text(
                    _issue_markdown(
                        title,
                        iid,
                        str(issue.get("description") or ""),
                        [
                            str(n.get("body") or "")
                            for n in notes
                            if not n.get("system")
                        ],
                    )
                ),
                version=str(issue.get("updated_at") or ""),
            )
        branch, _, path = rest.partition(":")
        url = (
            f"{self.api}/projects/{project}/repository/files/{quote(path, safe='')}/raw"
        )
        title = f"{repo}/{path}"
        if _is_text(path):
            response = await api_get(
                url,
                "GitLab",
                client=self.client,
                headers=self._headers(),
                params={"ref": branch},
                max_bytes=MAX_FILE_BYTES,
            )
            text = response.content.decode("utf-8", "replace")
            return FetchedContent(
                title=title,
                text=truncate_text(_fence(path, text)),
                version=item.version,
            )
        file_path = await download_into_uploads(
            f"{url}?ref={quote(branch, safe='')}",
            "GitLab",
            PurePosixPath(path).name,
            prefix="gitlab",
            client=self.client,
            headers=self._headers(),
        )
        return FetchedContent(title=title, file_path=file_path, version=item.version)
