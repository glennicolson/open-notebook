"""SMTP sending (against a tiny in-process SMTP server) and calendar events
(ICS files, CalDAV PUT through httpx.MockTransport)."""

import socket
import socketserver
import threading

import httpx
import pytest

from open_notebook.exceptions import ExternalServiceError, InvalidInputError
from open_notebook.integrations import calendar, email
from open_notebook.observability import local_only


class _SmtpHandler(socketserver.StreamRequestHandler):
    """Just enough SMTP for smtplib: EHLO, AUTH PLAIN, MAIL, RCPT, DATA."""

    def send(self, line: str) -> None:
        self.wfile.write((line + "\r\n").encode())

    def handle(self) -> None:
        server = self.server
        self.send("220 test.invalid ESMTP")
        message: dict = {"rcpt": []}
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode().rstrip("\r\n")
            verb = line.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                self.send("250-test.invalid")
                self.send("250 AUTH PLAIN")
            elif verb == "AUTH":
                server.auth.append(line)  # type: ignore[attr-defined]
                ok = server.accept_login  # type: ignore[attr-defined]
                self.send("235 ok" if ok else "535 bad credentials")
            elif verb == "MAIL":
                message["from"] = line
                self.send("250 ok")
            elif verb == "RCPT":
                message["rcpt"].append(line)
                self.send("250 ok")
            elif verb == "DATA":
                self.send("354 go ahead")
                body = []
                while True:
                    data = self.rfile.readline().decode()
                    if data in (".\r\n", ".\n"):
                        break
                    body.append(data)
                message["data"] = "".join(body)
                server.messages.append(message)  # type: ignore[attr-defined]
                message = {"rcpt": []}
                self.send("250 queued")
            elif verb == "QUIT":
                self.send("221 bye")
                return
            else:
                self.send("250 ok")


@pytest.fixture
def smtp_server():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SmtpHandler)
    server.daemon_threads = True
    server.messages = []  # type: ignore[attr-defined]
    server.auth = []  # type: ignore[attr-defined]
    server.accept_login = True  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def config_for(server, username=""):
    return {
        "host": "127.0.0.1",
        "port": server.server_address[1],
        "security": "none",
        "username": username,
        "password": "test-password" if username else "",
        "sender": "notebook@example.org",
        "sender_name": "Open Notebook",
    }


def test_addresses_are_checked():
    assert email.check_address(" Ada <ada@example.org> ") == "ada@example.org"
    for bad in ("nope", "a@b", "x@example.org\r\nBcc: y@example.org", ""):
        with pytest.raises(InvalidInputError):
            email.check_address(bad)
    assert email.check_recipients(["a@example.org", "a@example.org"]) == [
        "a@example.org"
    ]
    with pytest.raises(InvalidInputError):
        email.check_recipients([f"u{i}@example.org" for i in range(21)])


def test_subject_cannot_inject_headers():
    message = email.build_message(
        "s@example.org", ["r@example.org"], "Hi\r\nBcc: evil@example.org", "Body"
    )
    assert message["Subject"] == "Hi Bcc: evil@example.org"
    assert message["Bcc"] is None


@pytest.mark.asyncio
async def test_send_through_smtp(smtp_server, _isolated_observability):
    result = await email.send_email(
        ["reader@example.org"],
        "Weekly research",
        "Hello from the test.",
        config=config_for(smtp_server, username="notebook"),
    )
    assert result["recipients"] == ["reader@example.org"]
    [message] = smtp_server.messages
    assert "reader@example.org" in message["rcpt"][0]
    assert "Subject: Weekly research" in message["data"]
    assert "Hello from the test." in message["data"]
    assert smtp_server.auth and smtp_server.auth[0].startswith("AUTH PLAIN")
    ledger = [e for e in _isolated_observability if e.get("provider") == "smtp"]
    assert ledger and ledger[-1]["success"] is True


@pytest.mark.asyncio
async def test_refused_login_is_reported(smtp_server):
    smtp_server.accept_login = False
    with pytest.raises(ExternalServiceError):
        await email.send_email(
            ["reader@example.org"],
            "S",
            "B",
            config=config_for(smtp_server, username="notebook"),
        )
    assert smtp_server.messages == []


@pytest.mark.asyncio
async def test_local_only_allows_a_local_smtp_server(smtp_server, monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    local_only.reset_cached_state()
    await email.send_email(["r@example.org"], "S", "B", config=config_for(smtp_server))
    assert len(smtp_server.messages) == 1


@pytest.mark.asyncio
async def test_local_only_refuses_a_hosted_smtp_server(monkeypatch):
    monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
    local_only.reset_cached_state()

    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    config = {
        "host": "smtp.example.com",
        "port": 587,
        "security": "starttls",
        "username": "",
        "password": "",
        "sender": "s@example.org",
    }
    with pytest.raises(local_only.LocalOnlyError):
        await email.send_email(["r@example.org"], "S", "B", config=config)


def test_ics_file():
    event = calendar.build_ics(
        "Review; notes, part 1",
        "2026-05-01T14:00:00+02:00",
        description="Line one\nLine two " + "x" * 120,
        location="Room 4",
        uid="fixed@open-notebook",
    )
    ics = event["ics"]
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "DTSTART:20260501T120000Z" in ics
    assert "DTEND:20260501T130000Z" in ics  # one hour by default
    assert "SUMMARY:Review\\; notes\\, part 1" in ics
    assert "DESCRIPTION:Line one\\nLine two" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert event["filename"] == "review--notes--part-1.ics"


@pytest.mark.parametrize(
    "start,end",
    [
        ("not a date", None),
        ("2026-05-01T14:00:00Z", "2026-05-01T13:00:00Z"),
        ("2026-05-01T00:00:00Z", "2026-07-01T00:00:00Z"),
    ],
)
def test_ics_rejects_bad_times(start, end):
    with pytest.raises(InvalidInputError):
        calendar.build_ics("Title", start, end)


@pytest.mark.asyncio
async def test_caldav_put(monkeypatch):
    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(201)

    event = calendar.build_ics("Call", "2026-05-01T09:00:00Z", uid="u1@open-notebook")
    config = {
        "url": "https://dav.example.com/cal/home/",
        "username": "reader",
        "password": "test-password",
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await calendar.caldav_create_event(event, config=config, client=client)
    request = seen[0]
    assert request.method == "PUT"
    assert str(request.url).startswith("https://dav.example.com/cal/home/")
    assert request.headers["If-None-Match"] == "*"
    assert request.headers["Authorization"].startswith("Basic ")
    assert request.content.decode() == event["ics"]
    assert result["uid"] == "u1@open-notebook"


@pytest.mark.asyncio
async def test_caldav_refused_login(monkeypatch):
    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    event = calendar.build_ics("Call", "2026-05-01T09:00:00Z")
    transport = httpx.MockTransport(lambda request: httpx.Response(401))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ExternalServiceError):
            await calendar.caldav_create_event(
                event,
                config={
                    "url": "https://dav.example.com/c/",
                    "username": "",
                    "password": "",
                },
                client=client,
            )
