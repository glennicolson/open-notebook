"""The test suite must never connect to a developer's own database."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from open_notebook.database import repository

ROOT = Path(__file__).parent.parent
NOWHERE = "ws://127.0.0.1:9/rpc"


def test_the_suite_points_at_no_database():
    assert os.environ["SURREAL_URL"] == NOWHERE
    assert repository.get_database_url() == NOWHERE


@pytest.mark.parametrize("where", ["environment", "parent .env"])
def test_a_configured_database_is_ignored(tmp_path, where):
    """Neither an exported address nor a .env in a parent folder gets through."""
    real = "ws://127.0.0.1:8999/rpc"
    env = {k: v for k, v in os.environ.items() if not k.startswith("SURREAL_")}
    if where == "environment":
        env["SURREAL_URL"] = real
    else:
        (tmp_path / ".env").write_text(f"SURREAL_URL={real}\n")
    inner = tmp_path / "checkout" / "tests"
    inner.mkdir(parents=True)
    (inner / "conftest.py").write_text((ROOT / "tests" / "conftest.py").read_text())
    probe = (
        "import os, runpy; runpy.run_path('tests/conftest.py'); "
        "from dotenv import load_dotenv, find_dotenv; "
        "load_dotenv(find_dotenv(usecwd=True)); "
        "print('URL=' + os.environ['SURREAL_URL'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=inner.parent,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"URL={NOWHERE}" in result.stdout
