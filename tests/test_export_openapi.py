"""scripts/export_openapi.py: the schema the frontend's types are generated from."""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "export_openapi.py"
COMMITTED = REPO_ROOT / "frontend" / "src" / "lib" / "api" / "openapi.json"


def _run(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    # No database settings at all: the export must not need them. PATH and HOME
    # are kept so the interpreter starts normally.
    env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_exports_the_schema_without_a_database(tmp_path):
    """Run from an unrelated directory, with nothing configured and no server."""
    out = tmp_path / "openapi.json"

    result = _run("-o", str(out), cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    schema = json.loads(out.read_text(encoding="utf-8"))
    assert schema["openapi"].startswith("3.")
    assert "/api/notebooks" in schema["paths"]
    assert "NotebookResponse" in schema["components"]["schemas"]


def test_committed_schema_is_current(tmp_path):
    """The committed file is what the code produces now.

    If this fails, a request or response model changed: run `make generate-api`
    and commit frontend/src/lib/api/openapi.json and generated.ts.
    """
    result = _run("--check", cwd=tmp_path)

    assert result.returncode == 0, (
        f"{COMMITTED.relative_to(REPO_ROOT)} is stale: run `make generate-api`.\n"
        f"{result.stderr}"
    )


def test_check_reports_a_stale_file(tmp_path):
    stale = tmp_path / "openapi.json"
    stale.write_text("{}\n", encoding="utf-8")

    result = _run("--check", "-o", str(stale), cwd=tmp_path)

    assert result.returncode == 1
    assert "out of date" in result.stderr
    assert stale.read_text(encoding="utf-8") == "{}\n", "--check must not write"
