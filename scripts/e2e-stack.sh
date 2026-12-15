#!/usr/bin/env bash
# The stack the end-to-end suite (frontend/e2e) runs against: SurrealDB in
# memory, a deterministic fake AI provider, the API, the worker and the built
# Next.js app, all on their own ports and with their own data directory.
#
#   scripts/e2e-stack.sh up            start everything and register the fake provider
#   scripts/e2e-stack.sh down          stop everything this script started
#   scripts/e2e-stack.sh status        show what is running
#   scripts/e2e-stack.sh restart-api   restart the API (and worker); honours E2E_PASSWORD, E2E_USERNAME
#   scripts/e2e-stack.sh restart-web   rebuild and restart the frontend
#   scripts/e2e-stack.sh restart-fake  restart the fake provider
#   scripts/e2e-stack.sh run [args]    up, run the three Playwright projects, down
#
# Nothing here touches a development stack: the ports differ from the defaults
# (3000 / 5055 / 8000), the data lives in .e2e/ and every process is stopped by
# the PID recorded when it started. See docs/7-DEVELOPMENT/testing.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
E2E_DIR="${E2E_DIR:-$ROOT/.e2e}"
# Working directory of the API and worker. The app keeps its files in ./data
# and reads migrations and prompts by relative path, so this directory links
# to the code and gets its own data/ (see prepare_run_dir).
RUN_DIR="$E2E_DIR/run"
LOG_DIR="$E2E_DIR/logs"
PID_DIR="$E2E_DIR/pids"

export E2E_DB_PORT="${E2E_DB_PORT:-8028}"
export E2E_API_PORT="${E2E_API_PORT:-5068}"
export E2E_WEB_PORT="${E2E_WEB_PORT:-3068}"
export E2E_FAKE_PORT="${E2E_FAKE_PORT:-5069}"
export E2E_WATCH_DIR="${E2E_WATCH_DIR:-$E2E_DIR/watch}"
export E2E_DATA_DIR="$RUN_DIR/data"
# Set E2E_DB_EXTERNAL=1 when a SurrealDB you started yourself is already
# listening on E2E_DB_PORT (user root / pass root); otherwise the script runs
# one in Docker and removes it afterwards.
E2E_DB_EXTERNAL="${E2E_DB_EXTERNAL:-0}"
E2E_DB_CONTAINER="${E2E_DB_CONTAINER:-open-notebook-e2e-db}"
E2E_DB_IMAGE="${E2E_DB_IMAGE:-surrealdb/surrealdb:v2}"
# Password of the login journey. Empty for the main project.
E2E_PASSWORD="${E2E_PASSWORD:-}"
export E2E_AUTH_PASSWORD="${E2E_AUTH_PASSWORD:-e2e-correct-horse}"
# Username of the username-and-password journey. Empty everywhere else.
E2E_USERNAME="${E2E_USERNAME:-}"
export E2E_AUTH_USERNAME="${E2E_AUTH_USERNAME:-e2e-owner}"

API_URL="http://127.0.0.1:$E2E_API_PORT"
WEB_URL="http://127.0.0.1:$E2E_WEB_PORT"
FAKE_URL="http://127.0.0.1:$E2E_FAKE_PORT"

PYTHON="$ROOT/.venv/bin/python"
WORKER="$ROOT/.venv/bin/surreal-commands-worker"

log() { printf '[e2e-stack] %s\n' "$*"; }
die() { printf '[e2e-stack] ERROR: %s\n' "$*" >&2; exit 1; }

# Environment shared by the API and the worker. Everything is set explicitly:
# a developer's .env (which load_dotenv() would otherwise supply) points at
# their own database and must never be used here.
backend_env() {
  export SURREAL_URL="ws://127.0.0.1:$E2E_DB_PORT/rpc"
  export SURREAL_USER="root"
  export SURREAL_PASSWORD="root"
  export SURREAL_NAMESPACE="open_notebook_e2e"
  export SURREAL_DATABASE="open_notebook_e2e"
  export OPEN_NOTEBOOK_ENCRYPTION_KEY="e2e-only-encryption-key"
  export OPEN_NOTEBOOK_PASSWORD="$E2E_PASSWORD"
  export OPEN_NOTEBOOK_USERNAME="$E2E_USERNAME"
  # The login journey triggers the lockout and then waits it out.
  export OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS="${E2E_LOCKOUT_SECONDS:-4}"
  export OPEN_NOTEBOOK_WATCH_DIRS="$E2E_WATCH_DIR"
  export OPEN_NOTEBOOK_PUBLIC_URL="$WEB_URL"
  export OPEN_NOTEBOOK_SCHEDULER_INTERVAL="5"
  export OPEN_NOTEBOOK_LOCAL_ONLY=""
  # Outside RUN_DIR, which `down` deletes: downloaded once, not on every run.
  export TIKTOKEN_CACHE_DIR="$E2E_DIR/tiktoken-cache"
  export PYTHONPATH="$ROOT"
  export PROMPTS_PATH="$ROOT/prompts"
  export PYTHONUNBUFFERED="1"
  export ESPERANTO_LLM_TIMEOUT="30"
  # No provider key from the caller's shell may reach the app.
  unset OPENAI_API_KEY ANTHROPIC_API_KEY GEMINI_API_KEY GOOGLE_API_KEY \
    OPENAI_COMPATIBLE_BASE_URL OPENAI_COMPATIBLE_API_KEY OLLAMA_API_BASE \
    FIRECRAWL_API_KEY JINA_API_KEY ELEVENLABS_API_KEY 2>/dev/null || true
}

prepare_run_dir() {
  local name
  mkdir -p "$RUN_DIR" "$LOG_DIR" "$PID_DIR" "$E2E_WATCH_DIR"
  for name in api commands open_notebook prompts pyproject.toml; do
    ln -sfn "$ROOT/$name" "$RUN_DIR/$name"
  done
}

pid_of() { [ -f "$PID_DIR/$1.pid" ] && cat "$PID_DIR/$1.pid" || true; }

is_running() {
  local pid
  pid="$(pid_of "$1")"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

port_in_use() {
  "$PYTHON" - "$1" <<'PY'
import socket, sys
s = socket.socket()
s.settimeout(0.5)
sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
}

require_free_port() {
  if port_in_use "$1"; then
    die "port $1 ($2) is already in use. Stop what is using it or set another port."
  fi
}

wait_for_http() {
  local url="$1" name="$2" tries="${3:-120}" i
  for ((i = 0; i < tries; i++)); do
    if curl -fsS -o /dev/null --max-time 3 "$url" 2>/dev/null; then
      return 0
    fi
    if [ -n "${4:-}" ] && ! is_running "$4"; then
      tail -n 40 "$LOG_DIR/$4.log" >&2 || true
      die "$name exited while starting (log: $LOG_DIR/$4.log)"
    fi
    sleep 0.5
  done
  [ -n "${4:-}" ] && tail -n 40 "$LOG_DIR/$4.log" >&2
  die "$name did not answer at $url"
}

# start NAME DIR CMD... : run in the background, record the PID. The log is
# appended to: `run` restarts the API and worker between projects, and a failure
# in the first one must still be readable afterwards (`up` empties the logs).
start() {
  local name="$1" dir="$2"
  shift 2
  if is_running "$name"; then
    log "$name already running (pid $(pid_of "$name"))"
    return 0
  fi
  echo "=== $name started $(date '+%Y-%m-%d %H:%M:%S') ===" >>"$LOG_DIR/$name.log"
  (cd "$dir" && exec "$@") >>"$LOG_DIR/$name.log" 2>&1 &
  echo $! >"$PID_DIR/$name.pid"
  log "started $name (pid $!)"
}

stop() {
  local name="$1" pid i
  pid="$(pid_of "$name")"
  [ -n "$pid" ] || return 0
  if kill -0 "$pid" 2>/dev/null; then
    # Children first (the worker forks; next may spawn helpers).
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill -TERM "$pid" 2>/dev/null || true
    for ((i = 0; i < 40; i++)); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.25
    done
    if kill -0 "$pid" 2>/dev/null; then
      pkill -KILL -P "$pid" 2>/dev/null || true
      kill -KILL "$pid" 2>/dev/null || true
    fi
    log "stopped $name (pid $pid)"
  fi
  rm -f "$PID_DIR/$name.pid"
}

start_db() {
  if [ "$E2E_DB_EXTERNAL" = "1" ]; then
    log "using the SurrealDB already on port $E2E_DB_PORT"
  else
    require_free_port "$E2E_DB_PORT" "SurrealDB"
    docker run --rm -d --name "$E2E_DB_CONTAINER" \
      -p "127.0.0.1:$E2E_DB_PORT:8000" "$E2E_DB_IMAGE" \
      start --user root --pass root memory >/dev/null
    echo "$E2E_DB_CONTAINER" >"$PID_DIR/db.container"
    log "started SurrealDB container $E2E_DB_CONTAINER on port $E2E_DB_PORT"
  fi
  wait_for_http "http://127.0.0.1:$E2E_DB_PORT/health" "SurrealDB" 120
}

stop_db() {
  [ -f "$PID_DIR/db.container" ] || return 0
  docker stop "$(cat "$PID_DIR/db.container")" >/dev/null 2>&1 || true
  log "stopped SurrealDB container $(cat "$PID_DIR/db.container")"
  rm -f "$PID_DIR/db.container"
}

start_fake() {
  require_free_port "$E2E_FAKE_PORT" "fake provider"
  start fake "$ROOT" "$PYTHON" "$ROOT/tests/e2e_support/fake_provider.py" \
    --port "$E2E_FAKE_PORT"
  wait_for_http "$FAKE_URL/health" "fake provider" 40 fake
}

start_api() {
  require_free_port "$E2E_API_PORT" "API"
  backend_env
  start api "$RUN_DIR" "$PYTHON" -m uvicorn api.main:app \
    --host 127.0.0.1 --port "$E2E_API_PORT"
  wait_for_http "$API_URL/health" "API" 240 api
}

start_worker() {
  backend_env
  start worker "$RUN_DIR" "$WORKER" --import-modules commands --max-tasks 5
}

build_web() {
  if [ "${E2E_SKIP_BUILD:-0}" = "1" ] && [ -f "$ROOT/frontend/.next/standalone/server.js" ]; then
    # The /api rewrite is baked into the build. A build made for another API
    # (a developer's own instance) would send the journeys' requests, wrong
    # passwords included, to that API: reuse only a build made for this one.
    if grep -q "\"$API_URL/api/" "$ROOT/frontend/.next/standalone/.next/routes-manifest.json" 2>/dev/null; then
      log "reusing the existing frontend build (E2E_SKIP_BUILD=1)"
      return 0
    fi
    log "the existing frontend build talks to another API: building again"
  fi
  log "building the frontend (INTERNAL_API_URL=$API_URL)"
  # The /api and /feeds rewrites are resolved at build time.
  (cd "$ROOT/frontend" && INTERNAL_API_URL="$API_URL" NEXT_TELEMETRY_DISABLED=1 \
    npm run build) >"$LOG_DIR/web-build.log" 2>&1 ||
    { tail -n 60 "$LOG_DIR/web-build.log" >&2; die "frontend build failed"; }
  # The standalone server does not serve these unless they sit next to it
  # (the Dockerfile copies them the same way).
  local standalone="$ROOT/frontend/.next/standalone"
  rm -rf "$standalone/.next/static" "$standalone/public"
  cp -R "$ROOT/frontend/.next/static" "$standalone/.next/static"
  cp -R "$ROOT/frontend/public" "$standalone/public"
}

start_web() {
  require_free_port "$E2E_WEB_PORT" "frontend"
  build_web
  # API_URL must be explicit: without it the app guesses <host>:5055, which
  # is a developer's own API.
  start web "$ROOT/frontend" env PORT="$E2E_WEB_PORT" HOSTNAME=127.0.0.1 \
    API_URL="$API_URL" INTERNAL_API_URL="$API_URL" NEXT_TELEMETRY_DISABLED=1 \
    node .next/standalone/server.js
  wait_for_http "$WEB_URL/config" "frontend" 120 web
}

configure() {
  E2E_PASSWORD="$E2E_PASSWORD" "$PYTHON" "$ROOT/tests/e2e_support/configure_stack.py" \
    --api "$API_URL" --provider "$FAKE_URL/v1"
}

cmd_up() {
  [ -x "$PYTHON" ] || die "no virtualenv at $ROOT/.venv - run 'uv sync' first"
  [ -d "$ROOT/frontend/node_modules" ] || die "run 'npm ci' in frontend/ first"
  prepare_run_dir
  rm -f "$LOG_DIR"/*.log
  start_db
  start_fake
  start_api
  start_worker
  configure
  start_web
  log "stack is up: app $WEB_URL, API $API_URL, fake provider $FAKE_URL"
}

cmd_down() {
  mkdir -p "$PID_DIR"
  stop web
  stop worker
  stop api
  stop fake
  stop_db
  if [ "${E2E_KEEP_DATA:-0}" != "1" ]; then
    rm -rf "$RUN_DIR" "$E2E_WATCH_DIR"
  fi
  log "stack is down"
}

cmd_restart_api() {
  prepare_run_dir
  stop worker
  stop api
  start_api
  start_worker
  log "API restarted ($([ -n "$E2E_PASSWORD" ] && echo "password set" || echo "no password")$([ -n "$E2E_USERNAME" ] && echo ", username set"))"
}

# Deletes the login the auth-stored and auth-passkey journeys created, with its
# passkeys (scripts/login.py).
remove_stored_login() {
  (backend_env && cd "$RUN_DIR" && "$PYTHON" "$ROOT/scripts/login.py" remove --yes) \
    >>"$LOG_DIR/login.log" 2>&1 || log "could not remove the stored login (see $LOG_DIR/login.log)"
}

cmd_restart_web() {
  prepare_run_dir
  stop web
  start_web
}

cmd_restart_fake() {
  prepare_run_dir
  stop fake
  start_fake
}

cmd_status() {
  local name
  for name in fake api worker web; do
    if is_running "$name"; then
      echo "$name: running (pid $(pid_of "$name"))"
    else
      echo "$name: stopped"
    fi
  done
  if [ -f "$PID_DIR/db.container" ]; then
    echo "db: container $(cat "$PID_DIR/db.container")"
  else
    echo "db: $([ "$E2E_DB_EXTERNAL" = "1" ] && echo external || echo stopped)"
  fi
}

cmd_run() {
  trap cmd_down EXIT
  cmd_up
  export E2E_BASE_URL="$WEB_URL" E2E_API_URL="$API_URL" E2E_FAKE_URL="$FAKE_URL"
  export E2E_STACK_SCRIPT="$ROOT/scripts/e2e-stack.sh"
  local status=0
  (cd "$ROOT/frontend" && npx playwright test --project=main "$@") || status=$?
  # The login journey needs a password, which the API reads once at startup.
  E2E_PASSWORD="$E2E_AUTH_PASSWORD" cmd_restart_api
  (cd "$ROOT/frontend" && npx playwright test --project=auth "$@") || status=$?
  # And once more with a username next to the password.
  E2E_PASSWORD="$E2E_AUTH_PASSWORD" E2E_USERNAME="$E2E_AUTH_USERNAME" cmd_restart_api
  (cd "$ROOT/frontend" && npx playwright test --project=auth-username "$@") || status=$?
  # Last, the login kept in the database: no password in the configuration,
  # the journey creates the login itself with the one-time setup code.
  E2E_PASSWORD="" E2E_USERNAME="" cmd_restart_api
  (cd "$ROOT/frontend" && npx playwright test --project=auth-stored "$@") || status=$?
  # Accounts (ADR-028): that login is the first admin; it creates a user,
  # shares a notebook with them and makes an access key.
  (cd "$ROOT/frontend" && npx playwright test --project=auth-accounts "$@") || status=$?
  # Then passkeys as that login's second step: a fresh login, a virtual
  # authenticator in the browser, the page opened at localhost.
  remove_stored_login
  E2E_PASSWORD="" E2E_USERNAME="" cmd_restart_api
  (cd "$ROOT/frontend" && npx playwright test --project=auth-passkey "$@") || status=$?
  # Leave the database open again, for a rerun on kept data (E2E_KEEP_DATA=1).
  remove_stored_login
  return "$status"
}

case "${1:-}" in
  up) cmd_up ;;
  down) cmd_down ;;
  status) cmd_status ;;
  restart-api) cmd_restart_api ;;
  restart-web) cmd_restart_web ;;
  restart-fake) cmd_restart_fake ;;
  configure) configure ;;
  run) shift; cmd_run "$@" ;;
  *)
    sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
