"""scripts/install.sh: the one-command installer.

Every test runs the real script in a temporary folder with a PATH that holds
only a fake `docker`, a fake `curl` and the few standard tools the script
needs. A real Docker on the machine is therefore never reachable: nothing is
started, pulled or contacted, also in the "Docker is missing" tests.
"""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import List

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "install.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not installed")

# The standard tools install.sh calls. Linked into the test PATH one by one, so
# /usr/bin (where a real docker may live) is never on it.
STANDARD_TOOLS = ("cat", "chmod", "grep", "mkdir", "mv", "od", "openssl", "sleep", "tr")

FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_LOG"
case "$*" in
  "info") exit "${FAKE_DOCKER_INFO_STATUS:-0}" ;;
esac
exit 0
"""

FAKE_CURL = """#!/bin/sh
echo "$*" >> "$FAKE_CURL_LOG"
exit 0
"""


class Installer:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.bin = tmp_path / "fake-bin"
        self.bin.mkdir()
        self.docker_log = tmp_path / "docker.log"
        self.curl_log = tmp_path / "curl.log"
        self._tool("docker", FAKE_DOCKER)
        self._tool("curl", FAKE_CURL)
        for name in STANDARD_TOOLS:
            real = shutil.which(name)
            if real:
                (self.bin / name).symlink_to(real)
        # With a space, as in "Application Support": paths must stay quoted.
        self.dir = tmp_path / "open notebook"

    def _tool(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def remove_docker(self) -> None:
        (self.bin / "docker").unlink()

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        assert BASH is not None
        return subprocess.run(
            [BASH, str(SCRIPT), "--dir", str(self.dir), *args],
            capture_output=True,
            text=True,
            timeout=120,
            env={
                "PATH": str(self.bin),
                "HOME": str(self.tmp / "home"),
                "FAKE_DOCKER_LOG": str(self.docker_log),
                "FAKE_CURL_LOG": str(self.curl_log),
                "OPEN_NOTEBOOK_INSTALL_WAIT_SECONDS": "3",
                **env,
            },
        )

    def docker_calls(self) -> List[str]:
        if not self.docker_log.exists():
            return []
        return self.docker_log.read_text().splitlines()

    def changing_docker_calls(self) -> List[str]:
        """Calls that start, pull or run something (not the read-only checks)."""
        return [c for c in self.docker_calls() if c not in ("compose version", "info")]

    def key(self) -> str:
        match = re.search(
            r"^OPEN_NOTEBOOK_ENCRYPTION_KEY=(.+)$",
            (self.dir / ".env").read_text(),
            re.M,
        )
        assert match
        return match.group(1)


@pytest.fixture
def installer(tmp_path: Path) -> Installer:
    return Installer(tmp_path)


def test_script_is_valid_bash_and_executable() -> None:
    assert BASH is not None
    result = subprocess.run([BASH, "-n", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert os.access(SCRIPT, os.X_OK)


def test_help(installer: Installer) -> None:
    result = installer.run("--help")

    assert result.returncode == 0
    for flag in ("--local", "--dir", "--dry-run", "--no-start", "--chat-model"):
        assert flag in result.stdout
    assert installer.docker_calls() == []


@pytest.mark.parametrize(
    "args", [["--frobnicate"], ["--chat-model"], ["--chat-model", "bad name; rm -rf"]]
)
def test_bad_arguments_fail_before_doing_anything(
    installer: Installer, args: List[str]
) -> None:
    result = installer.run(*args)

    assert result.returncode != 0
    assert "ERROR" in result.stderr
    assert not installer.dir.exists()
    assert installer.changing_docker_calls() == []


class TestDryRun:
    def test_changes_nothing_and_says_what_it_would_do(
        self, installer: Installer
    ) -> None:
        result = installer.run("--dry-run", "--local")

        assert result.returncode == 0, result.stderr
        assert not installer.dir.exists()
        assert installer.changing_docker_calls() == []
        assert not installer.curl_log.exists()

        out = result.stdout
        assert f"would create {installer.dir}" in out
        assert f"would write {installer.dir}/.env" in out
        assert f"would write {installer.dir}/docker-compose.yml" in out
        assert f"would write {installer.dir}/docker-compose.override.yml" in out
        assert "would run: docker compose up -d ollama" in out
        assert "would run: docker compose exec -T ollama ollama pull llama3.2" in out
        assert "ollama pull nomic-embed-text" in out
        assert "would run: docker compose up -d " in out
        assert "Nothing was changed" in out
        assert "http://localhost:8502" in out
        # A dry run must not print a key it never stored.
        assert not re.search(r"[0-9a-f]{64}", out)

    def test_without_local_there_is_no_ollama(self, installer: Installer) -> None:
        result = installer.run("--dry-run")

        assert result.returncode == 0
        assert "ollama" not in result.stdout.lower()
        assert "docker-compose.override.yml" not in result.stdout

    def test_reports_missing_docker_without_failing(self, installer: Installer) -> None:
        installer.remove_docker()

        result = installer.run("--dry-run")

        assert result.returncode == 0
        assert "Docker is not installed" in result.stderr
        assert "Fix the Docker warning above first" in result.stdout

    def test_existing_files_are_reported_as_kept(self, installer: Installer) -> None:
        installer.run("--no-start")
        before = (installer.dir / ".env").read_text()

        result = installer.run("--dry-run", "--local")

        assert f"kept     {installer.dir}/.env" in result.stdout
        assert f"kept     {installer.dir}/docker-compose.yml" in result.stdout
        assert "would write" in result.stdout  # the override is new
        assert (installer.dir / ".env").read_text() == before
        assert not (installer.dir / "docker-compose.override.yml").exists()


class TestFiles:
    def test_env_gets_a_fresh_private_key(self, installer: Installer) -> None:
        result = installer.run("--no-start")

        assert result.returncode == 0, result.stderr
        env_file = installer.dir / ".env"
        assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
        key = installer.key()
        assert re.fullmatch(r"[0-9a-f]{64}", key)
        assert key != "change-me-to-a-secret-string"
        # The key is written to the file, never to the terminal.
        assert key not in result.stdout + result.stderr
        assert installer.changing_docker_calls() == []

    def test_every_install_gets_its_own_key(self, tmp_path: Path) -> None:
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        first = Installer(tmp_path / "a")
        second = Installer(tmp_path / "b")
        first.run("--no-start")
        second.run("--no-start")

        assert first.key() != second.key()

    def test_compose_file_is_the_one_in_the_repository(
        self, installer: Installer
    ) -> None:
        installer.run("--no-start")

        written = (installer.dir / "docker-compose.yml").read_text()
        assert written == (ROOT / "docker-compose.yml").read_text(), (
            "scripts/install.sh embeds docker-compose.yml: update compose_yaml() "
            "in the script whenever docker-compose.yml changes"
        )
        assert '"${OPEN_NOTEBOOK_BIND_ADDRESS:-127.0.0.1}:8502:8502"' in written
        assert not (installer.dir / "docker-compose.override.yml").exists()

    def test_local_adds_ollama_and_the_preset(self, installer: Installer) -> None:
        installer.run("--no-start", "--local")

        override = (installer.dir / "docker-compose.override.yml").read_text()
        assert "image: ollama/ollama:latest" in override
        assert "- OLLAMA_API_BASE=http://ollama:11434" in override
        assert "- OPEN_NOTEBOOK_LOCAL_PRESET=ollama" in override
        assert "- OPEN_NOTEBOOK_LOCAL_CHAT_MODEL=llama3.2" in override
        assert "- OPEN_NOTEBOOK_LOCAL_EMBEDDING_MODEL=nomic-embed-text" in override
        # Ollama has no authentication: it must not be published on the host.
        assert "ports:" not in override

    def test_local_models_can_be_chosen(self, installer: Installer) -> None:
        installer.run(
            "--no-start",
            "--local",
            "--chat-model",
            "qwen3:4b",
            "--embedding-model=mxbai-embed-large",
        )

        override = (installer.dir / "docker-compose.override.yml").read_text()
        assert "- OPEN_NOTEBOOK_LOCAL_CHAT_MODEL=qwen3:4b" in override
        assert "- OPEN_NOTEBOOK_LOCAL_EMBEDDING_MODEL=mxbai-embed-large" in override

    def test_generated_files_parse_as_yaml(self, installer: Installer) -> None:
        yaml = pytest.importorskip("yaml")
        installer.run("--no-start", "--local")

        base = yaml.safe_load((installer.dir / "docker-compose.yml").read_text())
        override = yaml.safe_load(
            (installer.dir / "docker-compose.override.yml").read_text()
        )
        assert set(base["services"]) == {"surrealdb", "open_notebook"}
        assert set(override["services"]) == {"ollama", "open_notebook"}
        assert override["services"]["open_notebook"]["depends_on"] == ["ollama"]

    def test_default_folder_is_under_home(self, installer: Installer) -> None:
        assert BASH is not None
        home = installer.tmp / "home"
        home.mkdir()
        result = subprocess.run(
            [BASH, str(SCRIPT), "--no-start"],
            capture_output=True,
            text=True,
            timeout=60,
            env={
                "PATH": str(installer.bin),
                "HOME": str(home),
                "FAKE_DOCKER_LOG": str(installer.docker_log),
            },
        )

        assert result.returncode == 0, result.stderr
        assert (home / "open-notebook" / ".env").exists()


class TestIdempotent:
    def test_second_run_overwrites_nothing(self, installer: Installer) -> None:
        installer.run("--no-start", "--local")
        files = [".env", "docker-compose.yml", "docker-compose.override.yml"]
        before = {name: (installer.dir / name).read_bytes() for name in files}
        data = installer.dir / "notebook_data"
        data.mkdir()
        (data / "mine.txt").write_text("my notes")

        result = installer.run("--no-start", "--local", "--chat-model", "other")

        assert result.returncode == 0, result.stderr
        assert {name: (installer.dir / name).read_bytes() for name in files} == before
        assert (data / "mine.txt").read_text() == "my notes"
        assert result.stdout.count("kept     ") == 4  # folder + three files
        assert "wrote" not in result.stdout

    def test_user_edited_files_survive(self, installer: Installer) -> None:
        installer.dir.mkdir()
        (installer.dir / ".env").write_text("OPEN_NOTEBOOK_ENCRYPTION_KEY=my-own-key\n")
        (installer.dir / "docker-compose.yml").write_text("services: {}\n")

        result = installer.run("--no-start")

        assert result.returncode == 0
        assert (installer.dir / ".env").read_text() == (
            "OPEN_NOTEBOOK_ENCRYPTION_KEY=my-own-key\n"
        )
        assert (installer.dir / "docker-compose.yml").read_text() == "services: {}\n"

    def test_warns_about_an_env_file_without_a_key(self, installer: Installer) -> None:
        installer.dir.mkdir()
        (installer.dir / ".env").write_text("OPEN_NOTEBOOK_PASSWORD=secret\n")

        result = installer.run("--no-start")

        assert "has no OPEN_NOTEBOOK_ENCRYPTION_KEY" in result.stderr
        assert (installer.dir / ".env").read_text() == (
            "OPEN_NOTEBOOK_PASSWORD=secret\n"
        )


class TestStart:
    def test_cloud_install_starts_the_stack(self, installer: Installer) -> None:
        result = installer.run()

        assert result.returncode == 0, result.stderr
        assert installer.changing_docker_calls() == ["compose up -d"]
        assert "Open Notebook: http://localhost:8502" in result.stdout
        assert "add an AI provider" in result.stdout
        # It waited for the API's health endpoint.
        assert "http://127.0.0.1:5055/health" in installer.curl_log.read_text()

    def test_local_install_pulls_models_before_starting_the_app(
        self, installer: Installer
    ) -> None:
        result = installer.run("--local", "--chat-model", "gemma3:1b")

        assert result.returncode == 0, result.stderr
        assert installer.changing_docker_calls() == [
            "compose up -d ollama",
            "compose exec -T ollama ollama list",
            "compose exec -T ollama ollama pull gemma3:1b",
            "compose exec -T ollama ollama pull nomic-embed-text",
            "compose up -d",
        ]
        assert "gemma3:1b (chat) and nomic-embed-text (embeddings)" in result.stdout

    def test_docker_not_running_stops_before_writing_anything(
        self, installer: Installer
    ) -> None:
        result = installer.run(FAKE_DOCKER_INFO_STATUS="1")

        assert result.returncode == 1
        assert "Docker is installed but not running" in result.stderr
        assert not installer.dir.exists()
        assert installer.changing_docker_calls() == []

    def test_missing_docker_stops_with_install_instructions(
        self, installer: Installer
    ) -> None:
        installer.remove_docker()

        result = installer.run()

        assert result.returncode == 1
        assert "Docker is not installed" in result.stderr
        assert "docker.com" in result.stderr
        assert not installer.dir.exists()

    def test_a_failing_pull_stops_the_install(self, installer: Installer) -> None:
        installer._tool(
            "docker",
            '#!/bin/sh\necho "$*" >> "$FAKE_DOCKER_LOG"\n'
            'case "$*" in *"ollama pull"*) exit 1 ;; esac\nexit 0\n',
        )

        result = installer.run("--local")

        assert result.returncode != 0
        # The app is not started with no models to offer.
        assert installer.changing_docker_calls()[-1].startswith(
            "compose exec -T ollama ollama pull"
        )
        assert "compose up -d" not in installer.changing_docker_calls()
