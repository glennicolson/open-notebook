# Load environment variables
from dotenv import load_dotenv

load_dotenv()

# Keep the internal SurrealDB websocket out of any configured HTTP proxy
# (issue #1160). Must run after load_dotenv() (so a proxy set in .env is
# already visible) and before the DB is touched.
from open_notebook.utils.proxy import ensure_internal_no_proxy

ensure_internal_no_proxy()

# The job queue (surreal-commands) must use the same namespace and database
# as Open Notebook, defaults included (#1466).
from open_notebook.database.repository import apply_database_defaults

apply_database_defaults()

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Route

from api.auth import PasswordAuthMiddleware
from api.cors import (
    LOCALHOST_ORIGIN_REGEX,
    SameHostCORSMiddleware,
    is_allowed_by_default_policy,
)
from api.local_preset import start_local_preset

# Apps and integrations outside the web UI (ADR-041)
from api.mcp_server import MCPEndpoint
from api.metrics import install_metrics
from api.middleware import MaxBodySizeMiddleware, get_max_upload_size_bytes
from api.routers import access_keys as access_keys_router
from api.routers import agents as agents_router
from api.routers import (
    artifacts,
    auth,
    capabilities,
    chat,
    citations,
    config,
    credentials,
    discovery,
    embedding,
    embedding_rebuild,
    episode_profiles,
    insights,
    languages,
    living,
    models,
    notebooks,
    notes,
    podcast_feeds,
    podcasts,
    privacy,
    providers,
    search,
    settings,
    source_chat,
    sources,
    speaker_profiles,
    study,
    transformations,
    usage,
)
from api.routers import audit as audit_router
from api.routers import backup as backup_router
from api.routers import bundles as bundles_router
from api.routers import chat_export as chat_export_router
from api.routers import chat_routing as chat_routing_router
from api.routers import chat_settings as chat_settings_router
from api.routers import clients as clients_router
from api.routers import coediting as coediting_router
from api.routers import commands as commands_router
from api.routers import comments as comments_router
from api.routers import connectors as connectors_router
from api.routers import gallery as gallery_router
from api.routers import health as health_router
from api.routers import ingestion as ingestion_router
from api.routers import integrations as integrations_router
from api.routers import knowledge_graph as knowledge_graph_router
from api.routers import library_chat as library_chat_router
from api.routers import mcp_servers as mcp_servers_router
from api.routers import memory as memory_router
from api.routers import notifications as notifications_router
from api.routers import oidc as oidc_router
from api.routers import organization as organization_router
from api.routers import outputs as outputs_router
from api.routers import portability as portability_router
from api.routers import research as research_router
from api.routers import shared as shared_router
from api.routers import shared_items as shared_items_router
from api.routers import sharing as sharing_router
from api.routers import source_media as source_media_router
from api.routers import telegram as telegram_router
from api.routers import usage_analytics as usage_analytics_router
from api.routers import users as users_router
from api.routers import voice as voice_router
from api.routers import widgets as widgets_router
from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.exceptions import (
    AuthenticationError,
    ConfigurationError,
    ConflictError,
    ExternalServiceError,
    InvalidInputError,
    NetworkError,
    NotFoundError,
    OpenNotebookError,
    PermissionDeniedError,
    RateLimitError,
    UnsupportedTypeException,
)
from open_notebook.utils.encryption import DEFAULT_ENCRYPTION_KEY, get_secret_from_env


def _parse_cors_origins(raw: str) -> list[str]:
    """Parse CORS_ORIGINS env value into a list of origins."""
    value = raw.strip()
    if value == "*":
        return ["*"]
    return [origin.strip() for origin in value.split(",") if origin.strip()]


def _uses_same_host_cors(cors_origins_raw: str | None, password_set: bool) -> bool:
    """Whether the default CORS policy is limited to localhost and same-host origins.

    Without a password the API has no authentication, so the default wildcard
    would let any web page the user visits call it through their browser and
    read the answers. In that case, and only while CORS_ORIGINS is unset (or
    blank), the default admits browser origins on this machine and origins on
    the same host the browser used to reach the API, which is where the UI
    lives. An explicit CORS_ORIGINS (including "*") is the operator's choice
    and is kept.
    """
    return not (cors_origins_raw or "").strip() and not password_set


# Parsed once at module load; CORS_ORIGINS and OPEN_NOTEBOOK_PASSWORD changes
# require a restart. A blank CORS_ORIGINS counts as unset.
_cors_origins_raw = (os.getenv("CORS_ORIGINS") or "").strip() or None
CORS_SAME_HOST_ONLY = _uses_same_host_cors(
    _cors_origins_raw, bool(get_secret_from_env("OPEN_NOTEBOOK_PASSWORD"))
)
CORS_ALLOWED_ORIGINS = (
    [] if CORS_SAME_HOST_ONLY else _parse_cors_origins(_cors_origins_raw or "*")
)
CORS_ALLOWED_ORIGIN_REGEX = LOCALHOST_ORIGIN_REGEX if CORS_SAME_HOST_ONLY else None
CORS_IS_DEFAULT_WILDCARD = _cors_origins_raw is None and not CORS_SAME_HOST_ONLY
# Keyed on the parsed list, not on whether the env var was set: an operator
# who explicitly sets CORS_ORIGINS=* must get the same wildcard treatment as
# the default, or credentials would combine with a wildcard origin - the
# exact reflect-any-Origin behavior this flag exists to prevent. The
# same-host default doesn't grant credentials either: the frontend never
# sends credentialed requests, so there is nothing to allow.
CORS_ALLOW_CREDENTIALS = "*" not in CORS_ALLOWED_ORIGINS and not CORS_SAME_HOST_ONLY

# Parsed once at module load; OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB changes require a restart.
MAX_UPLOAD_SIZE_BYTES = get_max_upload_size_bytes()

DATABASE_STARTUP_RETRY_ATTEMPTS = 12
DATABASE_STARTUP_RETRY_INITIAL_DELAY_SECONDS = 1
DATABASE_STARTUP_RETRY_MAX_DELAY_SECONDS = 5
# Per-probe ceiling so a hung connection cannot exceed the retry budget or
# block startup indefinitely. A probe that exceeds this is treated as a
# transient failure and retried like any other unreachable-database attempt.
DATABASE_STARTUP_RETRY_PROBE_TIMEOUT_SECONDS = 5


# Response headers a page on another origin may read. The web UI is one: it
# is served on its own port and calls the API directly. Without this the
# browser hides Retry-After from it, and the login page cannot say how long a
# lockout lasts (it showed a fixed 30 seconds whatever the server answered).
CORS_EXPOSE_HEADERS = ["Retry-After"]


def _cors_headers(request: Request) -> dict[str, str]:
    """
    Build CORS headers for error responses.

    Mirrors Starlette CORSMiddleware behavior: reflects the request Origin
    when the origin is allowed (or when wildcard is configured, since
    browsers reject `Access-Control-Allow-Origin: *` combined with
    credentials). Omits `Access-Control-Allow-Origin` for disallowed
    origins so the browser blocks the error body from leaking cross-origin.
    Only claims Access-Control-Allow-Credentials when the real CORSMiddleware
    would (see its allow_credentials comment above) - otherwise error
    responses would grant credentialed access the success path doesn't.
    """
    origin = request.headers.get("origin")
    headers: dict[str, str] = {
        "Access-Control-Allow-Methods": "*",
        "Access-Control-Allow-Headers": "*",
        "Access-Control-Expose-Headers": ", ".join(CORS_EXPOSE_HEADERS),
    }
    if CORS_ALLOW_CREDENTIALS:
        headers["Access-Control-Allow-Credentials"] = "true"

    if origin and (
        "*" in CORS_ALLOWED_ORIGINS
        or origin in CORS_ALLOWED_ORIGINS
        or (
            CORS_SAME_HOST_ONLY
            and is_allowed_by_default_policy(origin, request.headers.get("host"))
        )
    ):
        headers["Access-Control-Allow-Origin"] = origin
        headers["Vary"] = "Origin"

    return headers


# Import commands to register them in the API process
try:
    logger.info("Commands imported in API process")
except Exception as e:
    logger.error(f"Failed to import commands in API process: {e}")


async def _wait_for_database(migration_manager: AsyncMigrationManager) -> None:
    """
    Wait for SurrealDB to accept connections before running migrations.

    Docker Compose can start the API before the database name is resolvable. Keep
    migration errors fail-fast by only retrying this lightweight readiness probe.
    """
    attempts = max(1, DATABASE_STARTUP_RETRY_ATTEMPTS)
    delay = DATABASE_STARTUP_RETRY_INITIAL_DELAY_SECONDS

    for attempt in range(1, attempts + 1):
        try:
            await asyncio.wait_for(
                migration_manager.ping(),
                timeout=DATABASE_STARTUP_RETRY_PROBE_TIMEOUT_SECONDS,
            )
            if attempt > 1:
                logger.info(f"Database became reachable on attempt {attempt}")
            return
        except Exception as e:
            if attempt == attempts:
                logger.error(
                    f"Database did not become reachable after {attempts} attempts"
                )
                raise

            logger.warning(
                "Database is not reachable yet "
                f"(attempt {attempt}/{attempts}): {str(e)}. "
                f"Retrying in {delay:g} seconds..."
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, DATABASE_STARTUP_RETRY_MAX_DELAY_SECONDS)


async def _run_database_migrations() -> None:
    """Run startup database migrations after SurrealDB is reachable."""
    migration_manager = AsyncMigrationManager()
    await _wait_for_database(migration_manager)

    current_version = await migration_manager.get_current_version()
    logger.info(f"Current database version: {current_version}")

    if await migration_manager.needs_migration():
        logger.warning("Database migrations are pending. Running migrations...")
        await migration_manager.run_migration_up()
        new_version = await migration_manager.get_current_version()
        logger.success(
            f"Migrations completed successfully. Database is now at version {new_version}"
        )
    else:
        logger.info("Database is already at the latest version. No migrations needed.")


async def _report_login_state() -> None:
    """Say at startup whether a login protects the instance, and from where."""
    from api import auth_login

    try:
        config = await auth_login.get_login_config(fresh=True)
        stored = await auth_login.load_stored_login()
    except Exception as e:
        logger.error(f"Could not read the login configuration: {e}")
        return

    if config.source == auth_login.SOURCE_DATABASE:
        logger.info("Login required (stored in the database as a hash).")
        auth_login.clear_setup_code()
        return
    if config.source == auth_login.SOURCE_ENVIRONMENT:
        logger.info(
            "Login required (OPEN_NOTEBOOK_PASSWORD). The password is kept in "
            "plain text in the configuration; to store only a hash, remove it "
            "and create the login in Settings or with "
            "`uv run python scripts/login.py set`."
        )
        if stored is not None:
            logger.warning(
                "OPEN_NOTEBOOK_PASSWORD is set, so the login stored in the "
                "database is ignored."
            )
        return

    code_path = auth_login.ensure_setup_code()
    logger.warning(
        "No login is set. Authentication is disabled: anyone who can reach the "
        "API or the UI can use the app and its stored provider keys. Create a "
        "login in Settings > Account > Login"
        + (f" with the one-time setup code in {code_path}" if code_path else "")
        + ", or run `uv run python scripts/login.py set`. Until then, keep the "
        "published ports bound to 127.0.0.1."
    )
    if get_secret_from_env("OPEN_NOTEBOOK_USERNAME"):
        logger.warning(
            "OPEN_NOTEBOOK_USERNAME is set without OPEN_NOTEBOOK_PASSWORD: "
            "it has no effect."
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan event handler for the FastAPI application.
    Runs database migrations automatically on startup.
    """
    # Startup: Security checks
    logger.info("Starting API initialization...")

    # Security check: Encryption key
    encryption_key = get_secret_from_env("OPEN_NOTEBOOK_ENCRYPTION_KEY")
    if not encryption_key:
        logger.warning(
            "OPEN_NOTEBOOK_ENCRYPTION_KEY not set. "
            "API key encryption will fail until this is configured. "
            "Set OPEN_NOTEBOOK_ENCRYPTION_KEY to any secret string."
        )
    elif encryption_key == DEFAULT_ENCRYPTION_KEY:
        logger.warning(
            "OPEN_NOTEBOOK_ENCRYPTION_KEY is using the public example value. "
            "Generate a private key before storing provider credentials. "
            "Changing the key makes existing stored credentials unreadable; "
            "re-create provider configurations after changing it."
        )

    # Run database migrations

    try:
        await _run_database_migrations()
    except Exception as e:
        logger.error(f"CRITICAL: Database migration failed: {str(e)}")
        logger.exception(e)
        # Fail fast - don't start the API with an outdated database schema
        raise RuntimeError(f"Failed to run database migrations: {str(e)}") from e

    # Security check: the login. Needs the migrated schema, so it runs here.
    await _report_login_state()

    # One-time, idempotent import of pre-ADR-021 chat history (SQLite file)
    # into SurrealDB. Never raises; the file is renamed, not deleted.
    from open_notebook.utils.checkpoint_migration import import_legacy_chat_history

    await import_legacy_chat_history()

    # Token counts need an encoding file; fetch it in the background if this
    # installation has not cached it yet.
    from open_notebook.utils.token_utils import prefetch_encoding

    prefetch_encoding()

    logger.success("API initialization completed successfully")

    # Optional first-run bootstrap (OPEN_NOTEBOOK_LOCAL_PRESET); background task.
    local_preset_task = start_local_preset()
    # Recurring jobs normally tick inside the worker; this starts the loop
    # here only when OPEN_NOTEBOOK_SCHEDULER=api (ADR-023).
    from open_notebook.scheduler.runner import start_api_task

    scheduler_task = start_api_task()

    # Yield control to the application
    yield

    if local_preset_task is not None:
        local_preset_task.cancel()
    if scheduler_task is not None:
        scheduler_task.cancel()

    # Save notes still being edited live (ADR-043).
    from open_notebook.coediting.hub import close_all as close_coediting

    await close_coediting()

    # Shutdown: cleanup if needed
    logger.info("API shutdown complete")


app = FastAPI(
    title="Open Notebook API",
    description="API for Open Notebook - Research Assistant",
    lifespan=lifespan,
)

if CORS_SAME_HOST_ONLY:
    logger.warning(
        "OPEN_NOTEBOOK_PASSWORD and CORS_ORIGINS are not set — the API accepts "
        "browser cross-origin requests only from localhost and from pages on "
        "the same host the API is reached at. If the UI and the API are served "
        "from different host names (for example behind a reverse proxy), set "
        "OPEN_NOTEBOOK_PASSWORD or list the UI origin in CORS_ORIGINS."
    )
elif CORS_IS_DEFAULT_WILDCARD:
    logger.warning(
        "CORS_ORIGINS is not set — API accepts cross-origin requests from any "
        "origin (default: '*'). For production deployments, set CORS_ORIGINS to "
        "your frontend origin(s), e.g. "
        "CORS_ORIGINS=https://notebook.example.com"
    )
else:
    logger.info(f"CORS allowed origins: {CORS_ALLOWED_ORIGINS}")

# Add password authentication middleware first
# Exclude /api/auth/status, /api/auth/login and /api/config from authentication
app.add_middleware(
    PasswordAuthMiddleware,
    excluded_paths=[
        "/",
        "/health",
        "/docs",
        "/openapi.json",
        "/redoc",
        "/api/auth/status",
        "/api/auth/login",
        # The second step of a sign-in: each needs the token the password
        # step handed out, and a passkey answer or an unused recovery code.
        "/api/auth/login/passkey",
        "/api/auth/login/recovery",
        "/api/auth/login/totp",
        # Choosing a password with a one-time code from an admin (ADR-028).
        "/api/auth/setup-account",
        # Single sign-on: guarded by the provider and a one-time state.
        "/api/auth/oidc/start",
        "/api/auth/oidc/callback",
        # Creating the first login: guarded by the one-time setup code, and
        # refused once a login exists.
        "/api/auth/setup",
        "/api/config",
        # Embeddable chat widget: authenticated by the widget key and the
        # page's origin instead (api/routers/widgets.py, ADR-041).
        *widgets_router.PUBLIC_WIDGET_PATHS,
        # The public gallery page (ADR-044): off until an admin turns it on;
        # each entry opens through its own read-only share link.
        gallery_router.PUBLIC_GALLERY_PATH,
    ],
    # Private podcast feeds: a podcast app can't send the password, so these
    # routes are authenticated by the feed token in their path instead.
    # Read-only share links (ADR-029): the token in the path is the permission.
    excluded_path_patterns=podcast_feeds.PUBLIC_FEED_PATH_PATTERNS
    + shared_router.SHARED_PATH_PATTERNS,
)

# Reject oversized request bodies before they reach auth or routing - added
# after PasswordAuthMiddleware (so it wraps around it) so a too-large request
# is rejected before spending any work checking credentials.
logger.info(
    f"Max request body size: {MAX_UPLOAD_SIZE_BYTES / (1024 * 1024):g}MB "
    "(set OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB to change)"
)
app.add_middleware(MaxBodySizeMiddleware, max_body_size=MAX_UPLOAD_SIZE_BYTES)

# Add CORS middleware last (so it processes first, and so it can attach
# CORS headers to a 413 raised by MaxBodySizeMiddleware)
#
# allow_credentials is tied to whether CORS_ORIGINS resolves to specific
# origins: combining allow_origins=["*"] with allow_credentials=True makes
# Starlette reflect the request's Origin header verbatim (browsers reject a
# literal "*" alongside credentials), which defeats the origin allowlist.
# The frontend never sends credentialed requests (withCredentials: false)
# and auth is a Bearer header, not a cookie, so this isn't independently
# exploitable today - but there's no reason to allow it for any wildcard
# case. Once an operator explicitly scopes CORS_ORIGINS to real origins,
# credentialed cross-origin requests to those origins are safe to allow.
app.add_middleware(
    SameHostCORSMiddleware,
    allow_same_host=CORS_SAME_HOST_ONLY,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_origin_regex=CORS_ALLOWED_ORIGIN_REGEX,
    allow_credentials=CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=CORS_EXPOSE_HEADERS,
)

# Outermost: the chat widget's public paths answer CORS for the websites the
# widgets are embedded on; every other path is left to the policy above.
app.add_middleware(widgets_router.WidgetCORSMiddleware)


# Custom exception handler to ensure CORS headers are included in error responses
# This helps when errors occur before the CORS middleware can process them
@app.exception_handler(StarletteHTTPException)
async def custom_http_exception_handler(request: Request, exc: StarletteHTTPException):
    """
    Custom exception handler that ensures CORS headers are included in error responses.
    This is particularly important for 413 (Payload Too Large) errors during file uploads.

    Note: If a reverse proxy (nginx, traefik) returns 413 before the request reaches
    FastAPI, this handler won't be called. In that case, configure your reverse proxy
    to add CORS headers to error responses.
    """
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers={**(exc.headers or {}), **_cors_headers(request)},
    )


@app.exception_handler(NotFoundError)
async def not_found_error_handler(request: Request, exc: NotFoundError):
    return JSONResponse(
        status_code=404,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(InvalidInputError)
async def invalid_input_error_handler(request: Request, exc: InvalidInputError):
    return JSONResponse(
        status_code=400,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(ConflictError)
async def conflict_error_handler(request: Request, exc: ConflictError):
    return JSONResponse(
        status_code=409,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(AuthenticationError)
async def authentication_error_handler(request: Request, exc: AuthenticationError):
    return JSONResponse(
        status_code=401,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(PermissionDeniedError)
async def permission_denied_error_handler(request: Request, exc: PermissionDeniedError):
    return JSONResponse(
        status_code=403,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(RateLimitError)
async def rate_limit_error_handler(request: Request, exc: RateLimitError):
    headers = _cors_headers(request)
    if exc.retry_after:
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse(
        status_code=429,
        content={"detail": str(exc)},
        headers=headers,
    )


@app.exception_handler(ConfigurationError)
async def configuration_error_handler(request: Request, exc: ConfigurationError):
    return JSONResponse(
        status_code=422,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(NetworkError)
async def network_error_handler(request: Request, exc: NetworkError):
    return JSONResponse(
        status_code=502,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(ExternalServiceError)
async def external_service_error_handler(request: Request, exc: ExternalServiceError):
    return JSONResponse(
        status_code=502,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(UnsupportedTypeException)
async def unsupported_type_error_handler(
    request: Request, exc: UnsupportedTypeException
):
    return JSONResponse(
        status_code=415,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


@app.exception_handler(OpenNotebookError)
async def open_notebook_error_handler(request: Request, exc: OpenNotebookError):
    return JSONResponse(
        status_code=500,
        content={"detail": str(exc)},
        headers=_cors_headers(request),
    )


# Include routers
app.include_router(auth.router, prefix="/api", tags=["auth"])
app.include_router(config.router, prefix="/api", tags=["config"])
app.include_router(notebooks.router, prefix="/api", tags=["notebooks"])
app.include_router(search.router, prefix="/api", tags=["search"])
app.include_router(models.router, prefix="/api", tags=["models"])
app.include_router(transformations.router, prefix="/api", tags=["transformations"])
app.include_router(notes.router, prefix="/api", tags=["notes"])
app.include_router(embedding.router, prefix="/api", tags=["embedding"])
app.include_router(
    embedding_rebuild.router, prefix="/api/embeddings", tags=["embeddings"]
)
app.include_router(settings.router, prefix="/api", tags=["settings"])
app.include_router(sources.router, prefix="/api", tags=["sources"])
app.include_router(insights.router, prefix="/api", tags=["insights"])
app.include_router(commands_router.router, prefix="/api", tags=["commands"])
app.include_router(podcasts.router, prefix="/api", tags=["podcasts"])
app.include_router(podcast_feeds.router, prefix="/api", tags=["podcasts"])
app.include_router(podcast_feeds.public_router, tags=["podcast-feeds"])
app.include_router(living.router, prefix="/api", tags=["feeds-and-briefings"])
app.include_router(discovery.router, prefix="/api", tags=["discovery"])
app.include_router(episode_profiles.router, prefix="/api", tags=["episode-profiles"])
app.include_router(speaker_profiles.router, prefix="/api", tags=["speaker-profiles"])
app.include_router(chat.router, prefix="/api", tags=["chat"])
app.include_router(source_chat.router, prefix="/api", tags=["source-chat"])
app.include_router(chat_export_router.router, prefix="/api", tags=["chat"])
app.include_router(chat_routing_router.router, prefix="/api", tags=["chat"])
app.include_router(chat_settings_router.router, prefix="/api", tags=["chat"])
app.include_router(credentials.router, prefix="/api", tags=["credentials"])
app.include_router(providers.router, prefix="/api", tags=["providers"])
app.include_router(capabilities.router, prefix="/api", tags=["capabilities"])
app.include_router(languages.router, prefix="/api", tags=["languages"])
app.include_router(health_router.router, prefix="/api", tags=["health"])
app.include_router(usage.router, prefix="/api", tags=["usage"])
app.include_router(privacy.router, prefix="/api", tags=["privacy"])

# GET /metrics (Prometheus). Off unless OPEN_NOTEBOOK_METRICS_ENABLED is true.
install_metrics(app)
app.include_router(citations.router, prefix="/api", tags=["citations"])
app.include_router(artifacts.router, prefix="/api", tags=["artifacts"])
app.include_router(study.router, prefix="/api", tags=["study"])
app.include_router(backup_router.router, prefix="/api", tags=["backup"])
app.include_router(library_chat_router.router, prefix="/api", tags=["library-chat"])
app.include_router(organization_router.router, prefix="/api", tags=["organization"])
app.include_router(portability_router.router, prefix="/api", tags=["portability"])
app.include_router(memory_router.router, prefix="/api", tags=["memory"])
app.include_router(source_media_router.router, prefix="/api", tags=["source-media"])
app.include_router(
    knowledge_graph_router.router, prefix="/api", tags=["knowledge-graph"]
)
# sources batch: connectors, crawl, paste, Takeout import, re-sync
app.include_router(connectors_router.router, prefix="/api", tags=["connectors"])
app.include_router(ingestion_router.router, prefix="/api", tags=["ingestion"])
app.include_router(outputs_router.router, prefix="/api", tags=["outputs"])
app.include_router(research_router.router, prefix="/api", tags=["research"])
app.include_router(agents_router.router, prefix="/api", tags=["agents"])
app.include_router(mcp_servers_router.router, prefix="/api", tags=["mcp-servers"])
app.include_router(integrations_router.router, prefix="/api", tags=["integrations"])
app.include_router(voice_router.router, prefix="/api", tags=["voice"])
app.include_router(clients_router.router, prefix="/api", tags=["clients"])
app.include_router(widgets_router.router, prefix="/api", tags=["widgets"])
app.include_router(widgets_router.public_router, prefix="/api", tags=["widgets"])
app.include_router(widgets_router.script_router, tags=["widgets"])
app.include_router(bundles_router.router, prefix="/api", tags=["bundles"])
app.include_router(telegram_router.router, prefix="/api", tags=["telegram"])
app.include_router(coediting_router.router, prefix="/api", tags=["co-editing"])
app.include_router(comments_router.router, prefix="/api", tags=["comments"])
app.include_router(notifications_router.router, prefix="/api", tags=["notifications"])
app.include_router(shared_items_router.router, prefix="/api", tags=["shared-items"])
app.include_router(
    usage_analytics_router.router, prefix="/api", tags=["usage-analytics"]
)
# Built-in MCP server (Streamable HTTP), behind the same login as the API.
app.router.routes.append(
    Route("/mcp", endpoint=MCPEndpoint(), methods=["GET", "POST", "DELETE"])
)
app.include_router(oidc_router.router, prefix="/api", tags=["auth"])
app.include_router(users_router.router, prefix="/api", tags=["users"])
app.include_router(access_keys_router.router, prefix="/api", tags=["access-keys"])
app.include_router(sharing_router.router, prefix="/api", tags=["sharing"])
app.include_router(shared_router.router, prefix="/api", tags=["shared"])
app.include_router(gallery_router.router, prefix="/api", tags=["gallery"])
app.include_router(gallery_router.public_router, prefix="/api", tags=["gallery"])
app.include_router(audit_router.router, prefix="/api", tags=["audit"])


@app.get("/")
async def root():
    return {"message": "Open Notebook API is running"}


@app.get("/health")
async def health():
    return {"status": "healthy"}
