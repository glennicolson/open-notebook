"""
Authentication router for Open Notebook API.

- GET  /auth/status:  whether a login is required, and what the form asks for
- POST /auth/login:   trade a username and password for a session token
- POST /auth/logout:  revoke the session token sent with the request
- POST /auth/setup:   create the first account (an admin), with the setup code
- POST /auth/setup-account: choose a password with a one-time code from an admin
- GET  /auth/account: the signed-in account
- PUT  /auth/account: change one's username or password
- PUT  /auth/profile: change one's display name and e-mail address
- GET  /auth/sessions, POST /auth/sessions/{id}/revoke,
  POST /auth/sessions/revoke-all: one's own sessions
- POST /auth/login/passkey, /auth/login/recovery, /auth/login/totp: the
  second step of a sign-in
- GET  /auth/passkeys, POST /auth/passkeys/options, POST /auth/passkeys,
  POST /auth/passkeys/{id}/remove, POST /auth/recovery-codes,
  POST /auth/totp/setup, /auth/totp/enable, /auth/totp/disable: managing it

Where the login lives and how it is checked: api/auth_login.py (ADR-025),
accounts: api/users.py (ADR-028). Passkeys and recovery codes:
api/auth_passkeys.py (ADR-026); authenticator apps: api/totp.py (ADR-030).
Access keys cannot reach any of this (api/auth.py).
"""

from typing import Optional

from fastapi import APIRouter, Depends, Request
from loguru import logger

from api import audit, auth_login, auth_passkeys, totp, users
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
    list_user_sessions,
    looks_like_session_token,
    revoke_session,
    revoke_user_session,
    revoke_user_sessions,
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
from api.models_accounts import (
    AccountSetupRequest,
    AuthStatusResponse,
    ProfileUpdateRequest,
    SessionEntry,
    SessionListResponse,
    TotpEnabledResponse,
    TotpEnableRequest,
    TotpSetupRequest,
    TotpSetupResponse,
    TotpSignInRequest,
)
from api.principal import (
    KIND_USER,
    Principal,
    get_principal,
    principal_from_scope,
    require_interactive,
)
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
    NotFoundError,
    RateLimitError,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_SET_IN_CONFIGURATION = (
    "The login is set with OPEN_NOTEBOOK_PASSWORD in the server's configuration. "
    "Remove it there to manage accounts in the app."
)


@router.get("/status", response_model=AuthStatusResponse)
async def get_auth_status():
    """
    Whether a login is required, for the sign-in page. Public: it says what
    the form must ask for and nothing about the accounts themselves.
    """
    config = await get_login_config()
    sso = None
    if config.source == SOURCE_DATABASE:
        try:
            from api import oidc

            sso = await oidc.public_info()
        except Exception as e:  # the form still works without the button
            logger.warning(f"Could not read the single sign-on settings: {e}")
    return {
        "auth_enabled": config.enabled,
        # Tells the login page to ask for a username too. Says nothing about
        # what the username is.
        "username_required": config.username_required,
        # No login exists yet: POST /api/auth/setup can create one.
        "setup_available": config.source == SOURCE_NONE,
        # Single sign-on offered on the sign-in page: its button label.
        "sso_available": sso is not None,
        "sso_name": sso,
        "message": "Authentication is required"
        if config.enabled
        else "Authentication is disabled",
    }


def _too_many_attempts(retry_after: int) -> RateLimitError:
    return RateLimitError(
        f"Too many failed attempts. Try again in {retry_after} seconds.",
        retry_after=retry_after,
    )


async def _check_not_locked_out(key: str) -> None:
    retry_after = await login_rate_limiter.check(key)
    if retry_after:
        raise _too_many_attempts(retry_after)


async def _count_failure(key: str) -> None:
    lockout = await login_rate_limiter.failure(key)
    if lockout:
        raise _too_many_attempts(lockout)


def _client(request: Request) -> Optional[str]:
    agent = request.headers.get("user-agent") or ""
    return agent[:200] or None


async def _new_session(
    config: LoginConfig,
    user_id: Optional[str] = None,
    method: str = "password",
    request: Optional[Request] = None,
) -> LoginResponse:
    token, expires_at = await create_session(
        config.session_secret,
        user_id=user_id,
        method=method,
        client=_client(request) if request is not None else None,
    )
    return LoginResponse(
        token=token,
        expires_at=expires_at,
        expires_in=get_session_ttl_seconds(),
    )


async def signed_in(request: Request, user: "users.User", method: str) -> LoginResponse:
    """Finish a sign-in of a database account: a session, the audit entry."""
    config = await get_login_config(fresh=True)
    await users.record_login(user.id)
    await audit.record(
        "auth.sign_in",
        request=request,
        actor_name=user.username,
        target=user.id,
        detail={"method": method},
    )
    session = await _new_session(config, user.id, method, request)
    # The audit row above has no actor id yet (the request was anonymous).
    return session


async def second_step_or_session(
    request: Request, user: "users.User", method: str
) -> LoginStartResponse:
    """After the first factor: ask for the second step, or sign in."""
    if await auth_passkeys.has_second_step(user.id):
        step = await auth_passkeys.begin_second_step(
            user.id, request.headers.get("origin"), totp=user.totp_enabled
        )
        return LoginStartResponse(
            second_step=SecondStepChallenge(
                token=step.token,
                expires_in=auth_passkeys.CHALLENGE_TTL_SECONDS,
                passkey_options=step.passkey_options,
                passkey_origins=step.passkey_origins,
                totp=step.totp,
            )
        )
    session = await signed_in(request, user, method)
    return LoginStartResponse(
        token=session.token,
        expires_at=session.expires_at,
        expires_in=session.expires_in,
    )


@router.post("/login", response_model=LoginStartResponse)
async def login(payload: LoginRequest, request: Request):
    """
    Exchange a username and password for a session token (the environment
    login without a username takes the password alone; see
    ``username_required`` in GET /api/auth/status).

    An account with a second step answers with ``second_step`` instead of a
    token: finish at POST /api/auth/login/passkey, /login/totp or
    /login/recovery.

    The token is random, stored server-side as a hash and expires after
    OPEN_NOTEBOOK_SESSION_TTL_HOURS without use. Send it as
    ``Authorization: Bearer <token>``. Repeated wrong attempts from one
    client are answered with 429 and a Retry-After header.
    """
    # Read past the cache: an account created a moment ago must work at once.
    config = await get_login_config(fresh=True)
    if not config.enabled:
        raise InvalidInputError("Authentication is disabled; no login is required")

    key = client_key(request)
    await _check_not_locked_out(key)

    if config.source == SOURCE_ENVIRONMENT:
        if not await auth_login.check_credentials(
            config, payload.username, payload.password
        ):
            await audit.record(
                "auth.sign_in_failed",
                request=request,
                outcome="failure",
                actor_name=payload.username or None,
            )
            await _count_failure(key)
            raise AuthenticationError(
                "Invalid username or password"
                if config.username_required
                else "Invalid password"
            )
        await login_rate_limiter.success(key)
        await audit.record(
            "auth.sign_in",
            request=request,
            actor_name="(configured login)",
            detail={"method": "password"},
        )
        session = await _new_session(config, None, "password", request)
        return LoginStartResponse(
            token=session.token,
            expires_at=session.expires_at,
            expires_in=session.expires_in,
        )

    try:
        user = await auth_login.authenticate_user(payload.username, payload.password)
    except AuthenticationError:
        # Right password, disabled account.
        await audit.record(
            "auth.sign_in_failed",
            request=request,
            outcome="failure",
            actor_name=payload.username,
            detail={"reason": "disabled"},
        )
        raise
    if user is None:
        await audit.record(
            "auth.sign_in_failed",
            request=request,
            outcome="failure",
            actor_name=(payload.username or "")[:64] or None,
        )
        await _count_failure(key)
        raise AuthenticationError("Invalid username or password")

    # With a second step the failure count stays until it has answered.
    if not await auth_passkeys.has_second_step(user.id):
        await login_rate_limiter.success(key)
    return await second_step_or_session(request, user, "password")


async def _second_step_login(request: Request) -> tuple[LoginConfig, str]:
    """The login a second step belongs to, and the client it is counted against."""
    config = await get_login_config(fresh=True)
    if config.source != SOURCE_DATABASE:
        raise InvalidInputError("This login has no second step.")
    key = client_key(request)
    await _check_not_locked_out(key)
    return config, key


async def _finish_second_step(
    request: Request, key: str, user_id: str, method: str
) -> LoginResponse:
    user = await users.get_user(user_id)
    if user is None or user.disabled:
        raise AuthenticationError(auth_passkeys.EXPIRED)
    await login_rate_limiter.success(key)
    return await signed_in(request, user, method)


@router.post("/login/passkey", response_model=LoginResponse)
async def login_with_passkey(payload: PasskeySignInRequest, request: Request):
    """
    Second step of a sign-in: the passkey's answer to ``passkey_options``
    from POST /api/auth/login. The token works once.
    """
    _, key = await _second_step_login(request)
    try:
        passkey = await auth_passkeys.finish_with_passkey(
            payload.second_step_token, payload.credential
        )
    except AuthenticationError:
        await audit.record(
            "auth.sign_in_failed",
            request=request,
            outcome="failure",
            detail={"method": "passkey"},
        )
        await _count_failure(key)
        raise
    return await _finish_second_step(request, key, passkey.user_id or "", "passkey")


@router.post("/login/recovery", response_model=LoginResponse)
async def login_with_recovery_code(
    payload: RecoveryCodeSignInRequest, request: Request
):
    """
    Second step of a sign-in without a passkey or the app: one unused
    recovery code. Each code works once.
    """
    _, key = await _second_step_login(request)
    try:
        user_id = await auth_passkeys.finish_with_recovery_code(
            payload.second_step_token, payload.code
        )
    except AuthenticationError:
        await audit.record(
            "auth.sign_in_failed",
            request=request,
            outcome="failure",
            detail={"method": "recovery_code"},
        )
        await _count_failure(key)
        raise
    return await _finish_second_step(request, key, user_id, "recovery_code")


@router.post("/login/totp", response_model=LoginResponse)
async def login_with_totp(payload: TotpSignInRequest, request: Request):
    """Second step of a sign-in: a six-digit code from the authenticator app."""
    _, key = await _second_step_login(request)
    try:
        user_id = await totp.finish_sign_in(payload.second_step_token, payload.code)
    except AuthenticationError:
        await audit.record(
            "auth.sign_in_failed",
            request=request,
            outcome="failure",
            detail={"method": "totp"},
        )
        await _count_failure(key)
        raise
    return await _finish_second_step(request, key, user_id, "totp")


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

    revoked = await revoke_session(credentials, config.session_secret)
    if revoked:
        await audit.record("auth.sign_out", request=request)
    return LogoutResponse(revoked=revoked)


# --- one's own sessions -----------------------------------------------------------


@router.post("/sessions/revoke-all", response_model=RevokeAllSessionsResponse)
async def revoke_all(
    request: Request, principal: Principal = Depends(require_interactive)
):
    """
    Sign out everywhere: end every session of this account, this one
    included. For a browser that was lost or left signed in somewhere;
    signing in again needs the password (and the second step, if any).
    """
    config = await get_login_config()
    if not config.enabled:
        raise InvalidInputError("Authentication is disabled; there are no sessions")
    revoked = await revoke_user_sessions(principal.user_id)
    await audit.record(
        "auth.sign_out_everywhere",
        request=request,
        principal=principal,
        detail={"sessions": revoked},
    )
    logger.info(f"Signed out everywhere: {revoked} session(s) ended.")
    return RevokeAllSessionsResponse(revoked=revoked)


@router.get("/sessions", response_model=SessionListResponse)
async def list_sessions(principal: Principal = Depends(require_interactive)):
    """This account's live sessions (browsers and clients signed in)."""
    config = await get_login_config()
    if not config.enabled:
        return SessionListResponse(sessions=[])
    rows = await list_user_sessions(principal.user_id)
    return SessionListResponse(
        sessions=[
            SessionEntry(**row, current=row["id"] == principal.session_id)
            for row in rows
        ]
    )


@router.post("/sessions/{session_id}/revoke", response_model=RevokeAllSessionsResponse)
async def revoke_one_session(
    session_id: str,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """End one of this account's sessions."""
    if not await revoke_user_session(principal.user_id, session_id):
        raise NotFoundError("Session not found")
    await audit.record(
        "auth.sign_out",
        request=request,
        principal=principal,
        detail={"session": "other"},
    )
    return RevokeAllSessionsResponse(revoked=1)


# --- creating accounts ----------------------------------------------------------


@router.post("/setup", response_model=LoginResponse)
async def setup_login(payload: LoginSetupRequest, request: Request):
    """
    Create the first account, an admin, and sign in with it.

    Works once, while no account exists, and needs the one-time setup code
    the API wrote to ``login-setup-code`` in its data folder: until a login
    exists the instance is open, so creating one must take more than reaching
    the page. The password is stored only as a salted scrypt hash. Notebooks
    made so far become this admin's.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(_SET_IN_CONFIGURATION)
    if config.source == SOURCE_DATABASE:
        raise ConflictError("A login already exists. Sign in to change it.")

    key = client_key(request)
    await _check_not_locked_out(key)
    # Makes sure there is a code to compare with (the file may have been
    # removed by hand); a code written just now cannot match this request.
    auth_login.ensure_setup_code()
    if not auth_login.setup_code_matches(payload.setup_code):
        await _count_failure(key)
        raise AuthenticationError("The setup code is not correct.")

    user = await auth_login.create_login(payload.username, payload.password)
    await login_rate_limiter.success(key)
    await audit.record(
        "auth.setup", request=request, actor_name=user.username, target=user.id
    )
    return await signed_in(request, user, "password")


@router.post("/setup-account", response_model=LoginStartResponse)
async def setup_account(payload: AccountSetupRequest, request: Request):
    """
    Choose a password with the one-time setup code an admin handed over (a
    new account, or a reset of a forgotten password), and sign in.
    """
    config = await get_login_config(fresh=True)
    if config.source != SOURCE_DATABASE:
        raise InvalidInputError("There are no accounts to set up here.")
    key = client_key(request)
    await _check_not_locked_out(key)
    try:
        user = await users.redeem_setup_code(
            payload.username, payload.setup_code, payload.password
        )
    except AuthenticationError:
        await _count_failure(key)
        raise
    await login_rate_limiter.success(key)
    await audit.record(
        "auth.password_changed",
        request=request,
        actor_name=user.username,
        target=user.id,
        detail={"with": "setup_code"},
    )
    return await second_step_or_session(request, user, "password")


# --- one's own account -------------------------------------------------------------


@router.get("/account", response_model=LoginAccountResponse)
async def get_login_account(request: Request):
    """The signed-in account and where the login comes from. Never a password."""
    config = await get_login_config(fresh=True)
    setup_available = config.source == SOURCE_NONE
    response = LoginAccountResponse(
        source=config.source,  # type: ignore[arg-type]
        username=config.username,
        can_change=False,
        setup_available=setup_available,
        setup_code_path=auth_login.ensure_setup_code() if setup_available else None,
        password_min_length=MIN_PASSWORD_LENGTH,
        role="admin",
    )
    if config.source != SOURCE_DATABASE:
        return response
    principal = await get_principal(request)
    if principal.kind != KIND_USER or not principal.user_id:
        return response
    user = await users.require_user(principal.user_id)
    response.username = user.username
    response.user_id = user.id
    response.display_name = user.name
    response.email = user.email
    response.role = user.role  # type: ignore[assignment]
    response.has_password = user.has_password
    response.can_change = user.has_password
    response.totp_enabled = user.totp_enabled
    return response


def _require_account(principal: Principal) -> str:
    if principal.kind != KIND_USER or not principal.user_id:
        raise InvalidInputError("Sign in with an account first.")
    return principal.user_id


@router.put("/account", response_model=LoginResponse)
async def change_login_account(
    payload: LoginChangeRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    Change one's username, password or both. Asks for the current password
    again, signs the account out everywhere and answers with a new session
    for this client.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(_SET_IN_CONFIGURATION)
    if config.source != SOURCE_DATABASE:
        raise InvalidInputError("There is no login to change yet.")
    user_id = _require_account(principal)

    key = client_key(request)
    await _check_not_locked_out(key)
    try:
        user = await auth_login.change_login(
            user_id,
            payload.current_password,
            new_username=(payload.new_username or "").strip() or None,
            new_password=payload.new_password or None,
        )
    except AuthenticationError:
        await _count_failure(key)
        raise

    await login_rate_limiter.success(key)
    await audit.record(
        "auth.password_changed",
        request=request,
        principal=principal,
        target=user.id,
        detail={
            "password": bool(payload.new_password),
            "username": bool(payload.new_username),
        },
    )
    return await _new_session(
        await get_login_config(fresh=True), user.id, "password", request
    )


@router.put("/profile", response_model=LoginAccountResponse)
async def update_profile(
    request: Request,
    payload: ProfileUpdateRequest,
    principal: Principal = Depends(require_interactive),
):
    """Change one's display name and e-mail address."""
    user_id = _require_account(principal)
    display = payload.display_name
    email = payload.email
    await users.update_user(
        user_id,
        display_name=display,
        email=email if email else None,
        clear_email=email == "",
    )
    return await get_login_account(request)


# --- the second step: passkeys, the app, recovery codes ------------------------------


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
    Ask for the caller's current password again before an action that a
    browser left signed in must not be able to take on its own (restoring a
    backup replaces every record, and the backup brings its own database code
    with it; creating an access key outlives the session).

    Without a login there is nothing to confirm. Wrong answers count towards
    the same lockout as sign-in. They answer 400, not 401: the session is
    fine, only the typed password is wrong, and the page signs out on a 401.
    """
    await confirm_identity(request, password)


async def confirm_identity(
    request: Request, password: Optional[str], totp_code: Optional[str] = None
) -> None:
    """
    ``confirm_current_password``, also accepting a code from the authenticator
    app for an account without a password (single sign-on only).
    """
    config = await get_login_config(fresh=True)
    if config.source not in (SOURCE_DATABASE, SOURCE_ENVIRONMENT):
        return
    principal = principal_from_scope(request) or await get_principal(request)
    key = client_key(request)
    await _check_not_locked_out(key)
    if config.source == SOURCE_ENVIRONMENT:
        if not password:
            raise InvalidInputError("Enter the current password to confirm.")
        ok = await auth_login.check_credentials(config, config.username, password)
    else:
        if principal.kind != KIND_USER or not principal.user_id:
            raise InvalidInputError("Sign in with an account first.")
        user = await users.require_user(principal.user_id)
        if user.has_password:
            if not password:
                raise InvalidInputError("Enter the current password to confirm.")
            ok = await auth_login.verify_user_password(user.id, password)
        elif user.totp_enabled and totp_code:
            ok = await totp.check_code(user.id, totp_code)
        else:
            raise InvalidInputError(
                "This needs your password. Ask an admin for a setup code to choose one."
            )
    if not ok:
        await _count_failure(key)
        raise InvalidInputError("The current password is not correct.")
    await login_rate_limiter.success(key)


async def _account_with_password(
    request: Request, principal: Principal, password: str
) -> str:
    """
    The signed-in account, once its current password has been typed again: a
    browser left signed in must not be enough to change how sign-in works.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(_SET_IN_CONFIGURATION)
    if config.source != SOURCE_DATABASE:
        raise InvalidInputError("Create the login first; passkeys are its second step.")
    user_id = _require_account(principal)
    key = client_key(request)
    await _check_not_locked_out(key)
    if not await auth_login.verify_user_password(user_id, password):
        await _count_failure(key)
        raise AuthenticationError("The current password is not correct.")
    await login_rate_limiter.success(key)
    return user_id


@router.get("/passkeys", response_model=PasskeyListResponse)
async def list_passkeys(principal: Principal = Depends(require_interactive)):
    """This account's passkeys, app and how many recovery codes are left."""
    config = await get_login_config(fresh=True)
    if config.source != SOURCE_DATABASE or principal.kind != KIND_USER:
        return PasskeyListResponse(available=False)
    user_id = principal.user_id or ""
    user = await users.require_user(user_id)
    return PasskeyListResponse(
        available=True,
        passkeys=[_passkey_info(p) for p in await auth_passkeys.list_passkeys(user_id)],
        recovery_codes_left=await auth_passkeys.recovery_codes_left(user_id),
        max_passkeys=auth_passkeys.MAX_PASSKEYS,
        totp_enabled=user.totp_enabled,
    )


@router.post("/passkeys/options", response_model=PasskeyRegistrationOptionsResponse)
async def passkey_registration_options(
    payload: CurrentPasswordRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    First half of adding a passkey: options for navigator.credentials.create().
    The passkey will work at the address the page is open at (the request's
    Origin), which must be https or localhost.
    """
    user_id = await _account_with_password(request, principal, payload.current_password)
    user = await users.require_user(user_id)
    token, options = await auth_passkeys.begin_registration(
        user_id, user.username, request.headers.get("origin")
    )
    return PasskeyRegistrationOptionsResponse(registration_token=token, options=options)


@router.post("/passkeys", response_model=PasskeyAddedResponse)
async def add_passkey(
    payload: PasskeyRegistrationRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    Second half of adding a passkey. The account's first second step switches
    it on: every other session of the account is signed out, this client gets
    a new one, and the recovery codes are returned once.
    """
    passkey, codes = await auth_passkeys.finish_registration(
        payload.registration_token, payload.credential, payload.name
    )
    if passkey.user_id != principal.user_id:
        # The token was made for another account's session.
        await auth_passkeys.remove_passkey(passkey.user_id or "", passkey.id)
        raise AuthenticationError(auth_passkeys.EXPIRED)
    await audit.record(
        "auth.second_step_changed",
        request=request,
        principal=principal,
        detail={"added": "passkey"},
    )
    session = None
    if codes is not None:
        session = await _new_session(
            await get_login_config(fresh=True), passkey.user_id, "passkey", request
        )
    return PasskeyAddedResponse(
        passkey=_passkey_info(passkey), recovery_codes=codes, session=session
    )


@router.post("/passkeys/{passkey_id}/remove", response_model=LoginResponse)
async def remove_passkey(
    passkey_id: str,
    payload: CurrentPasswordRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    Remove a passkey. Signs the account out everywhere and answers with a new
    session for this client. Removing the last second step switches it off.
    """
    user_id = await _account_with_password(request, principal, payload.current_password)
    await auth_passkeys.remove_passkey(user_id, passkey_id)
    await audit.record(
        "auth.second_step_changed",
        request=request,
        principal=principal,
        detail={"removed": "passkey"},
    )
    return await _new_session(
        await get_login_config(fresh=True), user_id, "password", request
    )


@router.post("/recovery-codes", response_model=RecoveryCodesResponse)
async def new_recovery_codes(
    payload: CurrentPasswordRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Replace the recovery codes. The old ones stop working."""
    user_id = await _account_with_password(request, principal, payload.current_password)
    codes = await auth_passkeys.regenerate_recovery_codes(user_id)
    await audit.record(
        "auth.second_step_changed",
        request=request,
        principal=principal,
        detail={"recovery_codes": "replaced"},
    )
    return RecoveryCodesResponse(recovery_codes=codes)


@router.post("/totp/setup", response_model=TotpSetupResponse)
async def totp_setup(
    payload: TotpSetupRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    First half of adding an authenticator app: the secret and a QR code to
    scan. Nothing changes until POST /api/auth/totp/enable confirms a code.
    """
    user_id = await _account_with_password(request, principal, payload.current_password)
    user = await users.require_user(user_id)
    setup = await totp.begin_setup(user_id, user.username)
    return TotpSetupResponse(
        setup_token=setup.token,
        secret=setup.secret,
        otpauth_uri=setup.uri,
        qr_svg=setup.qr_svg,
    )


@router.post("/totp/enable", response_model=TotpEnabledResponse)
async def totp_enable(
    payload: TotpEnableRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Switch the app on with a code it shows. The first second step returns
    the recovery codes (once) and a new session for this client."""
    user_id = _require_account(principal)
    codes = await totp.finish_setup(user_id, payload.setup_token, payload.code)
    await audit.record(
        "auth.second_step_changed",
        request=request,
        principal=principal,
        detail={"added": "totp"},
    )
    session = None
    if codes is not None:
        session = await _new_session(
            await get_login_config(fresh=True), user_id, "totp", request
        )
    return TotpEnabledResponse(recovery_codes=codes, session=session)


@router.post("/totp/disable", response_model=LoginResponse)
async def totp_disable(
    payload: CurrentPasswordRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Remove the authenticator app. Signs the account out everywhere and
    answers with a new session for this client."""
    user_id = await _account_with_password(request, principal, payload.current_password)
    await totp.disable(user_id)
    await audit.record(
        "auth.second_step_changed",
        request=request,
        principal=principal,
        detail={"removed": "totp"},
    )
    return await _new_session(
        await get_login_config(fresh=True), user_id, "password", request
    )
