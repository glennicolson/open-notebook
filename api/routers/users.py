"""
Managing user accounts (ADR-028). Admins only, signed in to the app (an
access key never reaches /api/users, api/auth.py).

- GET  /users                     every account
- POST /users                     create one, with a one-time setup code
- PATCH /users/{id}               display name, e-mail, role, disabled
- POST /users/{id}/setup-code     reset: a new setup code, the old password goes
- POST /users/{id}/sign-out       end every session of the account
- POST /users/{id}/delete         delete it; its notebooks go to another user
- GET  /users/directory           names for the share dialog (any signed-in user)

Making someone an admin, resetting a password and deleting an account ask
for the admin's current password again (as ADR-027 does for restore): a
browser left signed in must not be enough to take the instance.
"""

from typing import List

from fastapi import APIRouter, Depends, Request

from api import audit, auth_passkeys, users
from api.auth_login import SOURCE_DATABASE, SOURCE_ENVIRONMENT, get_login_config
from api.auth_sessions import revoke_user_sessions
from api.models_accounts import (
    SetupCodeRequest,
    SetupCodeResponse,
    SignedOutResponse,
    UserCreateRequest,
    UserDeleteRequest,
    UserDirectoryEntry,
    UserDirectoryResponse,
    UserInfo,
    UserListResponse,
    UserUpdateRequest,
)
from api.principal import (
    ROLE_ADMIN,
    Principal,
    require_interactive,
    require_interactive_admin,
)
from api.routers.auth import confirm_identity
from open_notebook.exceptions import ConflictError, InvalidInputError

router = APIRouter(prefix="/users", tags=["users"])

SETUP_PAGE = "/setup-account"


async def _accounts_in_force() -> None:
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_ENVIRONMENT:
        raise ConflictError(
            "The login is set with OPEN_NOTEBOOK_PASSWORD in the server's "
            "configuration. Remove it there and create the first account to "
            "manage several accounts."
        )
    if config.source != SOURCE_DATABASE:
        raise ConflictError(
            "Create the first account in Settings > Account > Login first."
        )


async def user_info(user: users.User) -> UserInfo:
    return UserInfo(
        id=user.id,
        username=user.username,
        display_name=user.name,
        email=user.email,
        role=user.role,  # type: ignore[arg-type]
        disabled=user.disabled,
        has_password=user.has_password,
        setup_pending=user.setup_pending,
        setup_code_expires=user.setup_code_expires if user.setup_pending else None,
        second_step=await auth_passkeys.has_second_step(user.id),
        sso=bool(user.oidc_subject),
        created=user.created,
        last_login=user.last_login,
    )


@router.get("", response_model=UserListResponse)
async def list_users(principal: Principal = Depends(require_interactive_admin)):
    await _accounts_in_force()
    return UserListResponse(
        users=[await user_info(u) for u in await users.list_users()]
    )


@router.get("/directory", response_model=UserDirectoryResponse)
async def user_directory(principal: Principal = Depends(require_interactive)):
    """Who a notebook can be shared with: enabled accounts, names only."""
    config = await get_login_config()
    if config.source != SOURCE_DATABASE:
        return UserDirectoryResponse(users=[])
    entries: List[UserDirectoryEntry] = [
        UserDirectoryEntry(id=u.id, username=u.username, display_name=u.name)
        for u in await users.list_users()
        if not u.disabled
    ]
    return UserDirectoryResponse(users=entries)


@router.post("", response_model=SetupCodeResponse)
async def create_user(
    payload: UserCreateRequest,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    """
    Create an account. Answers with a one-time setup code (shown once, valid
    for a week) that the person uses at /setup-account to choose a password.
    """
    await _accounts_in_force()
    if payload.role == ROLE_ADMIN:
        await confirm_identity(request, payload.current_password)
    user, code = await users.create_user(
        payload.username,
        payload.role,
        display_name=payload.display_name,
        email=payload.email,
    )
    await audit.record(
        "user.created",
        request=request,
        principal=principal,
        target=user.id,
        detail={"username": user.username, "role": user.role},
    )
    return SetupCodeResponse(
        user=await user_info(user), setup_code=code, setup_url_path=SETUP_PAGE
    )


@router.patch("/{user_id}", response_model=UserInfo)
async def update_user(
    user_id: str,
    payload: UserUpdateRequest,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    """Change an account. Disabling it signs it out everywhere."""
    await _accounts_in_force()
    before = await users.require_user(user_id)
    if before.id == principal.user_id and (
        payload.disabled or (payload.role and payload.role != ROLE_ADMIN)
    ):
        raise InvalidInputError(
            "You cannot disable your own account or take away your own admin role."
        )
    if payload.role == ROLE_ADMIN and before.role != ROLE_ADMIN:
        await confirm_identity(request, payload.current_password)
    user = await users.update_user(
        user_id,
        display_name=payload.display_name,
        email=payload.email or None,
        clear_email=payload.email == "",
        role=payload.role,
        disabled=payload.disabled,
    )
    changes = {
        key: value
        for key, value in {
            "role": payload.role if payload.role != before.role else None,
            "disabled": payload.disabled
            if payload.disabled is not None and payload.disabled != before.disabled
            else None,
        }.items()
        if value is not None
    }
    await audit.record(
        "user.updated",
        request=request,
        principal=principal,
        target=user.id,
        detail={"username": user.username, **changes},
    )
    return await user_info(user)


@router.post("/{user_id}/setup-code", response_model=SetupCodeResponse)
async def reset_user(
    user_id: str,
    payload: SetupCodeRequest,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    """
    A new one-time setup code for the account. Its password stops working at
    once and it is signed out everywhere; the person chooses a new password
    with the code. Its passkeys and app stay.
    """
    await _accounts_in_force()
    await confirm_identity(request, payload.current_password)
    user = await users.require_user(user_id)
    code = await users.issue_setup_code(user.id, reset_password=True)
    await audit.record(
        "user.setup_code",
        request=request,
        principal=principal,
        target=user.id,
        detail={"username": user.username},
    )
    return SetupCodeResponse(
        user=await user_info(await users.require_user(user.id)),
        setup_code=code,
        setup_url_path=SETUP_PAGE,
    )


@router.post("/{user_id}/sign-out", response_model=SignedOutResponse)
async def sign_out_user(
    user_id: str,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    """End every session of the account (its access keys keep working)."""
    await _accounts_in_force()
    user = await users.require_user(user_id)
    revoked = await revoke_user_sessions(user.id)
    await audit.record(
        "user.signed_out",
        request=request,
        principal=principal,
        target=user.id,
        detail={"username": user.username, "sessions": revoked},
    )
    return SignedOutResponse(revoked=revoked)


@router.post("/{user_id}/delete", response_model=SignedOutResponse)
async def delete_user(
    user_id: str,
    payload: UserDeleteRequest,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    """
    Delete the account. Its notebooks, sources, notes and chats go to
    ``reassign_to``; its sessions, passkeys, access keys and shares go away.
    """
    await _accounts_in_force()
    user = await users.require_user(user_id)
    if user.id == principal.user_id:
        raise InvalidInputError("You cannot delete your own account.")
    await confirm_identity(request, payload.current_password)
    await users.delete_user(user.id, payload.reassign_to)
    await audit.record(
        "user.deleted",
        request=request,
        principal=principal,
        target=user.id,
        detail={"username": user.username, "reassigned_to": payload.reassign_to},
    )
    return SignedOutResponse(revoked=0)
