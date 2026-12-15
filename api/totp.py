"""
An authenticator app as a second sign-in step (RFC 6238, ADR-030).

Any TOTP app works (Google Authenticator, 1Password, Aegis, Authy...): six
digits, a new code every 30 seconds, HMAC-SHA1, the defaults every app
expects. A code of the previous or the next 30 seconds is accepted too (clock
drift), and each code works once: the last step used is stored
(``user.totp_last_step``) and nothing at or before it is accepted again.

The shared secret is stored encrypted with ``OPEN_NOTEBOOK_ENCRYPTION_KEY``,
like provider keys (``user.totp_secret``, migration 45). Setting it up is two
requests: ``begin_setup`` shows the secret (and a QR code of it) and keeps it,
encrypted, in a short-lived challenge; ``finish_setup`` switches it on once a
code from the app proves it was scanned. The recovery codes of the passkeys
(api/auth_passkeys.py) are shared: the first second step of an account,
passkey or app, creates them.
"""

import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import quote, urlencode

from loguru import logger

from api import auth_passkeys, auth_sessions
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    ConfigurationError,
    InvalidInputError,
)

ISSUER = "Open Notebook"
DIGITS = 6
PERIOD = 30
DRIFT_STEPS = 1
SECRET_BYTES = 20
PURPOSE_SETUP = "totp-setup"
SETUP_TTL_SECONDS = 600


def new_secret() -> str:
    return (
        base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii").rstrip("=")
    )


def _key(secret: str) -> bytes:
    padded = secret.upper() + "=" * (-len(secret) % 8)
    return base64.b32decode(padded, casefold=True)


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def current_step(now: Optional[float] = None) -> int:
    return int((time.time() if now is None else now) // PERIOD)


def matching_step(
    secret: str, code: str, last_step: int = 0, now: Optional[float] = None
) -> Optional[int]:
    """The time step ``code`` belongs to, if it is valid and newer than ``last_step``."""
    typed = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(typed) != DIGITS:
        return None
    step = current_step(now)
    found: Optional[int] = None
    for candidate in range(step - DRIFT_STEPS, step + DRIFT_STEPS + 1):
        # Compare every candidate, so the time taken says nothing.
        if (
            hmac.compare_digest(code_at(secret, candidate), typed)
            and candidate > last_step
        ):
            found = candidate
    return found


def provisioning_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    query = urlencode(
        {
            "secret": secret,
            "issuer": ISSUER,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": PERIOD,
        }
    )
    return f"otpauth://totp/{label}?{query}"


def qr_svg(text: str) -> str:
    """An SVG QR code of ``text`` (made here: the secret never leaves the server)."""
    import segno

    buffer = io.BytesIO()
    segno.make(text, error="m").save(
        buffer, kind="svg", scale=4, border=2, xmldecl=False
    )
    return buffer.getvalue().decode("utf-8")


def _encrypt(secret: str) -> str:
    from open_notebook.utils.encryption import (
        encrypt_value,
        require_private_encryption_key,
    )

    try:
        require_private_encryption_key()
        return encrypt_value(secret)
    except ConfigurationError:
        raise
    except Exception as e:
        raise ConfigurationError(
            "An authenticator app needs OPEN_NOTEBOOK_ENCRYPTION_KEY set to a "
            "private value: its secret is stored encrypted."
        ) from e


def _decrypt(value: str) -> str:
    from open_notebook.utils.encryption import decrypt_value

    return decrypt_value(value)


@dataclass(frozen=True)
class TotpSetup:
    token: str
    secret: str
    uri: str
    qr_svg: str


async def begin_setup(user_id: str, account: str) -> TotpSetup:
    """A new secret for the account's app, kept until a code confirms it."""
    secret = new_secret()
    encrypted = _encrypt(secret)
    token = auth_passkeys.CHALLENGE_TOKEN_PREFIX + secrets.token_urlsafe(32)
    await repo_query(
        "CREATE type::thing('auth_challenge', $id) SET purpose = $purpose, "
        "challenge = $secret, origin = '', rp_id = '', user = $user, "
        "expires_at = time::now() + <duration>$ttl RETURN NONE",
        {
            "id": auth_passkeys._record_key(token),
            "purpose": PURPOSE_SETUP,
            "secret": encrypted,
            "user": ensure_record_id(user_id),
            "ttl": f"{SETUP_TTL_SECONDS}s",
        },
    )
    uri = provisioning_uri(secret, account)
    return TotpSetup(token=token, secret=secret, uri=uri, qr_svg=qr_svg(uri))


async def finish_setup(user_id: str, token: str, code: str) -> Optional[List[str]]:
    """
    Switch the app on once ``code`` matches the secret from ``begin_setup``.
    Returns the recovery codes when this is the account's first second step
    (and then signs the account out everywhere else).
    """
    rows = await repo_query(
        "SELECT * FROM type::thing('auth_challenge', $id) "
        "WHERE expires_at > time::now() AND purpose = $purpose AND user = $user",
        {
            "id": auth_passkeys._record_key(token or ""),
            "purpose": PURPOSE_SETUP,
            "user": ensure_record_id(user_id),
        },
    )
    row = rows[0] if rows and isinstance(rows[0], dict) else None
    if row is None:
        raise InvalidInputError(auth_passkeys.EXPIRED)
    encrypted = str(row.get("challenge") or "")
    step = matching_step(_decrypt(encrypted), code)
    if step is None:
        raise InvalidInputError(
            "That code does not match. Check the app and try again."
        )
    first = not await auth_passkeys.has_second_step(user_id)
    await repo_query(
        "UPDATE $user SET totp_secret = $secret, totp_enabled = true, "
        "totp_last_step = $step, updated = time::now() RETURN NONE",
        {"user": ensure_record_id(user_id), "secret": encrypted, "step": step},
    )
    await repo_query(
        "DELETE type::thing('auth_challenge', $id) RETURN NONE",
        {"id": auth_passkeys._record_key(token)},
    )
    codes = None
    if first:
        codes = await auth_passkeys.replace_recovery_codes(user_id)
        await auth_sessions.revoke_user_sessions(user_id)
    logger.info("An authenticator app was switched on for an account.")
    return codes


async def disable(user_id: str) -> None:
    await repo_query(
        "UPDATE $user SET totp_secret = NONE, totp_enabled = false, "
        "updated = time::now() RETURN NONE",
        {"user": ensure_record_id(user_id)},
    )
    await auth_passkeys.second_step_removed(user_id)
    await auth_sessions.revoke_user_sessions(user_id)


async def check_code(user_id: str, code: str) -> bool:
    """Check (and use up) an app code of this account."""
    rows = await repo_query(
        "SELECT totp_secret, totp_enabled, totp_last_step FROM $user",
        {"user": ensure_record_id(user_id)},
    )
    row = rows[0] if rows and isinstance(rows[0], dict) else None
    if not row or not row.get("totp_enabled") or not row.get("totp_secret"):
        return False
    try:
        secret = _decrypt(str(row["totp_secret"]))
    except Exception as e:
        logger.error(f"Could not read an authenticator app secret: {e}")
        return False
    step = matching_step(secret, code, int(row.get("totp_last_step") or 0))
    if step is None:
        return False
    # Atomic: of two requests with the same code only one moves the step.
    updated = await repo_query(
        "UPDATE $user SET totp_last_step = $step WHERE totp_last_step < $step "
        "RETURN AFTER",
        {"user": ensure_record_id(user_id), "step": step},
    )
    return bool(updated)


async def finish_sign_in(token: str, code: str) -> str:
    """Second step of a sign-in with an app code. Returns the user id."""
    row = await auth_passkeys.take_sign_in_challenge(token)
    user_id = auth_passkeys.challenge_user(row)
    if not await check_code(user_id, code):
        await auth_passkeys.count_sign_in_failure(token)
        raise AuthenticationError("The code is not correct.")
    await auth_passkeys.end_sign_in_challenge(token)
    return user_id
