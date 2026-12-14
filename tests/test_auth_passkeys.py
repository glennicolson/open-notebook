"""Passkeys as the second step of the stored login (ADR-026).

Runs against an embedded SurrealDB with migrations 30 (sessions), 41
(auth_login) and 42 (passkeys) applied. ``SoftPasskey`` stands in for the
authenticator: it builds the same registration and sign-in answers a browser
hands over, signed with a real P-256 key, so the WebAuthn checks are real.
"""

import hashlib
import json
import os
from typing import Any, AsyncIterator, Optional

import cbor2
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from surrealdb import AsyncSurreal
from webauthn.helpers import bytes_to_base64url

from api import auth_login, auth_passkeys, auth_sessions
from api.auth import PasswordAuthMiddleware
from api.auth_login import load_stored_login as real_load_stored_login
from api.login_rate_limit import login_rate_limiter
from api.main import (
    authentication_error_handler,
    conflict_error_handler,
    invalid_input_error_handler,
    rate_limit_error_handler,
)
from api.routers import auth as auth_router
from open_notebook.backup import service as backup_service
from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.database.repository import parse_record_ids
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
    RateLimitError,
)

USERNAME = "Morgan"
PASSWORD = "a long enough passphrase"
SITE = "https://notebook.example.com"
LOCAL = "http://localhost:3000"
MIGRATIONS = (29, 40, 41)  # 30, 41, 42


class SoftPasskey:
    """A software authenticator for one site, as a browser would present it."""

    def __init__(self, origin: str = SITE, rp_id: Optional[str] = None) -> None:
        self.origin = origin
        self.rp_id = rp_id or origin.split("://", 1)[1].split(":", 1)[0]
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.sign_count = 0

    def _authenticator_data(self, with_credential: bool) -> bytes:
        flags = 0x01 | 0x04 | (0x40 if with_credential else 0)  # present, verified
        data = (
            hashlib.sha256(self.rp_id.encode()).digest()
            + bytes([flags])
            + self.sign_count.to_bytes(4, "big")
        )
        if with_credential:
            numbers = self.key.public_key().public_numbers()
            cose_key = cbor2.dumps(
                {
                    1: 2,
                    3: -7,
                    -1: 1,
                    -2: numbers.x.to_bytes(32, "big"),
                    -3: numbers.y.to_bytes(32, "big"),
                }
            )
            data += (
                bytes(16)
                + len(self.credential_id).to_bytes(2, "big")
                + self.credential_id
                + cose_key
            )
        return data

    def _client_data(self, kind: str, challenge: str) -> bytes:
        return json.dumps(
            {
                "type": kind,
                "challenge": challenge,
                "origin": self.origin,
                "crossOrigin": False,
            }
        ).encode()

    def register(self, options: dict) -> dict:
        client_data = self._client_data("webauthn.create", options["challenge"])
        attestation = cbor2.dumps(
            {
                "fmt": "none",
                "attStmt": {},
                "authData": self._authenticator_data(True),
            }
        )
        credential_id = bytes_to_base64url(self.credential_id)
        return {
            "id": credential_id,
            "rawId": credential_id,
            "type": "public-key",
            "authenticatorAttachment": "platform",
            "clientExtensionResults": {},
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "attestationObject": bytes_to_base64url(attestation),
                "transports": ["internal", "not-a-transport"],
            },
        }

    def answer(self, options: dict) -> dict:
        self.sign_count += 1
        client_data = self._client_data("webauthn.get", options["challenge"])
        authenticator_data = self._authenticator_data(False)
        signature = self.key.sign(
            authenticator_data + hashlib.sha256(client_data).digest(),
            ec.ECDSA(hashes.SHA256()),
        )
        credential_id = bytes_to_base64url(self.credential_id)
        return {
            "id": credential_id,
            "rawId": credential_id,
            "type": "public-key",
            "clientExtensionResults": {},
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(authenticator_data),
                "signature": bytes_to_base64url(signature),
            },
        }


@pytest.fixture(autouse=True)
def _fast_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_login, "_SCRYPT_N", 2**10)


@pytest_asyncio.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    manager = AsyncMigrationManager()
    database: Any
    async with AsyncSurreal("mem://") as database:
        await database.use("auth_passkeys", "test")
        for index in MIGRATIONS:
            await database.query(manager.up_migrations[index].sql)

        async def fake_repo_query(query: str, vars: Optional[dict] = None) -> Any:
            result = parse_record_ids(await database.query(query, vars))
            if isinstance(result, str):  # as repo_query does
                raise RuntimeError(f"{result} <- {query[:60]}")
            return result

        for module in (auth_login, auth_sessions, auth_passkeys, backup_service):
            monkeypatch.setattr(module, "repo_query", fake_repo_query)
        monkeypatch.setattr(auth_login, "load_stored_login", real_load_stored_login)
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "")
        monkeypatch.setenv("OPEN_NOTEBOOK_USERNAME", "")
        auth_login.invalidate_login_cache()
        auth_sessions.clear_session_cache()
        login_rate_limiter.reset()
        await auth_login.create_login(USERNAME, PASSWORD)
        yield database
        auth_login.invalidate_login_cache()
        auth_sessions.clear_session_cache()
        login_rate_limiter.reset()


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        PasswordAuthMiddleware,
        excluded_paths=[
            "/api/auth/status",
            "/api/auth/login",
            "/api/auth/login/passkey",
            "/api/auth/login/recovery",
            "/api/auth/setup",
        ],
    )
    app.add_exception_handler(RateLimitError, rate_limit_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(AuthenticationError, authentication_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(InvalidInputError, invalid_input_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(ConflictError, conflict_error_handler)  # type: ignore[arg-type]
    app.include_router(auth_router.router, prefix="/api")

    @app.get("/api/protected")
    async def protected() -> dict:
        return {"ok": True}

    return app


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test")


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _password_step(client: AsyncClient, origin: str = SITE) -> dict:
    response = await client.post(
        "/api/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"Origin": origin},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _add_passkey(
    client: AsyncClient, token: str, passkey: SoftPasskey, name: str = "Laptop"
) -> dict:
    headers = {**_bearer(token), "Origin": passkey.origin}
    options = await client.post(
        "/api/auth/passkeys/options",
        json={"current_password": PASSWORD},
        headers=headers,
    )
    assert options.status_code == 200, options.text
    body = options.json()
    added = await client.post(
        "/api/auth/passkeys",
        json={
            "registration_token": body["registration_token"],
            "credential": passkey.register(body["options"]),
            "name": name,
        },
        headers=headers,
    )
    assert added.status_code == 200, added.text
    return added.json()


async def _protected(client: AsyncClient, token: str) -> int:
    return (await client.get("/api/protected", headers=_bearer(token))).status_code


# --- the address ------------------------------------------------------------------


@pytest.mark.parametrize(
    "header, expected",
    [
        (
            "https://Notebook.Example.com",
            ("https://notebook.example.com", "notebook.example.com"),
        ),
        ("https://example.com:8443", ("https://example.com:8443", "example.com")),
        ("http://localhost:3000", ("http://localhost:3000", "localhost")),
        ("http://app.localhost:3000", ("http://app.localhost:3000", "app.localhost")),
    ],
)
def test_ceremony_origin_accepts_https_and_localhost(
    header: str, expected: tuple
) -> None:
    assert auth_passkeys.ceremony_origin(header) == expected


@pytest.mark.parametrize(
    "header",
    [
        "",
        None,
        "http://example.com",
        "http://192.168.1.20:8502",
        "https://10.0.0.5",
        "https://[::1]:3000",
        "ftp://example.com",
        "null",
    ],
)
def test_ceremony_origin_refuses_what_browsers_refuse(header: Optional[str]) -> None:
    with pytest.raises(InvalidInputError):
        auth_passkeys.ceremony_origin(header)


def test_recovery_codes_are_typed_forgivingly() -> None:
    code = auth_passkeys._new_recovery_code()
    assert len(code) == 19 and code.count("-") == 3
    assert not set(code.replace("-", "")) & set("01ilo")
    assert auth_passkeys._recovery_key(code) == auth_passkeys._recovery_key(
        " " + code.upper().replace("-", " ") + " "
    )
    assert auth_passkeys._recovery_key(code) != auth_passkeys._recovery_key(
        code[:-1] + "2x"
    )


def test_names_are_cleaned() -> None:
    assert auth_passkeys.clean_name("  My   MacBook ") == "My MacBook"
    assert auth_passkeys.clean_name("") == auth_passkeys.DEFAULT_NAME
    assert len(auth_passkeys.clean_name("x" * 500)) == auth_passkeys.MAX_NAME_LENGTH
    with pytest.raises(InvalidInputError):
        auth_passkeys.clean_name("bad\x07name")


# --- switching the second step on ------------------------------------------------


@pytest.mark.asyncio
async def test_without_passkeys_the_password_signs_in(db: Any) -> None:
    async with _client() as client:
        body = await _password_step(client)
        assert body["token"] and body["second_step"] is None
        assert await _protected(client, body["token"]) == 200
        listed = await client.get("/api/auth/passkeys", headers=_bearer(body["token"]))
        assert listed.json() == {
            "available": True,
            "passkeys": [],
            "recovery_codes_left": 0,
            "max_passkeys": auth_passkeys.MAX_PASSKEYS,
        }


@pytest.mark.asyncio
async def test_adding_a_passkey_needs_the_current_password(db: Any) -> None:
    async with _client() as client:
        token = (await _password_step(client))["token"]
        wrong = await client.post(
            "/api/auth/passkeys/options",
            json={"current_password": "not the password"},
            headers={**_bearer(token), "Origin": SITE},
        )
        assert wrong.status_code == 401
        unsigned = await client.post(
            "/api/auth/passkeys/options",
            json={"current_password": PASSWORD},
            headers={"Origin": SITE},
        )
        assert unsigned.status_code == 401
        assert await auth_passkeys.list_passkeys() == []


@pytest.mark.asyncio
async def test_first_passkey_switches_the_second_step_on(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        first = (await _password_step(client))["token"]
        other_device = (await _password_step(client))["token"]
        added = await _add_passkey(client, first, passkey)

        assert added["passkey"]["name"] == "Laptop"
        assert added["passkey"]["origin"] == SITE
        assert len(added["recovery_codes"]) == auth_passkeys.RECOVERY_CODE_COUNT
        # Sessions opened with the password alone are over; this client got a new one.
        assert await _protected(client, first) == 401
        assert await _protected(client, other_device) == 401
        assert await _protected(client, added["session"]["token"]) == 200

        stored = await auth_passkeys.list_passkeys()
        assert [p.transports for p in stored] == [("internal",)]
        assert (await auth_login.get_login_config(fresh=True)).second_step is True

        # The password alone no longer signs in.
        step = await _password_step(client)
        assert step["token"] is None
        assert step["second_step"]["passkey_options"]["rpId"] == "notebook.example.com"
        assert step["second_step"]["passkey_origins"] == [SITE]
        assert await _protected(client, step["second_step"]["token"]) == 401


@pytest.mark.asyncio
async def test_nothing_secret_is_stored(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        token = (await _password_step(client))["token"]
        added = await _add_passkey(client, token, passkey)
    stored = json.dumps(
        [
            await db.query(f"SELECT * FROM {table}")
            for table in ("auth_passkey", "auth_recovery_code", "auth_challenge")
        ],
        default=str,
    )
    for code in added["recovery_codes"]:
        assert code not in stored and code.replace("-", "") not in stored
    assert PASSWORD not in stored


@pytest.mark.asyncio
async def test_registration_is_refused_on_an_ip_address(db: Any) -> None:
    async with _client() as client:
        token = (await _password_step(client))["token"]
        response = await client.post(
            "/api/auth/passkeys/options",
            json={"current_password": PASSWORD},
            headers={**_bearer(token), "Origin": "http://192.168.1.20:8502"},
        )
        assert response.status_code == 400
        assert "IP address" in response.json()["detail"]


@pytest.mark.asyncio
async def test_registration_answer_must_match_the_page_and_works_once(db: Any) -> None:
    async with _client() as client:
        token = (await _password_step(client))["token"]
        headers = {**_bearer(token), "Origin": SITE}

        async def options() -> dict:
            response = await client.post(
                "/api/auth/passkeys/options",
                json={"current_password": PASSWORD},
                headers=headers,
            )
            return response.json()

        # Made on another site (a look-alike page relaying the ceremony).
        body = await options()
        elsewhere = SoftPasskey(origin="https://notebook.example.net")
        refused = await client.post(
            "/api/auth/passkeys",
            json={
                "registration_token": body["registration_token"],
                "credential": elsewhere.register(body["options"]),
            },
            headers=headers,
        )
        assert refused.status_code == 400
        # The token is spent, whatever the outcome.
        genuine = SoftPasskey()
        again = await client.post(
            "/api/auth/passkeys",
            json={
                "registration_token": body["registration_token"],
                "credential": genuine.register(body["options"]),
            },
            headers=headers,
        )
        assert again.status_code == 401
        assert await auth_passkeys.list_passkeys() == []


# --- signing in -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sign_in_with_the_passkey(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)
        step = (await _password_step(client))["second_step"]
        answer = passkey.answer(step["passkey_options"])
        done = await client.post(
            "/api/auth/login/passkey",
            json={"second_step_token": step["token"], "credential": answer},
        )
        assert done.status_code == 200, done.text
        assert await _protected(client, done.json()["token"]) == 200
        # The same answer cannot be replayed.
        replay = await client.post(
            "/api/auth/login/passkey",
            json={"second_step_token": step["token"], "credential": answer},
        )
        assert replay.status_code == 401
        stored = (await auth_passkeys.list_passkeys())[0]
        assert stored.sign_count == 1 and stored.last_used is not None


@pytest.mark.asyncio
async def test_an_answer_for_another_challenge_or_key_is_refused(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)

        earlier = (await _password_step(client))["second_step"]
        later = (await _password_step(client))["second_step"]
        stale = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": later["token"],
                "credential": passkey.answer(earlier["passkey_options"]),
            },
        )
        assert stale.status_code == 401

        login_rate_limiter.reset()
        step = (await _password_step(client))["second_step"]
        impostor = SoftPasskey()
        impostor.credential_id = passkey.credential_id  # right id, wrong key
        forged = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": impostor.answer(step["passkey_options"]),
            },
        )
        assert forged.status_code == 401
        assert forged.json()["detail"] == "The passkey was not accepted."


@pytest.mark.asyncio
async def test_an_answer_made_on_a_look_alike_site_is_refused(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)
        step = (await _password_step(client))["second_step"]
        # Same key, but the browser was on another site when it signed.
        passkey.origin = "https://notebook.example.net"
        phished = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": passkey.answer(step["passkey_options"]),
            },
        )
        assert phished.status_code == 401


@pytest.mark.asyncio
async def test_a_passkey_is_only_offered_at_its_own_address(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)
        for origin in (LOCAL, "http://192.168.1.20:8502"):
            step = (await _password_step(client, origin=origin))["second_step"]
            assert step["passkey_options"] is None
            assert step["passkey_origins"] == [SITE]
        # A token handed out without a passkey challenge accepts no passkey.
        refused = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": passkey.answer({"challenge": "AAAA"}),
            },
        )
        assert refused.status_code == 401


@pytest.mark.asyncio
async def test_expired_second_step_token(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)
        step = (await _password_step(client))["second_step"]
        await db.query("UPDATE auth_challenge SET expires_at = time::now() - 1s")
        late = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": passkey.answer(step["passkey_options"]),
            },
        )
        assert late.status_code == 401
        assert late.json()["detail"] == auth_passkeys.EXPIRED


@pytest.mark.asyncio
async def test_recovery_code_signs_in_once(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        code = added["recovery_codes"][0]

        step = (await _password_step(client, origin=LOCAL))["second_step"]
        typo = await client.post(
            "/api/auth/login/recovery",
            json={"second_step_token": step["token"], "code": "aaaa-bbbb-cccc-dddd"},
        )
        assert typo.status_code == 401
        # A typo does not spend the token; the right code, typed loosely, works.
        done = await client.post(
            "/api/auth/login/recovery",
            json={
                "second_step_token": step["token"],
                "code": code.upper().replace("-", " "),
            },
        )
        assert done.status_code == 200, done.text
        assert await _protected(client, done.json()["token"]) == 200
        assert (
            await auth_passkeys.recovery_codes_left()
            == auth_passkeys.RECOVERY_CODE_COUNT - 1
        )

        login_rate_limiter.reset()
        again = (await _password_step(client))["second_step"]
        reused = await client.post(
            "/api/auth/login/recovery",
            json={"second_step_token": again["token"], "code": code},
        )
        assert reused.status_code == 401


@pytest.mark.asyncio
async def test_wrong_recovery_codes_spend_the_token_and_lock_out(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        step = (await _password_step(client))["second_step"]
        statuses = []
        for _ in range(auth_passkeys.MAX_SECOND_STEP_FAILURES + 1):
            response = await client.post(
                "/api/auth/login/recovery",
                json={
                    "second_step_token": step["token"],
                    "code": "aaaa-bbbb-cccc-dddd",
                },
            )
            statuses.append(response.status_code)
        assert statuses[0] == 401 and statuses[-1] == 429

        # After the lockout the token is gone too: even a right code needs the password again.
        login_rate_limiter.reset()
        spent = await client.post(
            "/api/auth/login/recovery",
            json={
                "second_step_token": step["token"],
                "code": added["recovery_codes"][0],
            },
        )
        assert spent.status_code == 401
        assert spent.json()["detail"] == auth_passkeys.EXPIRED
        assert (
            await auth_passkeys.recovery_codes_left()
            == auth_passkeys.RECOVERY_CODE_COUNT
        )


@pytest.mark.asyncio
async def test_second_step_endpoints_refuse_a_login_without_passkeys(db: Any) -> None:
    async with _client() as client:
        for path, body in (
            (
                "/api/auth/login/passkey",
                {"second_step_token": "onc_x", "credential": {}},
            ),
            ("/api/auth/login/recovery", {"second_step_token": "onc_x", "code": "a"}),
        ):
            response = await client.post(path, json=body)
            assert response.status_code == 400


# --- managing ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_second_passkey_and_duplicates(db: Any) -> None:
    laptop, phone = SoftPasskey(), SoftPasskey()
    async with _client() as client:
        first = await _add_passkey(
            client, (await _password_step(client))["token"], laptop
        )
        token = first["session"]["token"]
        second = await _add_passkey(client, token, phone, name="Phone")
        # Adding another one changes nothing for anyone signed in.
        assert second["recovery_codes"] is None and second["session"] is None
        assert await _protected(client, token) == 200

        headers = {**_bearer(token), "Origin": SITE}
        options = (
            await client.post(
                "/api/auth/passkeys/options",
                json={"current_password": PASSWORD},
                headers=headers,
            )
        ).json()
        excluded = {entry["id"] for entry in options["options"]["excludeCredentials"]}
        assert excluded == {
            bytes_to_base64url(laptop.credential_id),
            bytes_to_base64url(phone.credential_id),
        }
        duplicate = await client.post(
            "/api/auth/passkeys",
            json={
                "registration_token": options["registration_token"],
                "credential": laptop.register(options["options"]),
            },
            headers=headers,
        )
        assert duplicate.status_code == 409

        listed = (await client.get("/api/auth/passkeys", headers=_bearer(token))).json()
        assert [p["name"] for p in listed["passkeys"]] == ["Laptop", "Phone"]
        assert listed["recovery_codes_left"] == auth_passkeys.RECOVERY_CODE_COUNT

        # Either one signs in.
        step = (await _password_step(client))["second_step"]
        done = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": phone.answer(step["passkey_options"]),
            },
        )
        assert done.status_code == 200


@pytest.mark.asyncio
async def test_removing_passkeys(db: Any) -> None:
    laptop, phone = SoftPasskey(), SoftPasskey()
    async with _client() as client:
        token = (
            await _add_passkey(client, (await _password_step(client))["token"], laptop)
        )["session"]["token"]
        await _add_passkey(client, token, phone, name="Phone")
        ids = {p.name: p.id for p in await auth_passkeys.list_passkeys()}

        wrong = await client.post(
            f"/api/auth/passkeys/{ids['Phone']}/remove",
            json={"current_password": "not the password"},
            headers=_bearer(token),
        )
        assert wrong.status_code == 401
        assert len(await auth_passkeys.list_passkeys()) == 2

        removed = await client.post(
            f"/api/auth/passkeys/{ids['Phone']}/remove",
            json={"current_password": PASSWORD},
            headers=_bearer(token),
        )
        assert removed.status_code == 200
        # Everyone is signed out: the phone may be why it was removed.
        assert await _protected(client, token) == 401
        token = removed.json()["token"]
        assert await _protected(client, token) == 200

        # The removed passkey no longer answers.
        step = (await _password_step(client))["second_step"]
        gone = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": phone.answer(step["passkey_options"]),
            },
        )
        assert gone.status_code == 401

        missing = await client.post(
            f"/api/auth/passkeys/{ids['Phone']}/remove",
            json={"current_password": PASSWORD},
            headers=_bearer(token),
        )
        assert missing.status_code == 400

        # Removing the last one switches the second step off, codes included.
        last = await client.post(
            f"/api/auth/passkeys/{ids['Laptop']}/remove",
            json={"current_password": PASSWORD},
            headers=_bearer(token),
        )
        assert last.status_code == 200
        assert await auth_passkeys.recovery_codes_left() == 0
        login_rate_limiter.reset()
        assert (await _password_step(client))["token"]


@pytest.mark.asyncio
async def test_new_recovery_codes_replace_the_old(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        token = added["session"]["token"]
        wrong = await client.post(
            "/api/auth/recovery-codes",
            json={"current_password": "not the password"},
            headers=_bearer(token),
        )
        assert wrong.status_code == 401
        fresh = await client.post(
            "/api/auth/recovery-codes",
            json={"current_password": PASSWORD},
            headers=_bearer(token),
        )
        codes = fresh.json()["recovery_codes"]
        assert len(codes) == auth_passkeys.RECOVERY_CODE_COUNT
        assert not set(codes) & set(added["recovery_codes"])

        step = (await _password_step(client))["second_step"]
        old = await client.post(
            "/api/auth/login/recovery",
            json={
                "second_step_token": step["token"],
                "code": added["recovery_codes"][0],
            },
        )
        assert old.status_code == 401
        new = await client.post(
            "/api/auth/login/recovery",
            json={"second_step_token": step["token"], "code": codes[0]},
        )
        assert new.status_code == 200


@pytest.mark.asyncio
async def test_recovery_codes_need_a_passkey(db: Any) -> None:
    async with _client() as client:
        token = (await _password_step(client))["token"]
        response = await client.post(
            "/api/auth/recovery-codes",
            json={"current_password": PASSWORD},
            headers=_bearer(token),
        )
        assert response.status_code == 400


@pytest.mark.asyncio
async def test_changing_the_password_keeps_the_second_step(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        changed = await client.put(
            "/api/auth/account",
            json={
                "current_password": PASSWORD,
                "new_password": "a different passphrase",
            },
            headers=_bearer(added["session"]["token"]),
        )
        assert changed.status_code == 200
        response = await client.post(
            "/api/auth/login",
            json={"username": USERNAME, "password": "a different passphrase"},
            headers={"Origin": SITE},
        )
        step = response.json()["second_step"]
        assert response.json()["token"] is None
        done = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["token"],
                "credential": passkey.answer(step["passkey_options"]),
            },
        )
        assert done.status_code == 200


@pytest.mark.asyncio
async def test_a_password_change_ends_half_finished_sign_ins(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        # Someone who knew the old password got as far as the second step.
        step = (await _password_step(client))["second_step"]
        changed = await client.put(
            "/api/auth/account",
            json={
                "current_password": PASSWORD,
                "new_password": "a different passphrase",
            },
            headers=_bearer(added["session"]["token"]),
        )
        assert changed.status_code == 200
        late = await client.post(
            "/api/auth/login/recovery",
            json={
                "second_step_token": step["token"],
                "code": added["recovery_codes"][0],
            },
        )
        assert late.status_code == 401
        assert late.json()["detail"] == auth_passkeys.EXPIRED
        # The code was not spent on the refused attempt.
        assert (
            await auth_passkeys.recovery_codes_left()
            == auth_passkeys.RECOVERY_CODE_COUNT
        )


# --- the terminal, the configured password, restore -------------------------------


@pytest.mark.asyncio
async def test_remove_all_is_the_way_back_in(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        assert await auth_passkeys.remove_all() == 1
        assert await _protected(client, added["session"]["token"]) == 401
        assert await auth_passkeys.recovery_codes_left() == 0
        assert (await _password_step(client))["token"]
        assert await auth_passkeys.remove_all() == 0


@pytest.mark.asyncio
async def test_removing_the_login_removes_its_second_step(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)
    await auth_login.remove_login()
    assert await auth_passkeys.list_passkeys() == []
    assert await auth_passkeys.recovery_codes_left() == 0
    await auth_login.create_login(USERNAME, PASSWORD)
    assert (await auth_login.get_login_config(fresh=True)).second_step is False


@pytest.mark.asyncio
async def test_passkeys_belong_to_the_stored_login_only(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _client() as client:
        token = (await _password_step(client))["token"]
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "from the settings file")
        configured = {"Authorization": "Bearer from the settings file", "Origin": SITE}
        listed = await client.get("/api/auth/passkeys", headers=configured)
        assert listed.json()["available"] is False
        refused = await client.post(
            "/api/auth/passkeys/options",
            json={"current_password": "from the settings file"},
            headers=configured,
        )
        assert refused.status_code == 409
        assert await _protected(client, token) == 401


@pytest.mark.asyncio
async def test_restore_keeps_the_second_step_of_this_installation(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        added = await _add_passkey(
            client, (await _password_step(client))["token"], passkey
        )
        before = await backup_service._current_login()
        assert before is not None and len(before["second_step"]["auth_passkey"]) == 1

        # What an older backup brings: the same login, no second step.
        for table in ("auth_passkey", "auth_recovery_code"):
            await db.query(f"DELETE {table}")
        auth_login.invalidate_login_cache()
        assert (await _password_step(client))["token"]

        assert await backup_service._keep_login(before) is False
        auth_login.invalidate_login_cache()
        step = await _password_step(client)
        assert step["token"] is None
        done = await client.post(
            "/api/auth/login/passkey",
            json={
                "second_step_token": step["second_step"]["token"],
                "credential": passkey.answer(step["second_step"]["passkey_options"]),
            },
        )
        assert done.status_code == 200
        assert await auth_passkeys.recovery_codes_left() == len(added["recovery_codes"])


@pytest.mark.asyncio
async def test_restore_does_not_bring_back_removed_passkeys(db: Any) -> None:
    passkey = SoftPasskey()
    async with _client() as client:
        await _add_passkey(client, (await _password_step(client))["token"], passkey)
        from_backup = await backup_service._current_login()
        await auth_passkeys.remove_all()
        now = await backup_service._current_login()

        # The import puts the backup's passkey back; keeping the login undoes it.
        assert from_backup is not None
        await backup_service._keep_login(from_backup)
        assert len(await auth_passkeys.list_passkeys()) == 1
        await backup_service._keep_login(now)
        assert await auth_passkeys.list_passkeys() == []
        auth_login.invalidate_login_cache()
        assert (await _password_step(client))["token"]


@pytest.mark.asyncio
async def test_an_error_behind_the_login_is_not_reported_as_a_session_outage(
    db: Any,
) -> None:
    app = _app()

    @app.get("/api/broken")
    async def broken() -> dict:
        raise RuntimeError("the request itself failed")

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        token = (await _password_step(client))["token"]
        response = await client.get("/api/broken", headers=_bearer(token))
        assert response.status_code == 500
