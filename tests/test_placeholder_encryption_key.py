"""Saving a credential under the public example encryption key is refused.

The shipped compose file falls back to `change-me-to-a-secret-string` so an
install without a .env can still read what it stored. Nothing new may be
written under that key; reading what is already there keeps working.
"""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from api import credentials_service
from open_notebook.domain.credential import Credential
from open_notebook.exceptions import ConfigurationError
from open_notebook.utils import encryption as enc
from open_notebook.utils.encryption import (
    DEFAULT_ENCRYPTION_KEY,
    PLACEHOLDER_KEY_MESSAGE,
    decrypt_value,
    encrypt_value,
    is_placeholder_encryption_key,
    require_private_encryption_key,
)


def _use_key(monkeypatch: pytest.MonkeyPatch, key: str | None) -> None:
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", raising=False)
    if key is None:
        monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", raising=False)
    else:
        monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", key)
    monkeypatch.setattr(enc, "_ENCRYPTION_KEY", None)
    monkeypatch.setattr(enc, "_FERNET", None)
    monkeypatch.setattr(enc, "_FERNET_LEGACY", None)
    monkeypatch.setattr(enc, "PBKDF2_ITERATIONS", 1_000)


@pytest.fixture
def placeholder_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_key(monkeypatch, DEFAULT_ENCRYPTION_KEY)


@pytest.fixture
def private_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_key(monkeypatch, "a-private-key-nobody-else-has")


@pytest.fixture
def client() -> TestClient:
    from api.main import app

    return TestClient(app)


class TestGuard:
    def test_placeholder_is_refused_with_instructions(
        self, placeholder_key: None
    ) -> None:
        assert is_placeholder_encryption_key() is True
        with pytest.raises(ConfigurationError) as raised:
            require_private_encryption_key()

        message = str(raised.value)
        assert message == PLACEHOLDER_KEY_MESSAGE
        assert "OPEN_NOTEBOOK_ENCRYPTION_KEY" in message
        assert "openssl rand -hex 32" in message
        assert "docker compose up -d" in message

    def test_placeholder_from_a_secret_file_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
    ) -> None:
        _use_key(monkeypatch, None)
        secret = tmp_path / "key"
        secret.write_text(DEFAULT_ENCRYPTION_KEY + "\n")
        monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", str(secret))

        with pytest.raises(ConfigurationError):
            require_private_encryption_key()

    def test_private_key_passes(self, private_key: None) -> None:
        assert is_placeholder_encryption_key() is False
        require_private_encryption_key()

    def test_unset_key_is_left_to_the_existing_check(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # "Not configured" has its own error (require_encryption_key).
        _use_key(monkeypatch, None)
        require_private_encryption_key()
        with pytest.raises(ValueError):
            credentials_service.require_encryption_key()


class TestCredentialModel:
    @pytest.mark.asyncio
    async def test_save_is_refused_before_touching_the_database(
        self, placeholder_key: None
    ) -> None:
        cred = Credential(
            name="Work", provider="openai", api_key=SecretStr("sk-secret-value")
        )
        with (
            patch(
                "open_notebook.domain.base.repo_create", new_callable=AsyncMock
            ) as create,
            patch(
                "open_notebook.domain.base.repo_update", new_callable=AsyncMock
            ) as update,
        ):
            with pytest.raises(ConfigurationError):
                await cred.save()

        create.assert_not_called()
        update.assert_not_called()

    @pytest.mark.asyncio
    async def test_save_without_a_secret_is_refused_too(
        self, placeholder_key: None
    ) -> None:
        cred = Credential(
            name="Local", provider="ollama", base_url="http://localhost:11434"
        )
        with pytest.raises(ConfigurationError):
            await cred.save()

    def test_existing_credentials_still_decrypt(self, placeholder_key: None) -> None:
        stored = encrypt_value("sk-stored-earlier")

        assert decrypt_value(stored) == "sk-stored-earlier"
        row = {"name": "Old", "provider": "openai", "api_key": stored}
        cred = Credential._from_db_row(row)
        assert cred.api_key is not None
        assert cred.api_key.get_secret_value() == "sk-stored-earlier"

    @pytest.mark.asyncio
    async def test_listing_decrypts_under_the_placeholder(
        self, placeholder_key: None
    ) -> None:
        stored = encrypt_value("sk-stored-earlier")
        rows = [
            {
                "id": "credential:old",
                "name": "Old",
                "provider": "openai",
                "modalities": ["language"],
                "api_key": stored,
            }
        ]
        with patch(
            "open_notebook.domain.credential.repo_query",
            new_callable=AsyncMock,
            return_value=rows,
        ):
            credentials = await Credential.get_all()

        assert len(credentials) == 1
        assert credentials[0].decryption_error is None
        assert credentials[0].api_key is not None
        assert credentials[0].api_key.get_secret_value() == "sk-stored-earlier"


class TestApi:
    def test_create_is_422_with_the_explanation(
        self, client: TestClient, placeholder_key: None
    ) -> None:
        response = client.post(
            "/api/credentials",
            json={
                "name": "Work",
                "provider": "openai",
                "modalities": ["language"],
                "api_key": "sk-secret-value",
            },
        )

        assert response.status_code == 422
        assert response.json() == {"detail": PLACEHOLDER_KEY_MESSAGE}
        assert "sk-secret-value" not in response.text

    def test_update_is_422_before_the_credential_is_loaded(
        self, client: TestClient, placeholder_key: None
    ) -> None:
        with patch.object(Credential, "get", new_callable=AsyncMock) as get:
            response = client.put("/api/credentials/credential:abc", json={"name": "x"})

        assert response.status_code == 422
        assert response.json() == {"detail": PLACEHOLDER_KEY_MESSAGE}
        get.assert_not_called()

    @pytest.mark.parametrize(
        "path",
        [
            "/api/credentials/migrate-from-env",
            "/api/credentials/migrate-from-provider-config",
        ],
    )
    def test_migrations_that_save_credentials_are_422(
        self, client: TestClient, placeholder_key: None, path: str
    ) -> None:
        response = client.post(path)

        assert response.status_code == 422
        assert response.json() == {"detail": PLACEHOLDER_KEY_MESSAGE}

    def test_create_works_with_a_private_key(
        self, client: TestClient, private_key: None
    ) -> None:
        async def fake_save(self: Credential) -> None:
            require_private_encryption_key()
            object.__setattr__(self, "id", "credential:new")

        with patch.object(Credential, "save", fake_save):
            response = client.post(
                "/api/credentials",
                json={
                    "name": "Work",
                    "provider": "openai",
                    "modalities": ["language"],
                    "api_key": "sk-secret-value",
                },
            )

        assert response.status_code == 201
        assert response.json()["name"] == "Work"
        assert "sk-secret-value" not in response.text
