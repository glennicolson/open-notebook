"""
Pytest configuration file.

This file ensures that the project root is in the Python path,
allowing tests to import from the api and open_notebook modules.
"""

import os
import sys
from pathlib import Path

import pytest

# Ensure password auth is disabled for tests BEFORE any imports
# The PasswordAuthMiddleware skips auth when this env var is not set
# Set to empty string instead of deleting to prevent it from being reloaded
os.environ["OPEN_NOTEBOOK_PASSWORD"] = ""
os.environ["OPEN_NOTEBOOK_USERNAME"] = ""
# The app under test is built without Prometheus metrics, whatever the
# developer's own .env says (set before .env is loaded, which does not override).
os.environ["OPEN_NOTEBOOK_METRICS_ENABLED"] = "false"
# Likewise the public address of a developer's own instance: links are built
# from the request unless a test sets this itself.
os.environ["OPEN_NOTEBOOK_PUBLIC_URL"] = ""

# A test never reaches a database it did not set up (tests/memdb.py patches the
# connection). Set, not defaulted, and before any .env is read: load_dotenv()
# does not override, but it does search the parent folders, so a checkout or
# worktree inside another one would otherwise connect to that one's database.
# Nothing listens on port 9. Tests that need a real database take a throwaway
# one from OPEN_NOTEBOOK_TEST_SURREAL_URL.
os.environ["SURREAL_URL"] = "ws://127.0.0.1:9/rpc"
os.environ["SURREAL_USER"] = "test"
os.environ["SURREAL_PASSWORD"] = "test"

# Load environment variables from .env file
# This must be done BEFORE any imports that depend on environment variables
from dotenv import load_dotenv

# Load .env file from project root
dotenv_path = Path(__file__).parent.parent / ".env"
if dotenv_path.exists():
    load_dotenv(dotenv_path)
    print(f"Loaded environment variables from {dotenv_path}")
else:
    print(f"Warning: .env file not found at {dotenv_path}")

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


@pytest.fixture(autouse=True)
def _no_token_encoding_download(monkeypatch):
    """Tests that patch ``tiktoken.get_encoding`` must reach the patch, and no
    test starts a background download (tests/test_token_encoding.py resets this)."""
    from open_notebook.utils import token_utils

    monkeypatch.setattr(token_utils, "_ready", True)


@pytest.fixture(autouse=True)
def _isolated_observability(monkeypatch):
    """Keep usage recording and local-only mode away from the database.

    Model calls record a usage event and read the local-only setting
    (ADR-020). In tests neither may reach a real SurrealDB: events are
    collected in memory, and the stored setting reads as "off" unless a test
    patches it. Yields the list of recorded event rows.
    """
    from open_notebook.observability import local_only, recorder

    events: list = []
    recorder.set_sink(events.append)
    local_only.reset_cached_state()
    monkeypatch.delenv(local_only.LOCAL_ONLY_ENV, raising=False)
    monkeypatch.delenv(recorder.TRACKING_ENV, raising=False)

    async def _stored_off() -> bool:
        return False

    monkeypatch.setattr(local_only, "_load_stored_setting", _stored_off)
    try:
        yield events
    finally:
        recorder.set_sink(None)
        local_only.reset_cached_state()


@pytest.fixture(autouse=True)
def _no_stored_login(monkeypatch, tmp_path):
    """
    The auth middleware asks the database whether a login is stored
    (api/auth_login.py). The suite runs without a database, so the default
    answer is "none"; tests of the stored login replace this.
    """
    try:
        from api import auth_login
    except Exception:
        yield
        return

    async def no_login():
        return None

    monkeypatch.setattr(auth_login, "load_stored_login", no_login)
    # The one-time setup code goes to a scratch folder, not the real data folder.
    monkeypatch.setattr(auth_login, "DATA_FOLDER", str(tmp_path / "data"))
    auth_login.invalidate_login_cache()
    yield
    auth_login.invalidate_login_cache()


@pytest.fixture(autouse=True)
def _isolated_accounts(monkeypatch):
    """
    Keep the accounts system (ADR-028..030) off the database and fresh for
    every test: the failed-login lockout counts in memory only, audit events
    are collected in a list (yielded), and the API rate limit, user cache and
    access-key cache start empty.
    """
    try:
        from api import access_keys, audit, users
        from api.api_rate_limit import api_rate_limiter, share_link_rate_limiter
        from api.login_rate_limit import login_rate_limiter
    except Exception:
        yield []
        return

    events: list = []
    monkeypatch.setattr(login_rate_limiter, "persist", False)
    login_rate_limiter.reset()
    audit.set_sink(events.append)
    api_rate_limiter.reset()
    share_link_rate_limiter.reset()
    users.forget_cached_user()
    access_keys.forget_cached_keys()
    try:
        yield events
    finally:
        audit.set_sink(None)
        login_rate_limiter.reset()
        api_rate_limiter.reset()
        users.forget_cached_user()
        access_keys.forget_cached_keys()
