"""The Docker image must not run its programs as root (ADR-019).

Building the image is not part of the unit suite, so these tests pin the
pieces that make it work: the Dockerfile's user and ownership, and the
entrypoint's behaviour when it is not root (which is how CI runs it).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text()
ENTRYPOINT = ROOT / "scripts" / "docker-entrypoint.sh"
ENTRYPOINT_TEXT = ENTRYPOINT.read_text()
SUPERVISORD = (ROOT / "supervisord.conf").read_text()


def _stage(name: str) -> str:
    """The Dockerfile text of one build stage."""
    match = re.search(
        rf"^FROM \S+ AS {name}\n(.*?)(?=^FROM |\Z)", DOCKERFILE, re.S | re.M
    )
    assert match, f"stage {name} not found"
    return match.group(1)


class TestDockerfile:
    def test_runtime_creates_the_unprivileged_user(self) -> None:
        base = _stage("runtime-base")
        assert "ARG APP_UID=1000" in base
        assert "ARG APP_GID=1000" in base
        assert "useradd --uid ${APP_UID} --gid ${APP_GID}" in base
        assert "ENV OPEN_NOTEBOOK_USER=opennotebook" in base

    def test_everything_copied_into_the_runtime_is_owned_by_that_user(self) -> None:
        copies = [
            line
            for line in _stage("runtime-base").splitlines()
            if line.startswith("COPY ") and " /app" in line
        ]
        assert len(copies) >= 7
        for line in copies:
            assert "--chown=opennotebook:opennotebook" in line, line

    def test_no_recursive_chown_layer(self) -> None:
        # `RUN chown -R` over the venv would store it twice in the image.
        instructions = "\n".join(
            line
            for line in DOCKERFILE.splitlines()
            if not line.lstrip().startswith("#")
        )
        assert not re.search(r"chown\s+-R", instructions)

    def test_writable_directories_belong_to_the_user(self) -> None:
        base = _stage("runtime-base")
        chown = re.search(r"chown opennotebook:opennotebook ([^&]+)&&", base, re.S)
        assert chown
        owned = chown.group(1).replace("\\", " ").split()
        for path in (
            "/app/data",
            "/app/frontend/.next/cache",
            "/var/log/supervisor",
        ):
            assert path in owned
        assert "chown opennotebook:opennotebook /mydata" in _stage("single")

    def test_container_starts_through_the_entrypoint_not_a_user_instruction(
        self,
    ) -> None:
        # Root at start is deliberate: the entrypoint fixes old data folders,
        # then drops privileges. A USER line would break existing bind mounts.
        assert not re.search(r"^USER ", DOCKERFILE, re.M)
        assert 'ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]' in DOCKERFILE


class TestSupervisord:
    def test_pidfile_is_writable_without_root(self) -> None:
        assert "pidfile=/tmp/supervisord.pid" in SUPERVISORD

    def test_telegram_bot_program_is_off_by_default(self) -> None:
        block = SUPERVISORD.split("[program:telegram-bot]", 1)[1]
        assert '${OPEN_NOTEBOOK_TELEGRAM_BOT:-false}' in block
        assert "autorestart=unexpected" in block and "exitcodes=0" in block
        assert "python -m api.telegram_bot" in block

    def test_no_program_pins_a_user(self) -> None:
        # supervisord itself runs unprivileged; `user=` would fail for any
        # other uid (`--user`, runAsNonRoot).
        assert not re.search(r"^user\s*=", SUPERVISORD, re.M)


class TestEntrypointScript:
    def test_drops_privileges_with_setpriv_before_the_command(self) -> None:
        assert (
            'exec setpriv --reuid "$APP_UID" --regid "$APP_GID" --init-groups -- "$@"'
            in ENTRYPOINT_TEXT
        )
        assert ENTRYPOINT_TEXT.rstrip().endswith('exec "$@"')

    def test_data_folders_are_handed_over(self) -> None:
        assert "ensure_owned /app/data" in ENTRYPOINT_TEXT
        assert "ensure_owned /mydata" in ENTRYPOINT_TEXT

    def test_stdio_handover_avoids_the_two_traps(self) -> None:
        line = next(
            ln for ln in ENTRYPOINT_TEXT.splitlines() if "/fd/1" in ln and "chown" in ln
        )
        # This shell's fds, not the chown process's own...
        assert '"/proc/$$/fd/1" "/proc/$$/fd/2"' in line
        assert "/proc/self" not in line
        # ...and no redirection: dash would point fd 2 at /dev/null first.
        assert ">" not in line

    def test_opt_in_installs_run_as_the_app_user(self) -> None:
        installs = [
            ln.strip() for ln in ENTRYPOINT_TEXT.splitlines() if "uv pip install" in ln
        ]
        assert len(installs) == 2
        for line in installs:
            assert line.startswith("if as_app uv pip install"), line
        assert 'as_app "$VENV_PY" -m playwright install chromium' in ENTRYPOINT_TEXT
        # apt needs root, so only this step stays outside as_app.
        assert '"$VENV_PY" -m playwright install-deps chromium' in ENTRYPOINT_TEXT

    def test_is_valid_posix_shell(self) -> None:
        result = subprocess.run(
            ["sh", "-n", str(ENTRYPOINT)], capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="exercises the non-root path")
class TestEntrypointAsNonRoot:
    """Started as a normal user (`--user`, runAsNonRoot) there is nothing to
    drop and nothing to chown: the command must simply run."""

    def _run(self, *command: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(ENTRYPOINT), *command],
            capture_output=True,
            text=True,
            timeout=60,
            env={
                "PATH": os.environ["PATH"],
                "HOME": os.environ.get("HOME", "/"),
                **env,
            },
        )

    def test_runs_the_command_as_the_current_user(self) -> None:
        result = self._run("sh", "-c", "echo ran-as-$(id -u)")

        assert result.returncode == 0, result.stderr
        assert f"ran-as-{os.getuid()}" in result.stdout
        assert f"[entrypoint] Starting Open Notebook (uid {os.getuid()})." in (
            result.stdout
        )
        assert "setpriv" not in result.stdout + result.stderr
        assert "Giving" not in result.stdout

    def test_passes_arguments_and_exit_status_through(self) -> None:
        result = self._run("sh", "-c", 'echo "$1"; exit 7', "sh", "two words")

        assert result.returncode == 7
        assert "two words" in result.stdout

    def test_unwritable_home_falls_back_to_tmp(self) -> None:
        result = self._run("sh", "-c", 'echo "home=$HOME"', HOME="/nonexistent-home")

        assert "home=/tmp" in result.stdout

    def test_opt_in_runtime_without_a_venv_degrades_instead_of_failing(self) -> None:
        # No /app/.venv on the test machine: the install is skipped loudly
        # and the command still runs.
        result = self._run("echo", "still-started", OPEN_NOTEBOOK_ENABLE_DOCLING="true")

        assert result.returncode == 0
        assert "still-started" in result.stdout
        assert "skipping Docling install" in result.stdout
