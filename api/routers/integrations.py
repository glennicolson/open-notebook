"""Email (SMTP), calendar (CalDAV / ICS) and outgoing webhooks."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api.permissions import acting_user_id, require_admin
from open_notebook.domain import service_secret
from open_notebook.exceptions import InvalidInputError
from open_notebook.integrations import calendar, email, webhooks
from open_notebook.integrations.settings import IntegrationSettings

# Email, calendar and webhook settings are the instance's: admins only,
# except turning an event into an .ics file.
router = APIRouter()
ADMIN = [Depends(require_admin)]


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, datetime) else str(value)


# --- email and calendar settings -------------------------------------------------


class IntegrationSettingsResponse(BaseModel):
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: Optional[str] = None
    smtp_from: Optional[str] = None
    smtp_sender_name: Optional[str] = None
    smtp_password_set: bool = False
    caldav_url: Optional[str] = None
    caldav_username: Optional[str] = None
    caldav_password_set: bool = False


class IntegrationSettingsUpdate(BaseModel):
    smtp_host: Optional[str] = Field(None, max_length=255)
    smtp_port: Optional[int] = Field(None, ge=1, le=65535)
    smtp_security: Optional[Literal["starttls", "ssl", "none"]] = None
    smtp_username: Optional[str] = Field(None, max_length=255)
    smtp_from: Optional[str] = Field(None, max_length=255)
    smtp_sender_name: Optional[str] = Field(None, max_length=100)
    smtp_password: Optional[str] = Field(
        None, max_length=500, description="Write-only; empty string removes it"
    )
    caldav_url: Optional[str] = Field(None, max_length=2000)
    caldav_username: Optional[str] = Field(None, max_length=255)
    caldav_password: Optional[str] = Field(
        None, max_length=500, description="Write-only; empty string removes it"
    )


async def _settings_response(settings: Any) -> IntegrationSettingsResponse:
    smtp_names = await service_secret.secret_names(email.SECRET_SCOPE)
    caldav_names = await service_secret.secret_names(calendar.SECRET_SCOPE)
    return IntegrationSettingsResponse(
        smtp_host=settings.smtp_host,
        smtp_port=int(settings.smtp_port or 587),
        smtp_security=settings.smtp_security or "starttls",
        smtp_username=settings.smtp_username,
        smtp_from=settings.smtp_from,
        smtp_sender_name=settings.smtp_sender_name,
        smtp_password_set="password" in smtp_names,
        caldav_url=settings.caldav_url,
        caldav_username=settings.caldav_username,
        caldav_password_set="password" in caldav_names,
    )


def _clean_host(value: str) -> str:
    host = value.strip().lower()
    if not host or any(c in host for c in "/:@ \t\r\n") or len(host) > 253:
        raise InvalidInputError(
            "Enter the SMTP server's host name, e.g. smtp.example.com"
        )
    return host


@router.get(
    "/integrations/settings",
    dependencies=ADMIN,
    response_model=IntegrationSettingsResponse,
)
async def get_integration_settings():
    return await _settings_response(await IntegrationSettings.get_instance())


@router.put(
    "/integrations/settings",
    dependencies=ADMIN,
    response_model=IntegrationSettingsResponse,
)
async def update_integration_settings(body: IntegrationSettingsUpdate):
    from open_notebook.utils.url_validation import validate_url

    settings: Any = await IntegrationSettings.get_instance()
    given = body.model_fields_set
    old_smtp_host = settings.smtp_host
    old_caldav_url = settings.caldav_url
    if "smtp_host" in given:
        settings.smtp_host = _clean_host(body.smtp_host) if body.smtp_host else None
    if "smtp_from" in given:
        settings.smtp_from = (
            email.check_address(body.smtp_from) if body.smtp_from else None
        )
    for field in ("smtp_port", "smtp_security", "smtp_username", "smtp_sender_name"):
        if field in given and getattr(body, field) is not None:
            setattr(settings, field, getattr(body, field))
    if "caldav_url" in given:
        if body.caldav_url:
            try:
                await validate_url(body.caldav_url, "CalDAV")
            except ValueError as e:
                raise InvalidInputError(str(e)) from e
        settings.caldav_url = body.caldav_url or None
    if "caldav_username" in given:
        settings.caldav_username = body.caldav_username or None
    await settings.update()
    # A saved password must not follow a new address unless entered again
    # (ADR-027).
    if settings.smtp_host != old_smtp_host and "smtp_password" not in given:
        await service_secret.set_secret(email.SECRET_SCOPE, "password", None)
    if settings.caldav_url != old_caldav_url and "caldav_password" not in given:
        await service_secret.set_secret(calendar.SECRET_SCOPE, "password", None)
    if "smtp_password" in given:
        await service_secret.set_secret(
            email.SECRET_SCOPE, "password", body.smtp_password or None
        )
    if "caldav_password" in given:
        await service_secret.set_secret(
            calendar.SECRET_SCOPE, "password", body.caldav_password or None
        )
    return await _settings_response(settings)


class TestEmailRequest(BaseModel):
    to: str = Field(..., max_length=255)


@router.post("/integrations/email/test", dependencies=ADMIN)
async def send_test_email(body: TestEmailRequest):
    """Send a short test message with the saved SMTP settings."""
    result = await email.send_email(
        [body.to],
        "Open Notebook test email",
        "This is a test message from Open Notebook. Email sending works.",
    )
    return {"message": "Sent", "recipients": result["recipients"]}


class CalendarEventRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    start: str
    end: Optional[str] = None
    description: Optional[str] = Field(None, max_length=5000)
    location: Optional[str] = Field(None, max_length=300)


@router.post("/integrations/calendar/ics")
async def download_ics(body: CalendarEventRequest):
    """An .ics file for any calendar app (nothing leaves the server)."""
    event = calendar.build_ics(
        body.title, body.start, body.end, body.description or "", body.location or ""
    )
    return Response(
        content=event["ics"],
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{event["filename"]}"'},
    )


# --- webhooks ------------------------------------------------------------------------


class WebhookEventInfo(BaseModel):
    name: str
    description: str


class WebhookResponse(BaseModel):
    id: str
    name: str
    url: str
    events: List[str]
    enabled: bool = True
    last_status: Optional[str] = None
    last_delivery_at: Optional[str] = None
    created: Optional[str] = None


class WebhookCreated(WebhookResponse):
    secret: str = Field(..., description="Signing secret; shown only now")


class WebhookCreate(BaseModel):
    name: str = Field("Webhook", max_length=100)
    url: str = Field(..., max_length=2000)
    events: List[str] = Field(..., min_length=1)


class WebhookUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    url: Optional[str] = Field(None, max_length=2000)
    events: Optional[List[str]] = None
    enabled: Optional[bool] = None


class DeliveryResponse(BaseModel):
    id: str
    delivery_id: str
    event: str
    status: str
    attempts: List[Dict[str, Any]] = []
    created: Optional[str] = None
    updated: Optional[str] = None


def _webhook(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "url": row["url"],
        "events": list(row.get("events") or []),
        "enabled": bool(row.get("enabled", True)),
        "last_status": row.get("last_status"),
        "last_delivery_at": _iso(row.get("last_delivery_at")),
        "created": _iso(row.get("created")),
    }


@router.get(
    "/webhooks/events", dependencies=ADMIN, response_model=List[WebhookEventInfo]
)
async def list_webhook_events():
    return [
        WebhookEventInfo(name=name, description=text)
        for name, text in webhooks.EVENTS.items()
    ]


@router.get("/webhooks", dependencies=ADMIN, response_model=List[WebhookResponse])
async def list_webhooks():
    return [WebhookResponse(**_webhook(r)) for r in await webhooks.list_webhooks()]


@router.post("/webhooks", dependencies=ADMIN, response_model=WebhookCreated)
async def create_webhook(body: WebhookCreate):
    row, secret = await webhooks.create_webhook(
        body.name, body.url, body.events, created_by=acting_user_id()
    )
    return WebhookCreated(**_webhook(row), secret=secret)


@router.put(
    "/webhooks/{webhook_id}", dependencies=ADMIN, response_model=WebhookResponse
)
async def update_webhook(webhook_id: str, body: WebhookUpdate):
    row = await webhooks.update_webhook(webhook_id, body.model_dump(exclude_unset=True))
    return WebhookResponse(**_webhook(row))


@router.delete("/webhooks/{webhook_id}", dependencies=ADMIN)
async def delete_webhook(webhook_id: str):
    await webhooks.delete_webhook(webhook_id)
    return {"message": "Webhook deleted"}


@router.post("/webhooks/{webhook_id}/rotate-secret", dependencies=ADMIN)
async def rotate_webhook_secret(webhook_id: str):
    """Issue a new signing secret (shown only now)."""
    await webhooks.get_webhook(webhook_id)
    return {"secret": await webhooks.rotate_secret(webhook_id)}


@router.post("/webhooks/{webhook_id}/test", dependencies=ADMIN)
async def test_webhook(webhook_id: str):
    """Send one signed webhook.test event now and report the answer."""
    result = await webhooks.send_test(webhook_id)
    return {
        "status": result["status"],
        "http_status": result.get("status_code"),
        "error": result.get("error"),
        "duration_ms": result.get("duration_ms"),
    }


@router.get(
    "/webhooks/{webhook_id}/deliveries",
    dependencies=ADMIN,
    response_model=List[DeliveryResponse],
)
async def list_webhook_deliveries(webhook_id: str, limit: int = 50):
    rows = await webhooks.list_deliveries(webhook_id, limit)
    return [
        DeliveryResponse(
            id=str(r["id"]),
            delivery_id=r.get("delivery_id") or "",
            event=r.get("event") or "",
            status=r.get("status") or "pending",
            attempts=list(r.get("attempts") or []),
            created=_iso(r.get("created")),
            updated=_iso(r.get("updated")),
        )
        for r in rows
    ]
