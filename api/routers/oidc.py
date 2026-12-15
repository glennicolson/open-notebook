"""
Single sign-on (ADR-030; api/oidc.py).

- POST /auth/oidc/start      the provider's sign-in address (public)
- POST /auth/oidc/callback   finish: a session, or the second step (public)
- GET/PUT/DELETE /auth/oidc/config   the provider settings (admins, in the app)

Access keys never reach these (api/auth.py refuses /api/auth for keys).
"""

from fastapi import APIRouter, Depends, Query, Request

from api import audit, oidc
from api.auth_login import SOURCE_DATABASE, get_login_config
from api.login_rate_limit import client_key, login_rate_limiter
from api.models import LoginStartResponse
from api.models_accounts import (
    OidcCallbackRequest,
    OidcConfigRequest,
    OidcConfigResponse,
    OidcStartResponse,
)
from api.principal import Principal, require_interactive_admin
from api.routers.auth import (
    _check_not_locked_out,
    _count_failure,
    confirm_identity,
    second_step_or_session,
)
from open_notebook.exceptions import AuthenticationError, ConflictError

router = APIRouter(prefix="/auth/oidc", tags=["auth"])


async def _accounts() -> None:
    config = await get_login_config(fresh=True)
    if config.source != SOURCE_DATABASE:
        raise ConflictError(
            "Single sign-on needs accounts. Create the first account first."
        )


@router.post("/start", response_model=OidcStartResponse)
async def oidc_start(
    request: Request,
    redirect_uri: str = Query(
        ..., max_length=2000, description="This app's /auth/oidc/callback address"
    ),
):
    await _accounts()
    await _check_not_locked_out(client_key(request))
    return OidcStartResponse(authorization_url=await oidc.start(redirect_uri))


@router.post("/callback", response_model=LoginStartResponse)
async def oidc_callback(payload: OidcCallbackRequest, request: Request):
    await _accounts()
    key = client_key(request)
    await _check_not_locked_out(key)
    try:
        user = await oidc.callback(payload.code, payload.state)
    except AuthenticationError:
        await audit.record(
            "auth.sign_in_failed",
            request=request,
            outcome="failure",
            detail={"method": "sso"},
        )
        await _count_failure(key)
        raise
    await login_rate_limiter.success(key)
    return await second_step_or_session(request, user, "sso")


def _response(config: dict | None) -> OidcConfigResponse:
    if not config:
        return OidcConfigResponse(configured=False)
    return OidcConfigResponse(
        configured=True,
        enabled=bool(config.get("enabled")),
        display_name=str(config.get("display_name") or "Single sign-on"),
        issuer=str(config.get("issuer") or ""),
        client_id=str(config.get("client_id") or ""),
        has_client_secret=bool(config.get("client_secret")),
        allowed_domains=list(config.get("allowed_domains") or []),
        allowed_emails=list(config.get("allowed_emails") or []),
        auto_create=bool(config.get("auto_create")),
        default_role=config.get("default_role") or "viewer",
        redirect_path=oidc.CALLBACK_PATH,
    )


@router.get("/config", response_model=OidcConfigResponse)
async def get_oidc_config(principal: Principal = Depends(require_interactive_admin)):
    return _response(await oidc.load_config())


@router.put("/config", response_model=OidcConfigResponse)
async def set_oidc_config(
    payload: OidcConfigRequest,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    """Set up the provider. Asks for the admin's password again."""
    await _accounts()
    await confirm_identity(request, payload.current_password)
    config = await oidc.save_config(
        enabled=payload.enabled,
        display_name=payload.display_name,
        issuer=payload.issuer,
        client_id=payload.client_id,
        client_secret=payload.client_secret,
        allowed_domains=payload.allowed_domains,
        allowed_emails=payload.allowed_emails,
        auto_create=payload.auto_create,
        default_role=payload.default_role,
    )
    await audit.record(
        "oidc.changed",
        request=request,
        principal=principal,
        detail={
            "enabled": payload.enabled,
            "issuer": config.get("issuer"),
            "auto_create": payload.auto_create,
        },
    )
    return _response(config)


@router.delete("/config", response_model=OidcConfigResponse)
async def delete_oidc_config(
    request: Request, principal: Principal = Depends(require_interactive_admin)
):
    await oidc.remove_config()
    await audit.record(
        "oidc.changed", request=request, principal=principal, detail={"removed": True}
    )
    return OidcConfigResponse(configured=False)
