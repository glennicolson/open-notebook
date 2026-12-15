"""
Access keys for agents and API clients (ADR-028; api/access_keys.py).

- GET    /access-keys            your keys (admins: ``?everyone=true`` for all)
- POST   /access-keys            create one; the key is in the answer, once
- DELETE /access-keys/{key_id}   revoke (yours; admins: any)

Only from the app: an access key cannot create, list or revoke keys
(api/auth.py). Creating one asks for the current password again: a key
outlives the session that made it, so a stolen session must not be able to
mint one.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query, Request

from api import access_keys, audit, users
from api.auth_login import SOURCE_NONE, get_login_config
from api.models_accounts import (
    AccessKeyCreatedResponse,
    AccessKeyCreateRequest,
    AccessKeyInfo,
    AccessKeyListResponse,
)
from api.permissions import NB_VIEWER, require_notebooks_role
from api.principal import Principal, require_interactive
from api.routers.auth import confirm_identity
from open_notebook.exceptions import ConflictError, NotFoundError

router = APIRouter(prefix="/access-keys", tags=["access-keys"])


def _info(key: access_keys.AccessKey, names: Dict[str, str]) -> AccessKeyInfo:
    return AccessKeyInfo(
        id=key.id,
        name=key.name,
        hint=key.hint,
        scopes=list(key.scopes),  # type: ignore[arg-type]
        notebook_ids=list(key.notebook_ids) if key.notebook_ids is not None else None,
        expires_at=key.expires_at,
        created=key.created,
        last_used=key.last_used,
        expired=key.expired,
        user_id=key.user_id,
        username=names.get(key.user_id or "") if key.user_id else None,
    )


async def _names() -> Dict[str, str]:
    try:
        return {u.id: u.username for u in await users.list_users()}
    except Exception:
        return {}


@router.get("", response_model=AccessKeyListResponse)
async def list_keys(
    everyone: bool = Query(False, description="Admins: every account's keys"),
    principal: Principal = Depends(require_interactive),
):
    keys = await access_keys.list_access_keys(
        principal.user_id, everyone=everyone and principal.is_admin
    )
    names = await _names()
    return AccessKeyListResponse(keys=[_info(k, names) for k in keys])


@router.post("", response_model=AccessKeyCreatedResponse)
async def create_key(
    payload: AccessKeyCreateRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    Create an access key for your account. It can do at most what your role
    allows, limited further by its scopes and, optionally, to some notebooks.
    """
    config = await get_login_config(fresh=True)
    if config.source == SOURCE_NONE:
        raise ConflictError(
            "Without a login the API needs no key. Create a login first."
        )
    await confirm_identity(request, payload.current_password, payload.totp_code)
    if payload.notebook_ids is not None:
        await require_notebooks_role(principal, payload.notebook_ids, NB_VIEWER)
    expires: Optional[datetime] = None
    if payload.expires_in_days:
        expires = datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
    key, token = await access_keys.create_access_key(
        principal.user_id,
        principal.role,
        payload.name,
        payload.scopes,
        notebook_ids=[
            n if n.startswith("notebook:") else f"notebook:{n}"
            for n in payload.notebook_ids
        ]
        if payload.notebook_ids is not None
        else None,
        expires_at=expires,
    )
    await audit.record(
        "access_key.created",
        request=request,
        principal=principal,
        target=f"access_key:{key.id}",
        detail={
            "name": key.name,
            "scopes": list(key.scopes),
            "notebooks": len(key.notebook_ids) if key.notebook_ids else None,
            "expires": key.expires_at.isoformat() if key.expires_at else None,
        },
    )
    return AccessKeyCreatedResponse(key=_info(key, await _names()), token=token)


@router.delete("/{key_id}", response_model=AccessKeyInfo)
async def revoke_key(
    key_id: str,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Revoke a key: it stops working at once."""
    key = await access_keys.get_access_key(key_id)
    if key is None or (key.user_id != principal.user_id and not principal.is_admin):
        raise NotFoundError("Access key not found")
    await access_keys.revoke_access_key(key.id)
    await audit.record(
        "access_key.revoked",
        request=request,
        principal=principal,
        target=f"access_key:{key.id}",
        detail={"name": key.name},
    )
    return _info(key, await _names())
