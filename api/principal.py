"""
Who a request comes from (ADR-028).

``PasswordAuthMiddleware`` (api/auth.py) works out the caller once per request
and stores a ``Principal`` in the ASGI scope. Routers read it with the
``get_principal`` dependency, or through the helpers in api/permissions.py.

Kinds of caller:

- ``open``: no login is configured, so authentication is off. Acts as an
  admin, as the app always has without a login.
- ``environment``: the login configured with ``OPEN_NOTEBOOK_PASSWORD``. One
  admin without a user record.
- ``user``: a signed-in user (a session token).
- ``access_key``: an ``onk_`` access key of a user (or of the environment
  login). Limited by its scopes and, optionally, to some notebooks. It can
  never manage users, keys, the login, passkeys, credentials or restore.
- ``link``: a share link or a chat widget key. Reads its one notebook and
  nothing else (``link_principal``).
- ``anonymous``: a request on a path the middleware lets through without a
  login. Reaches no notebook.

The caller is also kept in a context variable for the duration of the
request (``current_principal``), so code that calls a route function or a
permission helper directly from Python (the built-in MCP server, agent
tools) is checked as the same caller rather than as nobody in particular.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import FrozenSet, Iterator, Optional

from fastapi import Request

from open_notebook.exceptions import AuthenticationError, PermissionDeniedError

ROLE_ADMIN = "admin"
ROLE_EDITOR = "editor"
ROLE_VIEWER = "viewer"
ROLES = (ROLE_ADMIN, ROLE_EDITOR, ROLE_VIEWER)

SCOPE_READ = "read"
SCOPE_WRITE = "write"
SCOPE_ADMIN = "admin"
SCOPES = (SCOPE_READ, SCOPE_WRITE, SCOPE_ADMIN)
ALL_SCOPES: FrozenSet[str] = frozenset(SCOPES)

# The scopes a key of a user with this role may carry: never more than the
# user could do.
SCOPES_FOR_ROLE = {
    ROLE_ADMIN: ALL_SCOPES,
    ROLE_EDITOR: frozenset({SCOPE_READ, SCOPE_WRITE}),
    ROLE_VIEWER: frozenset({SCOPE_READ}),
}

KIND_OPEN = "open"
KIND_ENVIRONMENT = "environment"
KIND_USER = "user"
KIND_ACCESS_KEY = "access_key"
KIND_LINK = "link"
KIND_ANONYMOUS = "anonymous"

PRINCIPAL_SCOPE_KEY = "open_notebook.principal"


@dataclass(frozen=True)
class Principal:
    kind: str
    role: str
    user_id: Optional[str] = None
    username: Optional[str] = None
    display_name: Optional[str] = None
    # Record id of the session (a hash of its token), for "this session".
    session_id: Optional[str] = None
    # Record id of the access key.
    key_id: Optional[str] = None
    scopes: FrozenSet[str] = field(default_factory=lambda: ALL_SCOPES)
    # An access key limited to some notebooks: their record ids.
    notebook_ids: Optional[FrozenSet[str]] = None

    @property
    def is_access_key(self) -> bool:
        return self.kind == KIND_ACCESS_KEY

    @property
    def interactive(self) -> bool:
        """A person in the app, not an access key."""
        return not self.is_access_key

    @property
    def sees_all_notebooks(self) -> bool:
        """Admins reach every notebook (an access key may still narrow it)."""
        return self.role == ROLE_ADMIN

    @property
    def is_admin(self) -> bool:
        """May use the instance-wide admin pages and endpoints."""
        return self.role == ROLE_ADMIN and SCOPE_ADMIN in self.scopes

    @property
    def can_write(self) -> bool:
        """May change anything at all (an access key without write scope may not)."""
        return SCOPE_WRITE in self.scopes or SCOPE_ADMIN in self.scopes

    @property
    def can_create_notebooks(self) -> bool:
        return self.role in (ROLE_ADMIN, ROLE_EDITOR) and self.can_write

    @property
    def audit_name(self) -> str:
        if self.kind == KIND_OPEN:
            return "(no login)"
        if self.kind == KIND_ENVIRONMENT:
            return "(configured login)"
        return self.username or self.user_id or "(unknown)"


OPEN_PRINCIPAL = Principal(kind=KIND_OPEN, role=ROLE_ADMIN)
ENVIRONMENT_PRINCIPAL = Principal(kind=KIND_ENVIRONMENT, role=ROLE_ADMIN)


# Nothing to read: requests on paths that skip the login.
ANONYMOUS_PRINCIPAL = Principal(
    kind=KIND_ANONYMOUS,
    role=ROLE_VIEWER,
    scopes=frozenset({SCOPE_READ}),
    notebook_ids=frozenset(),
)

_current: ContextVar[Optional[Principal]] = ContextVar(
    "open_notebook_principal", default=None
)


def link_principal(notebook_id: str) -> Principal:
    """The caller behind a share link or a widget key: read one notebook."""
    from api.permissions import _record_id

    return Principal(
        kind=KIND_LINK,
        role=ROLE_VIEWER,
        scopes=frozenset({SCOPE_READ}),
        notebook_ids=frozenset({_record_id(str(notebook_id), "notebook")}),
    )


def current_principal() -> Optional[Principal]:
    """The caller of the request being served, if the middleware set one."""
    return _current.get()


@contextmanager
def use_principal(principal: Principal) -> Iterator[Principal]:
    """Act as ``principal`` inside the block (share links, widgets, tests)."""
    token = _current.set(principal)
    try:
        yield principal
    finally:
        _current.reset(token)


def set_current_principal(principal: Optional[Principal]) -> None:
    """Set the caller for the rest of this task (the auth middleware)."""
    _current.set(principal)


def set_principal(request: Request, principal: Principal) -> None:
    request.scope[PRINCIPAL_SCOPE_KEY] = principal
    _current.set(principal)


def principal_from_scope(request: Request) -> Optional[Principal]:
    value = request.scope.get(PRINCIPAL_SCOPE_KEY)
    return value if isinstance(value, Principal) else None


async def get_principal(request: Request) -> Principal:
    """
    FastAPI dependency: the caller of this request.

    Set by the auth middleware. Without it (an app built without the
    middleware, as some tests do) the caller is the open principal only while
    no login is configured; otherwise the request is refused.
    """
    principal = principal_from_scope(request)
    if principal is not None:
        return principal
    from api.auth_login import get_login_config

    config = await get_login_config()
    if not config.enabled:
        return OPEN_PRINCIPAL
    raise AuthenticationError("Sign in first.")


async def require_admin(request: Request) -> Principal:
    """FastAPI dependency: an admin (an access key needs the admin scope)."""
    principal = await get_principal(request)
    if not principal.is_admin:
        raise PermissionDeniedError("Only an admin can do this.")
    return principal


async def require_interactive(request: Request) -> Principal:
    """
    FastAPI dependency: a person signed in to the app, not an access key.
    For managing users, keys, the login, passkeys, credentials and restore.
    """
    principal = await get_principal(request)
    if principal.is_access_key:
        raise PermissionDeniedError("An access key cannot do this. Sign in to the app.")
    return principal


async def require_interactive_admin(request: Request) -> Principal:
    principal = await require_interactive(request)
    if not principal.is_admin:
        raise PermissionDeniedError("Only an admin can do this.")
    return principal


async def require_writer(request: Request) -> Principal:
    """FastAPI dependency: may change things (role editor or admin, write scope)."""
    principal = await get_principal(request)
    if not principal.can_create_notebooks:
        raise PermissionDeniedError("Your account can only read.")
    return principal
