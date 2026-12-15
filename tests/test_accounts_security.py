"""Share links, the authenticator app, single sign-on, the audit log and rate
limits (ADR-029, ADR-030), on an embedded database (tests/accounts_db.py).

Single sign-on talks to a provider mocked with httpx.MockTransport: discovery,
keys (JWKS) and the token endpoint, with ID tokens signed by a real RSA key,
so PKCE, state, nonce and the token checks are real.
"""

import base64
import hashlib
import json
import time
from typing import Any, AsyncIterator, Dict, Optional
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import rsa

from api import access_keys, audit, auth_login, oidc, totp, users
from api.api_rate_limit import TokenBucketLimiter, api_rate_limiter
from api.login_rate_limit import LoginRateLimiter
from api.routers import audit as audit_router
from api.routers import oidc as oidc_router
from api.routers import shared as shared_router
from api.routers import sharing as sharing_router
from tests.accounts_db import (
    PASSWORD,
    accounts_app,
    accounts_db,
    bearer,
    client_for,
    sign_in,
)

__all__ = ["accounts_db"]

ROUTERS = [
    sharing_router.router,
    shared_router.router,
    audit_router.router,
    oidc_router.router,
]
ISSUER = "https://idp.example.com"
CLIENT_ID = "open-notebook-test"
CALLBACK = "http://test/auth/oidc/callback"


@pytest.fixture(autouse=True)
def _private_key(monkeypatch: pytest.MonkeyPatch) -> None:
    # Secrets are encrypted with this; the public placeholder is refused.
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "test-only encryption key")
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", raising=False)


@pytest_asyncio.fixture
async def world(accounts_db: Any) -> AsyncIterator[Dict[str, Any]]:
    admin = await auth_login.create_login("admin", PASSWORD)
    ed, _ = await users.create_user("ed", "editor", password=PASSWORD)
    vi, _ = await users.create_user("vi", "viewer", password=PASSWORD)
    await accounts_db.query(
        "CREATE notebook:alpha SET name = 'Alpha', description = 'Shared', owner = $ed;"
        "CREATE notebook:beta SET name = 'Beta', description = 'Private', owner = $admin;"
        "CREATE notebook_share SET notebook = notebook:alpha, user = $vi, "
        "role = 'viewer';"
        "CREATE note:public SET title = 'Visible', content = 'in alpha', owner = $ed;"
        "RELATE note:public->artifact->notebook:alpha;"
        "CREATE note:secret SET title = 'Hidden', content = 'in beta', owner = $admin;"
        "RELATE note:secret->artifact->notebook:beta;"
        "CREATE source:file SET title = 'A file', topics = [], "
        "asset = { file_path: '/data/uploads/private.pdf' };"
        "RELATE source:file->reference->notebook:alpha;",
        {
            "ed": users._user_record(ed.id),
            "vi": users._user_record(vi.id),
            "admin": users._user_record(admin.id),
        },
    )
    yield {"admin": admin, "ed": ed, "vi": vi, "db": accounts_db}


def _client() -> httpx.AsyncClient:
    return client_for(accounts_app(ROUTERS))


# --- share links ------------------------------------------------------------------


class TestShareLinks:
    @pytest.mark.asyncio
    async def test_a_link_shows_one_notebook_read_only_without_a_login(
        self, world: Dict[str, Any], _isolated_accounts: list
    ) -> None:
        async with _client() as client:
            ed = await sign_in(client, "ed")
            made = await client.post(
                "/api/notebooks/alpha/share-links",
                headers=ed,
                json={"label": "For the team"},
            )
            assert made.status_code == 200, made.text
            token = made.json()["token"]
            assert token.startswith("onl_")
            assert made.json()["url_path"] == f"/shared/{token}"
            # Stored by its hash only.
            assert token not in str(await world["db"].query("SELECT * FROM share_link"))

            view = await client.get(f"/api/shared/{token}")
            assert view.status_code == 200
            assert view.headers["x-robots-tag"].startswith("noindex")
            assert view.headers["cache-control"] == "no-store"
            assert view.headers["referrer-policy"] == "no-referrer"
            body = view.json()
            assert body["notebook_name"] == "Alpha"
            assert [n["title"] for n in body["notes"]] == ["Visible"]
            assert "Hidden" not in view.text
            # A file source is listed by title; its server path never shows.
            assert body["sources"][0]["title"] == "A file"
            assert "/data/uploads" not in view.text

            listed = await client.get("/api/notebooks/alpha/share-links", headers=ed)
            assert listed.json()["links"][0]["views"] == 1
            link_id = listed.json()["links"][0]["id"]
            revoked = await client.delete(f"/api/share-links/{link_id}", headers=ed)
            assert revoked.status_code == 200
            gone = await client.get(f"/api/shared/{token}")
            assert gone.status_code == 404
            assert gone.headers["x-robots-tag"].startswith("noindex")
        events = [e["event"] for e in _isolated_accounts]
        assert "share_link.created" in events and "share_link.revoked" in events
        assert token not in str(_isolated_accounts)

    @pytest.mark.asyncio
    async def test_who_may_make_links(self, world: Dict[str, Any]) -> None:
        async with _client() as client:
            vi = await sign_in(client, "vi")
            refused = await client.post(
                "/api/notebooks/alpha/share-links", headers=vi, json={}
            )
            assert refused.status_code == 403
            hidden = await client.post(
                "/api/notebooks/beta/share-links", headers=vi, json={}
            )
            assert hidden.status_code == 404
        _, key = await access_keys.create_access_key(
            world["ed"].id, "editor", "agent", ["read", "write"]
        )
        async with _client() as client:
            by_key = await client.post(
                "/api/notebooks/alpha/share-links", headers=bearer(key), json={}
            )
            assert by_key.status_code == 403

    @pytest.mark.asyncio
    async def test_unknown_malformed_and_expired_tokens_look_the_same(
        self, world: Dict[str, Any]
    ) -> None:
        async with _client() as client:
            ed = await sign_in(client, "ed")
            made = await client.post(
                "/api/notebooks/alpha/share-links",
                headers=ed,
                json={"expires_in_days": 1},
            )
            token = made.json()["token"]
            await world["db"].query(
                "UPDATE share_link SET expires_at = time::now() - 1m"
            )
            for value in (token, "onl_" + "A" * 43):
                response = await client.get(f"/api/shared/{value}")
                assert response.status_code == 404
            # Not a token at all: the login is asked for, nothing is looked up.
            assert (await client.get("/api/shared/anything")).status_code == 401

    @pytest.mark.asyncio
    async def test_an_artifact_link_shows_that_artifact_only(
        self, world: Dict[str, Any]
    ) -> None:
        await world["db"].query(
            "CREATE generated_artifact:one SET notebook = notebook:alpha, "
            "type_name = 'summary', type_title = 'Summary', title = 'One', "
            "status = 'completed', output_format = 'markdown', renderer = 'markdown', "
            "content = '# One';"
            "CREATE generated_artifact:two SET notebook = notebook:alpha, "
            "type_name = 'summary', type_title = 'Summary', title = 'Two', "
            "status = 'completed', output_format = 'markdown', renderer = 'markdown', "
            "content = '# Two';"
        )
        async with _client() as client:
            ed = await sign_in(client, "ed")
            made = await client.post(
                "/api/notebooks/alpha/share-links",
                headers=ed,
                json={"kind": "artifact", "target_id": "generated_artifact:one"},
            )
            assert made.status_code == 200, made.text
            view = (await client.get(f"/api/shared/{made.json()['token']}")).json()
            assert [a["title"] for a in view["artifacts"]] == ["One"]
            assert view["artifacts"][0]["renderer"] == "markdown"
            assert view["notes"] == []

    @pytest.mark.asyncio
    async def test_the_public_page_is_rate_limited(
        self, world: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            shared_router, "share_link_rate_limiter", TokenBucketLimiter(60, 2)
        )
        async with _client() as client:
            codes = [
                (await client.get(f"/api/shared/onl_{'B' * 43}")).status_code
                for _ in range(3)
            ]
        assert codes == [404, 404, 429]

    @pytest.mark.asyncio
    async def test_sharing_with_people(self, world: Dict[str, Any]) -> None:
        out, _ = await users.create_user("out", "editor", password=PASSWORD)
        async with _client() as client:
            ed = await sign_in(client, "ed")
            shared = await client.put(
                "/api/notebooks/alpha/shares",
                headers=ed,
                json={"user_id": out.id, "role": "editor"},
            )
            assert shared.status_code == 200, shared.text
            assert {s["username"]: s["role"] for s in shared.json()["shares"]} == {
                "vi": "viewer",
                "out": "editor",
            }
            # An editor share may not share further.
            other = await sign_in(client, "out")
            refused = await client.put(
                "/api/notebooks/alpha/shares",
                headers=other,
                json={"user_id": world["vi"].id, "role": "editor"},
            )
            assert refused.status_code == 403
            # Anyone may leave a notebook shared with them.
            vi = await sign_in(client, "vi")
            left = await client.delete(
                f"/api/notebooks/alpha/shares/{world['vi'].id}", headers=vi
            )
            assert left.status_code == 200
            # Giving it away keeps the old owner as an editor.
            moved = await client.put(
                "/api/notebooks/alpha/owner", headers=ed, json={"user_id": out.id}
            )
            assert moved.status_code == 200
            assert moved.json()["owner"]["username"] == "out"
            assert moved.json()["your_role"] == "editor"


# --- the authenticator app -------------------------------------------------------


class TestTotp:
    def test_rfc_6238_vector(self) -> None:
        secret = base64.b32encode(b"12345678901234567890").decode()
        assert totp.code_at(secret, 1) == "287082"  # T = 59 s
        assert totp.matching_step(secret, "287082", 0, now=59) == 1
        assert totp.matching_step(secret, "287082", 1, now=59) is None  # used
        assert totp.matching_step(secret, "287082", 0, now=59 + 120) is None

    @pytest.mark.asyncio
    async def test_enrol_then_sign_in_with_a_code_once(
        self, world: Dict[str, Any]
    ) -> None:
        async with _client() as client:
            ed = await sign_in(client, "ed")
            wrong = await client.post(
                "/api/auth/totp/setup", headers=ed, json={"current_password": "nope"}
            )
            assert wrong.status_code == 401
            setup = await client.post(
                "/api/auth/totp/setup", headers=ed, json={"current_password": PASSWORD}
            )
            assert setup.status_code == 200
            secret = setup.json()["secret"]
            assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")
            assert setup.json()["qr_svg"].lstrip().startswith("<")
            # Stored encrypted, never as the secret itself.
            rows = await world["db"].query("SELECT * FROM auth_challenge")
            assert secret not in str(rows)

            bad = await client.post(
                "/api/auth/totp/enable",
                headers=ed,
                json={"setup_token": setup.json()["setup_token"], "code": "000000"},
            )
            assert bad.status_code == 400
            step = totp.current_step()
            enabled = await client.post(
                "/api/auth/totp/enable",
                headers=ed,
                json={
                    "setup_token": setup.json()["setup_token"],
                    "code": totp.code_at(secret, step),
                },
            )
            assert enabled.status_code == 200, enabled.text
            codes = enabled.json()["recovery_codes"]
            assert len(codes) > 0
            # Other sessions ended; this client got a new one.
            assert (await client.get("/api/protected", headers=ed)).status_code == 401
            assert (
                await client.get(
                    "/api/protected",
                    headers=bearer(enabled.json()["session"]["token"]),
                )
            ).status_code == 200
            stored = await world["db"].query(
                "SELECT totp_secret FROM user WHERE username = 'ed'"
            )
            assert secret not in str(stored)

            first = await client.post(
                "/api/auth/login", json={"username": "ed", "password": PASSWORD}
            )
            challenge = first.json()["second_step"]
            assert first.json()["token"] is None and challenge["totp"] is True
            refused = await client.post(
                "/api/auth/login/totp",
                json={"second_step_token": challenge["token"], "code": "123456"},
            )
            assert refused.status_code == 401
            code = totp.code_at(secret, step + 1)
            again = (
                await client.post(
                    "/api/auth/login", json={"username": "ed", "password": PASSWORD}
                )
            ).json()["second_step"]
            done = await client.post(
                "/api/auth/login/totp",
                json={"second_step_token": again["token"], "code": code},
            )
            assert done.status_code == 200, done.text
            # The same code does not work twice.
            third = (
                await client.post(
                    "/api/auth/login", json={"username": "ed", "password": PASSWORD}
                )
            ).json()["second_step"]
            replay = await client.post(
                "/api/auth/login/totp",
                json={"second_step_token": third["token"], "code": code},
            )
            assert replay.status_code == 401

            # A recovery code still works instead of the app.
            fourth = (
                await client.post(
                    "/api/auth/login", json={"username": "ed", "password": PASSWORD}
                )
            ).json()["second_step"]
            recovered = await client.post(
                "/api/auth/login/recovery",
                json={"second_step_token": fourth["token"], "code": codes[0]},
            )
            assert recovered.status_code == 200

    @pytest.mark.asyncio
    async def test_the_public_placeholder_key_is_refused(
        self, world: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "OPEN_NOTEBOOK_ENCRYPTION_KEY", "change-me-to-a-secret-string"
        )
        async with _client() as client:
            ed = await sign_in(client, "ed")
            refused = await client.post(
                "/api/auth/totp/setup", headers=ed, json={"current_password": PASSWORD}
            )
            assert refused.status_code == 422


# --- single sign-on ------------------------------------------------------------------


class FakeProvider:
    """An OpenID provider behind httpx.MockTransport."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        self.jwks = {"keys": [{**public, "kid": "k1", "alg": "RS256", "use": "sig"}]}
        self.claims: Dict[str, Any] = {}
        self.challenge: Optional[str] = None
        self.nonce: Optional[str] = None
        self.override_nonce: Optional[str] = None

    def authorize(self, url: str) -> str:
        query = parse_qs(urlsplit(url).query)
        assert query["code_challenge_method"] == ["S256"]
        assert query["client_id"] == [CLIENT_ID]
        assert query["redirect_uri"] == [CALLBACK]
        self.challenge = query["code_challenge"][0]
        self.nonce = query["nonce"][0]
        return query["state"][0]

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/jwks",
                },
            )
        if path == "/jwks":
            return httpx.Response(200, json=self.jwks)
        if path == "/token":
            form = parse_qs(request.content.decode())
            verifier = form["code_verifier"][0]
            digest = hashlib.sha256(verifier.encode()).digest()
            expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if expected != self.challenge or form["code"] != ["the-code"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            assert form["client_secret"] == ["test client secret"]
            now = int(time.time())
            token = jwt.encode(
                {
                    "iss": ISSUER,
                    "aud": CLIENT_ID,
                    "sub": "subject-1",
                    "iat": now,
                    "exp": now + 300,
                    "nonce": self.override_nonce or self.nonce,
                    **self.claims,
                },
                self.key,
                algorithm="RS256",
                headers={"kid": "k1"},
            )
            return httpx.Response(200, json={"id_token": token})
        return httpx.Response(404)


@pytest_asyncio.fixture
async def provider(
    world: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FakeProvider]:
    fake = FakeProvider()

    async def no_dns(url: str, provider: str) -> None:
        return None

    monkeypatch.setattr(oidc, "validate_url", no_dns)
    oidc.set_transport(httpx.MockTransport(fake.handler))
    await oidc.save_config(
        enabled=True,
        display_name="Company login",
        issuer=ISSUER,
        client_id=CLIENT_ID,
        client_secret="test client secret",
        allowed_domains=["example.org"],
        allowed_emails=[],
        auto_create=False,
        default_role="viewer",
    )
    yield fake
    oidc.set_transport(None)


async def _sso(client: httpx.AsyncClient, fake: FakeProvider) -> httpx.Response:
    started = await client.post(
        "/api/auth/oidc/start", params={"redirect_uri": CALLBACK}
    )
    assert started.status_code == 200, started.text
    state = fake.authorize(started.json()["authorization_url"])
    return await client.post(
        "/api/auth/oidc/callback", json={"code": "the-code", "state": state}
    )


class TestSingleSignOn:
    @pytest.mark.asyncio
    async def test_the_button_is_offered_and_the_secret_is_stored_encrypted(
        self, world: Dict[str, Any], provider: FakeProvider
    ) -> None:
        async with _client() as client:
            status = (await client.get("/api/auth/status")).json()
        assert status["sso_available"] is True
        assert status["sso_name"] == "Company login"
        rows = await world["db"].query("SELECT * FROM auth_oidc")
        assert "test client secret" not in json.dumps(rows, default=str)

    @pytest.mark.asyncio
    async def test_an_existing_user_is_matched_by_verified_email(
        self, world: Dict[str, Any], provider: FakeProvider
    ) -> None:
        await users.update_user(world["vi"].id, email="vi@example.org")
        provider.claims = {"email": "vi@example.org", "email_verified": True}
        async with _client() as client:
            done = await _sso(client, provider)
            assert done.status_code == 200, done.text
            token = done.json()["token"]
            account = await client.get("/api/auth/account", headers=bearer(token))
            assert account.json()["username"] == "vi"
        linked = await users.get_user(world["vi"].id)
        assert linked is not None and linked.oidc_subject == f"{ISSUER}|subject-1"

    @pytest.mark.asyncio
    async def test_unknown_people_are_refused_unless_auto_create_is_on(
        self, world: Dict[str, Any], provider: FakeProvider
    ) -> None:
        provider.claims = {
            "email": "new@example.org",
            "email_verified": True,
            "preferred_username": "newcomer",
        }
        async with _client() as client:
            refused = await _sso(client, provider)
            assert refused.status_code == 401

            config = await oidc.load_config()
            assert config is not None
            await world["db"].query("UPDATE auth_oidc:main SET auto_create = true")
            created = await _sso(client, provider)
            assert created.status_code == 200, created.text
        user = await users.find_by_username("newcomer")
        assert user is not None and user.role == "viewer"
        assert not user.has_password

    @pytest.mark.asyncio
    async def test_domains_unverified_emails_replays_and_bad_nonces_fail(
        self, world: Dict[str, Any], provider: FakeProvider
    ) -> None:
        await users.update_user(world["vi"].id, email="vi@example.org")
        async with _client() as client:
            provider.claims = {"email": "vi@elsewhere.test", "email_verified": True}
            assert (await _sso(client, provider)).status_code == 401
            provider.claims = {"email": "vi@example.org", "email_verified": False}
            assert (await _sso(client, provider)).status_code == 401

            provider.claims = {"email": "vi@example.org", "email_verified": True}
            provider.override_nonce = "someone else's nonce"
            assert (await _sso(client, provider)).status_code == 401
            provider.override_nonce = None

            started = await client.post(
                "/api/auth/oidc/start", params={"redirect_uri": CALLBACK}
            )
            state = provider.authorize(started.json()["authorization_url"])
            body = {"code": "the-code", "state": state}
            first = await client.post("/api/auth/oidc/callback", json=body)
            assert first.status_code == 200
            replay = await client.post("/api/auth/oidc/callback", json=body)
            assert replay.status_code == 401
            forged = await client.post(
                "/api/auth/oidc/callback", json={"code": "the-code", "state": "made-up"}
            )
            assert forged.status_code == 401

    @pytest.mark.asyncio
    async def test_the_return_address_must_be_the_callback_page(
        self, world: Dict[str, Any], provider: FakeProvider
    ) -> None:
        async with _client() as client:
            for bad in (
                "http://test/elsewhere",
                "javascript:alert(1)",
                "http://user@test/auth/oidc/callback",
                "http://test/auth/oidc/callback?next=x",
            ):
                response = await client.post(
                    "/api/auth/oidc/start", params={"redirect_uri": bad}
                )
                assert response.status_code == 400, bad

    @pytest.mark.asyncio
    async def test_only_admins_configure_it(
        self, world: Dict[str, Any], provider: FakeProvider
    ) -> None:
        async with _client() as client:
            ed = await sign_in(client, "ed")
            assert (
                await client.get("/api/auth/oidc/config", headers=ed)
            ).status_code == 403
            admin = await sign_in(client, "admin")
            config = (await client.get("/api/auth/oidc/config", headers=admin)).json()
            assert config["has_client_secret"] is True
            assert "test client secret" not in json.dumps(config)


# --- the audit log -------------------------------------------------------------------


class TestAuditLog:
    @pytest.mark.asyncio
    async def test_admins_read_filter_and_export_it(
        self, world: Dict[str, Any]
    ) -> None:
        audit.set_sink(None)  # write to the database in this test
        await audit.record("auth.sign_in", actor_name="ed")
        await audit.record("auth.sign_in_failed", outcome="failure", actor_name="=cmd")
        await audit.record("user.created", actor_name="admin", detail={"role": "x"})
        async with _client() as client:
            ed = await sign_in(client, "ed")
            assert (await client.get("/api/audit", headers=ed)).status_code == 403
            admin = await sign_in(client, "admin")
            everything = (await client.get("/api/audit", headers=admin)).json()
            assert "user.created" in everything["event_types"]
            assert len(everything["events"]) >= 3
            failures = await client.get(
                "/api/audit", headers=admin, params={"outcome": "failure"}
            )
            assert [e["event"] for e in failures.json()["events"]] == [
                "auth.sign_in_failed"
            ]
            family = await client.get(
                "/api/audit", headers=admin, params={"event": "user."}
            )
            assert {e["event"] for e in family.json()["events"]} == {"user.created"}

            csv = await client.get("/api/audit/export.csv", headers=admin)
            assert csv.status_code == 200
            assert csv.headers["content-type"].startswith("text/csv")
            assert csv.text.splitlines()[0].startswith("at,event,outcome")
            # A cell a spreadsheet would run as a formula is defused.
            assert "'=cmd" in csv.text

    @pytest.mark.asyncio
    async def test_retention(self, world: Dict[str, Any]) -> None:
        audit.set_sink(None)
        async with _client() as client:
            admin = await sign_in(client, "admin")
            settings = await client.get("/api/audit/settings", headers=admin)
            assert settings.json() == {"retention_days": 365}
            too_short = await client.put(
                "/api/audit/settings", headers=admin, json={"retention_days": 1}
            )
            assert too_short.status_code == 422
            changed = await client.put(
                "/api/audit/settings", headers=admin, json={"retention_days": 30}
            )
            assert changed.json() == {"retention_days": 30}
        await world["db"].query(
            "CREATE audit_event SET event = 'auth.sign_in', at = time::now() - 40d"
        )
        await audit.purge()
        old = await world["db"].query(
            "SELECT * FROM audit_event WHERE at < time::now() - 31d"
        )
        assert old == []

    @pytest.mark.asyncio
    async def test_recording_never_raises(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        audit.set_sink(None)

        async def broken(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("database down")

        monkeypatch.setattr(audit, "repo_query", broken)
        await audit.record("auth.sign_in")


# --- rate limits ---------------------------------------------------------------------


class TestRateLimits:
    def test_token_bucket(self) -> None:
        now = [0.0]
        limiter = TokenBucketLimiter(60, 2, clock=lambda: now[0])
        assert limiter.take("a") == 0
        assert limiter.take("a") == 0
        assert limiter.take("a") == 1
        assert limiter.take("b") == 0  # per caller
        now[0] += 1.0
        assert limiter.take("a") == 0
        assert TokenBucketLimiter(0, 1).take("a") == 0  # 0 switches it off

    @pytest.mark.asyncio
    async def test_the_api_limit_answers_429_per_session(
        self, world: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(api_rate_limiter, "limiter", TokenBucketLimiter(60, 3))
        async with _client() as client:
            ed = await sign_in(client, "ed")
            vi = await sign_in(client, "vi")
            codes = [
                (await client.get("/api/protected", headers=ed)).status_code
                for _ in range(4)
            ]
            assert codes == [200, 200, 200, 429]
            limited = await client.get("/api/protected", headers=ed)
            assert int(limited.headers["retry-after"]) >= 1
            assert (await client.get("/api/protected", headers=vi)).status_code == 200

    @pytest.mark.asyncio
    async def test_the_login_lockout_survives_a_restart(self, accounts_db: Any) -> None:
        now = [1_000_000.0]
        first = LoginRateLimiter(
            max_attempts=2, lockout_seconds=60, clock=lambda: now[0], persist=True
        )
        assert await first.failure("198.51.100.9") == 0
        assert await first.failure("198.51.100.9") == 60
        rows = await accounts_db.query("SELECT * FROM auth_lockout")
        assert len(rows) == 1 and "198.51.100.9" not in str(rows)

        # A new process: nothing in memory, the lockout comes from the database.
        restarted = LoginRateLimiter(
            max_attempts=2, lockout_seconds=60, clock=lambda: now[0], persist=True
        )
        assert await restarted.check("198.51.100.9") == 60
        assert await restarted.check("198.51.100.10") == 0
        now[0] += 61
        assert await restarted.check("198.51.100.9") == 0
        await restarted.success("198.51.100.9")
        assert await accounts_db.query("SELECT * FROM auth_lockout") == []
