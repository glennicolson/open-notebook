# ADR-019: The Docker image runs as an unprivileged user, dropping root in the entrypoint

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-007](ADR-007-optin-runtimes.md), [ADR-018](ADR-018-safe-by-default-install.md)

## Context

Every process in the image ran as root: supervisord, the API, the worker (which parses untrusted documents and web pages), the Next.js server and, in the single image, SurrealDB. A bug in any of them gave root inside the container.

Two things made a plain `USER` instruction insufficient:

- **Existing installs.** Bind-mounted data folders (`./notebook_data`, `/mydata`) were written by root. A container that starts as uid 1000 cannot write to them, and nothing in the container could fix that.
- **Opt-in runtimes ([ADR-007](ADR-007-optin-runtimes.md)).** The entrypoint installs Chromium's system libraries with `apt` when local Crawl4AI is enabled. That needs root.

## Decision

**The image creates `opennotebook` (uid/gid 1000, build args `APP_UID`/`APP_GID`). The container starts as root, the entrypoint does the two root-only steps, then `exec setpriv --reuid --regid --init-groups` runs supervisord, and with it every program, as that user.**

- `ensure_owned` checks `/app/data` and `/mydata` on each start (`find ! -user … -quit`) and runs `chown -R` only when something there belongs to another user. A failed chown warns and continues.
- Opt-in installs run through `as_app` (venv and caches are owned by the app user); only `playwright install-deps` stays root.
- supervisord reopens `/dev/stdout` and `/dev/stderr` for program logs. They belong to root, so the entrypoint chowns them through `/proc/$$/fd/1` and `/2`. Two traps are recorded in the script: `/proc/self` would be the `chown` process, and a `2>/dev/null` on that command makes dash point the shell's own fd 2 at `/dev/null` before forking, which chowns `/dev/null` instead.
- Files are given to the app user with `COPY --chown`, never `RUN chown -R` (that would duplicate the multi-GB venv layer).
- A container started as non-root (`--user 1000:1000`, `runAsNonRoot`) skips the root steps. `OPEN_NOTEBOOK_RUN_AS_ROOT=true` restores the old behaviour.

## Alternatives considered

- **`USER opennotebook` in the Dockerfile**: no root at any point and what image scanners look for, but existing bind mounts break on upgrade and local Crawl4AI cannot install its libraries. Still available per deployment with `--user 1000:1000`.
- **supervisord as root with `user=` per program**: avoids the stdio hand-over, but PID 1 stays root and a `--user` start fails with "can't drop privilege as nonroot user" for any uid but the configured one.
- **`gosu`/`su-exec`**: same effect as `setpriv`, which is already in the base image (util-linux).
- **Runtime `PUID`/`PGID`**: convenient on hosts whose user is not uid 1000, but ownership inside the image is fixed at build time, so it would need a recursive chown of the venv on start. Build args cover the need.

## Consequences

- On the first start after upgrading, a bind-mounted `notebook_data` changes owner from root to uid 1000 on the host.
- Rootless Docker/Podman users whose in-container root is their own user should set `OPEN_NOTEBOOK_RUN_AS_ROOT=true` to avoid files owned by a sub-uid.
- Verified by building both targets and running them: all processes as uid 1000, root-owned volumes handed over, `--user 1000:1000`, the run-as-root switch, and the Crawl4AI opt-in path (Chromium launched as uid 1000). Docling's install was not exercised; it uses the same `as_app uv pip install` call as Crawl4AI.
