"""Run AI-written Python in a locked-down, throwaway Docker container.

The code never runs in this process or on the host: each call starts a fresh
container with no network, a read-only root filesystem, no capabilities, a
non-root user, CPU / memory / process limits and no mounts at all. Input files
and the code travel on stdin; results come back as one JSON line on stdout.

Nothing here reads settings. The caller must check that the sandbox is
enabled before calling :func:`run_python`.
"""

import asyncio
import base64
import binascii
import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from open_notebook.exceptions import (
    ConfigurationError,
    ConflictError,
    ExternalServiceError,
    InvalidInputError,
)
from open_notebook.sandbox.docker_client import DockerClient, DockerError
from open_notebook.sandbox.runner import RESULT_MARKER, RUNNER_SOURCE

SANDBOX_IMAGE_DIR = Path(__file__).resolve().parent / "image"
SANDBOX_USER = "10001:10001"
MAX_CODE_BYTES = 100 * 1024
MAX_OUTPUT_CHARS = 200_000
# Starting and removing a container takes a moment on top of the code's own
# time budget; this is not given to the code.
STARTUP_GRACE_S = 5.0
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_IMAGE_ENV = "OPEN_NOTEBOOK_SANDBOX_IMAGE"
CONTAINER_PREFIX = "on-sandbox-"
BUSY_MESSAGE = (
    "Another analysis is already running in the code sandbox. Only one runs "
    "at a time; try again when it has finished."
)
# One sandbox run at a time. The lock covers this process; the check for a
# running ``on-sandbox-*`` container covers the API and the worker together.
_RUN_LOCK = asyncio.Lock()
_BUSY_POLL_S = 1.0


def sandbox_image_tag() -> str:
    """Tag of the sandbox image: hash of the Dockerfile and requirements.

    Editing either file yields a new tag, so a stale image is never used.
    ``OPEN_NOTEBOOK_SANDBOX_IMAGE`` overrides it.
    """
    override = (os.environ.get(_IMAGE_ENV) or "").strip()
    if override:
        return override
    digest = hashlib.sha256()
    for name in ("Dockerfile", "requirements.txt"):
        digest.update((SANDBOX_IMAGE_DIR / name).read_bytes())
    return f"open-notebook-sandbox:{digest.hexdigest()[:12]}"


def _env_number(name: str, default: float, low: float, high: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning(f"{name}={raw!r} is not a number; using {default}")
        return default
    if value != value:  # NaN
        logger.warning(f"{name}={raw!r} is not a number; using {default}")
        return default
    clamped = min(max(value, low), high)
    if clamped != value:
        logger.warning(f"{name}={raw!r} is out of range; using {clamped}")
    return clamped


@dataclass
class SandboxLimits:
    cpus: float = 1.0
    memory_mb: int = 512
    pids: int = 64
    timeout_s: int = 60
    tmpfs_mb: int = 128
    max_input_mb: int = 20

    @classmethod
    def from_env(cls) -> "SandboxLimits":
        """Defaults, with ``OPEN_NOTEBOOK_SANDBOX_TIMEOUT`` (5-600 s),
        ``OPEN_NOTEBOOK_SANDBOX_MEMORY_MB`` (128-8192) and
        ``OPEN_NOTEBOOK_SANDBOX_CPUS`` (0.25-8) applied and clamped."""
        base = cls()
        return cls(
            cpus=_env_number("OPEN_NOTEBOOK_SANDBOX_CPUS", base.cpus, 0.25, 8.0),
            memory_mb=int(
                _env_number(
                    "OPEN_NOTEBOOK_SANDBOX_MEMORY_MB", base.memory_mb, 128, 8192
                )
            ),
            timeout_s=int(
                _env_number("OPEN_NOTEBOOK_SANDBOX_TIMEOUT", base.timeout_s, 5, 600)
            ),
        )


@dataclass
class SandboxResult:
    ok: bool
    stdout: str = ""
    stderr: str = ""
    error: Optional[str] = None
    images: Dict[str, bytes] = field(default_factory=dict)
    table: Optional[Dict[str, Any]] = None
    timed_out: bool = False
    exit_code: Optional[int] = None


def build_run_args(name: str, image: str, limits: SandboxLimits) -> List[str]:
    """``docker`` arguments for one sandbox run. No volume or bind mounts."""
    return [
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        f"/work:rw,size={int(limits.tmpfs_mb)}m,uid=10001,gid=10001,mode=0700",
        "--tmpfs",
        "/tmp:rw,size=16m,uid=10001,gid=10001",
        "--user",
        SANDBOX_USER,
        "--cpus",
        f"{float(limits.cpus):g}",
        "--memory",
        f"{int(limits.memory_mb)}m",
        "--memory-swap",
        f"{int(limits.memory_mb)}m",
        "--pids-limit",
        str(int(limits.pids)),
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--ipc",
        "none",
        "--workdir",
        "/work",
        "-e",
        "MPLCONFIGDIR=/tmp",
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint",
        "python",
        image,
        "-I",
        "-c",
        RUNNER_SOURCE,
    ]


def _parse_result_line(stdout: bytes) -> Optional[Dict[str, Any]]:
    """The last ``__ON_RESULT__`` line that holds a JSON object, if any."""
    text = stdout.decode("utf-8", "replace")
    for line in reversed(text.splitlines()):
        if not line.startswith(RESULT_MARKER):
            continue
        try:
            data = json.loads(line[len(RESULT_MARKER) :])
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _decode_images(raw: Any) -> Dict[str, bytes]:
    images: Dict[str, bytes] = {}
    if not isinstance(raw, dict):
        return images
    for name, b64 in raw.items():
        if not isinstance(name, str) or not isinstance(b64, str):
            continue
        safe = os.path.basename(name)
        if not safe or not safe.lower().endswith(".png"):
            continue
        try:
            data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            continue
        if data.startswith(PNG_MAGIC):
            images[safe] = data
    return images


def _clean_table(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    columns = raw.get("columns")
    rows = raw.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list):
        return None
    if not all(isinstance(r, list) for r in rows):
        return None
    return {
        "columns": [str(c) for c in columns],
        "rows": [[str(v) for v in r] for r in rows],
    }


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _tail(data: bytes, limit: int = 2000) -> str:
    text = data.decode("utf-8", "replace").strip()
    return text[-limit:]


async def _require_ready(client: DockerClient, image: str) -> None:
    if not await client.available():
        raise ConfigurationError(
            "Docker is not reachable, so the code-run sandbox is unavailable. "
            "Start Docker (or set DOCKER_HOST) and try again."
        )
    if not await client.image_exists(image):
        raise ConfigurationError(
            f"The sandbox image {image} is not built. "
            "Build the sandbox image in Settings first."
        )


async def _acquire_slot(client: DockerClient, wait_s: float) -> None:
    """Take the one sandbox slot, waiting up to ``wait_s`` seconds for it.

    Raises :class:`ConflictError` (HTTP 409) when another run still holds it.
    On success the caller owns ``_RUN_LOCK`` and must release it.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.0, wait_s)
    if wait_s <= 0:
        if _RUN_LOCK.locked():
            raise ConflictError(BUSY_MESSAGE)
        await _RUN_LOCK.acquire()
    else:
        try:
            await asyncio.wait_for(_RUN_LOCK.acquire(), timeout=wait_s)
        except asyncio.TimeoutError:
            raise ConflictError(BUSY_MESSAGE) from None
    try:
        # A run started by the other process (API or worker).
        while await client.running_containers(CONTAINER_PREFIX):
            if loop.time() >= deadline:
                raise ConflictError(BUSY_MESSAGE)
            await asyncio.sleep(_BUSY_POLL_S)
    except BaseException:
        _RUN_LOCK.release()
        raise


def sandbox_busy() -> bool:
    """True while this process is running sandbox code."""
    return _RUN_LOCK.locked()


async def run_python(
    code: str,
    files: Dict[str, bytes],
    *,
    client: Optional[DockerClient] = None,
    limits: Optional[SandboxLimits] = None,
    image: Optional[str] = None,
    wait_s: float = 0.0,
) -> SandboxResult:
    """Run ``code`` in a fresh sandbox container with ``files`` in
    ``/work/input``. See the module docstring for the isolation applied.

    Only one run happens at a time. With ``wait_s`` 0 (interactive callers) a
    busy sandbox raises :class:`ConflictError` at once; background jobs pass a
    wait and queue behind the running analysis."""
    limits = limits or SandboxLimits.from_env()
    if not isinstance(code, str) or not code.strip():
        raise InvalidInputError("There is no code to run.")
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        raise InvalidInputError(
            f"The code is larger than {MAX_CODE_BYTES // 1024} KB and was not run."
        )
    total = sum(len(data) for data in files.values())
    if total > limits.max_input_mb * 1024 * 1024:
        raise InvalidInputError(
            f"The input files add up to more than {limits.max_input_mb} MB, "
            "the sandbox limit."
        )

    client = client or DockerClient()
    image = image or sandbox_image_tag()
    await _require_ready(client, image)

    await _acquire_slot(client, wait_s)
    try:
        return await _run_in_container(client, image, limits, code, files)
    finally:
        _RUN_LOCK.release()


async def _run_in_container(
    client: DockerClient,
    image: str,
    limits: SandboxLimits,
    code: str,
    files: Dict[str, bytes],
) -> SandboxResult:
    name = f"{CONTAINER_PREFIX}{uuid.uuid4().hex}"
    payload = json.dumps(
        {
            "code": code,
            "files": {
                fname: base64.b64encode(data).decode("ascii")
                for fname, data in files.items()
            },
            "max_output_bytes": MAX_OUTPUT_CHARS,
        }
    ).encode("utf-8")

    rr = await client.run(
        build_run_args(name, image, limits),
        payload,
        timeout=float(limits.timeout_s) + STARTUP_GRACE_S,
    )

    if rr.timed_out:
        return SandboxResult(
            ok=False,
            timed_out=True,
            exit_code=rr.exit_code,
            error=(
                f"The analysis took longer than {limits.timeout_s} seconds "
                "and was stopped"
            ),
        )

    result = _parse_result_line(rr.stdout)
    if result is None:
        if rr.stdout_truncated:
            error = (
                "The analysis produced too much output and was stopped. "
                "Print less, or save fewer or smaller images."
            )
        elif rr.exit_code == 137:
            error = (
                "The analysis was stopped: it ran out of memory "
                f"(limit {limits.memory_mb} MB) or was killed."
            )
        else:
            error = f"The sandbox exited with code {rr.exit_code} without a result."
            detail = _tail(rr.stderr)
            if detail:
                error += f" {detail}"
        return SandboxResult(
            ok=False,
            stderr=_tail(rr.stderr, MAX_OUTPUT_CHARS),
            error=error,
            exit_code=rr.exit_code,
        )

    error_text = result.get("error")
    return SandboxResult(
        ok=bool(result.get("ok")) and not error_text,
        stdout=_text(result.get("stdout")),
        stderr=_text(result.get("stderr")),
        error=error_text if isinstance(error_text, str) and error_text else None,
        images=_decode_images(result.get("images")),
        table=_clean_table(result.get("table")),
        timed_out=False,
        exit_code=rr.exit_code,
    )


async def sandbox_status(client: Optional[DockerClient] = None) -> Dict[str, Any]:
    client = client or DockerClient()
    tag = sandbox_image_tag()
    available = await client.available()
    ready = await client.image_exists(tag) if available else False
    return {"docker_available": available, "image": tag, "image_ready": ready}


async def build_sandbox_image(client: Optional[DockerClient] = None) -> str:
    """Build the sandbox image; returns the tail of the build log."""
    client = client or DockerClient()
    if not await client.available():
        raise ConfigurationError(
            "Docker is not reachable, so the sandbox image cannot be built. "
            "Start Docker (or set DOCKER_HOST) and try again."
        )
    tag = sandbox_image_tag()
    try:
        return await client.build(str(SANDBOX_IMAGE_DIR), tag)
    except DockerError as e:
        raise ExternalServiceError(
            f"Building the sandbox image {tag} failed: {e}\n{e.log_tail}"
        ) from e
