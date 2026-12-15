"""Tests for the code-run sandbox (open_notebook.sandbox).

Most tests use a fake DockerClient. The runner tests execute RUNNER_SOURCE
with the host Python, but only with trivial code written in this file, never
AI-written code. One test runs a real container and is skipped unless Docker
is reachable and python:3.12-slim is already present locally (no pulls here).
"""

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from open_notebook.exceptions import (
    ConfigurationError,
    ConflictError,
    ExternalServiceError,
    InvalidInputError,
)
from open_notebook.sandbox import service
from open_notebook.sandbox.docker_client import (
    DockerClient,
    DockerError,
    RunResult,
    _container_name,
)
from open_notebook.sandbox.runner import RESULT_MARKER, RUNNER_SOURCE
from open_notebook.sandbox.service import (
    SandboxLimits,
    build_run_args,
    build_sandbox_image,
    run_python,
    sandbox_image_tag,
    sandbox_status,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class FakeDocker(DockerClient):
    def __init__(
        self,
        *,
        available: bool = True,
        image: bool = True,
        result: Optional[RunResult] = None,
        build_error: Optional[DockerError] = None,
    ) -> None:
        super().__init__(binary="docker-not-used")
        self._available = available
        self._image = image
        self._result = result or RunResult(0, b"", b"", False)
        self._build_error = build_error
        self.run_calls: List[Dict[str, Any]] = []
        self.build_calls: List[Any] = []

    async def available(self) -> bool:
        return self._available

    async def image_exists(self, tag: str) -> bool:
        return self._image

    async def build(self, context_dir: str, tag: str, timeout: float = 1200) -> str:
        self.build_calls.append((context_dir, tag))
        if self._build_error:
            raise self._build_error
        return "built ok"

    async def run(self, args, stdin, timeout, **kwargs) -> RunResult:  # type: ignore[override]
        self.run_calls.append({"args": args, "stdin": stdin, "timeout": timeout})
        return self._result


def result_line(**overrides: Any) -> bytes:
    data: Dict[str, Any] = {
        "ok": True,
        "stdout": "",
        "stderr": "",
        "error": None,
        "images": {},
        "table": None,
    }
    data.update(overrides)
    return (RESULT_MARKER + json.dumps(data) + "\n").encode()


# --- run arguments -------------------------------------------------------------


def test_run_args_have_every_hardening_flag_and_no_mounts():
    limits = SandboxLimits()
    args = build_run_args("on-sandbox-abc", "img:tag", limits)
    joined = " ".join(args[: args.index("img:tag")])

    for flag in [
        "run --rm -i --name on-sandbox-abc",
        "--network none",
        "--read-only",
        "--tmpfs /work:rw,size=128m,uid=10001,gid=10001,mode=0700",
        "--tmpfs /tmp:rw,size=16m,uid=10001,gid=10001",
        "--user 10001:10001",
        "--cpus 1",
        "--memory 512m",
        "--memory-swap 512m",
        "--pids-limit 64",
        "--cap-drop ALL",
        "--security-opt no-new-privileges",
        "--ipc none",
        "--workdir /work",
        "-e MPLCONFIGDIR=/tmp",
        "-e HOME=/tmp",
        "-e PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint python",
    ]:
        assert flag in joined, flag

    for forbidden in ["-v", "--volume", "--mount", "--privileged", "--cap-add"]:
        assert not any(a == forbidden or a.startswith(forbidden + "=") for a in args)
    assert args[-4:] == ["img:tag", "-I", "-c", RUNNER_SOURCE]
    assert _container_name(args) == "on-sandbox-abc"


def test_limits_from_env_are_validated_and_clamped(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_TIMEOUT", "99999")
    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_MEMORY_MB", "not-a-number")
    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_CPUS", "0.01")
    limits = SandboxLimits.from_env()
    assert limits.timeout_s == 600
    assert limits.memory_mb == 512
    assert limits.cpus == 0.25

    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_TIMEOUT", "30")
    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_MEMORY_MB", "1024")
    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_CPUS", "2")
    limits = SandboxLimits.from_env()
    assert (limits.timeout_s, limits.memory_mb, limits.cpus) == (30, 1024, 2.0)


def test_image_tag_is_stable_and_hash_based(monkeypatch):
    monkeypatch.delenv("OPEN_NOTEBOOK_SANDBOX_IMAGE", raising=False)
    tag = sandbox_image_tag()
    assert tag == sandbox_image_tag()
    repo, _, digest = tag.partition(":")
    assert repo == "open-notebook-sandbox"
    assert len(digest) == 12 and all(c in "0123456789abcdef" for c in digest)

    monkeypatch.setenv("OPEN_NOTEBOOK_SANDBOX_IMAGE", "my/sandbox:1")
    assert sandbox_image_tag() == "my/sandbox:1"


def test_image_tag_changes_with_requirements(monkeypatch, tmp_path):
    monkeypatch.delenv("OPEN_NOTEBOOK_SANDBOX_IMAGE", raising=False)
    for name in ("Dockerfile", "requirements.txt"):
        shutil.copy(service.SANDBOX_IMAGE_DIR / name, tmp_path / name)
    monkeypatch.setattr(service, "SANDBOX_IMAGE_DIR", tmp_path)
    before = sandbox_image_tag()
    (tmp_path / "requirements.txt").write_text("pandas==2.2.2\n")
    assert sandbox_image_tag() != before


# --- refusals ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_refuses_when_docker_unreachable():
    fake = FakeDocker(available=False)
    with pytest.raises(ConfigurationError, match="Docker is not reachable"):
        await run_python("print(1)", {}, client=fake)
    assert fake.run_calls == []


@pytest.mark.asyncio
async def test_refuses_when_image_missing():
    fake = FakeDocker(image=False)
    with pytest.raises(ConfigurationError, match="Build the sandbox image in Settings"):
        await run_python("print(1)", {}, client=fake, image="x:y")
    assert fake.run_calls == []


@pytest.mark.asyncio
async def test_refuses_oversized_code_and_inputs():
    fake = FakeDocker()
    with pytest.raises(InvalidInputError):
        await run_python("x = 1\n" * 20_000, {}, client=fake)
    limits = SandboxLimits(max_input_mb=1)
    with pytest.raises(InvalidInputError):
        await run_python(
            "print(1)",
            {"big.csv": b"a" * (1024 * 1024 + 1)},
            client=fake,
            limits=limits,
        )
    with pytest.raises(InvalidInputError):
        await run_python("   ", {}, client=fake)
    assert fake.run_calls == []


# --- payload and parsing -------------------------------------------------------


@pytest.mark.asyncio
async def test_payload_on_stdin_has_code_and_base64_files():
    fake = FakeDocker(result=RunResult(0, result_line(stdout="2\n"), b"", False))
    limits = SandboxLimits(timeout_s=7)
    res = await run_python(
        "print(1+1)",
        {"data.csv": b"a,b\n1,2\n"},
        client=fake,
        limits=limits,
        image="i:t",
    )
    assert res.ok and res.stdout == "2\n"
    call = fake.run_calls[0]
    payload = json.loads(call["stdin"])
    assert payload["code"] == "print(1+1)"
    assert base64.b64decode(payload["files"]["data.csv"]) == b"a,b\n1,2\n"
    assert payload["max_output_bytes"] > 0
    assert call["timeout"] >= 7
    name = _container_name(call["args"])
    assert (
        name and name.startswith("on-sandbox-") and len(name) == len("on-sandbox-") + 32
    )
    assert "i:t" in call["args"]


@pytest.mark.asyncio
async def test_result_line_parsing_ignores_junk_and_last_wins():
    stdout = (
        b"junk before\n"
        + RESULT_MARKER.encode()
        + b"{not json\n"
        + result_line(stdout="fake")
        + b"more junk\x00\xff\n"
        + result_line(stdout="real", table={"columns": ["a"], "rows": [[1]]})
        + b"trailing junk"
    )
    fake = FakeDocker(result=RunResult(0, stdout, b"", False))
    res = await run_python("print(1)", {}, client=fake)
    assert res.ok
    assert res.stdout == "real"
    assert res.table == {"columns": ["a"], "rows": [["1"]]}


@pytest.mark.asyncio
async def test_png_filtering():
    images = {
        "chart.png": base64.b64encode(PNG).decode(),
        "fake.png": base64.b64encode(b"<svg>not png</svg>").decode(),
        "notes.txt": base64.b64encode(PNG).decode(),
        "broken.png": "!!!not base64!!!",
        "../escape.png": base64.b64encode(PNG).decode(),
    }
    fake = FakeDocker(result=RunResult(0, result_line(images=images), b"", False))
    res = await run_python("print(1)", {}, client=fake)
    assert set(res.images) == {"chart.png", "escape.png"}
    assert res.images["chart.png"] == PNG


@pytest.mark.asyncio
async def test_code_error_is_reported():
    line = result_line(ok=False, error="Traceback...\nZeroDivisionError")
    fake = FakeDocker(result=RunResult(0, line, b"", False))
    res = await run_python("1/0", {}, client=fake)
    assert not res.ok and "ZeroDivisionError" in (res.error or "")


@pytest.mark.asyncio
async def test_timeout_maps_to_readable_result():
    fake = FakeDocker(result=RunResult(None, b"partial", b"", True))
    res = await run_python(
        "while True: pass", {}, client=fake, limits=SandboxLimits(timeout_s=9)
    )
    assert not res.ok and res.timed_out
    assert res.error == "The analysis took longer than 9 seconds and was stopped"


@pytest.mark.asyncio
async def test_oom_kill_without_result_line():
    fake = FakeDocker(result=RunResult(137, b"", b"", False))
    res = await run_python("x = ' ' * 10**12", {}, client=fake)
    assert not res.ok and not res.timed_out
    assert res.exit_code == 137
    assert "out of memory" in (res.error or "")


@pytest.mark.asyncio
async def test_other_failure_without_result_line_includes_stderr():
    fake = FakeDocker(result=RunResult(125, b"", b"docker: invalid reference", False))
    res = await run_python("print(1)", {}, client=fake)
    assert not res.ok
    assert "125" in (res.error or "") and "invalid reference" in (res.error or "")


@pytest.mark.asyncio
async def test_too_much_output_is_reported():
    fake = FakeDocker(
        result=RunResult(None, b"x" * 100, b"", False, stdout_truncated=True)
    )
    res = await run_python("print(1)", {}, client=fake)
    assert not res.ok and "too much output" in (res.error or "")


# --- status and build -----------------------------------------------------------


@pytest.mark.asyncio
async def test_status_and_build():
    status = await sandbox_status(FakeDocker(available=False))
    assert status["docker_available"] is False and status["image_ready"] is False
    assert status["image"] == sandbox_image_tag()

    status = await sandbox_status(FakeDocker())
    assert status == {
        "docker_available": True,
        "image": sandbox_image_tag(),
        "image_ready": True,
    }

    with pytest.raises(ConfigurationError):
        await build_sandbox_image(FakeDocker(available=False))

    fake = FakeDocker()
    assert await build_sandbox_image(fake) == "built ok"
    assert fake.build_calls == [(str(service.SANDBOX_IMAGE_DIR), sandbox_image_tag())]

    failing = FakeDocker(build_error=DockerError("exit 1", "ERROR: no wheel"))
    with pytest.raises(ExternalServiceError, match="no wheel"):
        await build_sandbox_image(failing)


# --- runner, executed with the host Python on test-authored code only ---------


def run_runner(workdir: Path, code: str, files: Optional[Dict[str, bytes]] = None):
    payload = {
        "code": code,
        "files": {k: base64.b64encode(v).decode() for k, v in (files or {}).items()},
        "max_output_bytes": 10_000,
    }
    env = {"ON_SANDBOX_WORKDIR": str(workdir), "PATH": os.environ.get("PATH", "")}
    proc = subprocess.run(
        [sys.executable, "-I", "-c", RUNNER_SOURCE],
        input=json.dumps(payload).encode(),
        capture_output=True,
        env=env,
        timeout=60,
    )
    parsed = service._parse_result_line(proc.stdout)
    assert parsed is not None, proc.stderr.decode()
    return parsed


def test_runner_captures_output(tmp_path):
    res = run_runner(tmp_path, "import sys\nprint(1+1)\nprint('warn', file=sys.stderr)")
    assert res["ok"] is True
    assert res["stdout"] == "2\n"
    assert res["stderr"] == "warn\n"
    assert res["error"] is None
    assert res["images"] == {} and res["table"] is None


def test_runner_captures_exceptions(tmp_path):
    res = run_runner(tmp_path, "x = 1\ny = x / 0\n")
    assert res["ok"] is False
    assert "ZeroDivisionError" in res["error"]
    assert 'File "analysis.py", line 2' in res["error"]
    assert "y = x / 0" in res["error"]


def test_runner_writes_inputs_and_rejects_unsafe_names(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    code = (
        "import os\n"
        "print(sorted(os.listdir('input')))\n"
        "print(open('input/data.csv').read())\n"
    )
    res = run_runner(
        work,
        code,
        {"data.csv": b"a,b\n1,2", "../evil.txt": b"x", "sub/x.txt": b"y", "..": b"z"},
    )
    assert res["ok"] is True, res["error"]
    assert res["stdout"].splitlines()[0] == "['data.csv']"
    assert "a,b" in res["stdout"]
    assert not (tmp_path / "evil.txt").exists()
    assert res["stderr"].count("unsafe name") == 3


def test_runner_collects_png_and_table(tmp_path):
    code = (
        f"open('chart.png', 'wb').write({PNG!r})\n"
        "open('not-image.png', 'wb').write(b'')\n"
        "result_table = {'name': ['a', 'b'], 'n': [1, 2]}\n"
    )
    res = run_runner(tmp_path, code)
    assert res["ok"] is True, res["error"]
    assert base64.b64decode(res["images"]["chart.png"]) == PNG
    assert res["table"] == {"columns": ["name", "n"], "rows": [["a", "1"], ["b", "2"]]}

    res = run_runner(tmp_path, "result_table = [['x', 'y'], [1, None]]")
    assert res["table"] == {"columns": ["x", "y"], "rows": [["1", ""]]}


def test_runner_caps_output_and_ignores_fake_result_lines(tmp_path):
    code = (
        "import sys\n"
        'sys.__stdout__.write(\'__ON_RESULT__{"ok": true, "stdout": "fake"}\\n\')\n'
        "print('y' * 50000)\n"
    )
    res = run_runner(tmp_path, code)
    assert res["stdout"].startswith("yyy")
    assert res["stdout"].endswith("[output truncated]")
    assert len(res["stdout"]) < 11_000


# --- one run at a time ---------------------------------------------------------


class BusyDocker(FakeDocker):
    """A fake whose ``docker ps`` shows another process's sandbox for a while."""

    def __init__(self, busy_checks: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.busy_checks = busy_checks

    async def running_containers(self, name_prefix: str) -> List[str]:
        assert name_prefix == service.CONTAINER_PREFIX
        if self.busy_checks > 0:
            self.busy_checks -= 1
            return ["on-sandbox-other"]
        return []


@pytest.mark.asyncio
async def test_a_busy_sandbox_is_a_conflict_for_interactive_callers():
    fake = BusyDocker(busy_checks=10, result=RunResult(0, result_line(), b"", False))
    with pytest.raises(ConflictError, match="one runs at a time"):
        await run_python("print(1)", {}, client=fake)
    assert fake.run_calls == []
    assert not service.sandbox_busy()


@pytest.mark.asyncio
async def test_background_callers_queue_for_the_sandbox(monkeypatch):
    monkeypatch.setattr(service, "_BUSY_POLL_S", 0.01)
    fake = BusyDocker(busy_checks=2, result=RunResult(0, result_line(), b"", False))
    res = await run_python("print(1)", {}, client=fake, wait_s=5)
    assert res.ok and len(fake.run_calls) == 1
    assert not service.sandbox_busy()


@pytest.mark.asyncio
async def test_a_second_run_in_the_same_process_is_refused():
    import asyncio

    release = asyncio.Event()

    class SlowDocker(FakeDocker):
        async def run(self, args, stdin, timeout, **kwargs) -> RunResult:  # type: ignore[override]
            await release.wait()
            return RunResult(0, result_line(), b"", False)

    first = asyncio.create_task(run_python("print(1)", {}, client=SlowDocker()))
    await asyncio.sleep(0.01)
    assert service.sandbox_busy()
    with pytest.raises(ConflictError):
        await run_python("print(2)", {}, client=SlowDocker())
    release.set()
    assert (await first).ok
    assert not service.sandbox_busy()


# --- real container ---------------------------------------------------------------


def _docker_ready() -> bool:
    docker = os.environ.get("DOCKER_BIN") or "docker"
    try:
        for args in (
            ["version", "--format", "{{.Server.Version}}"],
            ["image", "inspect", "python:3.12-slim"],
        ):
            proc = subprocess.run([docker, *args], capture_output=True, timeout=10)
            if proc.returncode != 0:
                return False
    except (OSError, subprocess.TimeoutExpired):
        return False
    return True


@pytest.mark.skipif(
    not _docker_ready(),
    reason="Docker is not reachable or python:3.12-slim is not present locally",
)
@pytest.mark.asyncio
async def test_real_container_is_locked_down():
    code = (
        "import os, socket\n"
        "print(6 * 7)\n"
        "try:\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=2)\n"
        "    net = 'connected'\n"
        "except OSError as e:\n"
        "    net = 'blocked'\n"
        "try:\n"
        "    open('/etc/x', 'w').write('x')\n"
        "    fs = 'wrote'\n"
        "except OSError:\n"
        "    fs = 'blocked'\n"
        "print(net, fs, os.getuid() == 10001)\n"
        "print(open('input/hello.txt').read())\n"
        f"open('plot.png', 'wb').write({PNG!r})\n"
        "result_table = [['k', 'v'], ['a', 1]]\n"
    )
    res = await run_python(
        code,
        {"hello.txt": b"hi from stdin"},
        image="python:3.12-slim",
        limits=SandboxLimits(timeout_s=30),
    )
    assert res.ok, (res.error, res.stderr)
    lines = res.stdout.splitlines()
    assert lines[0] == "42"
    assert lines[1] == "blocked blocked True"
    assert lines[2] == "hi from stdin"
    assert res.images == {"plot.png": PNG}
    assert res.table == {"columns": ["k", "v"], "rows": [["a", "1"]]}


@pytest.mark.skipif(
    not _docker_ready(),
    reason="Docker is not reachable or python:3.12-slim is not present locally",
)
@pytest.mark.asyncio
async def test_real_container_timeout_kills_and_removes_container():
    client = DockerClient()
    res = await run_python(
        "while True:\n    pass\n",
        {},
        client=client,
        image="python:3.12-slim",
        limits=SandboxLimits(timeout_s=1),
    )
    assert res.timed_out and not res.ok
    left = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "name=on-sandbox-"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert left.stdout.strip() == ""


def _sandbox_image_ready() -> bool:
    docker = os.environ.get("DOCKER_BIN") or "docker"
    try:
        proc = subprocess.run(
            [docker, "image", "inspect", sandbox_image_tag()],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


@pytest.mark.skipif(
    not _sandbox_image_ready(),
    reason="The sandbox image is not built (Settings → Studio outputs builds it)",
)
@pytest.mark.asyncio
async def test_real_sandbox_image_runs_pandas_and_draws_a_chart():
    code = (
        "import pandas as pd\n"
        "import matplotlib\n"
        "matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\n"
        "df = pd.read_csv('input/data.csv')\n"
        "totals = df.groupby('region')['amount'].sum()\n"
        "print(totals.to_dict())\n"
        "totals.plot(kind='bar')\n"
        "plt.savefig('chart.png')\n"
        "result_table = [['region', 'amount'], *map(list, totals.items())]\n"
    )
    res = await run_python(
        code,
        {"data.csv": b"region,amount\nnorth,3\nsouth,5\nnorth,4\n"},
        limits=SandboxLimits(timeout_s=60),
    )
    assert res.ok, (res.error, res.stderr)
    assert res.stdout.strip() == "{'north': 7, 'south': 5}"
    assert list(res.images) == ["chart.png"]
    assert res.images["chart.png"].startswith(b"\x89PNG")
    assert res.table == {
        "columns": ["region", "amount"],
        "rows": [["north", "7"], ["south", "5"]],
    }
