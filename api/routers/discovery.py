"""Source discovery: providers, settings, runs and adding chosen results."""

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from api import audit
from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    caller,
    get_principal,
    require_admin,
    require_notebook_role,
)
from open_notebook.discovery import service
from open_notebook.discovery.config import SECRET_SCOPE, search_config
from open_notebook.discovery.providers import DEFAULT_ENABLED_PROVIDERS, PROVIDERS
from open_notebook.discovery.settings import DiscoverySettings
from open_notebook.domain.notebook import Notebook
from open_notebook.domain.service_secret import secret_names, set_secret
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from open_notebook.observability.destinations import host_from_url
from open_notebook.utils.url_validation import validate_url

router = APIRouter()


class ProviderInfo(BaseModel):
    name: str
    label: str
    description: str
    requires_config: bool
    configured: bool
    enabled: bool
    kind: str = "academic"
    needs_key: bool = False
    has_key: bool = False
    option_fields: List[str] = []
    docs_url: Optional[str] = None


class DiscoverySettingsResponse(BaseModel):
    searxng_url: Optional[str] = None
    enabled_providers: List[str]
    provider_options: Dict[str, Dict[str, Any]] = {}
    web_providers: Optional[List[str]] = None
    keys_set: List[str] = Field(
        default_factory=list,
        description="Providers that have an API key stored (never the keys)",
    )


class DiscoverySettingsUpdate(BaseModel):
    searxng_url: Optional[str] = Field(None, max_length=500)
    enabled_providers: Optional[List[str]] = None
    provider_options: Optional[Dict[str, Dict[str, str]]] = None
    web_providers: Optional[List[str]] = None
    api_keys: Optional[Dict[str, Optional[str]]] = Field(
        None,
        description=(
            "Write-only. Provider name -> new API key; an empty value removes "
            "the stored key. Keys are encrypted and never returned."
        ),
    )


class DiscoveryRunCreate(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    providers: Optional[List[str]] = None
    suggest_queries: bool = Field(
        False,
        description=(
            "Let the chat model propose search queries from the question and "
            "the titles of the notebook's sources."
        ),
    )


class CandidateResponse(BaseModel):
    title: str
    url: str
    snippet: str = ""
    provider: str = ""
    date: Optional[str] = None
    authors: Optional[str] = None
    query: Optional[str] = None
    score: float = 0.0
    added_source_id: Optional[str] = None


class DiscoveryRunResponse(BaseModel):
    id: str
    notebook_id: str
    question: str
    providers: List[str]
    suggest_queries: bool
    status: str
    progress: Dict[str, Any] = {}
    queries: List[str] = []
    warnings: List[str] = []
    error: Optional[str] = None
    candidate_count: int = 0
    candidates: Optional[List[CandidateResponse]] = None
    report_status: Optional[str] = None
    report_error: Optional[str] = None
    report_note_id: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None


class AddCandidatesRequest(BaseModel):
    urls: List[str] = Field(..., min_length=1, max_length=60)
    write_report: bool = Field(
        False,
        description="Write a cited research report once the added sources are processed",
    )


class AddCandidatesResponse(BaseModel):
    added: List[Dict[str, str]]
    skipped: List[Dict[str, str]]
    report_command_id: Optional[str] = None


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _run_response(row: Dict[str, Any], with_candidates: bool) -> DiscoveryRunResponse:
    candidates = row.get("candidates")
    count = row.get("candidate_count")
    if count is None:
        count = len(candidates or [])
    return DiscoveryRunResponse(
        id=str(row["id"]),
        notebook_id=str(row["notebook"]),
        question=row["question"],
        providers=list(row.get("providers") or []),
        suggest_queries=bool(row.get("use_llm")),
        status=row.get("status") or "queued",
        progress=dict(row.get("progress") or {}),
        queries=list(row.get("queries") or []),
        warnings=list(row.get("warnings") or []),
        error=row.get("error"),
        candidate_count=count,
        candidates=[CandidateResponse(**c) for c in candidates or []]
        if with_candidates
        else None,
        report_status=row.get("report_status"),
        report_error=row.get("report_error"),
        report_note_id=str(row["report_note"]) if row.get("report_note") else None,
        created=_iso(row.get("created")),
        updated=_iso(row.get("updated")),
    )


async def _settings() -> Any:
    return await DiscoverySettings.get_instance()


async def _settings_response(settings: Any) -> DiscoverySettingsResponse:
    return DiscoverySettingsResponse(
        searxng_url=settings.searxng_url,
        enabled_providers=_enabled(settings),
        provider_options=dict(getattr(settings, "provider_options", None) or {}),
        web_providers=getattr(settings, "web_providers", None),
        keys_set=await secret_names(SECRET_SCOPE),
    )


def _enabled(settings: Any) -> List[str]:
    enabled = settings.enabled_providers
    if enabled is None:
        enabled = list(DEFAULT_ENABLED_PROVIDERS)
    return [name for name in enabled if name in PROVIDERS]


async def _submit(command_name: str, args: Dict[str, Any]) -> Optional[str]:
    from surreal_commands import submit_command

    import commands.living_commands  # noqa: F401  (registers the commands)

    command_id = await asyncio.to_thread(
        submit_command, "open_notebook", command_name, args
    )
    return str(command_id) if command_id else None


async def _notebook_for(principal: Any, notebook_id: str, needed: str) -> None:
    """The caller's role on the notebook, then that it exists."""
    await require_notebook_role(caller(principal), notebook_id, needed)
    await Notebook.get(notebook_id)


async def _run_for(principal: Any, run_id: str, needed: str) -> Dict[str, Any]:
    """The discovery run, once the caller has ``needed`` on its notebook."""
    principal = caller(principal)
    row = await service.get_run(run_id)
    notebook = row.get("notebook")
    if not notebook:
        if not (principal.sees_all_notebooks and principal.notebook_ids is None):
            raise NotFoundError("Discovery run not found")
        if needed != NB_VIEWER and not principal.can_write:
            raise PermissionDeniedError("This access key can only read.")
        return row
    try:
        await require_notebook_role(principal, str(notebook), needed)
    except NotFoundError:
        raise NotFoundError("Discovery run not found")
    return row


@router.get("/discovery/providers", response_model=List[ProviderInfo])
async def list_providers():
    settings = await _settings()
    config = await search_config()
    enabled = _enabled(settings)
    keys = config.get("api_keys") or {}
    return [
        ProviderInfo(
            name=provider.name,
            label=provider.label,
            description=provider.description,
            requires_config=provider.requires_config,
            configured=provider.is_configured(config),
            enabled=provider.name in enabled,
            kind=provider.kind,
            needs_key=provider.needs_key,
            has_key=bool(keys.get(provider.name)),
            option_fields=list(provider.option_fields),
            docs_url=provider.docs_url,
        )
        for provider in PROVIDERS.values()
    ]


@router.get("/discovery/settings", response_model=DiscoverySettingsResponse)
async def get_discovery_settings():
    return await _settings_response(await _settings())


async def _check_option_urls(options: Dict[str, Dict[str, str]]) -> None:
    for name, values in options.items():
        for field, value in values.items():
            if field in ("endpoint", "base_url") and value:
                try:
                    await validate_url(value, PROVIDERS[name].label)
                except ValueError as e:
                    raise InvalidInputError(str(e)) from e


@router.put("/discovery/settings", response_model=DiscoverySettingsResponse)
async def update_discovery_settings(
    body: DiscoverySettingsUpdate,
    request: Request,
    principal: Principal = Depends(require_admin),
):
    """Instance-wide search settings: admins only."""
    settings = await _settings()
    fields = body.model_fields_set
    if "searxng_url" in fields:
        url = (body.searxng_url or "").strip().rstrip("/") or None
        if url:
            try:
                await validate_url(url, "SearXNG")
            except ValueError as e:
                raise InvalidInputError(str(e)) from e
        settings.searxng_url = url
    if "enabled_providers" in fields and body.enabled_providers is not None:
        unknown = [name for name in body.enabled_providers if name not in PROVIDERS]
        if unknown:
            raise InvalidInputError(f"Unknown search provider: {', '.join(unknown)}")
        settings.enabled_providers = list(dict.fromkeys(body.enabled_providers))
    if "web_providers" in fields:
        names = body.web_providers
        if names is not None:
            bad = [n for n in names if n not in PROVIDERS or PROVIDERS[n].kind != "web"]
            if bad:
                raise InvalidInputError(f"Not a web search provider: {', '.join(bad)}")
            names = list(dict.fromkeys(names)) or None
        settings.web_providers = names
    if "provider_options" in fields and body.provider_options is not None:
        options: Dict[str, Dict[str, str]] = {}
        for name, values in body.provider_options.items():
            provider = PROVIDERS.get(name)
            if provider is None:
                raise InvalidInputError(f"Unknown search provider: {name}")
            allowed = set(provider.option_fields)
            unknown_fields = [f for f in values if f not in allowed]
            if unknown_fields:
                raise InvalidInputError(
                    f"{provider.label} has no option {', '.join(unknown_fields)}"
                )
            cleaned = {
                f: str(v).strip().rstrip("/")[:500]
                for f, v in values.items()
                if str(v or "").strip()
            }
            if cleaned:
                options[name] = cleaned
        await _check_option_urls(options)
        # A saved key must not follow a new address unless it is entered
        # again (ADR-027): changing an endpoint drops the stored key.
        old = dict(settings.provider_options or {})
        for name in set(old) | set(options):
            if any(
                (old.get(name) or {}).get(f) != (options.get(name) or {}).get(f)
                for f in ("endpoint", "base_url")
            ) and not (body.api_keys or {}).get(name):
                await set_secret(SECRET_SCOPE, name, None)
        settings.provider_options = options
    if body.api_keys:
        for name, value in body.api_keys.items():
            provider = PROVIDERS.get(name)
            if provider is None or not provider.needs_key:
                raise InvalidInputError(f"{name} does not take an API key")
            await set_secret(SECRET_SCOPE, name, (value or "").strip()[:500] or None)
    await settings.update()
    await audit.record(
        "settings.changed",
        request=request,
        principal=principal,
        target="discovery",
        detail={"fields": sorted(fields)},
    )
    return await _settings_response(settings)


@router.post("/notebooks/{notebook_id}/discovery", response_model=DiscoveryRunResponse)
async def start_discovery(
    notebook_id: str,
    body: DiscoveryRunCreate,
    principal: Principal = Depends(get_principal),
):
    """Start a search in the background. Nothing is added to the notebook."""
    await _notebook_for(principal, notebook_id, NB_EDITOR)
    settings = await _settings()
    config = await search_config()
    providers = body.providers if body.providers is not None else _enabled(settings)
    unknown = [name for name in providers if name not in PROVIDERS]
    if unknown:
        raise InvalidInputError(f"Unknown search provider: {', '.join(unknown)}")
    providers = [name for name in dict.fromkeys(providers)]
    if not providers:
        raise InvalidInputError("Choose at least one search provider")
    unconfigured = [
        PROVIDERS[name].label
        for name in providers
        if not PROVIDERS[name].is_configured(config)
    ]
    if unconfigured:
        raise InvalidInputError(
            f"{', '.join(unconfigured)} is not configured. Set it up in Settings."
        )
    if not body.question.strip():
        raise InvalidInputError("A topic or question is required")
    run = await service.create_run(
        notebook_id, body.question, providers, body.suggest_queries
    )
    try:
        command_id = await _submit("discover_sources", {"run_id": str(run["id"])})
    except Exception:
        await service.update_run(
            str(run["id"]), status="failed", error="The search could not be queued"
        )
        raise
    if command_id:
        from open_notebook.database.repository import ensure_record_id

        await service.update_run(str(run["id"]), command=ensure_record_id(command_id))
    return _run_response(run, with_candidates=True)


@router.get(
    "/notebooks/{notebook_id}/discovery", response_model=List[DiscoveryRunResponse]
)
async def list_discovery_runs(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    await _notebook_for(principal, notebook_id, NB_VIEWER)
    rows = await service.list_runs(notebook_id)
    return [_run_response(row, with_candidates=False) for row in rows]


@router.get("/discovery/runs/{run_id}", response_model=DiscoveryRunResponse)
async def get_discovery_run(run_id: str, principal: Principal = Depends(get_principal)):
    return _run_response(
        await _run_for(principal, run_id, NB_VIEWER), with_candidates=True
    )


@router.delete("/discovery/runs/{run_id}")
async def delete_discovery_run(
    run_id: str, principal: Principal = Depends(get_principal)
):
    await _run_for(principal, run_id, NB_EDITOR)
    await service.delete_run(run_id)
    return {"message": "Search deleted"}


@router.post("/discovery/runs/{run_id}/add", response_model=AddCandidatesResponse)
async def add_discovery_candidates(
    run_id: str,
    body: AddCandidatesRequest,
    principal: Principal = Depends(get_principal),
):
    """Add the results the user ticked as normal sources."""
    await _run_for(principal, run_id, NB_EDITOR)
    settings = await _settings()
    result = await service.add_candidates(
        run_id, body.urls, search_host=host_from_url(settings.searxng_url)
    )
    report_command_id = None
    if body.write_report and result["added"]:
        await service.update_run(run_id, report_status="queued", report_error=None)
        report_command_id = await _submit("research_report", {"run_id": run_id})
    return AddCandidatesResponse(
        added=result["added"],
        skipped=result["skipped"],
        report_command_id=report_command_id,
    )
