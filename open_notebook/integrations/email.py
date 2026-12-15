"""Email by SMTP, for scheduled results and the agents' "send email" skill.

The server, port, security mode, user name and sender address are settings
(``open_notebook:integration_settings``); the password is a credential
(scope ``smtp``), encrypted and never returned. Gmail and Outlook work
through their SMTP servers with an app password (see the docs); their
proprietary APIs are not used.

Limits: at most ``MAX_RECIPIENTS`` recipients and ``MAX_BODY_CHARS`` of
text per message; addresses are checked so no header can be injected. In
local-only mode the SMTP server must be on a local address. Every send is
listed in the privacy ledger.
"""

import asyncio
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from typing import Any, Dict, List, Optional

from open_notebook.domain import service_secret
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
    NetworkError,
)
from open_notebook.integrations.settings import IntegrationSettings
from open_notebook.observability.destinations import Destination, classify_host
from open_notebook.observability.local_only import enforce_destination
from open_notebook.observability.recorder import PendingEvent, record_event

SECRET_SCOPE = "smtp"
MAX_RECIPIENTS = 20
MAX_BODY_CHARS = 200_000
MAX_SUBJECT_CHARS = 300
SMTP_TIMEOUT_SECONDS = 20.0
_ADDRESS_RE = re.compile(r"^[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+$")


def check_address(value: str) -> str:
    value = (value or "").strip()
    if "\r" in value or "\n" in value:
        raise InvalidInputError("An email address cannot contain line breaks")
    _, address = parseaddr(value)
    if not address or not _ADDRESS_RE.match(address):
        raise InvalidInputError(f"Not an email address: {value[:100]}")
    return address


def check_recipients(recipients: List[str]) -> List[str]:
    addresses = list(dict.fromkeys(check_address(r) for r in recipients if r))
    if not addresses:
        raise InvalidInputError("Add at least one recipient")
    if len(addresses) > MAX_RECIPIENTS:
        raise InvalidInputError(f"At most {MAX_RECIPIENTS} recipients per message")
    return addresses


def build_message(
    sender: str,
    recipients: List[str],
    subject: str,
    body: str,
    html: Optional[str] = None,
    sender_name: Optional[str] = None,
) -> EmailMessage:
    subject = " ".join((subject or "").split())[:MAX_SUBJECT_CHARS]
    if len(body or "") > MAX_BODY_CHARS:
        raise InvalidInputError(
            f"The message is too long (over {MAX_BODY_CHARS} characters)"
        )
    message = EmailMessage()
    message["From"] = formataddr((sender_name or "Open Notebook", sender))
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject or "(no subject)"
    message["Message-ID"] = make_msgid(domain=sender.split("@", 1)[-1])
    message.set_content(body or "")
    if html:
        message.add_alternative(html, subtype="html")
    return message


async def smtp_config() -> Dict[str, Any]:
    settings: Any = await IntegrationSettings.get_instance()
    if not settings.smtp_host or not settings.smtp_from:
        raise ConfigurationError(
            "Email is not set up. Add an SMTP server and sender address in "
            "Settings, Integrations."
        )
    return {
        "host": settings.smtp_host,
        "port": int(settings.smtp_port or 587),
        "security": settings.smtp_security or "starttls",
        "username": settings.smtp_username or "",
        "sender": check_address(settings.smtp_from),
        "sender_name": settings.smtp_sender_name or "Open Notebook",
        "password": await service_secret.get_secret(SECRET_SCOPE, "password") or "",
    }


def _send_blocking(
    config: Dict[str, Any], message: EmailMessage, to: List[str]
) -> None:
    context = ssl.create_default_context()
    smtp: smtplib.SMTP
    if config["security"] == "ssl":
        smtp = smtplib.SMTP_SSL(
            config["host"],
            config["port"],
            timeout=SMTP_TIMEOUT_SECONDS,
            context=context,
        )
    else:
        smtp = smtplib.SMTP(
            config["host"], config["port"], timeout=SMTP_TIMEOUT_SECONDS
        )
    with smtp:
        smtp.ehlo()
        if config["security"] == "starttls":
            smtp.starttls(context=context)
            smtp.ehlo()
        if config["username"]:
            smtp.login(config["username"], config["password"])
        smtp.send_message(message, from_addr=config["sender"], to_addrs=to)


async def send_email(
    to: List[str],
    subject: str,
    body: str,
    html: Optional[str] = None,
    *,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Send one message. Returns ``{"message_id", "recipients"}``."""
    config = config or await smtp_config()
    recipients = check_recipients(to)
    message = build_message(
        config["sender"], recipients, subject, body, html, config.get("sender_name")
    )
    host = str(config["host"])
    destination = Destination(host=host, is_local=await classify_host(host), url=None)
    await enforce_destination(
        destination, kind="fetch", provider="smtp", what="sending email"
    )
    started = time.perf_counter()
    error: Optional[BaseException] = None
    try:
        await asyncio.to_thread(_send_blocking, config, message, recipients)
    except smtplib.SMTPAuthenticationError as e:
        error = e
        raise ExternalServiceError(
            "The SMTP server refused the user name or password"
        ) from e
    except smtplib.SMTPException as e:
        error = e
        raise ExternalServiceError(f"The SMTP server refused the message: {e}") from e
    except (OSError, TimeoutError) as e:
        error = e
        raise NetworkError(f"Could not reach the SMTP server {host}: {e}") from e
    finally:
        record_event(
            PendingEvent(
                kind="fetch",
                provider="smtp",
                feature="email",
                dest_host=host,
                dest_is_local=destination.is_local,
                success=error is None,
                error_class=type(error).__name__ if error else None,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                input_payload=f"{subject}\n{body}",
            )
        )
    return {"message_id": message["Message-ID"], "recipients": recipients}
