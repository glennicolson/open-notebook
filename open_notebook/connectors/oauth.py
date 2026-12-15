"""OAuth 2 authorization-code flow for connectors (Google Drive, Dropbox,
OneDrive), with the owner's own app registration.

The owner registers an OAuth app at the provider (their own Google Cloud
project, Dropbox app or Microsoft Entra app) with the redirect URI
``<web address of Open Notebook>/settings/connectors/oauth`` and enters its
client ID and secret on the connector. Then:

1. ``start_authorization`` stores a random state (with its expiry and the
   redirect URI) in the connector's encrypted secrets and returns the
   provider's authorization URL. The browser goes there.
2. The provider sends the browser back to the redirect URI, a page of the
   web app, which posts ``code`` and ``state`` to the API with the user's
   session (so the callback needs no hole in the login).
3. ``complete_authorization`` checks the state (constant-time, single use,
   10 minutes), exchanges the code for tokens and stores them encrypted.

Access tokens are refreshed with the refresh token when they are within a
minute of expiring. PKCE (S256) is used as well, where the provider accepts
it, on top of the client secret.
"""

import base64
import hashlib
import secrets as secrets_module
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional
from urllib.parse import urlencode, urlparse

import httpx

from open_notebook.connectors.http import api_post
from open_notebook.exceptions import AuthenticationError, InvalidInputError

STATE_TTL_SECONDS = 600
REDIRECT_PATH = "/settings/connectors/oauth"


@dataclass
class OAuthProvider:
    authorize_url: str
    token_url: str
    scopes: str
    extra_authorize_params: Dict[str, str] = field(default_factory=dict)
    use_pkce: bool = True


def validate_redirect_uri(redirect_uri: str) -> str:
    uri = (redirect_uri or "").strip()
    parts = urlparse(uri)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidInputError("The redirect address must be an http(s) URL")
    if parts.path.rstrip("/") != REDIRECT_PATH or parts.query or parts.fragment:
        raise InvalidInputError(
            f"The redirect address must end with {REDIRECT_PATH} and have no query"
        )
    return uri.rstrip("/")


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets_module.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return verifier, challenge


def start_authorization(
    provider: OAuthProvider,
    connector_id: str,
    secrets: Dict[str, Any],
    redirect_uri: str,
    now: Optional[float] = None,
) -> str:
    """Put a fresh state into ``secrets`` (mutated) and return the URL."""
    client_id = str(secrets.get("client_id") or "").strip()
    if not client_id or not secrets.get("client_secret"):
        raise InvalidInputError(
            "Enter the OAuth client ID and client secret of your own app first"
        )
    redirect_uri = validate_redirect_uri(redirect_uri)
    nonce = secrets_module.token_urlsafe(24)
    record_key = connector_id.split(":", 1)[-1]
    state = f"{record_key}.{nonce}"
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
        **provider.extra_authorize_params,
    }
    if provider.scopes:
        params["scope"] = provider.scopes
    secrets["oauth_state"] = nonce
    secrets["oauth_state_expires"] = (now or time.time()) + STATE_TTL_SECONDS
    secrets["redirect_uri"] = redirect_uri
    if provider.use_pkce:
        verifier, challenge = _pkce_pair()
        secrets["oauth_verifier"] = verifier
        params["code_challenge"] = challenge
        params["code_challenge_method"] = "S256"
    return f"{provider.authorize_url}?{urlencode(params)}"


def connector_key_from_state(state: str) -> str:
    key = (state or "").split(".", 1)[0]
    if not key or not key.replace("_", "").isalnum() or len(key) > 64:
        raise InvalidInputError("Invalid authorization state")
    return f"connector:{key}"


def _check_state(secrets: Dict[str, Any], state: str, now: float) -> None:
    expected = str(secrets.get("oauth_state") or "")
    nonce = (state or "").split(".", 1)[-1]
    if not expected or not secrets_module.compare_digest(expected, nonce):
        raise AuthenticationError(
            "The authorization could not be matched to this connector. Start again."
        )
    if now > float(secrets.get("oauth_state_expires") or 0):
        raise AuthenticationError("The authorization took too long. Start again.")


def _store_tokens(secrets: Dict[str, Any], payload: Dict[str, Any], now: float) -> None:
    access = payload.get("access_token")
    if not access:
        raise AuthenticationError("The provider did not return an access token")
    secrets["access_token"] = access
    if payload.get("refresh_token"):
        secrets["refresh_token"] = payload["refresh_token"]
    expires_in = payload.get("expires_in")
    try:
        secrets["expires_at"] = now + float(expires_in) if expires_in else None
    except (TypeError, ValueError):
        secrets["expires_at"] = None


async def complete_authorization(
    provider: OAuthProvider,
    secrets: Dict[str, Any],
    state: str,
    code: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    now: Optional[float] = None,
) -> None:
    """Exchange the code for tokens and store them in ``secrets`` (mutated)."""
    moment = now or time.time()
    _check_state(secrets, state, moment)
    if not code or len(code) > 4096:
        raise InvalidInputError("The authorization code is missing")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": str(secrets.get("redirect_uri") or ""),
        "client_id": str(secrets.get("client_id") or ""),
        "client_secret": str(secrets.get("client_secret") or ""),
    }
    if provider.use_pkce and secrets.get("oauth_verifier"):
        data["code_verifier"] = str(secrets["oauth_verifier"])
    # Single use, whatever the outcome.
    for key in ("oauth_state", "oauth_state_expires", "oauth_verifier"):
        secrets.pop(key, None)
    response = await api_post(
        provider.token_url,
        "OAuth token exchange",
        client=client,
        data=data,
        headers={"Accept": "application/json"},
    )
    _store_tokens(secrets, response.json(), moment)


async def access_token(
    provider: OAuthProvider,
    secrets: Dict[str, Any],
    *,
    client: Optional[httpx.AsyncClient] = None,
    now: Optional[float] = None,
) -> tuple[str, bool]:
    """Return (a valid access token, whether ``secrets`` changed)."""
    moment = now or time.time()
    token = secrets.get("access_token")
    expires_at = secrets.get("expires_at")
    if token and (not expires_at or float(expires_at) - 60 > moment):
        return str(token), False
    refresh = secrets.get("refresh_token")
    if not refresh:
        raise AuthenticationError(
            "This connector is not authorized (or its access ran out). Use "
            "'Authorize' on the connector again."
        )
    response = await api_post(
        provider.token_url,
        "OAuth token refresh",
        client=client,
        data={
            "grant_type": "refresh_token",
            "refresh_token": str(refresh),
            "client_id": str(secrets.get("client_id") or ""),
            "client_secret": str(secrets.get("client_secret") or ""),
        },
        headers={"Accept": "application/json"},
    )
    _store_tokens(secrets, response.json(), moment)
    return str(secrets["access_token"]), True


class OAuthConnectorMixin:
    """For connectors whose credentials come from the OAuth flow above."""

    secrets: Dict[str, Any]
    client: Optional[httpx.AsyncClient]

    # Provided by Connector (listed first in the bases of a connector class).
    persist_secrets: Callable[[], Awaitable[None]]

    def oauth_provider(self) -> OAuthProvider:  # pragma: no cover - abstract
        raise NotImplementedError

    async def bearer_headers(self) -> Dict[str, str]:
        token, changed = await access_token(
            self.oauth_provider(), self.secrets, client=self.client
        )
        if changed:
            await self.persist_secrets()
        return {"Authorization": f"Bearer {token}"}
