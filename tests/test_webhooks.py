"""Outgoing webhooks: signing, address checks, queueing, retries, the log.

Deliveries go to httpx.MockTransport; the database is the in-memory
SurrealDB; secrets live in a dict instead of the credential store.
"""

import json
import socket
import time

import httpx
import pytest

from open_notebook.exceptions import InvalidInputError
from open_notebook.integrations import webhooks
from open_notebook.observability import local_only
from tests.memdb import memory_database


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = "10.0.0.5" if str(host).endswith("internal.test") else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    monkeypatch.delenv(webhooks.ALLOW_PRIVATE_ENV, raising=False)


@pytest.fixture
def secrets(monkeypatch):
    store: dict = {}

    async def get_secret(scope, name):
        return store.get((scope, name))

    async def set_secret(scope, name, value):
        if value:
            store[(scope, name)] = value
        else:
            store.pop((scope, name), None)

    monkeypatch.setattr(webhooks.service_secret, "get_secret", get_secret)
    monkeypatch.setattr(webhooks.service_secret, "set_secret", set_secret)
    return store


def test_signature_round_trip_and_tampering():
    body = b'{"event":"note.created"}'
    ts = str(int(time.time()))
    signature = webhooks.sign("whsec_test", ts, body)
    assert signature.startswith("sha256=")
    assert webhooks.verify_signature("whsec_test", ts, body, signature)
    assert not webhooks.verify_signature("whsec_other", ts, body, signature)
    assert not webhooks.verify_signature("whsec_test", ts, body + b" ", signature)
    old = str(int(time.time()) - 3600)
    assert not webhooks.verify_signature(
        "whsec_test", old, body, webhooks.sign("whsec_test", old, body)
    )
    assert not webhooks.verify_signature("whsec_test", "nope", body, signature)


@pytest.mark.asyncio
async def test_private_addresses_need_the_operator_switch(monkeypatch):
    assert await webhooks.check_url(" https://hooks.example.com/x ") == (
        "https://hooks.example.com/x"
    )
    for url in (
        "http://n8n.internal.test/webhook",
        "http://127.0.0.1:5678/hook",
        "http://169.254.169.254/latest",
    ):
        with pytest.raises(InvalidInputError):
            await webhooks.check_url(url)
    with pytest.raises(InvalidInputError):
        await webhooks.check_url("ftp://hooks.example.com/")
    monkeypatch.setenv(webhooks.ALLOW_PRIVATE_ENV, "true")
    assert await webhooks.check_url("http://n8n.internal.test/webhook")


def test_events_are_checked():
    assert webhooks.check_events(["note.created", "note.created"]) == ["note.created"]
    with pytest.raises(InvalidInputError):
        webhooks.check_events(["note.deleted"])
    with pytest.raises(InvalidInputError):
        webhooks.check_events([])


def recorder(statuses):
    """A receiver answering with the given statuses in turn."""
    seen = []

    def handler(request):
        seen.append(request)
        status = statuses[min(len(seen), len(statuses)) - 1]
        return httpx.Response(status, text="ok")

    return seen, httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_emit_queue_and_deliver_with_retries(secrets):
    async with memory_database():
        hook, secret = await webhooks.create_webhook(
            "Automation", "https://hooks.example.com/on", ["note.created"]
        )
        other, _ = await webhooks.create_webhook(
            "Other", "https://hooks.example.com/other", ["podcast.ready"]
        )
        assert secret.startswith("whsec_")
        submitted = []

        async def submit(delivery_id):
            submitted.append(delivery_id)

        queued = await webhooks.emit_event(
            "note.created", {"note_id": "note:1"}, submit=submit
        )
        assert queued == submitted and len(queued) == 1

        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)

        seen, client = recorder([503, 200])
        async with client:
            result = await webhooks.deliver(queued[0], client=client, sleep=fake_sleep)
        assert result["status"] == "delivered"
        assert [a["status_code"] for a in result["attempts"]] == [503, 200]
        assert sleeps == [webhooks.BACKOFF_SECONDS[1]]

        request = seen[-1]
        assert request.headers["X-OpenNotebook-Event"] == "note.created"
        body = request.content
        assert json.loads(body)["data"] == {"note_id": "note:1"}
        assert webhooks.verify_signature(
            secret,
            request.headers[webhooks.TIMESTAMP_HEADER],
            body,
            request.headers[webhooks.SIGNATURE_HEADER],
        )

        log = await webhooks.list_deliveries(str(hook["id"]))
        assert [(d["event"], d["status"]) for d in log] == [
            ("note.created", "delivered")
        ]
        assert await webhooks.list_deliveries(str(other["id"])) == []
        refreshed = await webhooks.get_webhook(str(hook["id"]))
        assert refreshed["last_status"] == "delivered"


@pytest.mark.asyncio
async def test_client_errors_are_not_retried(secrets):
    async with memory_database():
        await webhooks.create_webhook(
            "A", "https://hooks.example.com/a", ["note.created"]
        )

        async def submit(delivery_id):
            return None

        [delivery_id] = await webhooks.emit_event("note.created", {}, submit=submit)

        async def no_sleep(seconds):
            raise AssertionError("must not wait")

        seen, client = recorder([404])
        async with client:
            result = await webhooks.deliver(delivery_id, client=client, sleep=no_sleep)
        assert result["status"] == "failed" and len(seen) == 1


@pytest.mark.asyncio
async def test_gives_up_after_the_last_backoff(secrets):
    async with memory_database():
        await webhooks.create_webhook(
            "A", "https://hooks.example.com/a", ["note.created"]
        )

        async def submit(delivery_id):
            return None

        [delivery_id] = await webhooks.emit_event("note.created", {}, submit=submit)

        async def fake_sleep(seconds):
            return None

        seen, client = recorder([500])
        async with client:
            result = await webhooks.deliver(
                delivery_id, client=client, sleep=fake_sleep, backoff=(0, 1, 2)
            )
        assert result["status"] == "failed" and len(seen) == 3


@pytest.mark.asyncio
async def test_disabled_webhooks_get_no_events(secrets):
    async with memory_database():
        hook, _ = await webhooks.create_webhook(
            "A", "https://hooks.example.com/a", ["note.created"]
        )
        await webhooks.update_webhook(str(hook["id"]), {"enabled": False})

        async def submit(delivery_id):
            raise AssertionError("nothing to queue")

        assert await webhooks.emit_event("note.created", {}, submit=submit) == []


@pytest.mark.asyncio
async def test_emit_never_raises(monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("database down")

    monkeypatch.setattr(webhooks, "repo_query", broken)
    assert await webhooks.emit_event("note.created", {}) == []


@pytest.mark.asyncio
async def test_new_address_gets_a_new_secret(secrets):
    async with memory_database():
        hook, first = await webhooks.create_webhook(
            "A", "https://hooks.example.com/a", ["note.created"]
        )
        hook_id = str(hook["id"])
        await webhooks.update_webhook(hook_id, {"name": "Renamed"})
        assert secrets[("webhook", hook_id)] == first
        await webhooks.update_webhook(hook_id, {"url": "https://other.example.com/b"})
        assert secrets[("webhook", hook_id)] != first
        with pytest.raises(InvalidInputError):
            await webhooks.update_webhook(hook_id, {"url": "http://10.0.0.9/"})
        await webhooks.delete_webhook(hook_id)
        assert ("webhook", hook_id) not in secrets


@pytest.mark.asyncio
async def test_test_button_sends_one_signed_event(secrets):
    async with memory_database():
        hook, secret = await webhooks.create_webhook(
            "A", "https://hooks.example.com/a", ["note.created"]
        )
        seen, client = recorder([204])
        async with client:
            result = await webhooks.send_test(str(hook["id"]), client=client)
        assert result["status"] == "delivered" and result["status_code"] == 204
        assert seen[0].headers["X-OpenNotebook-Event"] == webhooks.TEST_EVENT
        log = await webhooks.list_deliveries(str(hook["id"]))
        assert log[0]["event"] == webhooks.TEST_EVENT


@pytest.mark.asyncio
async def test_local_only_mode_holds_deliveries(secrets, monkeypatch):
    async with memory_database():
        hook, secret = await webhooks.create_webhook(
            "A", "https://hooks.example.com/a", ["note.created"]
        )
        monkeypatch.setenv(local_only.LOCAL_ONLY_ENV, "true")
        local_only.reset_cached_state()
        seen, client = recorder([200])
        async with client:
            result = await webhooks.send_test(str(hook["id"]), client=client)
        assert result["status"] == "failed" and seen == []
