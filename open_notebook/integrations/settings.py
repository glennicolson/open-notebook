"""Settings for email and calendar integrations (no secrets here).

Passwords live in the credential system (scopes ``smtp`` and ``caldav``).
"""

from typing import ClassVar, Optional

from pydantic import Field

from open_notebook.domain.base import RecordModel


class IntegrationSettings(RecordModel):
    record_id: ClassVar[str] = "open_notebook:integration_settings"
    smtp_host: Optional[str] = Field(None, description="SMTP server host name")
    smtp_port: Optional[int] = Field(587, description="SMTP port")
    smtp_security: Optional[str] = Field(
        "starttls", description="'starttls', 'ssl' or 'none'"
    )
    smtp_username: Optional[str] = None
    smtp_from: Optional[str] = Field(None, description="Sender address")
    smtp_sender_name: Optional[str] = Field("Open Notebook")
    caldav_url: Optional[str] = Field(
        None, description="CalDAV calendar collection URL (events are PUT there)"
    )
    caldav_username: Optional[str] = None
