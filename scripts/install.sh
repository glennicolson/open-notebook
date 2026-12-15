#!/usr/bin/env bash
# Open Notebook installer for macOS and Linux.
#
#   bash install.sh             # cloud providers: you add an API key in the UI
#   bash install.sh --local     # fully local: adds Ollama and pulls two models
#   bash install.sh --dry-run   # show what would happen, change nothing
#
# What it does:
#   1. checks that Docker and Docker Compose v2 are installed and running
#   2. creates the install folder (default: ~/open-notebook)
#   3. writes .env with a freshly generated encryption key
#   4. writes docker-compose.yml (and, with --local, docker-compose.override.yml
#      with an Ollama service and the local preset)
#   5. starts the services (with --local: pulls a chat and an embedding model first)
#   6. prints the address to open
#
# Safe to run again: an existing .env, compose file or data folder is never
# overwritten or deleted. Re-running only starts whatever is not running.
#
# Works with the bash 3.2 that ships with macOS. No sudo, no prompts.

set -euo pipefail

INSTALL_DIR="${OPEN_NOTEBOOK_INSTALL_DIR:-$HOME/open-notebook}"
LOCAL=false
DRY_RUN=false
START=true
CHAT_MODEL="llama3.2"
EMBEDDING_MODEL="nomic-embed-text"
# How long to wait for the API after starting (seconds). 0 skips the wait.
WAIT_SECONDS="${OPEN_NOTEBOOK_INSTALL_WAIT_SECONDS:-180}"

UI_URL="http://localhost:8502"
HEALTH_URL="http://127.0.0.1:5055/health"

usage() {
    cat <<'USAGE'
Usage: install.sh [options]

  --local                  Fully local setup: add an Ollama service, pull a chat
                           model and an embedding model, and register them in
                           Open Notebook automatically (no API key needed).
  --dir DIR                Install folder (default: ~/open-notebook).
  --chat-model NAME        Ollama chat model for --local (default: llama3.2, ~2 GB).
  --embedding-model NAME   Ollama embedding model for --local
                           (default: nomic-embed-text, ~270 MB).
  --no-start               Only write the files; do not start anything.
  --dry-run                Print what would be done; create and start nothing.
  -h, --help               Show this help.

Existing files (.env, docker-compose.yml, docker-compose.override.yml) and data
folders are kept as they are.
USAGE
}

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

need_value() {
    if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        printf 'ERROR: %s needs a value\n\n' "$1" >&2
        usage >&2
        exit 2
    fi
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --local) LOCAL=true ;;
        --dry-run) DRY_RUN=true ;;
        --no-start) START=false ;;
        --dir)
            need_value "$@"
            INSTALL_DIR="$2"
            shift
            ;;
        --dir=*) INSTALL_DIR="${1#--dir=}" ;;
        --chat-model)
            need_value "$@"
            CHAT_MODEL="$2"
            shift
            ;;
        --chat-model=*) CHAT_MODEL="${1#--chat-model=}" ;;
        --embedding-model)
            need_value "$@"
            EMBEDDING_MODEL="$2"
            shift
            ;;
        --embedding-model=*) EMBEDDING_MODEL="${1#--embedding-model=}" ;;
        -h | --help)
            usage
            exit 0
            ;;
        *)
            printf 'ERROR: unknown option: %s\n\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

[ -n "$INSTALL_DIR" ] || die "--dir must not be empty"

# Model names end up in a YAML file and on a command line: keep them to the
# characters Ollama model names use.
check_model_name() {
    case "$2" in
        '' | *[!A-Za-z0-9._:/-]*) die "$1: '$2' is not a valid Ollama model name" ;;
    esac
}
check_model_name --chat-model "$CHAT_MODEL"
check_model_name --embedding-model "$EMBEDDING_MODEL"

ENV_FILE="$INSTALL_DIR/.env"
COMPOSE_FILE="$INSTALL_DIR/docker-compose.yml"
OVERRIDE_FILE="$INSTALL_DIR/docker-compose.override.yml"

# ---------------------------------------------------------------------------
# File contents
# ---------------------------------------------------------------------------

# Kept identical to the docker-compose.yml in the repository root
# (tests/test_install_script.py compares them).
compose_yaml() {
    cat <<'COMPOSE_EOF'
services:
  surrealdb:
    image: surrealdb/surrealdb:v2
    # Credentials default to root:root for a zero-config local setup. Before
    # exposing this instance to a network, set SURREAL_USER / SURREAL_PASSWORD
    # in a .env file (see .env.example) — they are applied here and to the
    # open_notebook service below, so the two always stay in sync.
    # List (exec) form so each interpolated value stays a single argument —
    # a password containing spaces would otherwise be split into several.
    command: ["start", "--log", "info", "--user", "${SURREAL_USER:-root}", "--pass", "${SURREAL_PASSWORD:-root}", "rocksdb:/mydata/mydatabase.db"]
    user: root  # Required for bind mounts on Linux
    ports:
      # Bound to localhost only: the open_notebook service reaches this over
      # the internal compose network regardless, so the host port is purely
      # for local debugging (e.g. Surrealist, `surreal sql`). Exposing this
      # on 0.0.0.0 would let anyone who can reach the host connect with the
      # default root:root credentials.
      - "127.0.0.1:8000:8000"
    volumes:
      - ./surreal_data:/mydata
    environment:
      - SURREAL_EXPERIMENTAL_GRAPHQL=true
    restart: always
    pull_policy: always

  open_notebook:
    image: lfnovo/open_notebook:v1-latest
    ports:
      # Published on this machine only (127.0.0.1) by default. To reach the
      # UI and API from other devices, set OPEN_NOTEBOOK_BIND_ADDRESS=0.0.0.0
      # (or one specific interface address) in a .env file next to this file,
      # and set OPEN_NOTEBOOK_PASSWORD first: without a password, anyone who
      # can reach these ports can use the app and its stored provider keys.
      - "${OPEN_NOTEBOOK_BIND_ADDRESS:-127.0.0.1}:8502:8502"  # Web UI
      - "${OPEN_NOTEBOOK_BIND_ADDRESS:-127.0.0.1}:5055:5055"  # REST API
    environment:
      # Encryption key and password. Put a generated key in a .env file next
      # to this file (see .env.example), the same way SURREAL_USER /
      # SURREAL_PASSWORD work. The fallback is the public placeholder, kept
      # so an install with no .env can still decrypt credentials. Replace it
      # before saving provider keys. An empty password leaves authentication off.
      - OPEN_NOTEBOOK_ENCRYPTION_KEY=${OPEN_NOTEBOOK_ENCRYPTION_KEY:-change-me-to-a-secret-string}
      - OPEN_NOTEBOOK_PASSWORD=${OPEN_NOTEBOOK_PASSWORD:-}
      - OPEN_NOTEBOOK_USERNAME=${OPEN_NOTEBOOK_USERNAME:-}

      # Database connection. SURREAL_USER / SURREAL_PASSWORD default to root:root
      # for local use; override them in a .env file before exposing the instance
      # (the same values configure the surrealdb service above).
      - SURREAL_URL=ws://surrealdb:8000/rpc
      - SURREAL_USER=${SURREAL_USER:-root}
      - SURREAL_PASSWORD=${SURREAL_PASSWORD:-root}
      - SURREAL_NAMESPACE=open_notebook
      - SURREAL_DATABASE=open_notebook

      # OPTIONAL: heavy extraction runtimes, installed on first startup when
      # enabled (downloads are cached on the ./notebook_data volume, so only the
      # first boot is slow). See docs/5-CONFIGURATION/environment-reference.md.
      # - OPEN_NOTEBOOK_ENABLE_DOCLING=true    # Docling engine + OCR + image sources (large ML stack)
      # - OPEN_NOTEBOOK_ENABLE_CRAWL4AI=true   # local Crawl4AI (bundles a Chromium browser)
      # - CRAWL4AI_API_URL=http://crawl4ai:11235  # use a remote Crawl4AI server instead (no local install)
      # - CRAWL4AI_API_TOKEN=${CRAWL4AI_API_TOKEN}  # bearer token for that server (required by Crawl4AI >= 0.9.0)

      # OPTIONAL: max concurrent background tasks the worker processes at once
      # (default 5). Set to 1 for sequential processing on single-GPU / local
      # LLM setups to avoid overloading the model with parallel requests.
      # - OPEN_NOTEBOOK_WORKER_MAX_TASKS=1
    volumes:
      - ./notebook_data:/app/data
    depends_on:
      - surrealdb
    restart: always
    pull_policy: always
COMPOSE_EOF
}

# Merged with docker-compose.yml by Docker Compose automatically.
override_yaml() {
    cat <<OVERRIDE_EOF
# Written by Open Notebook's install.sh --local.
# Adds Ollama and tells Open Notebook to set itself up with it on first start
# (OPEN_NOTEBOOK_LOCAL_PRESET). Ollama is reachable only from the other
# services here; no port is published on your machine.
services:
  ollama:
    image: ollama/ollama:latest
    volumes:
      - ./ollama_models:/root/.ollama
    restart: always

  open_notebook:
    environment:
      - OLLAMA_API_BASE=http://ollama:11434
      - OPEN_NOTEBOOK_LOCAL_PRESET=ollama
      - OPEN_NOTEBOOK_LOCAL_CHAT_MODEL=${CHAT_MODEL}
      - OPEN_NOTEBOOK_LOCAL_EMBEDDING_MODEL=${EMBEDDING_MODEL}
    depends_on:
      - ollama
OVERRIDE_EOF
}

generate_key() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32
    elif [ -r /dev/urandom ]; then
        LC_ALL=C od -An -N32 -tx1 /dev/urandom | tr -d ' \n'
        printf '\n'
    else
        return 1
    fi
}

env_file_content() {
    cat <<ENV_EOF
# Written by Open Notebook's install.sh. Docker Compose reads this file.
#
# KEEP THIS FILE. The key below encrypts the provider API keys you save in
# Open Notebook. If it is lost or changed, they can no longer be read and
# must be entered again. Back it up separately from your data folders.
OPEN_NOTEBOOK_ENCRYPTION_KEY=$1

# The login: create it in the app (Settings > Account > Login), where the password is
# stored only as a hash. Do that before making the app reachable from other
# devices. Alternative: a plain-text password here.
# OPEN_NOTEBOOK_PASSWORD=
# Optional, with a password: also ask for this username at sign-in.
# OPEN_NOTEBOOK_USERNAME=

# Optional: publish the app on the network instead of this machine only
# (0.0.0.0 = every interface). Set a password first.
# OPEN_NOTEBOOK_BIND_ADDRESS=0.0.0.0
ENV_EOF
}

# write_new FILE MODE DESCRIPTION: write stdin to FILE unless it exists.
write_new() {
    file="$1"
    mode="$2"
    what="$3"
    if [ -e "$file" ]; then
        say "  kept     $file (already exists)"
        cat >/dev/null
        return 0
    fi
    if [ "$DRY_RUN" = "true" ]; then
        say "  [dry-run] would write $file ($what)"
        cat >/dev/null
        return 0
    fi
    tmp="$file.tmp.$$"
    (
        umask 077
        cat >"$tmp"
    )
    chmod "$mode" "$tmp"
    mv "$tmp" "$file"
    say "  wrote    $file ($what)"
}

# Docker Compose, run from the install folder (it reads .env and both
# compose files from the current directory).
compose() {
    if [ "$DRY_RUN" = "true" ]; then
        say "  [dry-run] would run: docker compose $*   (in $INSTALL_DIR)"
        return 0
    fi
    (cd "$INSTALL_DIR" && docker compose "$@")
}

# ---------------------------------------------------------------------------
# 1. Docker
# ---------------------------------------------------------------------------
step "Checking Docker"

DOCKER_OK=true
docker_problem() {
    DOCKER_OK=false
    if [ "$DRY_RUN" = "true" ] || [ "$START" = "false" ]; then
        warn "$1"
    else
        die "$1"
    fi
}

if ! command -v docker >/dev/null 2>&1; then
    docker_problem "Docker is not installed. Install Docker Desktop (macOS: https://www.docker.com/products/docker-desktop/) or Docker Engine with the Compose plugin (Linux: https://docs.docker.com/engine/install/), then run this again."
elif ! docker compose version >/dev/null 2>&1; then
    docker_problem "Docker Compose v2 is missing ('docker compose' does not work). Update Docker Desktop, or install the docker-compose-plugin package on Linux."
elif ! docker info >/dev/null 2>&1; then
    docker_problem "Docker is installed but not running (or this user may not use it). Start Docker Desktop, or on Linux: sudo systemctl start docker."
else
    say "  Docker and Docker Compose are ready."
fi

# ---------------------------------------------------------------------------
# 2-4. Folder and files
# ---------------------------------------------------------------------------
step "Preparing $INSTALL_DIR"

if [ -d "$INSTALL_DIR" ]; then
    say "  kept     $INSTALL_DIR (already exists)"
elif [ "$DRY_RUN" = "true" ]; then
    say "  [dry-run] would create $INSTALL_DIR"
else
    mkdir -p "$INSTALL_DIR"
    say "  created  $INSTALL_DIR"
fi

if [ -e "$ENV_FILE" ]; then
    say "  kept     $ENV_FILE (already exists)"
    if ! grep -q '^OPEN_NOTEBOOK_ENCRYPTION_KEY=.' "$ENV_FILE"; then
        warn "$ENV_FILE has no OPEN_NOTEBOOK_ENCRYPTION_KEY. Open Notebook will not save provider credentials until you add one (for example the output of: openssl rand -hex 32)."
    fi
elif [ "$DRY_RUN" = "true" ]; then
    say "  [dry-run] would write $ENV_FILE (a new random encryption key, readable only by you)"
else
    KEY="$(generate_key)" || die "Could not generate an encryption key: neither openssl nor /dev/urandom is available."
    [ "${#KEY}" -ge 32 ] || die "Could not generate an encryption key."
    env_file_content "$KEY" | write_new "$ENV_FILE" 600 "a new random encryption key, readable only by you"
    unset KEY
fi

compose_yaml | write_new "$COMPOSE_FILE" 644 "database + Open Notebook, published on this machine only"

if [ "$LOCAL" = "true" ]; then
    override_yaml | write_new "$OVERRIDE_FILE" 644 "Ollama + local preset: $CHAT_MODEL, $EMBEDDING_MODEL"
fi

if [ "$START" = "false" ]; then
    step "Files are ready (--no-start)"
    say "  Start it with:  cd \"$INSTALL_DIR\" && docker compose up -d"
    if [ "$LOCAL" = "true" ]; then
        say "  Pull the models: docker compose exec ollama ollama pull $CHAT_MODEL"
        say "                   docker compose exec ollama ollama pull $EMBEDDING_MODEL"
    fi
    say "  Then open:       $UI_URL"
    exit 0
fi

# ---------------------------------------------------------------------------
# 5. Start
# ---------------------------------------------------------------------------
if [ "$LOCAL" = "true" ]; then
    step "Starting Ollama"
    compose up -d ollama

    if [ "$DRY_RUN" != "true" ]; then
        tries=0
        until compose exec -T ollama ollama list >/dev/null 2>&1; do
            tries=$((tries + 1))
            [ "$tries" -lt 30 ] || die "Ollama did not become ready. See: cd \"$INSTALL_DIR\" && docker compose logs ollama"
            sleep 2
        done
    fi

    step "Downloading models (this is the slow part: a few GB on the first run)"
    compose exec -T ollama ollama pull "$CHAT_MODEL"
    compose exec -T ollama ollama pull "$EMBEDDING_MODEL"
fi

step "Starting Open Notebook"
compose up -d

# ---------------------------------------------------------------------------
# 6. Wait and report
# ---------------------------------------------------------------------------
READY=unknown
if [ "$DRY_RUN" = "true" ]; then
    say "  [dry-run] would wait for $HEALTH_URL"
elif [ "$WAIT_SECONDS" -gt 0 ] 2>/dev/null && command -v curl >/dev/null 2>&1; then
    say "  Waiting for the app to answer (first start downloads the images)..."
    READY=no
    waited=0
    while [ "$waited" -lt "$WAIT_SECONDS" ]; do
        if curl -fsS -m 3 "$HEALTH_URL" >/dev/null 2>&1; then
            READY=yes
            break
        fi
        sleep 3
        waited=$((waited + 3))
    done
fi

step "Done"
if [ "$DRY_RUN" = "true" ]; then
    say "  Nothing was changed. Run again without --dry-run to install."
    [ "$DOCKER_OK" = "true" ] || say "  Fix the Docker warning above first."
    say "  Open Notebook would be at: $UI_URL"
    exit 0
fi

if [ "$READY" = "no" ]; then
    warn "The app did not answer within ${WAIT_SECONDS}s. It may still be starting. Check: cd \"$INSTALL_DIR\" && docker compose logs -f open_notebook"
fi

say "  Open Notebook: $UI_URL"
say "  Folder:        $INSTALL_DIR  (your data: notebook_data/, surreal_data/; your key: .env)"
if [ "$LOCAL" = "true" ]; then
    say "  Local models:  $CHAT_MODEL (chat) and $EMBEDDING_MODEL (embeddings) are registered"
    say "                 automatically within a minute of the first start. Nothing to configure."
else
    say "  Next:          open Settings > Models and add an AI provider (or re-run with --local)."
fi
say "  Stop:          cd \"$INSTALL_DIR\" && docker compose down"
say "  Update:        cd \"$INSTALL_DIR\" && docker compose pull && docker compose up -d"
