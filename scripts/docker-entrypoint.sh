#!/bin/sh
# Open Notebook container entrypoint.
#
# 1. Drops root. The image starts as root only so this script can hand data
#    folders written by older (root) images over to the unprivileged app user;
#    everything long-running (supervisord, API, worker, frontend, SurrealDB in
#    the single image) then runs as that user.
#      OPEN_NOTEBOOK_USER=opennotebook    user to run as (set by the image)
#      OPEN_NOTEBOOK_RUN_AS_ROOT=true     keep running as root (old behaviour)
#    A container started as another user (`--user`, runAsNonRoot) skips this:
#    there is nothing to drop and nothing it could chown.
# 2. Installs the OPT-IN heavy extraction runtimes (Docling, Crawl4AI local) when
#    the operator enables them via env vars, then hands off to CMD (supervisord).
#
#   OPEN_NOTEBOOK_ENABLE_DOCLING=true   -> content-core[docling]  (Docling engine, OCR, image sources)
#   OPEN_NOTEBOOK_ENABLE_CRAWL4AI=true  -> content-core[crawl4ai] + Chromium  (local JS rendering)
#
# Design (see docs/7-DEVELOPMENT/decisions/ADR-007-optin-runtimes.md):
#   - Blocking: installs finish before api/worker/frontend start.
#   - Degrade, don't die: a failed install logs LOUDLY and boot continues; the
#     runtime is simply reported unavailable by GET /api/capabilities.
#   - Caches persist on the /app/data volume (UV_CACHE_DIR, PLAYWRIGHT_BROWSERS_PATH,
#     HF_HOME), so a second boot reinstalls from cache instead of re-downloading.
#   - The venv itself lives in the image layer (ephemeral per container), so we
#     probe the actual venv each boot and reinstall when a fresh container lacks
#     the extra. This is immune to Python-version bumps in the base image.
#
# POSIX /bin/sh (dash) compatible — no bashisms.

VENV_PY="/app/.venv/bin/python"

# Chromium's system libraries (installed via apt by `playwright install --with-deps`)
# live in the CONTAINER filesystem, which resets per container — so this marker
# lives there too (NOT on the volume), making --with-deps run once per container.
PLAYWRIGHT_DEPS_STAMP="/app/.playwright-system-deps.done"

log() { echo "[entrypoint] $*"; }

is_true() {
    case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in
        1 | true | yes | on) return 0 ;;
        *) return 1 ;;
    esac
}

has_module() {
    "$VENV_PY" -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$1') else 1)" 2>/dev/null
}

# Pin the extra to the base install's content-core version so its transitive deps
# stay compatible with what's already locked in the image.
ccore_version() {
    "$VENV_PY" -c "import importlib.metadata as m; print(m.version('content-core'))" 2>/dev/null
}

# ---------------------------------------------------------------------------
# Privileges
# ---------------------------------------------------------------------------
APP_USER="${OPEN_NOTEBOOK_USER:-opennotebook}"
DROP_PRIVILEGES=false

if [ "$(id -u)" = "0" ]; then
    if is_true "$OPEN_NOTEBOOK_RUN_AS_ROOT"; then
        log "OPEN_NOTEBOOK_RUN_AS_ROOT is set: running as root."
    elif ! id "$APP_USER" >/dev/null 2>&1; then
        log "WARNING: user '$APP_USER' does not exist in this image; running as root."
    elif ! command -v setpriv >/dev/null 2>&1; then
        log "WARNING: setpriv not found; running as root."
    else
        DROP_PRIVILEGES=true
        APP_UID="$(id -u "$APP_USER")"
        APP_GID="$(id -g "$APP_USER")"
        APP_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
    fi
elif [ ! -w "${HOME:-/}" ]; then
    # Started as an arbitrary non-root user with no usable home directory.
    export HOME=/tmp
fi

# Run a command as the app user (or as ourselves when we are not root).
as_app() {
    if [ "$DROP_PRIVILEGES" = "true" ]; then
        HOME="${APP_HOME:-/tmp}" USER="$APP_USER" LOGNAME="$APP_USER" \
            setpriv --reuid "$APP_UID" --regid "$APP_GID" --init-groups -- "$@"
    else
        "$@"
    fi
}

# Give a data folder to the app user when something in it belongs to someone
# else: a bind mount or volume last written by an older image that ran as root.
# Checked on every start (cheap), changed only when needed.
ensure_owned() {
    dir="$1"
    [ -d "$dir" ] || return 0
    if [ -n "$(find "$dir" ! -user "$APP_UID" -print -quit 2>/dev/null)" ]; then
        log "Giving $dir to $APP_USER (uid $APP_UID): it was written by another user, usually an older image that ran as root."
        if ! chown -R "$APP_UID:$APP_GID" "$dir" 2>/dev/null; then
            log "WARNING: could not change the owner of everything in $dir (read-only or network mount?). If the app cannot write there, run: chown -R $APP_UID:$APP_GID <that folder on the host>, or set OPEN_NOTEBOOK_RUN_AS_ROOT=true."
        fi
    fi
}

if [ "$DROP_PRIVILEGES" = "true" ]; then
    ensure_owned /app/data
    ensure_owned /mydata
    # supervisord reopens /dev/stdout and /dev/stderr for its programs' logs.
    # Both were opened by root; hand them over, as the container runtime does
    # itself when a container is started with --user.
    # Two traps, both met in testing: address them through this shell's pid
    # ($$), because /proc/self would be the chown process; and put NO
    # redirection on this command, because dash applies redirections in the
    # shell itself before forking, so "2>/dev/null" would make fd 2 point at
    # /dev/null and chown that instead.
    chown "$APP_UID" "/proc/$$/fd/1" "/proc/$$/fd/2" \
        || log "WARNING: could not hand stdout/stderr to $APP_USER. If the programs fail to start with EACCES, set OPEN_NOTEBOOK_RUN_AS_ROOT=true."
fi

# Ensure the cache directories exist on the (possibly freshly mounted) volume.
as_app mkdir -p "${UV_CACHE_DIR:-/app/data/.cache/uv}" \
    "${PLAYWRIGHT_BROWSERS_PATH:-/app/data/.cache/playwright}" \
    "${HF_HOME:-/app/data/.cache/huggingface}" 2>/dev/null || true

CCORE_VERSION="$(ccore_version)"

# ---------------------------------------------------------------------------
# Docling
# ---------------------------------------------------------------------------
if is_true "$OPEN_NOTEBOOK_ENABLE_DOCLING"; then
    if has_module docling; then
        log "Docling already installed; skipping."
    elif [ -z "$CCORE_VERSION" ]; then
        log "WARNING: could not determine content-core version; skipping Docling install."
    else
        log "Installing Docling (first start; this pulls a large ML stack — several hundred MB to a few GB — and can take several minutes)..."
        if as_app uv pip install --python "$VENV_PY" "content-core[docling]==${CCORE_VERSION}"; then
            log "Docling installed. The Docling engine, OCR and image sources are now available."
        else
            log "WARNING: Docling install FAILED. Booting without it — the Docling engine, OCR and image sources will be unavailable. Fix connectivity and restart to retry."
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Crawl4AI (local). A remote server via CRAWL4AI_API_URL needs no local install.
# ---------------------------------------------------------------------------
if is_true "$OPEN_NOTEBOOK_ENABLE_CRAWL4AI"; then
    if [ -n "$CRAWL4AI_API_URL" ]; then
        log "CRAWL4AI_API_URL is set; using the remote Crawl4AI service (no local install)."
    else
        if has_module crawl4ai; then
            log "Crawl4AI package already installed."
        elif [ -z "$CCORE_VERSION" ]; then
            log "WARNING: could not determine content-core version; skipping Crawl4AI install."
        else
            log "Installing Crawl4AI local runtime (first start; also downloads a Chromium browser ~150MB)..."
            if as_app uv pip install --python "$VENV_PY" "content-core[crawl4ai]==${CCORE_VERSION}"; then
                log "Crawl4AI package installed."
            else
                log "WARNING: Crawl4AI install FAILED. Booting without local Crawl4AI — set CRAWL4AI_API_URL to use a remote server instead."
            fi
        fi

        # Ensure the Chromium browser (persisted on the volume, downloaded as
        # the app user) and its system libraries (apt, so root only; container
        # FS, once per container) are present.
        if has_module crawl4ai; then
            if [ ! -f "$PLAYWRIGHT_DEPS_STAMP" ]; then
                if [ "$(id -u)" = "0" ]; then
                    log "Installing Chromium system libraries (one-time for this container)..."
                    if "$VENV_PY" -m playwright install-deps chromium; then
                        touch "$PLAYWRIGHT_DEPS_STAMP"
                    else
                        log "WARNING: 'playwright install-deps chromium' failed; local Crawl4AI may not render pages."
                    fi
                else
                    log "WARNING: not running as root, so Chromium's system libraries cannot be installed. Local Crawl4AI needs them: start the container as root (the default; it drops privileges itself) or set CRAWL4AI_API_URL to use a remote server."
                fi
            fi
            if as_app "$VENV_PY" -m playwright install chromium >/dev/null 2>&1; then
                log "Chromium browser ready."
            else
                log "WARNING: 'playwright install chromium' failed; local Crawl4AI may not render pages."
            fi
        fi
    fi
fi

if [ "$DROP_PRIVILEGES" = "true" ]; then
    log "Starting Open Notebook as $APP_USER (uid $APP_UID)."
    export HOME="${APP_HOME:-/tmp}" USER="$APP_USER" LOGNAME="$APP_USER"
    exec setpriv --reuid "$APP_UID" --regid "$APP_GID" --init-groups -- "$@"
fi

log "Starting Open Notebook (uid $(id -u))."
exec "$@"
