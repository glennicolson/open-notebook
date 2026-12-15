"""A thin async wrapper over the ``docker`` command line.

No Docker SDK dependency and no shell: every call is
``asyncio.create_subprocess_exec(<docker>, *args)``. The binary comes from
``DOCKER_BIN`` (default ``docker``); ``DOCKER_HOST`` and the rest of the
environment are inherited, so a rootless daemon or a dedicated Docker host
works without code changes.
"""

import asyncio
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from loguru import logger

DEFAULT_MAX_STDOUT = 32 * 1024 * 1024
DEFAULT_MAX_STDERR = 256 * 1024
_BUILD_LOG_TAIL = 8000
_CLEANUP_TIMEOUT = 20.0


@dataclass
class RunResult:
    """Outcome of :meth:`DockerClient.run`."""

    exit_code: Optional[int]
    stdout: bytes
    stderr: bytes
    timed_out: bool
    stdout_truncated: bool = False
    stderr_truncated: bool = False


class DockerError(Exception):
    """A docker command failed. ``log_tail`` holds the end of its output."""

    def __init__(self, message: str, log_tail: str = "") -> None:
        super().__init__(message)
        self.log_tail = log_tail


class _OutputLimitExceeded(Exception):
    pass


def _container_name(args: List[str]) -> Optional[str]:
    for i, arg in enumerate(args):
        if arg == "--name" and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith("--name="):
            return arg.split("=", 1)[1]
    return None


class DockerClient:
    def __init__(self, binary: Optional[str] = None) -> None:
        self.binary = binary or os.environ.get("DOCKER_BIN") or "docker"

    async def _exec(
        self, args: List[str], timeout: float, merge_stderr: bool = False
    ) -> Tuple[int, bytes, bytes]:
        """Run a short docker command. Raises ``asyncio.TimeoutError`` or
        ``OSError`` (binary missing)."""
        proc = await asyncio.create_subprocess_exec(
            self.binary,
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT
            if merge_stderr
            else asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except BaseException:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
            raise
        return proc.returncode or 0, out or b"", err or b""

    async def available(self) -> bool:
        """True when the CLI is installed and the daemon answers within 5 s."""
        try:
            code, out, _ = await self._exec(
                ["version", "--format", "{{.Server.Version}}"], timeout=5.0
            )
        except (OSError, asyncio.TimeoutError):
            return False
        return code == 0 and bool(out.strip())

    async def image_exists(self, tag: str) -> bool:
        try:
            code, _, _ = await self._exec(
                ["image", "inspect", "--format", "{{.Id}}", tag], timeout=15.0
            )
        except (OSError, asyncio.TimeoutError):
            return False
        return code == 0

    async def running_containers(self, name_prefix: str) -> List[str]:
        """Names of running containers whose name starts with ``name_prefix``.

        Empty when Docker cannot be asked (missing binary, no daemon).
        """
        try:
            code, out, _ = await self._exec(
                [
                    "ps",
                    "--filter",
                    f"name=^{name_prefix}",
                    "--format",
                    "{{.Names}}",
                ],
                timeout=10.0,
            )
        except (OSError, asyncio.TimeoutError):
            return []
        if code != 0:
            return []
        names = out.decode("utf-8", "replace").split()
        return [n for n in names if n.startswith(name_prefix)]

    async def build(self, context_dir: str, tag: str, timeout: float = 1200) -> str:
        """Build ``context_dir`` as ``tag``; returns the tail of the build log.

        Raises :class:`DockerError` (with the log tail) on failure or timeout.
        """
        env = dict(os.environ)
        env.setdefault("BUILDKIT_PROGRESS", "plain")
        proc = await asyncio.create_subprocess_exec(
            self.binary,
            "build",
            "--tag",
            tag,
            context_dir,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
        tail = bytearray()

        async def pump() -> None:
            assert proc.stdout is not None
            while True:
                chunk = await proc.stdout.read(65536)
                if not chunk:
                    break
                tail.extend(chunk)
                if len(tail) > _BUILD_LOG_TAIL * 2:
                    del tail[: len(tail) - _BUILD_LOG_TAIL]

        try:
            await asyncio.wait_for(asyncio.gather(pump(), proc.wait()), timeout)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            text = bytes(tail[-_BUILD_LOG_TAIL:]).decode("utf-8", "replace")
            raise DockerError(
                f"docker build timed out after {timeout:.0f} s", text
            ) from None
        text = bytes(tail[-_BUILD_LOG_TAIL:]).decode("utf-8", "replace")
        if proc.returncode != 0:
            raise DockerError(
                f"docker build failed with exit code {proc.returncode}", text
            )
        return text

    async def _stop(
        self, name: Optional[str], proc: asyncio.subprocess.Process
    ) -> None:
        """Kill and remove the container, then reap the ``docker run`` client."""
        if name:
            for args in (["kill", name], ["rm", "-f", name]):
                try:
                    await self._exec(args, timeout=_CLEANUP_TIMEOUT)
                except (OSError, asyncio.TimeoutError) as e:
                    logger.warning(f"Sandbox cleanup '{args[0]}' failed: {e}")
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(proc.wait(), _CLEANUP_TIMEOUT)
        except asyncio.TimeoutError:
            logger.warning("docker run client did not exit after kill")

    async def run(
        self,
        args: List[str],
        stdin: bytes,
        timeout: float,
        *,
        max_stdout: int = DEFAULT_MAX_STDOUT,
        max_stderr: int = DEFAULT_MAX_STDERR,
    ) -> RunResult:
        """Run ``docker <args>``, feed ``stdin``, collect capped output.

        On timeout, on output over the caps, or when the caller is cancelled,
        the container named by ``--name`` in ``args`` is killed and removed.
        """
        name = _container_name(args)
        proc = await asyncio.create_subprocess_exec(
            self.binary,
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out_buf = bytearray()
        err_buf = bytearray()
        flags = {"stdout": False, "stderr": False}

        async def feed() -> None:
            assert proc.stdin is not None
            try:
                proc.stdin.write(stdin)
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except Exception:
                    pass

        async def pump(
            stream: Optional[asyncio.StreamReader], buf: bytearray, cap: int, key: str
        ) -> None:
            assert stream is not None
            while True:
                chunk = await stream.read(65536)
                if not chunk:
                    return
                room = cap - len(buf)
                if len(chunk) > room:
                    buf.extend(chunk[: max(room, 0)])
                    flags[key] = True
                    raise _OutputLimitExceeded(key)
                buf.extend(chunk)

        tasks = [
            asyncio.create_task(feed()),
            asyncio.create_task(pump(proc.stdout, out_buf, max_stdout, "stdout")),
            asyncio.create_task(pump(proc.stderr, err_buf, max_stderr, "stderr")),
        ]
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        timed_out = False
        limit_hit = False
        exit_code: Optional[int] = None
        stopped = False
        try:
            done, pending = await asyncio.wait(
                tasks, timeout=timeout, return_when=asyncio.FIRST_EXCEPTION
            )
            limit_hit = any(
                not t.cancelled() and isinstance(t.exception(), _OutputLimitExceeded)
                for t in done
            )
            if pending and not limit_hit:
                timed_out = True
            if not pending:
                try:
                    exit_code = await asyncio.wait_for(
                        proc.wait(), max(0.5, deadline - loop.time())
                    )
                except asyncio.TimeoutError:
                    timed_out = True
            if timed_out or limit_hit:
                await self._stop(name, proc)
                stopped = True
                exit_code = proc.returncode if not timed_out else None
        except asyncio.CancelledError:
            if not stopped:
                await asyncio.shield(self._stop(name, proc))
                stopped = True
            raise
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if not stopped and proc.returncode is None:
                await self._stop(name, proc)

        return RunResult(
            exit_code=exit_code,
            stdout=bytes(out_buf),
            stderr=bytes(err_buf),
            timed_out=timed_out,
            stdout_truncated=flags["stdout"],
            stderr_truncated=flags["stderr"],
        )
