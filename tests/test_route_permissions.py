"""The guard for every API route (ADR-029): each one is public by design,
open to anyone signed in (and listed here), admin-only, or checked against
the caller's notebook permissions.

A new route fails ``test_every_route_is_classified`` until it takes
``Depends(get_principal)`` (and checks it with ``api/permissions.py``),
``Depends(require_admin)``, or is added to one of the lists below with a
reason. ``test_other_peoples_notebook_data_is_out_of_reach`` then calls every
route that names a notebook, or something in one, as people who must not
reach ``ed``'s notebook, on the real app with an embedded database.
"""

import re
from typing import Any, AsyncIterator, Dict, Iterator, List, Set, Tuple

import pytest
import pytest_asyncio
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import TypeAdapter

from api import access_keys, auth_login, users
from api.auth import KEY_FORBIDDEN_PATTERNS, PasswordAuthMiddleware, key_may_request
from api.principal import KIND_ACCESS_KEY, Principal
from tests.accounts_db import PASSWORD, accounts_db, bearer, sign_in

__all__ = ["accounts_db"]

# --- what each route is ---------------------------------------------------------

# Reachable without signing in. Each has its own guard (a one-time code, a
# token in the path, a widget key and origin) or shows nothing private.
PUBLIC = {
    "GET /": "API banner",
    "GET /health": "liveness probe",
    "GET /api/auth/status": "tells the UI whether to show a login",
    "POST /api/auth/login": "the login itself",
    "POST /api/auth/login/passkey": "second step, needs the password step's token",
    "POST /api/auth/login/recovery": "second step, needs the password step's token",
    "POST /api/auth/login/totp": "second step, needs the password step's token",
    "POST /api/auth/setup": "first login, one-time setup code",
    "POST /api/auth/setup-account": "an admin's one-time code",
    "POST /api/auth/oidc/start": "single sign-on, guarded by the provider",
    "POST /api/auth/oidc/callback": "single sign-on, one-time state",
    "GET /api/config": "version and feature flags for the login page",
    "GET /feeds/podcast/{token}.xml": "private feed, token in the path",
    "HEAD /feeds/podcast/{token}.xml": "private feed, token in the path",
    "GET /feeds/podcast/{token}/episodes/{episode_key}.mp3": "private feed",
    "HEAD /feeds/podcast/{token}/episodes/{episode_key}.mp3": "private feed",
    "GET /feeds/podcast/{token}/cover.png": "private feed",
    "HEAD /feeds/podcast/{token}/cover.png": "private feed",
    "GET /api/shared/{token}": "read-only share link, one notebook",
    "GET /api/widgets/public/config": "widget key and origin, one notebook",
    "POST /api/widgets/public/chat": "widget key and origin, one notebook",
    "GET /widget.js": "the script a website embeds",
    "GET /api/gallery/public": "public gallery page, off until an admin turns it on",
}

# Anyone signed in: instance-wide settings and lists that hold no notebook
# content and no secret (changing them is admin-only), and actions on data
# the caller sends (transcribe, speak, calendar file).
SIGNED_IN = {
    "POST /api/auth/logout",
    "GET /api/auth/account",
    "GET /api/settings",
    "GET /api/models",
    "GET /api/models/defaults",
    "GET /api/models/providers",
    "GET /api/models/count/{provider}",
    "GET /api/models/by-provider/{provider}",
    "GET /api/providers",
    "GET /api/capabilities",
    "GET /api/languages",
    "GET /api/health/detailed",
    "GET /api/privacy/status",
    "GET /metrics",
    "GET /api/transformations/default-prompt",
    "GET /api/artifact-types/formats",
    "GET /api/watchers/options",
    "GET /api/discovery/providers",
    "GET /api/discovery/settings",
    "GET /api/chat/routing",
    "POST /api/chat/routing/preview",
    "GET /api/chat/vision-overrides",
    "GET /api/chat/vision-support",
    "GET /api/chat/settings",
    "GET /api/citations/settings",
    "GET /api/memory/settings",
    "GET /api/connectors/types",
    "GET /api/ingestion/image-settings",
    "GET /api/outputs/settings",
    "GET /api/outputs/capabilities",
    "GET /api/outputs/sandbox",
    "GET /api/agents/tools",
    "GET /api/agents/settings",
    "POST /api/integrations/calendar/ics",
    "GET /api/voice/status",
    "GET /api/voice/settings",
    "GET /api/voice/voices",
    "POST /api/voice/transcribe",
    "POST /api/voice/speak",
    "GET /api/clients/ping",
    "POST /api/bundles/preview",
}

ADMIN_DEPS = {"require_admin", "require_interactive_admin"}
PRINCIPAL_DEPS = {
    "get_principal",
    "require_interactive",
    "require_writer",
    "notebook_access.<locals>.dependency",
}

# Paths an access key must never reach, whatever its scopes (ADR-028).
KEY_FORBIDDEN_PREFIXES = (
    "/api/auth/",
    "/api/users",
    "/api/access-keys",
    "/api/credentials",
    "/api/backup",
    "/api/restore",
    "/api/share-links",
    "/api/notebooks/{notebook_id}/share",
    "/api/connectors",
    "/api/webhooks",
    "/api/mcp-servers",
    "/api/agents/plugins",
    "/api/widgets",
    "/api/telegram",
    "/api/integrations/settings",
    "/api/integrations/email",
)


def _app() -> Any:
    from api.main import app

    return app


def _routes() -> Iterator[Tuple[str, APIRoute]]:
    for route in _app().routes:
        if isinstance(route, APIRoute):
            for method in sorted(route.methods):
                yield f"{method} {route.path}", route


def _dependency_names(route: APIRoute) -> Set[str]:
    names: Set[str] = set()
    stack = [route.dependant]
    while stack:
        dependant = stack.pop()
        if dependant.call is not None:
            names.add(getattr(dependant.call, "__qualname__", str(dependant.call)))
        stack.extend(dependant.dependencies)
    return names


def _kind(key: str, route: APIRoute) -> str:
    names = _dependency_names(route)
    if names & ADMIN_DEPS:
        return "admin"
    if names & PRINCIPAL_DEPS:
        return "checked"
    if key in PUBLIC:
        return "public"
    if key in SIGNED_IN:
        return "signed-in"
    return "unclassified"


def _auth_options() -> Dict[str, Any]:
    for middleware in _app().user_middleware:
        if middleware.cls is PasswordAuthMiddleware:
            return dict(middleware.kwargs)
    raise AssertionError("PasswordAuthMiddleware is not installed")


def _excluded(path: str) -> bool:
    options = _auth_options()
    if path in options.get("excluded_paths", []):
        return True
    return any(
        re.match(p, path) if isinstance(p, str) else p.match(path)
        for p in options.get("excluded_path_patterns", [])
    )


def _sample(path: str, value: str = "x1") -> str:
    return re.sub(r"{(\w+)}", value, path)


# Path values in the shapes the public patterns expect (tokens, episode keys).
_SAMPLES = ("x1", "a" * 32, "Ab3_" * 11, "0" * 64, "ab12cd34", "onl_" + "a" * 43)


def _skips_login(path: str) -> bool:
    return any(_excluded(_sample(path, value)) for value in _SAMPLES)


# --- static checks ----------------------------------------------------------------


def test_every_route_is_classified() -> None:
    unclassified = [k for k, r in _routes() if _kind(k, r) == "unclassified"]
    assert unclassified == [], (
        "These routes neither check the caller (Depends(get_principal) with "
        "api/permissions.py, or Depends(require_admin)) nor are listed as "
        f"public or signed-in-only in this file: {unclassified}"
    )


def test_the_lists_name_real_routes() -> None:
    keys = {k for k, _ in _routes()}
    assert set(PUBLIC) - keys == set()
    assert SIGNED_IN - keys == set()


def test_public_routes_are_exactly_the_ones_the_login_skips() -> None:
    for key, route in _routes():
        skipped = _skips_login(route.path)
        if key in PUBLIC:
            assert skipped, f"{key} is listed as public but needs a login"
        elif route.path.startswith(("/docs", "/redoc", "/openapi")):
            continue
        else:
            assert not skipped, f"{key} skips the login but is not in PUBLIC"


def test_access_keys_cannot_reach_account_and_secret_management() -> None:
    key = Principal(
        kind=KIND_ACCESS_KEY,
        role="admin",
        user_id="user:k",
        username="k",
        key_id="access_key:k",
    )
    for method_path, route in _routes():
        method, path = method_path.split(" ", 1)
        if not path.startswith(KEY_FORBIDDEN_PREFIXES):
            continue
        if path in PUBLIC_PATHS:
            continue
        concrete = _sample(path)
        assert key_may_request(key, method, concrete), (
            f"An access key can reach {method} {path}: add it to "
            "KEY_FORBIDDEN_PATTERNS in api/auth.py"
        )
    assert KEY_FORBIDDEN_PATTERNS


PUBLIC_PATHS = {key.split(" ", 1)[1] for key in PUBLIC}


# --- other people's notebook data ---------------------------------------------------

# Seeded below: everything lives in ``ed``'s notebook ``alpha``.
SEEDED = {
    "notebook_id": "notebook:alpha",
    "source_id": "source:salpha",
    "note_id": "note:nalpha",
    "item_id": "source:salpha",
    "session_id": "chat_session:calpha",
    "artifact_id": "generated_artifact:aalpha",
    "episode_id": "episode:ealpha",
    "recording_id": "voice_recording:valpha",
    "run_id": "research_run:ralpha",
    "comment_id": "comment:kalpha",
    "notification_id": "notification:xalpha",
}
# Path parameters that are not notebook data (or a number in one).
NEUTRAL = {"number": "1", "index": "0"}


def _targets() -> List[Tuple[str, str, APIRoute]]:
    out = []
    for key, route in _routes():
        method, path = key.split(" ", 1)
        if method == "HEAD" or not path.startswith("/api/"):
            continue
        params = re.findall(r"{(\w+)}", path)
        if not params or not any(p in SEEDED for p in params):
            continue
        if any(p not in SEEDED and p not in NEUTRAL for p in params):
            continue
        concrete = path
        for p in params:
            concrete = concrete.replace("{" + p + "}", SEEDED.get(p) or NEUTRAL[p])
        out.append((method, concrete, route))
    return out


# --- valid request bodies --------------------------------------------------------
#
# Each route is called with a body that passes its own validation, generated
# from its schema (required fields, lengths, item counts, formats, forms and
# files), so a refusal proves the permission check ran: a 422 is never
# accepted as "nothing reached".

_FORMATS = {
    "uri": "https://example.com/a",
    "url": "https://example.com/a",
    "email": "someone@example.com",
    "date-time": "2026-01-01T00:00:00Z",
    "date": "2026-01-01",
    "time": "07:00:00",
    "uuid": "00000000-0000-4000-8000-000000000000",
}


# Bodies whose model checks one field against another (a validator the schema
# cannot show): the fields added to the generated body. Keyed by path.
BODY_ADDITIONS: Dict[str, Dict[str, Any]] = {
    "/api/clients/capture": {"text": "planted"},
}


def _string(schema: Dict[str, Any]) -> str:
    fmt = schema.get("format")
    if fmt in _FORMATS:
        return _FORMATS[fmt]
    pattern = schema.get("pattern")
    if pattern:
        for candidate in ("07:00", "#1a2b3c", "abc", "a1", "x", "1"):
            if re.search(pattern, candidate):
                return candidate
    low = int(schema.get("minLength", 1))
    high = int(schema.get("maxLength", max(low, 1)))
    return "a" * max(1, min(max(low, 1), high))


def _number(schema: Dict[str, Any]) -> Any:
    if "minimum" in schema:
        value = schema["minimum"]
    elif "exclusiveMinimum" in schema:
        value = schema["exclusiveMinimum"] + 1
    else:
        value = 1
    if "maximum" in schema:
        value = min(value, schema["maximum"])
    return int(value) if schema.get("type") == "integer" else value


def _example(schema: Dict[str, Any], defs: Dict[str, Any]) -> Any:
    if "$ref" in schema:
        return _example(defs[schema["$ref"].split("/")[-1]], defs)
    if "const" in schema:
        return schema["const"]
    for union in ("anyOf", "oneOf"):
        if union in schema:
            options = [o for o in schema[union] if o.get("type") != "null"]
            return _example(options[0], defs) if options else None
    if "allOf" in schema and schema["allOf"]:
        return _example(schema["allOf"][0], defs)
    if "enum" in schema:
        return schema["enum"][0]
    if "default" in schema and schema["default"] is not None:
        return schema["default"]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)
    if kind == "object":
        required = set(schema.get("required", []))
        props = schema.get("properties", {})
        return {k: _example(v, defs) for k, v in props.items() if k in required}
    if kind == "array":
        count = int(schema.get("minItems", 0))
        if not count:
            return []
        items = schema.get("items") or {"type": "string"}
        return [_example(items, defs) for _ in range(count)]
    if kind == "string":
        return _string(schema)
    if kind in ("integer", "number"):
        return _number(schema)
    if kind == "boolean":
        return False
    return None


def _schema_of(annotation: Any) -> Dict[str, Any]:
    try:
        return TypeAdapter(annotation).json_schema()
    except Exception:
        return {}


def _value(field: Any) -> Any:
    schema = _schema_of(field.field_info.annotation)
    # Constraints given on the parameter itself (Form(..., ge=0), Body(min_length=1)).
    for item in getattr(field.field_info, "metadata", []) or []:
        for attr, key in (
            ("ge", "minimum"),
            ("gt", "exclusiveMinimum"),
            ("le", "maximum"),
            ("min_length", "minLength"),
            ("max_length", "maxLength"),
        ):
            if getattr(item, attr, None) is not None:
                schema[key] = getattr(item, attr)
    return _example(schema, schema.get("$defs", {}))


def _form_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        import json

        return json.dumps(value)
    return "" if value is None else str(value)


def _request_kwargs(route: APIRoute) -> Dict[str, Any]:
    """``json=`` or ``data=``/``files=`` for a body the route will accept."""
    from fastapi import params as fastapi_params

    fields = route.dependant.body_params
    if not fields:
        return {}
    if any(isinstance(f.field_info, fastapi_params.Form) for f in fields):
        data: Dict[str, str] = {}
        files: Dict[str, Any] = {}
        for field in fields:
            name = field.alias or field.name
            if isinstance(field.field_info, fastapi_params.File):
                files[name] = ("part.webm", b"\x1aE\xdf\xa3 test", "audio/webm")
            elif field.field_info.is_required():
                data[name] = _form_text(_value(field))
        return {"data": data, "files": files or {"_": ("empty.txt", b"", "text/plain")}}
    embed = len(fields) > 1 or bool(getattr(fields[0].field_info, "embed", False))
    if embed:
        return {
            "json": {
                (f.alias or f.name): _value(f)
                for f in fields
                if f.field_info.is_required()
            }
        }
    body = _value(fields[0])
    if isinstance(body, dict):
        body.update(BODY_ADDITIONS.get(route.path, {}))
    return {"json": body}


def _body(route: APIRoute) -> Any:
    """The JSON body sent to a route (None without one); kept for other tests."""
    return _request_kwargs(route).get("json")


def test_generated_bodies_pass_validation() -> None:
    """The walk below only proves something if each body is one the route
    accepts: check every generated body against the route's own models."""
    from fastapi import params as fastapi_params

    bad: List[str] = []
    for key, route in _routes():
        fields = route.dependant.body_params
        if not fields:
            continue
        kwargs = _request_kwargs(route)
        for field in fields:
            if isinstance(field.field_info, fastapi_params.File):
                continue
            name = field.alias or field.name
            if isinstance(field.field_info, fastapi_params.Form):
                if not field.field_info.is_required():
                    continue
                value: Any = kwargs["data"][name]
            elif len(fields) > 1 or getattr(field.field_info, "embed", False):
                if not field.field_info.is_required():
                    continue
                value = kwargs["json"][name]
            else:
                value = kwargs["json"]
            try:
                TypeAdapter(field.field_info.annotation).validate_python(
                    value, strict=False
                )
                if isinstance(field.field_info, fastapi_params.Form):
                    continue
                for item in getattr(field.field_info, "metadata", []) or []:
                    low = getattr(item, "min_length", None)
                    if low is not None and len(value) < low:
                        raise ValueError(f"shorter than {low}")
            except Exception as e:
                bad.append(f"{key} {name}: {str(e)[:160]}")
    assert bad == [], "\n".join(bad)


@pytest.fixture(autouse=True)
def _no_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    """A route that wrongly let someone in must not queue real work."""
    import api.command_service as command_service
    import open_notebook.domain.notebook as domain

    monkeypatch.setattr(domain, "submit_command", lambda *a, **k: "command:none")

    async def no_job(*args: Any, **kwargs: Any) -> str:
        return "command:none"

    monkeypatch.setattr(command_service.CommandService, "submit_command_job", no_job)


@pytest_asyncio.fixture
async def outsiders(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    from open_notebook.database.repository import ensure_record_id

    db = accounts_db
    admin = await auth_login.create_login("admin", PASSWORD)
    ids = {"admin": admin.id}
    for name, role in (("ed", "editor"), ("vi", "viewer"), ("out", "editor")):
        user, _ = await users.create_user(name, role, password=PASSWORD)
        ids[name] = user.id
    rid = {k: ensure_record_id(v) for k, v in ids.items()}
    await db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = '', owner = $ed;"
        "CREATE notebook:gamma SET name = 'Gamma', description = '', owner = $ed;"
        "CREATE notebook:vbook SET name = 'Viewer', description = '', owner = $admin;"
        "CREATE notebook_share SET notebook = notebook:vbook, user = $vi,"
        " role = 'viewer';"
        "CREATE source:salpha SET title = 'In alpha', topics = [], owner = $ed;"
        "RELATE source:salpha->reference->notebook:alpha;"
        "CREATE note:nalpha SET title = 'Alpha note', content = 'x', owner = $ed;"
        "RELATE note:nalpha->artifact->notebook:alpha;"
        "CREATE chat_session:calpha SET title = 'Chat', owner = $ed;"
        "RELATE chat_session:calpha->refers_to->notebook:alpha;"
        "CREATE generated_artifact:aalpha SET title = 'A', notebook = 'notebook:alpha',"
        " type_name = 'summary', type_title = 'Summary', output_format = 'markdown',"
        " renderer = 'markdown', status = 'completed', content = 'x',"
        " created_by = $edid;"
        "CREATE episode:ealpha SET name = 'E', notebook = notebook:alpha,"
        " episode_profile = {}, speaker_profile = {}, briefing = 'b', content = 'c';"
        "CREATE voice_recording:valpha SET title = 'R', kind = 'meeting',"
        " notebook = notebook:alpha, created_by = $edid;"
        "CREATE research_run:ralpha SET question = 'Q', notebook = notebook:alpha,"
        " created_by = $edid;"
        "CREATE comment:kalpha SET notebook = notebook:alpha, target_kind = 'note',"
        " target_id = 'note:nalpha', body = 'Look', created_by = $edid,"
        " author_name = 'ed';"
        "CREATE notification:xalpha SET user = $edid, kind = 'reply',"
        " comment = comment:kalpha, notebook = notebook:alpha, excerpt = 'Look';",
        {**rid, "edid": ids["ed"]},
    )
    transport = ASGITransport(app=_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        heads = {
            "viewer": await sign_in(client, "vi"),
            "editor without a share": await sign_in(client, "out"),
        }
        ed = await users.require_user(ids["ed"])
        _, token = await access_keys.create_access_key(
            ed.id,
            ed.role,
            "gamma only",
            ["read", "write"],
            notebook_ids=["notebook:gamma"],
        )
        heads["ed's key for another notebook"] = bearer(token)
        owner = await sign_in(client, "ed")
        yield {"client": client, "as": heads, "owner": owner, "ids": ids}


@pytest.mark.asyncio
async def test_other_peoples_notebook_data_is_out_of_reach(
    outsiders: Dict[str, Any],
) -> None:
    client: AsyncClient = outsiders["client"]
    targets = _targets()
    assert len(targets) > 80, "the route walk found too few routes"
    leaks: List[str] = []
    for method, path, route in targets:
        kwargs = _request_kwargs(route)
        for who, headers in outsiders["as"].items():
            response = await client.request(method, path, headers=headers, **kwargs)
            # A valid body is sent, so only a refusal counts: a 422 would mean
            # the permission check never ran.
            if response.status_code not in (403, 404):
                leaks.append(
                    f"{method} {path} as {who}: {response.status_code} "
                    f"{response.text[:120]}"
                )
    assert leaks == [], "\n".join(leaks)


# The seeded records are real: their owner reads them (so the 404s above are
# refusals, not missing data).
OWNER_READS = [
    "/api/notebooks/notebook:alpha",
    "/api/sources/source:salpha",
    "/api/notes/note:nalpha",
    "/api/chat/sessions/chat_session:calpha",
    "/api/artifacts/generated_artifact:aalpha",
    "/api/podcasts/episodes/episode:ealpha",
    "/api/voice/recordings/voice_recording:valpha",
    "/api/research/runs/research_run:ralpha",
]


@pytest.mark.asyncio
async def test_the_owner_reaches_the_same_records(outsiders: Dict[str, Any]) -> None:
    client: AsyncClient = outsiders["client"]
    for path in OWNER_READS:
        response = await client.get(path, headers=outsiders["owner"])
        assert response.status_code == 200, (path, response.text[:200])


# --- a key's notebook limit holds for the client API and the MCP tools ----------


@pytest.mark.asyncio
async def test_client_api_keeps_to_the_keys_notebooks(
    outsiders: Dict[str, Any],
) -> None:
    client: AsyncClient = outsiders["client"]
    key = outsiders["as"]["ed's key for another notebook"]
    ask = await client.post(
        "/api/clients/ask",
        json={"question": "What is in it?", "notebook_id": "notebook:alpha"},
        headers=key,
    )
    assert ask.status_code == 404
    capture = await client.post(
        "/api/clients/capture",
        json={"notebook_id": "notebook:alpha", "text": "planted"},
        headers=key,
    )
    assert capture.status_code == 404


@pytest.mark.asyncio
async def test_mcp_tools_keep_to_the_keys_notebooks(outsiders: Dict[str, Any]) -> None:
    from api import mcp_server
    from api.principal import use_principal

    key = Principal(
        kind=KIND_ACCESS_KEY,
        role="editor",
        user_id=outsiders["ids"]["ed"],
        username="ed",
        key_id="access_key:gamma",
        notebook_ids=frozenset({"notebook:gamma"}),
    )
    with use_principal(key):
        listed = {n["id"] for n in await mcp_server.list_notebooks()}
        assert listed == {"notebook:gamma"}
        for call in (
            mcp_server.get_source("source:salpha"),
            mcp_server.create_note("notebook:alpha", "planted"),
            mcp_server.get_artifact("generated_artifact:aalpha"),
            mcp_server.list_artifacts("notebook:alpha"),
        ):
            await _refused(call)
        assert await mcp_server.podcast_status() == []


async def _refused(call: Any) -> None:
    from fastapi import HTTPException

    from open_notebook.exceptions import NotFoundError, PermissionDeniedError

    try:
        await call
    except (NotFoundError, PermissionDeniedError):
        return
    except HTTPException as e:
        assert e.status_code in (403, 404)
        return
    raise AssertionError("the call went through")
