"""
Authentication router for Open Notebook API.

- GET  /auth/status:  whether a login is required, and what the form asks for
- POST /auth/login:   trade the password (and username) for a session token
- POST /auth/logout:  revoke the session token sent with the request
- POST /auth/setup:   create the login, with the one-time setup code
- GET  /auth/account: where the login comes from and its username
- PUT  /auth/account: change the username or the password
- POST /auth/login/passkey, /auth/login/recovery: the second step of a sign-in
- GET  /auth/passkeys, POST /auth/passkeys/options, POST /auth/passkeys,
  POST /auth/passkeys/{id}/remove, POST /auth/recovery-codes: managing it

Where the login lives and how it is checked: api/auth_login.py (ADR-025).
Passkeys and recovery codes: api/auth_passkeys.py (ADR-026).
"""

from typing import Optional

from fastapi import APIRouter, Request
from loguru import logger

from api import auth_login, auth_passkeys
from api.auth_login import (
    MIN_PASSWORD_LENGTH,
    SOURCE_DATABASE,
    SOURCE_ENVIRONMENT,
    SOURCE_NONE,
    LoginConfig,
    get_login_config,
)
from api.auth_sessions import (
    create_session,
    get_session_ttl_seconds,
    looks_like_session_token,
    revoke_all_sessions,
    revoke_session,
)
from api.login_rate_limit import client_key, login_rate_limiter
from api.models import (
    CurrentPasswordRequest,
    LoginAccountResponse,
    LoginChangeRequest,
    LoginRequest,
    LoginResponse,
    LoginSetupRequest,
    LoginStartResponse,
    LogoutResponse,
    PasskeyAddedResponse,
    PasskeyInfo,
    PasskeyListResponse,
    PasskeyRegistrationOptionsResponse,
    PasskeyRegistrationRequest,
    PasskeySignInRequest,
    RecoveryCodeSignInRequest,
    RecoveryCodesResponse,
    RevokeAllSessionsResponse,
    SecondStepChallenge,
)
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
    RateLimitError,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_SET_IN_CONFIGURATION = (
    "The login is set with OPEN_NOTEBOOK_PASSWORD in the server's configuration. "
    "Remove it there to manage the login in the app."
)


@router.get("/status")
async def get_auth_status():
    """
    Whether a login is required, for the sign-in page. Public: it says what
    the form must ask for and nothing about the login itself.
    """
    config = await get_login_config()
    return {
        "auth_enabled": config.enabled,
        # Tells the login page to ask for a username too. Says nothing about
        # what the username is.
        "username_required": config.username_required,
        # No login exists yet: POST /api/auth/setup can create one.
        "setup_available": config.source == SOURCE_NONE,
        "message": "Authentication is required"
        if config.enabled
        else "Authentication is disabled",
    }


def _too_many_attempts(retry_after: int) -> RateLimitError:
    return RateLimitError(
        f"Too many failed attempts. Try again in {retry_after} seconds.",
        retry_after=retry_after,
    )


def _check_not_locked_out(key: str) -> None:
    retry_after = login_rate_limiter.retry_after(key)
    if retry_after:
        raise _too_many_attempts(retry_after)


def _count_failure(key: str) -> None:
    lockout = login_rate_limiter.record_failure(key)
    if lockout:
        raise _too_many_attempts(lockout)


async def _new_session(config: LoginConfig) -> LoginResponse:
    token, expires_at = await create_session(config.session_secret)
    return LoginResponse(
        token=token,
        expires_at=expires_at,
        expires_in=get_session_ttl_seconds(),
    )


@router.post("/login", response_model=LoginStartResponse)
async def login(payload: LoginRequest, request: Request):
    """
    Exchange the password for a session token. When the login has a username
    (``username_required`` in GET /api/auth/status) it must be sent too.

    A login with passkeys answers with ``second_step`` instead of a token:
    finish at POST /api/auth/login/passkey or /api/auth/login/recovery.

    The token is random, stored server-side as a hash and expires after
    OPEN_NOTEBOOK_SESSION_TTL_HOURS without use. Send it as
    ``Authorization: Bearer <token>``. Repeated wrong attempts from one
    client are answered with 429 and a Retry-After header.
    """
    # Read past the cache: a login created a moment ago must work at once.
    config = await get_login_config(fresh=True)
    if not config.enabled:
        raise InvalidInputError("Authentication is disabled; no login is required")

    key = client_key(request)
    _check_not_locked_out(key)

    if not await auth_login.check_credentials(
        config, payload.username, payload.password
    ):
        _count_failure(key)
        raise AuthenticationError(
            "Invalid username or password"
            if config.username_required
            else "Invalid password"
        )

    if config.second_step:
        # The password was right, which is not enough: no session yet, and
        # the failure count stays until the second step has answered.
        step = await auth_passkeys.begin_second_step(request.headers.get("origin"))
        return LoginStartResponse(
            second_step=SecondStepChallenge(
                token=step.token,
                expires_in=auth_passkeys.CHALLENGE_TTL_SECONDS,
                passkey_options=step.passkey_options,
                passkey_origins=step.passkey_origins,
            )
        )

    login_rate_limiter.record_success(key)
    session = await _new_session(config)
    return LoginStartResponse(
        token=session.token,
        expires_at=session.expires_at,
        expires_in=session.expires_in,
    )


async def _second_step_login(request: Request) -> tuple[LoginConfig, str]:
    """The login a second step belongs to, and the client it is counted against."""
    config = await get_login_config(fresh=True)
    if config.source != SOURCE_DATABASE or not config.second_step:
        raise InvalidInputError("This login has no second step.")
    key = client_key(request)
    _check_not_locked_out(key)
    return config, key


@router.post("/login/passkey", response_model=LoginResponse)
async def login_with_passkey(payload: PasskeySignInRequest, request: Request):
    """
    Second step of a sign-in: the passkey's answer to ``passkey_options``
    from POST /api/auth/login. The token works once.
    """
    config, key = await _second_step_login(request)
    try:
        await auth_passkeys.finish_with_passkey(
            payload.second_step_token, payload.credential
        )
    except AuthenticationError:
        _count_failure(key)
        raise
    login_rate_limiter.record_success(key)
    return await _new_session(config)


@router.post("/login/recovery", response_model=LoginResponse)
async def login_with_recovery_code(
    payload: RecoveryCodeSignInRequest, request: Request
):
    """
    Second step of a sign-in without a passkey: one unused recovery code.
    Each code works once.
    """
    config, key = await _second_step_login(request)
    try:
        await auth_passkeys.finish_with_recovery_code(
            payload.second_step_token, payload.code
        )
    except AuthenticationError:
        _count_failure(key)
        raise
    login_rate_limiter.record_success(key)
    return await _new_session(config)


@router.post("/logout", response_model=LogoutResponse)
async def logout(request: Request):
    """
    Revoke the session token this request was sent with.

    A request authenticated with the raw password (deprecated) has no session
    to revoke and gets ``revoked: false``.
    """
    config = await get_login_config()
    scheme, _, credentials = request.headers.get("Authorization", "").partition(" ")
    if (
        not config.enabled
        or scheme.lower() != "bearer"
        or not looks_like_session_token(credentials)
    ):
        return LogoutResponse(revoked=False)

    return LogoutResponse(
        revoked=await revoke_session(credentials, config.session_secret)
    )


@router.post("/sessions/revoke-all", response_model=RevokeAllSessionsResponse)
async def revoke_all(request: Request):
    """
    Sign out everywhere: end every session, this one included. For a browser
    that was lost or left signed in somewhere; signing in again needs the
    password (and the passkey, if there is one).
    """
    config = await get_login_config()
    if not config.enabled:
        raise InvalidInputError("Authentication is disabled; there are no sessions")
    revoked = await revoke_all_sessions()
    logger.info(f"Signed out everywhere: {revoked} session(s) ended.")
    return RevokeAllSessionsResponse(revoked=revoked)


@router.post("/setup", response_model=LoginResponse)
async def setup_login(payload: LoginSetupRequest, request: Request):
    """
    Create the instance's login and sign in with it.

    Works once, while no login exists, and needs the one-time setup code the
    API wrote to ``login-setup-code`` in its data folder: until a login exists
    the instance is open, so creating one must take more than reaching the
    page. The password is stored only as a salted scrypt hash.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(_SET_IN_CONFIGURATION)
    if config.source == SOURCE_DATABASE:
        raise ConflictError("A login already exists. Sign in to change it.")

    key = client_key(request)
    _check_not_locked_out(key)
    # Makes sure there is a code to compare with (the file may have been
    # removed by hand); a code written just now cannot match this request.
    auth_login.ensure_setup_code()
    if not auth_login.setup_code_matches(payload.setup_code):
        _count_failure(key)
        raise AuthenticationError("The setup code is not correct.")

    await auth_login.create_login(payload.username, payload.password)
    login_rate_limiter.record_success(key)
    return await _new_session(await get_login_config(fresh=True))


@router.get("/account", response_model=LoginAccountResponse)
async def get_login_account():
    """Where the login comes from, for the Settings page. Never the password."""
    config = await get_login_config(fresh=True)
    setup_available = config.source == SOURCE_NONE
    return LoginAccountResponse(
        source=config.source,  # type: ignore[arg-type]
        username=config.username,
        can_change=config.source == SOURCE_DATABASE,
        setup_available=setup_available,
        setup_code_path=auth_login.ensure_setup_code() if setup_available else None,
        password_min_length=MIN_PASSWORD_LENGTH,
    )


@router.put("/account", response_model=LoginResponse)
async def change_login_account(payload: LoginChangeRequest, request: Request):
    """
    Change the username, the password or both. Asks for the current password
    again, signs every session out and answers with a new session for this
    client.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(_SET_IN_CONFIGURATION)
    if config.source != SOURCE_DATABASE:
        raise InvalidInputError("There is no login to change yet.")

    key = client_key(request)
    _check_not_locked_out(key)
    try:
        await auth_login.change_login(
            payload.current_password,
            new_username=(payload.new_username or "").strip() or None,
            new_password=payload.new_password or None,
        )
    except AuthenticationError:
        _count_failure(key)
        raise

    login_rate_limiter.record_success(key)
    return await _new_session(await get_login_config(fresh=True))


# --- passkeys: the second step ----------------------------------------------------


def _passkey_info(passkey: auth_passkeys.Passkey) -> PasskeyInfo:
    return PasskeyInfo(
        id=passkey.id,
        name=passkey.name,
        origin=passkey.origin,
        created=passkey.created,
        last_used=passkey.last_used,
    )


async def confirm_current_password(request: Request, password: Optional[str]) -> None:
    """
    Ask for the current password again before an action that a browser left
    signed in must not be able to take on its own (restoring a backup replaces
    every record, and the backup brings its own database code with it).

    Without a login there is nothing to confirm. Wrong answers count towards
    the same lockout as sign-in. They answer 400, not 401: the session is
    fine, only the typed password is wrong, and the page signs out on a 401.
    """
    config = await get_login_config(fresh=True)
    if config.source not in (SOURCE_DATABASE, SOURCE_ENVIRONMENT):
        return
    if not password:
        raise InvalidInputError("Enter the current password to confirm.")
    key = client_key(request)
    _check_not_locked_out(key)
    if not await auth_login.check_credentials(config, config.username, password):
        _count_failure(key)
        raise InvalidInputError("The current password is not correct.")
    login_rate_limiter.record_success(key)


async def _stored_login_with_password(request: Request, password: str) -> LoginConfig:
    """
    The stored login, once the current password has been typed again: a
    browser left signed in must not be enough to change how sign-in works.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(_SET_IN_CONFIGURATION)
    if config.source != SOURCE_DATABASE:
        raise InvalidInputError("Create the login first; passkeys are its second step.")
    key = client_key(request)
    _check_not_locked_out(key)
    if not await auth_login.check_credentials(config, config.username, password):
        _count_failure(key)
        raise AuthenticationError("The current password is not correct.")
    login_rate_limiter.record_success(key)
    return config


@router.get("/passkeys", response_model=PasskeyListResponse)
async def list_passkeys():
    """The login's passkeys and how many recovery codes are left."""
    config = await get_login_config(fresh=True)
    if config.source != SOURCE_DATABASE:
        return PasskeyListResponse(available=False)
    return PasskeyListResponse(
        available=True,
        passkeys=[_passkey_info(p) for p in await auth_passkeys.list_passkeys()],
        recovery_codes_left=await auth_passkeys.recovery_codes_left(),
        max_passkeys=auth_passkeys.MAX_PASSKEYS,
    )


@router.post("/passkeys/options", response_model=PasskeyRegistrationOptionsResponse)
async def passkey_registration_options(
    payload: CurrentPasswordRequest, request: Request
):
    """
    First half of adding a passkey: options for navigator.credentials.create().
    The passkey will work at the address the page is open at (the request's
    Origin), which must be https or localhost.
    """
    config = await _stored_login_with_password(request, payload.current_password)
    token, options = await auth_passkeys.begin_registration(
        config.username or "", request.headers.get("origin")
    )
    return PasskeyRegistrationOptionsResponse(registration_token=token, options=options)


@router.post("/passkeys", response_model=PasskeyAddedResponse)
async def add_passkey(payload: PasskeyRegistrationRequest):
    """
    Second half of adding a passkey. The first one switches the second step
    on: every other session is signed out, this client gets a new one, and
    the recovery codes are returned once.
    """
    passkey, codes = await auth_passkeys.finish_registration(
        payload.registration_token, payload.credential, payload.name
    )
    session = None
    if codes is not None:
        session = await _new_session(await get_login_config(fresh=True))
    return PasskeyAddedResponse(
        passkey=_passkey_info(passkey), recovery_codes=codes, session=session
    )


@router.post("/passkeys/{passkey_id}/remove", response_model=LoginResponse)
async def remove_passkey(
    passkey_id: str, payload: CurrentPasswordRequest, request: Request
):
    """
    Remove a passkey. Signs every session out and answers with a new one for
    this client. Removing the last one switches the second step off.
    """
    await _stored_login_with_password(request, payload.current_password)
    await auth_passkeys.remove_passkey(passkey_id)
    return await _new_session(await get_login_config(fresh=True))


@router.post("/recovery-codes", response_model=RecoveryCodesResponse)
async def new_recovery_codes(payload: CurrentPasswordRequest, request: Request):
    """Replace the recovery codes. The old ones stop working."""
    await _stored_login_with_password(request, payload.current_password)
    return RecoveryCodesResponse(
        recovery_codes=await auth_passkeys.regenerate_recovery_codes()
    )
