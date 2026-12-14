"""
Passkeys: the second step of the stored login (ADR-026).

A login kept in the database (api/auth_login.py) can have passkeys. While it
has at least one, the password alone does not sign anyone in: POST
/api/auth/login answers with a second-step token instead of a session, and the
session is issued once a passkey (or a one-time recovery code) has answered.

What is stored (migration 42):

- ``auth_passkey``: the public key of each passkey, the web address (origin)
  it was registered at and a name. Never a secret: the private key stays in
  the authenticator (Touch ID, a phone, a security key).
- ``auth_recovery_code``: SHA-256 of each unused recovery code. The record id
  is the hash, so using a code is one atomic DELETE.
- ``auth_challenge``: the state between the two requests of a ceremony. The
  record id is the hash of a random token the browser sends back.

A passkey works at one address only. The browser binds it to the site's name
and the server checks the answer against the origin stored with the passkey,
never against a header of the request that carries the answer. That is what
makes a passkey useless to a look-alike site.

Still one shared login: every passkey opens the same instance.
"""

import hashlib
import ipaddress
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from loguru import logger
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    options_to_json_dict,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from api import auth_login
from open_notebook.database.repository import repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
)

RP_NAME = "Open Notebook"
# The same for every passkey of the instance: there is one login, and a
# WebAuthn user handle must not carry anything personal.
USER_HANDLE = b"open-notebook-login"

CHALLENGE_TTL_SECONDS = 300
CHALLENGE_TOKEN_PREFIX = "onc_"
PURPOSE_REGISTER = "register"
PURPOSE_SIGN_IN = "sign-in"
# Wrong answers one second-step token survives before the password has to be
# typed again. The login lockout (api/login_rate_limit.py) counts them too.
MAX_SECOND_STEP_FAILURES = 5

MAX_PASSKEYS = 20
MAX_NAME_LENGTH = 60
DEFAULT_NAME = "Passkey"

RECOVERY_CODE_COUNT = 10
# No 0/o, 1/l/i: the codes are read off paper and typed.
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_RECOVERY_GROUPS, _RECOVERY_GROUP_LENGTH = 4, 4

_KNOWN_TRANSPORTS = {transport.value for transport in AuthenticatorTransport}

EXPIRED = "This step has expired. Start again."


@dataclass(frozen=True)
class Passkey:
    id: str
    credential_id: str
    public_key: str
    sign_count: int
    name: str
    rp_id: str
    origin: str
    transports: Tuple[str, ...]
    created: Optional[datetime]
    last_used: Optional[datetime]


@dataclass(frozen=True)
class SecondStep:
    """What POST /api/auth/login hands back instead of a session."""

    token: str
    # WebAuthn request options for this address, or None when no passkey is
    # registered for it (then only a recovery code can answer).
    passkey_options: Optional[Dict[str, Any]]
    # Where the passkeys do work, for the sign-in page to say so.
    passkey_origins: List[str]


# --- the address a ceremony happens at ------------------------------------------


def ceremony_origin(origin_header: Optional[str]) -> Tuple[str, str]:
    """
    The page's origin and the passkey scope (RP ID) that goes with it.

    Browsers only do passkeys on HTTPS pages and on localhost, and never for
    an IP address, so anything else is refused here with the reason.
    """
    raw = (origin_header or "").strip()
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise InvalidInputError(
            "Passkeys are set up and used from the web page of this app."
        )
    is_localhost = host == "localhost" or host.endswith(".localhost")
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    if is_ip:
        raise InvalidInputError(
            "Passkeys do not work on an IP address. Open the app at an https "
            "address with a name, or at localhost."
        )
    if parts.scheme == "http" and not is_localhost:
        raise InvalidInputError(
            "Passkeys need https. Open the app at its https address, or at "
            "localhost on the computer it runs on."
        )
    try:
        port = parts.port
    except ValueError:
        raise InvalidInputError("The page address is not valid.")
    origin = f"{parts.scheme}://{host}" + (f":{port}" if port else "")
    return origin, host


def _origin_or_none(origin_header: Optional[str]) -> Optional[Tuple[str, str]]:
    try:
        return ceremony_origin(origin_header)
    except InvalidInputError:
        return None


# --- storage --------------------------------------------------------------------


def _record_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _passkey_from_row(row: Dict[str, Any]) -> Passkey:
    raw_id = str(row.get("id", ""))
    transports = row.get("transports") or []
    return Passkey(
        id=raw_id.split(":", 1)[1] if ":" in raw_id else raw_id,
        credential_id=str(row.get("credential_id", "")),
        public_key=str(row.get("public_key", "")),
        sign_count=int(row.get("sign_count") or 0),
        name=str(row.get("name") or DEFAULT_NAME),
        rp_id=str(row.get("rp_id", "")),
        origin=str(row.get("origin", "")),
        transports=tuple(str(t) for t in transports if isinstance(t, str)),
        created=row.get("created")
        if isinstance(row.get("created"), datetime)
        else None,
        last_used=row.get("last_used")
        if isinstance(row.get("last_used"), datetime)
        else None,
    )


async def list_passkeys() -> List[Passkey]:
    rows = await repo_query("SELECT * FROM auth_passkey ORDER BY created ASC")
    return [_passkey_from_row(row) for row in rows if isinstance(row, dict)]


async def recovery_codes_left() -> int:
    rows = await repo_query("SELECT count() AS n FROM auth_recovery_code GROUP ALL")
    first = rows[0] if rows else None
    count = first.get("n", 0) if isinstance(first, dict) else 0
    return count if isinstance(count, int) else 0


def _descriptor(passkey: Passkey) -> PublicKeyCredentialDescriptor:
    transports = [
        AuthenticatorTransport(t) for t in passkey.transports if t in _KNOWN_TRANSPORTS
    ]
    return PublicKeyCredentialDescriptor(
        id=base64url_to_bytes(passkey.credential_id),
        transports=transports or None,
    )


# --- challenges -----------------------------------------------------------------


async def _new_challenge(
    purpose: str, origin: str, rp_id: str, challenge: bytes
) -> str:
    token = CHALLENGE_TOKEN_PREFIX + secrets.token_urlsafe(32)
    try:
        await repo_query(
            "DELETE auth_challenge WHERE expires_at < time::now() RETURN NONE"
        )
    except Exception as e:  # best effort: never blocks a sign-in
        logger.warning(f"Could not purge expired sign-in challenges: {e}")
    await repo_query(
        "CREATE type::thing('auth_challenge', $id) SET purpose = $purpose, "
        "challenge = $challenge, origin = $origin, rp_id = $rp_id, "
        "expires_at = time::now() + <duration>$ttl RETURN NONE",
        {
            "id": _record_key(token),
            "purpose": purpose,
            "challenge": bytes_to_base64url(challenge) if challenge else "",
            "origin": origin,
            "rp_id": rp_id,
            "ttl": f"{CHALLENGE_TTL_SECONDS}s",
        },
    )
    return token


def _usable(row: Any, purpose: str) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict) or row.get("purpose") != purpose:
        return None
    return row


async def _take_challenge(token: str, purpose: str) -> Dict[str, Any]:
    """Use a challenge up. It answers once, whatever the outcome."""
    rows = await repo_query(
        "DELETE type::thing('auth_challenge', $id) "
        "WHERE expires_at > time::now() RETURN BEFORE",
        {"id": _record_key(token or "")},
    )
    row = _usable(rows[0] if rows else None, purpose)
    if row is None:
        raise AuthenticationError(EXPIRED)
    return row


async def _peek_challenge(token: str, purpose: str) -> Dict[str, Any]:
    rows = await repo_query(
        "SELECT * FROM type::thing('auth_challenge', $id) WHERE expires_at > time::now()",
        {"id": _record_key(token or "")},
    )
    row = _usable(rows[0] if rows else None, purpose)
    if row is None:
        raise AuthenticationError(EXPIRED)
    return row


async def _count_challenge_failure(token: str) -> None:
    await repo_query(
        "UPDATE type::thing('auth_challenge', $id) SET failures += 1 RETURN NONE",
        {"id": _record_key(token)},
    )
    await repo_query(
        "DELETE type::thing('auth_challenge', $id) WHERE failures >= $max RETURN NONE",
        {"id": _record_key(token), "max": MAX_SECOND_STEP_FAILURES},
    )


# --- recovery codes -------------------------------------------------------------


def _normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in (code or "").lower() if ch.isalnum())


def _recovery_key(code: str) -> str:
    return _record_key("recovery\x00" + _normalize_recovery_code(code))


def _new_recovery_code() -> str:
    groups = [
        "".join(
            secrets.choice(_RECOVERY_ALPHABET) for _ in range(_RECOVERY_GROUP_LENGTH)
        )
        for _ in range(_RECOVERY_GROUPS)
    ]
    return "-".join(groups)


async def _replace_recovery_codes() -> List[str]:
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    await repo_query("DELETE auth_recovery_code RETURN NONE")
    for code in codes:
        await repo_query(
            "CREATE type::thing('auth_recovery_code', $id) RETURN NONE",
            {"id": _recovery_key(code)},
        )
    return codes


async def regenerate_recovery_codes() -> List[str]:
    """New codes; the old ones stop working. Needs at least one passkey."""
    if not await list_passkeys():
        raise InvalidInputError(
            "Recovery codes belong to passkeys. Add a passkey first."
        )
    codes = await _replace_recovery_codes()
    logger.info("The recovery codes were replaced.")
    return codes


# --- adding a passkey -----------------------------------------------------------


async def begin_registration(
    username: str, origin_header: Optional[str]
) -> Tuple[str, Dict[str, Any]]:
    """
    First half of adding a passkey: the options for the browser and the token
    it sends back with the result. The caller has checked the password.
    """
    origin, rp_id = ceremony_origin(origin_header)
    existing = await list_passkeys()
    if len(existing) >= MAX_PASSKEYS:
        raise InvalidInputError(f"At most {MAX_PASSKEYS} passkeys can be registered.")
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=RP_NAME,
        user_id=USER_HANDLE,
        user_name=username,
        user_display_name=username,
        authenticator_selection=AuthenticatorSelectionCriteria(
            # A second step needs no account picker, so a security key need
            # not spend one of its few resident slots on it.
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        # Stops the same authenticator from being registered twice.
        exclude_credentials=[_descriptor(p) for p in existing if p.rp_id == rp_id],
    )
    token = await _new_challenge(PURPOSE_REGISTER, origin, rp_id, options.challenge)
    return token, options_to_json_dict(options)


def clean_name(name: Optional[str]) -> str:
    value = " ".join((name or "").split())
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise InvalidInputError("The name contains characters that are not allowed.")
    return value[:MAX_NAME_LENGTH] or DEFAULT_NAME


async def finish_registration(
    token: str, credential: Dict[str, Any], name: Optional[str]
) -> Tuple[Passkey, Optional[List[str]]]:
    """
    Second half of adding a passkey. Returns it and, when it is the first one
    (the second step has just been switched on), the recovery codes: shown
    once, stored only as hashes.
    """
    label = clean_name(name)
    row = await _take_challenge(token, PURPOSE_REGISTER)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(row["challenge"]),
            expected_rp_id=row["rp_id"],
            expected_origin=row["origin"],
        )
    except Exception as e:
        logger.warning(f"A passkey registration was refused: {e}")
        raise InvalidInputError("The passkey could not be verified. Try again.")

    credential_id = bytes_to_base64url(verified.credential_id)
    response = credential.get("response") if isinstance(credential, dict) else None
    sent = response.get("transports") if isinstance(response, dict) else None
    transports = [t for t in (sent or []) if t in _KNOWN_TRANSPORTS]

    first = not await list_passkeys()
    try:
        rows = await repo_query(
            "CREATE type::thing('auth_passkey', $id) SET credential_id = $credential_id, "
            "public_key = $public_key, sign_count = $sign_count, name = $name, "
            "rp_id = $rp_id, origin = $origin, transports = $transports RETURN AFTER",
            {
                "id": _record_key(credential_id),
                "credential_id": credential_id,
                "public_key": bytes_to_base64url(verified.credential_public_key),
                "sign_count": verified.sign_count,
                "name": label,
                "rp_id": row["rp_id"],
                "origin": row["origin"],
                "transports": transports,
            },
        )
    except Exception as e:
        logger.warning(f"Could not store a passkey: {e}")
        raise ConflictError("This passkey is already registered.")
    codes: Optional[List[str]] = None
    if first:
        codes = await _replace_recovery_codes()
        # Sessions opened with the password alone end here.
        await auth_login._forget_sessions()
        logger.info("A first passkey was added: signing in now takes a second step.")
    else:
        logger.info("A passkey was added.")
    auth_login.invalidate_login_cache()
    return _passkey_from_row(rows[0]), codes


# --- removing -------------------------------------------------------------------


async def remove_passkey(passkey_id: str) -> int:
    """
    Remove one passkey and sign everyone out (the device it lives on may be
    the reason). Returns how many are left; with none, the second step is off
    and the recovery codes go too.
    """
    rows = await repo_query(
        "DELETE type::thing('auth_passkey', $id) RETURN BEFORE", {"id": passkey_id}
    )
    if not rows:
        raise InvalidInputError("That passkey does not exist any more.")
    left = len(await list_passkeys())
    if left == 0:
        await repo_query("DELETE auth_recovery_code RETURN NONE")
        logger.info("The last passkey was removed: the second step is off.")
    auth_login.invalidate_login_cache()
    await auth_login._forget_sessions()
    return left


async def remove_all() -> int:
    """Switch the second step off (the terminal command, for a lost device)."""
    removed = len(await list_passkeys())
    await repo_query("DELETE auth_passkey RETURN NONE")
    await repo_query("DELETE auth_recovery_code RETURN NONE")
    await repo_query("DELETE auth_challenge RETURN NONE")
    auth_login.invalidate_login_cache()
    await auth_login._forget_sessions()
    return removed


# --- the second step of a sign-in ----------------------------------------------


async def begin_second_step(origin_header: Optional[str]) -> SecondStep:
    """
    Called once the password was right and the login has passkeys: what the
    browser needs to ask one of them, and the token for its answer.
    """
    passkeys = await list_passkeys()
    here = _origin_or_none(origin_header)
    usable = [p for p in passkeys if here is not None and p.origin == here[0]]
    options: Optional[Dict[str, Any]] = None
    challenge = b""
    if here is not None and usable:
        request_options = generate_authentication_options(
            rp_id=here[1],
            allow_credentials=[_descriptor(p) for p in usable],
            user_verification=UserVerificationRequirement.PREFERRED,
        )
        challenge = request_options.challenge
        options = options_to_json_dict(request_options)
    token = await _new_challenge(
        PURPOSE_SIGN_IN,
        here[0] if here else "",
        here[1] if here else "",
        challenge,
    )
    return SecondStep(
        token=token,
        passkey_options=options,
        passkey_origins=sorted({p.origin for p in passkeys}),
    )


async def finish_with_passkey(token: str, credential: Dict[str, Any]) -> Passkey:
    """Check a passkey's answer. Raises ``AuthenticationError`` otherwise."""
    row = await _take_challenge(token, PURPOSE_SIGN_IN)
    credential_id = credential.get("id") if isinstance(credential, dict) else None
    if not row.get("challenge") or not isinstance(credential_id, str):
        raise AuthenticationError("The passkey was not accepted.")
    rows = await repo_query(
        "SELECT * FROM type::thing('auth_passkey', $id)",
        {"id": _record_key(credential_id)},
    )
    passkey = _passkey_from_row(rows[0]) if rows and isinstance(rows[0], dict) else None
    # The answer is checked against what was stored when the passkey was
    # added. The challenge was made for one address; a passkey of another
    # address cannot answer it.
    if passkey is None or passkey.origin != row.get("origin"):
        raise AuthenticationError("The passkey was not accepted.")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(row["challenge"]),
            expected_rp_id=passkey.rp_id,
            expected_origin=passkey.origin,
            credential_public_key=base64url_to_bytes(passkey.public_key),
            credential_current_sign_count=passkey.sign_count,
        )
    except Exception as e:
        logger.warning(f"A passkey sign-in was refused: {e}")
        raise AuthenticationError("The passkey was not accepted.")
    await repo_query(
        "UPDATE type::thing('auth_passkey', $id) SET sign_count = $sign_count, "
        "last_used = time::now() RETURN NONE",
        {"id": passkey.id, "sign_count": verified.new_sign_count},
    )
    return passkey


async def finish_with_recovery_code(token: str, code: str) -> int:
    """
    Use a recovery code up. Returns how many are left. A wrong code leaves the
    token usable a few more times, so a typo does not mean typing the
    password again.
    """
    await _peek_challenge(token, PURPOSE_SIGN_IN)
    normalized = _normalize_recovery_code(code)
    rows: List[Dict[str, Any]] = []
    if len(normalized) == _RECOVERY_GROUPS * _RECOVERY_GROUP_LENGTH:
        rows = await repo_query(
            "DELETE type::thing('auth_recovery_code', $id) RETURN BEFORE",
            {"id": _recovery_key(normalized)},
        )
    if not rows:
        await _count_challenge_failure(token)
        raise AuthenticationError("The recovery code is not correct.")
    await repo_query(
        "DELETE type::thing('auth_challenge', $id) RETURN NONE",
        {"id": _record_key(token)},
    )
    left = await recovery_codes_left()
    logger.info(f"A recovery code was used to sign in; {left} left.")
    return left
