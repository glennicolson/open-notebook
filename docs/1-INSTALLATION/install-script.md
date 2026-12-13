# Install Script (macOS and Linux)

One command that does the [Docker Compose](docker-compose.md) install for you: it checks Docker, creates a folder, generates your encryption key, writes the compose file and starts everything. With `--local` it also adds [Ollama](../5-CONFIGURATION/ollama.md), downloads a chat model and an embedding model, and Open Notebook configures itself to use them, so there is no API key to get and nothing to set up in the UI.

On Windows, use WSL 2 with this script, or follow the [Docker Compose](docker-compose.md) guide.

## Prerequisites

- **Docker with Compose v2**, running. macOS: [Docker Desktop](https://www.docker.com/products/docker-desktop/). Linux: Docker Engine with the Compose plugin. The script checks and tells you what is missing; it does not install Docker.
- For `--local`: **8 GB of RAM or more** and about 3 GB of disk for the default models.

## Run it

Download the script, then run it. Downloading first lets you read it before it runs:

```bash
curl -fsSL -o install.sh https://raw.githubusercontent.com/lfnovo/open-notebook/main/scripts/install.sh
```

**With a cloud provider** (you add an API key in the UI afterwards):

```bash
bash install.sh
```

**Fully local** (Ollama, no API key, nothing leaves your machine):

```bash
bash install.sh --local
```

When it finishes it prints the address: **http://localhost:8502**.

To see what it would do without creating or starting anything:

```bash
bash install.sh --local --dry-run
```

## Options

| Option | What it does |
|---|---|
| `--local` | Adds an Ollama service, pulls the two models and turns on the [local preset](#what-local-sets-up) |
| `--dir DIR` | Install folder. Default: `~/open-notebook` (or `OPEN_NOTEBOOK_INSTALL_DIR`) |
| `--chat-model NAME` | Ollama chat model for `--local`. Default: `llama3.2` (about 2 GB) |
| `--embedding-model NAME` | Ollama embedding model for `--local`. Default: `nomic-embed-text` (about 270 MB) |
| `--no-start` | Write the files only; start nothing |
| `--dry-run` | Print every step; create, download and start nothing |
| `-h`, `--help` | Show the options |

The default chat model is small so that it runs on most machines. With 16 GB of RAM or a GPU, a larger one gives better answers, for example `--chat-model qwen3` (about 5 GB). Browse [ollama.com/library](https://ollama.com/library).

## What it creates

Everything lives in the install folder:

| Path | What it is |
|---|---|
| `.env` | `OPEN_NOTEBOOK_ENCRYPTION_KEY`, a random key generated on your machine (`openssl rand -hex 32`), readable only by you. **Keep this file**: without the key, saved provider credentials cannot be read. The key is never printed |
| `docker-compose.yml` | The same file as the [one in the repository](../../docker-compose.yml): the database and Open Notebook, published on this machine only (`127.0.0.1`) |
| `docker-compose.override.yml` | Only with `--local`: the Ollama service and the preset variables. Docker Compose merges it automatically |
| `surreal_data/`, `notebook_data/`, `ollama_models/` | Your data and the downloaded models, created by Docker on first start |

### Running it again

The script is safe to re-run, for example after a failed download. It **never overwrites or deletes** an existing `.env`, compose file or data folder: each one is reported as `kept`, and it only starts what is not running.

One consequence: options that change a file have no effect once that file exists. To switch an existing cloud install to local, run `bash install.sh --local` (the override file is new, so it is written). To change the models later, edit `docker-compose.override.yml`, or pull the model and pick it in the UI.

## What `--local` sets up

1. An `ollama` service next to the other two. It has no published port: only Open Notebook can reach it, at `http://ollama:11434`.
2. `ollama pull` for the chat and the embedding model, before the app starts. This is the slow step.
3. `OPEN_NOTEBOOK_LOCAL_PRESET=ollama` on the `open_notebook` service. On start, Open Notebook then:
   - adds an Ollama configuration named **Local Ollama** (unless an Ollama configuration already exists),
   - registers the chat and embedding models Ollama has, and
   - sets the default **Chat Model** and **Embedding Model** if they are empty.

The preset only adds. Configurations, models and defaults you already have are left alone, and once both defaults are set it does nothing on later starts. If the models are not there yet, it keeps checking every 20 seconds for 20 minutes; after that, restart the app (`docker compose restart open_notebook`) or set things up in the UI.

You can use the preset without the script: set the variables from the [environment reference](../5-CONFIGURATION/environment-reference.md#local-preset) on any install that can reach an Ollama server.

Ollama provides chat and embeddings only. For podcasts and audio transcription without the cloud, see [Local TTS](../5-CONFIGURATION/local-tts.md) and [Local STT](../5-CONFIGURATION/local-stt.md).

## After installing

```bash
cd ~/open-notebook
docker compose ps                      # what is running
docker compose logs -f open_notebook   # follow the app's log
docker compose down                    # stop
docker compose pull && docker compose up -d   # update
```

- Cloud install: [connect a provider](../4-AI-PROVIDERS/index.md#connect-a-provider).
- To use it from another device, set a password and the bind address in `.env`: [Access from another machine](docker-compose.md#access-from-another-machine).
- Backups, settings and everything else work as in the [Docker Compose](docker-compose.md) guide, because this is that install.

## Troubleshooting

**"Docker is not installed" / "not running" / "Docker Compose v2 is missing".** Fix what the message names and run the script again. Nothing was written.

**The script says the app did not answer.** The first start downloads the images and can take longer than the three minutes the script waits. Check `docker compose logs -f open_notebook` in the install folder; the address works once the log settles.

**`--local`: the Models page is empty.** Look for `Local preset` lines in `docker compose logs open_notebook`. "waiting for Ollama to have a chat model and an embedding model" means the pulls did not finish: run `docker compose exec ollama ollama list`, pull what is missing, and the preset picks it up within 20 seconds. "Local preset not applied" names a configuration problem, usually an `.env` without a private encryption key.

**A model download failed.** Run the script again; Ollama resumes the download.

**Slow answers.** Small models on a CPU are slow. See [GPU acceleration](../5-CONFIGURATION/ollama.md#gpu-acceleration) and consider `OPEN_NOTEBOOK_WORKER_MAX_TASKS=1`.
