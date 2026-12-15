"""
Single sign-on with an OpenID Connect provider (ADR-030).

Off unless an admin configures it (Settings > Single sign-on, stored in
``auth_oidc:main``, migration 45; the client secret is encrypted with
OPEN_NOTEBOOK_ENCRYPTION_KEY like provider keys). The flow is the
authorization-code flow with every protection the spec offers:

- **state**: 256 random bits, the key of an ``auth_challenge`` row that lives
  10 minutes and answers once; a callback without a live state is refused;
- **PKCE** (S256): the verifier stays in that row, only its hash goes out;
- **nonce**: stored in the row and required in the ID token;
- the ID token is verified with the provider's published keys (JWKS):
  signature, issuer, audience, expiry, and the nonce.

Who may sign in: an account already linked to the provider's subject; else
an account with the same verified e-mail address (it is linked then); else,
when ``auto_create`` is on, a new account with ``default_role`` (viewer
unless set to editor). Allowed domains and addresses, when set, limit all
three. A disabled account is refused. An account with a second step still
answers it after the provider: single sign-on replaces the password only.
"""

import base64
import hashlib
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from loguru import logger

from api import users
from api.principal import ROLE_EDITOR, ROLE_VIEWER
from open_notebook.database.repository import repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
)
from open_notebook.utils.encryption import (
    decrypt_value,
    encrypt_value,
    require_private_encryption_key,
)
from open_notebook.utils.url_validation import validate_url

PURPOSE = "oidc"
STATE_TTL_SECONDS = 600
DISCOVERY_TTL_SECONDS = 3600
CALLBACK_PATH = "/auth/oidc/callback"
SCOPES = "openid email profile"
ALGORITHMS = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256"]

NOT_ALLOWED = "This account may not sign in here. Ask an admin."
EXPIRED = "The sign-in took too long or was already used. Start again."

# Tests replace the network with an httpx.MockTransport.
_transport: Optional[httpx.AsyncBaseTransport] = None
_discovery_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_jwks_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def set_transport(transport: Optional[httpx.AsyncBaseTransport]) -> None:
    global _transport
    _transport = transport
    _discovery_cache.clear()
    _jwks_cache.clear()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport, timeout=10.0)


# --- settings -----------------------------------------------------------------------


def _clean_list(values: List[str], what: str) -> List[str]:
    cleaned: List[str] = []
    for value in values or []:
        text = (value or "").strip().lower().lstrip("@")
        if not text:
            continue
        if len(text) > 254 or " " in text:
            raise InvalidInputError(f"Not a valid {what}: {value!r}")
        if text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > 500:
        raise InvalidInputError(f"At most 500 {what}s.")
    return cleaned


async def load_config() -> Optional[Dict[str, Any]]:
    rows = await repo_query("SELECT * FROM auth_oidc:main")
    return rows[0] if rows and isinstance(rows[0], dict) else None


async def public_info() -> Optional[str]:
    """The button label when single sign-on is on, else None."""
    config = await load_config()
    if not config or not config.get("enabled") or not config.get("client_id"):
        return None
    return str(config.get("display_name") or "Single sign-on")


async def save_config(
    *,
    enabled: bool,
    display_name: Optional[str],
    issuer: str,
    client_id: str,
    client_secret: Optional[str],
    allowed_domains: List[str],
    allowed_emails: List[str],
    auto_create: bool,
    default_role: str,
) -> Dict[str, Any]:
    issuer = issuer.strip().rstrip("/")
    parts = urlsplit(issuer)
    if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
        raise InvalidInputError("The issuer must be an https address.")
    await validate_url(issuer, "oidc")
    if default_role not in (ROLE_EDITOR, ROLE_VIEWER):
        raise InvalidInputError("New accounts can be viewers or editors.")
    current = await load_config() or {}
    secret = current.get("client_secret")
    if client_secret:
        require_private_encryption_key()
        secret = encrypt_value(client_secret)
    await repo_query(
        "UPSERT auth_oidc:main CONTENT $data RETURN NONE",
        {
            "data": {
                "enabled": enabled,
                "display_name": (display_name or "").strip()[:60] or "Single sign-on",
                "issuer": issuer,
                "client_id": client_id.strip(),
                "client_secret": secret,
                "allowed_domains": _clean_list(allowed_domains, "domain"),
                "allowed_emails": _clean_list(allowed_emails, "address"),
                "auto_create": auto_create,
                "default_role": default_role,
            }
        },
    )
    _discovery_cache.clear()
    _jwks_cache.clear()
    return await load_config() or {}


async def remove_config() -> None:
    await repo_query("DELETE auth_oidc:main RETURN NONE")


# --- talking to the provider -------------------------------------------------------


async def _get_json(url: str) -> Dict[str, Any]:
    try:
        async with _client() as client:
            response = await client.get(url, headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise ExternalServiceError(f"Could not reach the sign-on provider: {e}") from e
    if response.status_code != 200:
        raise ExternalServiceError(
            f"The sign-on provider answered {response.status_code}."
        )
    data = response.json()
    if not isinstance(data, dict):
        raise ExternalServiceError("The sign-on provider sent an unexpected answer.")
    return data


async def discover(issuer: str) -> Dict[str, Any]:
    cached = _discovery_cache.get(issuer)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    document = await _get_json(f"{issuer}/.well-known/openid-configuration")
    if str(document.get("issuer", "")).rstrip("/") != issuer:
        raise ExternalServiceError(
            "The provider's discovery document names another issuer."
        )
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(document.get(key), str):
            raise ExternalServiceError(f"The provider's discovery lacks {key}.")
    _discovery_cache[issuer] = (time.monotonic() + DISCOVERY_TTL_SECONDS, document)
    return document


async def _jwks(uri: str, refresh: bool = False) -> Dict[str, Any]:
    cached = _jwks_cache.get(uri)
    if cached and cached[0] > time.monotonic() and not refresh:
        return cached[1]
    keys = await _get_json(uri)
    _jwks_cache[uri] = (time.monotonic() + DISCOVERY_TTL_SECONDS, keys)
    return keys


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _state_key(state: str) -> str:
    return hashlib.sha256(("oidc\x00" + state).encode()).hexdigest()


def check_redirect_uri(redirect_uri: str) -> str:
    """Only this app's own callback page, at an http(s) address."""
    parts = urlsplit(redirect_uri or "")
    if (
        parts.scheme not in ("http", "https")
        or not parts.netloc
        or parts.path != CALLBACK_PATH
        or parts.query
        or parts.fragment
        or "@" in parts.netloc
    ):
        raise InvalidInputError(f"The return address must end in {CALLBACK_PATH}.")
    return redirect_uri


async def _enabled_config() -> Dict[str, Any]:
    config = await load_config()
    if not config or not config.get("enabled") or not config.get("client_id"):
        raise InvalidInputError("Single sign-on is not set up.")
    return config


async def start(redirect_uri: str) -> str:
    """The provider's sign-in address, with a fresh state, nonce and PKCE."""
    config = await _enabled_config()
    redirect_uri = check_redirect_uri(redirect_uri)
    document = await discover(str(config["issuer"]))
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
    await repo_query(
        "CREATE type::thing('auth_challenge', $id) SET purpose = $purpose, "
        "challenge = '', origin = '', rp_id = '', nonce = $nonce, "
        "verifier = $verifier, redirect = $redirect, "
        "expires_at = time::now() + <duration>$ttl RETURN NONE",
        {
            "id": _state_key(state),
            "purpose": PURPOSE,
            "nonce": nonce,
            "verifier": verifier,
            "redirect": redirect_uri,
            "ttl": f"{STATE_TTL_SECONDS}s",
        },
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": config["client_id"],
            "redirect_uri": redirect_uri,
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    endpoint = str(document["authorization_endpoint"])
    return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}"


async def _take_state(state: str) -> Dict[str, Any]:
    rows = await repo_query(
        "DELETE type::thing('auth_challenge', $id) "
        "WHERE expires_at > time::now() RETURN BEFORE",
        {"id": _state_key(state or "")},
    )
    row = rows[0] if rows and isinstance(rows[0], dict) else None
    if row is None or row.get("purpose") != PURPOSE:
        raise AuthenticationError(EXPIRED)
    return row


async def _verify_id_token(
    token: str, config: Dict[str, Any], document: Dict[str, Any], nonce: str
) -> Dict[str, Any]:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as e:
        raise AuthenticationError("The sign-on provider sent an invalid token.") from e
    if header.get("alg") not in ALGORITHMS:
        raise AuthenticationError("The sign-on provider used an unsupported algorithm.")
    kid = header.get("kid")
    key = None
    for refresh in (False, True):
        keys = await _jwks(str(document["jwks_uri"]), refresh=refresh)
        for jwk in keys.get("keys", []):
            if isinstance(jwk, dict) and (kid is None or jwk.get("kid") == kid):
                key = jwt.PyJWK(jwk).key
                break
        if key is not None:
            break
    if key is None:
        raise AuthenticationError("The sign-on provider's signing key is unknown.")
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=[header["alg"]],
            audience=str(config["client_id"]),
            issuer=str(document["issuer"]),
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            leeway=60,
        )
    except jwt.PyJWTError as e:
        logger.info(f"Rejected an ID token: {e}")
        raise AuthenticationError("The sign-on provider's token is not valid.") from e
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise AuthenticationError("The sign-on provider's token is not valid.")
    return claims


def email_allowed(email: Optional[str], config: Dict[str, Any]) -> bool:
    domains = config.get("allowed_domains") or []
    emails = config.get("allowed_emails") or []
    if not domains and not emails:
        return True
    if not email:
        return False
    email = email.lower()
    return email in emails or email.rsplit("@", 1)[-1] in domains


async def callback(code: str, state: str) -> "users.User":
    """Finish a sign-on: the account it signs in to (a second step may follow)."""
    row = await _take_state(state)
    config = await _enabled_config()
    document = await discover(str(config["issuer"]))
    secret = config.get("client_secret")
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": str(row.get("redirect") or ""),
        "client_id": str(config["client_id"]),
        "code_verifier": str(row.get("verifier") or ""),
    }
    if secret:
        try:
            form["client_secret"] = decrypt_value(str(secret))
        except Exception as e:
            raise ConfigurationError(
                "The single sign-on client secret cannot be read; enter it again."
            ) from e
    try:
        async with _client() as client:
            response = await client.post(
                str(document["token_endpoint"]),
                data=form,
                headers={"Accept": "application/json"},
            )
    except httpx.HTTPError as e:
        raise ExternalServiceError(f"Could not reach the sign-on provider: {e}") from e
    if response.status_code != 200:
        raise AuthenticationError("The sign-on provider refused the sign-in.")
    id_token = (response.json() or {}).get("id_token")
    if not isinstance(id_token, str):
        raise AuthenticationError("The sign-on provider sent no ID token.")
    claims = await _verify_id_token(
        id_token, config, document, str(row.get("nonce") or "")
    )
    return await _account_for(claims, config)


async def _account_for(claims: Dict[str, Any], config: Dict[str, Any]) -> "users.User":
    subject = f"{config['issuer']}|{claims['sub']}"
    email = claims.get("email") if isinstance(claims.get("email"), str) else None
    verified = claims.get("email_verified") is True
    if not email_allowed(email if verified else None, config):
        raise AuthenticationError(NOT_ALLOWED)

    rows = await repo_query(
        "SELECT * FROM user WHERE oidc_subject = $subject LIMIT 1",
        {"subject": subject},
    )
    user = users.user_from_row(rows[0]) if rows else None
    if user is None and email and verified:
        matches = await users.find_by_email(email)
        if len(matches) == 1:
            user = matches[0]
            await repo_query(
                "UPDATE $id SET oidc_subject = $subject RETURN NONE",
                {"id": users._user_record(user.id), "subject": subject},
            )
    if user is None:
        if not config.get("auto_create") or not (email and verified):
            raise AuthenticationError(NOT_ALLOWED)
        user = await _create_from_claims(claims, email, subject, config)
    if user.disabled:
        raise AuthenticationError(NOT_ALLOWED)
    return user


async def _create_from_claims(
    claims: Dict[str, Any], email: str, subject: str, config: Dict[str, Any]
) -> "users.User":
    base = str(claims.get("preferred_username") or email.split("@", 1)[0])
    base = "".join(ch for ch in base if ch.isalnum() or ch in "._-")[:40] or "user"
    name = str(claims.get("name") or "")[:200] or None
    for attempt in range(20):
        username = base if attempt == 0 else f"{base}{attempt + 1}"
        if await users.find_by_username(username) is None:
            user, _ = await users.create_user(
                username,
                str(config.get("default_role") or ROLE_VIEWER),
                display_name=name,
                email=email,
                with_setup_code=False,
                oidc_subject=subject,
            )
            return user
    raise AuthenticationError(NOT_ALLOWED)
