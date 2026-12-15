# Privacy: the ledger, local-only mode and usage

Open Notebook keeps a record, in your own database, of every request that carries your content to a model or a content-processing service. You read it on the **Privacy** and **Usage** pages (Manage section of the sidebar). With accounts, the Privacy page is for admins, and the Usage page shows each person the model calls their own requests made (admins see all; calls by background jobs carry no account and appear to admins only). Local-only mode refuses any such request whose destination is not on this machine or your private network.

Nothing described here is sent anywhere. There is no telemetry.

---

## What is recorded

One row per model call and per outbound content-processing request, in the `usage_event` table:

| Recorded | Example |
|---|---|
| When | `2026-03-02T10:00:00Z` |
| What kind of request | language model, embedding, text-to-speech, speech-to-text, web fetch (a page you add, or a source discovery search), extraction |
| Which feature made it | for example `chat`, `ask`, `source_chat`, `transformation`, `embedding`, `search`, `podcast`, `source_processing`, `artifact`, `briefing`, `discovery`, `citation_check` |
| Provider and model | `openai` / `gpt-4o-mini` |
| Destination host, and whether it is local | `api.openai.com`, external |
| Size sent | characters and bytes |
| A short fingerprint | the first 16 hex characters of the SHA-256 of what was sent |
| Tokens in and out | as reported by the provider; when it reports none, an estimate made on this machine and marked `~` |
| Latency and outcome | `ok`, `error` (with the error's class name) or `blocked` |
| Notebook, source or note it relates to | the record id, when the caller knows it |

## What is not recorded

- **The content.** No prompt, no response, no document text, no audio, no error message. Only sizes and the fingerprint. The fingerprint lets you see that the same text was sent twice; it cannot be turned back into the text.
- **The full URL of a page you add.** A web fetch stores the host, and the size and fingerprint of the address.
- **API keys**, headers, or anything else about the credential.
- **Requests that carry none of your content**: listing a provider's models, the provider and credential connection checks that only call a provider's model-list endpoint (a check that local-only mode refuses is listed, as blocked), and the check for a new Open Notebook version (see [Known limits](#known-limits)).

Rows older than the retention period (90 days by default, 1 to 3650) are deleted about once an hour by whichever process is writing records. Change the period, or turn recording off, on the Privacy page. `OPEN_NOTEBOOK_USAGE_TRACKING=false` turns recording off for the whole installation and locks that switch.

Turning recording off stops the ledger and the Usage page from filling. It does not turn local-only mode off: refusals still happen, they are just not listed.

Recording never delays or fails your request. Rows are queued and written by a background thread; if the database is unavailable the row is dropped and the reason logged at debug level.

---

## Local-only mode

Turn it on in **Privacy → Local-only mode**, or set it for the whole installation:

```yaml
- OPEN_NOTEBOOK_LOCAL_ONLY=true
```

The environment variable wins over the saved setting and locks the switch in the UI. Any value other than `false`, `0`, `no`, `off` or empty turns it on, so a typo cannot leave it off. Set it on both the API and the worker (in the shipped single-container image they share one environment).

While it is on, a small **Local only** badge shows at the bottom of the sidebar.

### What counts as local

- This machine: `localhost`, `*.localhost`, `127.0.0.0/8`, `::1`, `0.0.0.0`.
- Private network ranges: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `100.64.0.0/10` (carrier-grade NAT, used by Tailscale and similar), and IPv6 unique local addresses (`fc00::/7`).
- A host name that resolves **only** to such addresses, for example `ollama` or `host.docker.internal` in Docker.
- A host you list in `OPEN_NOTEBOOK_LOCAL_ONLY_ALLOWED_HOSTS` (comma-separated host names; a leading dot, as in `.example.internal`, covers the domain and everything under it). Use this for a server you control that has a public address.
- A model that runs inside the Open Notebook process (the `transformers` embedding provider).

Not local: everything else, including link-local addresses, a name that cannot be resolved, a name that resolves to even one public address, and a model whose endpoint cannot be determined.

### Addresses on your own network are never sent to a hosted reader

In every mode, not only local-only: when the URL engine is `auto` and the address you add is on this machine or your private network (`localhost`, `192.168.x.x`, a name that resolves only to private addresses), the page is fetched directly. A hosted reader such as Jina could not reach it anyway, and would be told the address. An engine you chose explicitly is used as chosen.

A direct fetch identifies itself as `OpenNotebook/<version> (+https://github.com/lfnovo/open-notebook)`. Some sites, Wikipedia among them, refuse clients that do not say who they are. Set `OPEN_NOTEBOOK_USER_AGENT` to send something else.

### What is refused

| Request | In local-only mode |
|---|---|
| Language, embedding, text-to-speech and speech-to-text models, including the ones used for podcasts and for transcribing uploaded audio | Refused unless the provider's endpoint is local. Ollama, LM Studio, Speaches and any OpenAI-compatible server on a local address keep working |
| URL engine `auto` | Becomes a direct fetch from this machine (`simple`), instead of starting with Jina or Firecrawl |
| URL engine `jina`, or `firecrawl` / `crawl4ai` pointing at a remote server | Refused. Self-hosted Firecrawl or Crawl4AI on a local address, and Crawl4AI driving its own browser, are allowed |
| Docling image description sent to a vision endpoint | Refused unless the endpoint is local |
| LangSmith tracing (`LANGSMITH_TRACING=true`) to a non-local endpoint | Switched off in the process, with a warning in the log |
| Testing a model or a credential from Settings → Models | Refused for a non-local provider before any connection is made, and the test says so. This includes the checks that only call a model-list endpoint (OpenAI-compatible, Anthropic-compatible, Ollama, oMLX, Azure): they would send the API key |
| Listing a provider's models (the **Models** button on a configuration, and model discovery) | Refused for a non-local provider before any connection is made: the lookup carries no content, but it does send the API key. The list comes back empty and the refusal is in the ledger |
| Web search and source discovery (SearXNG, the hosted search services, arXiv, Semantic Scholar, OpenAlex, Crossref), in chat, agents, deep research and discovery | Refused for every provider, a SearXNG instance on your own machine or network included: a search sends your question (or queries derived from it and from your source titles), and SearXNG forwards it to public search engines. Discovery and deep research say which providers they skipped |

A refused request fails with a configuration error (HTTP 422) that names the provider and the host, for example:

```text
Local-only mode is on: the embedding model 'openai/text-embedding-3-small' would
send data to 'api.openai.com', which is not a local address.
```

Background jobs fail with the same message and are not retried. Each refusal is listed in the ledger with status **Blocked** and a size of zero: nothing was sent.

The check runs twice: when a model is built, and again when it is called, so a model built before you turned the mode on is refused too. If the saved setting cannot be read (database down), the request is not sent.

### What is still allowed

**The web page you add as a source is still fetched.** Adding a URL is a request to fetch that URL, so local-only mode lets it through, straight from this machine to the site (YouTube and Reddit links included). The site sees your address and the page you asked for, as it would in a browser. Every such fetch is listed in the ledger as an external **Web fetch**. If you want no outbound connection at all, add files or pasted text instead of URLs, or block outbound traffic at the network level.

**Feeds you set up are still polled.** An RSS address or a Zotero library you added to a notebook is fetched on its schedule, like a page you add by hand; what a feed brings in is then processed under the rules above.

Everything addressed to a local host is allowed and recorded as local.

---

## Voice and recordings

Dictation, spoken answers, voice mode, recordings and the podcast hosts' answers send audio or text only to the speech models set in **Settings → Models** (a podcast host uses its speaker profile's model), through the API; the browser does not call a speech service itself and does not use the browser's built-in speech recognition. Each request is a ledger row of kind `stt` or `tts` with the feature `voice_input` (dictation and voice mode), `voice_reply` (answers read aloud), `voice_recording` (recordings and uploads) or `podcast_ask` (Ask the hosts). Local-only mode refuses a speech model that is not on this machine or your network, like any other model.

Recordings are stored under `data/recordings/` while they are transcribed and deleted afterwards; the transcript becomes a source. When files are kept after processing (**Settings → Content Processing**), one copy of the audio is kept with that source.

## Chat features

- **Chat memory** is off by default (Settings → Memory). Saying "remember that …" is recognised by pattern matching, with no model call. A memory is embedded with the Embedding Model (recorded in the ledger with feature `memory`) so it can be found by meaning; in local-only mode a hosted embedding model is refused and the memory is kept without an embedding. Memories leave the machine only as part of chat prompts, to the chat model's provider.
- **Web search** (in chat, agents, deep research and discovery) sends the question to your search services and is off while local-only mode is on, a self-hosted SearXNG included.
- **Reranking** and **knowledge graph building** are model calls like any other: recorded in the ledger and refused in local-only mode when their model is hosted.

## Known limits

Local-only mode is a guard inside the application. It decides by destination address. It is not a firewall.

- **A local proxy or gateway counts as local.** If you point a provider at LiteLLM, an nginx proxy or an Ollama instance that itself forwards to a cloud service, Open Notebook sees a local address and cannot see what it forwards. The same applies to an outbound `HTTP_PROXY`.
- **Redirects.** A page you add may redirect to another host; the ledger lists the host you asked for.
- **DNS.** Whether a name is local is cached for five minutes. A name that changes from a private to a public address is noticed after that.
- **Some requests that carry no content are not governed**: the check for a new version on GitHub, and the optional runtime downloads (Docling, Crawl4AI, model weights for `transformers`).
- **LangSmith tracing is not in the ledger.** When it is enabled and local-only mode is off, prompts and source content go to LangSmith without a ledger row. Local-only mode switches it off.
- **The `auto` URL engine is listed once.** When local-only mode is off and `auto` falls back from one hosted engine to another, the ledger lists the first engine it tries.
- **Docling image description** is listed with the size of the whole file, an upper bound on what was sent.
- **The YouTube proxy** (`CCORE_YOUTUBE_PROXY`), if you set one, is not listed separately.
- **Your browser** is outside what this switch controls: it governs the API and the worker. Voice features send audio from the browser to your Open Notebook server only.
- **Token counts** marked `~` are estimates. Costs on the Usage page are computed in your browser from prices you type in; Open Notebook ships no prices, and the prices stay in that browser.
- **Days are UTC** on the Usage page.

For a guarantee that does not depend on the application, run Open Notebook on a network with no outbound route (for example a Docker network marked `internal: true`) alongside your local model server.

---

## Metrics for Prometheus

Off by default. Set `OPEN_NOTEBOOK_METRICS_ENABLED=true` on the API and restart; `GET /metrics` (port 5055, not under `/api`) then serves the Prometheus text format. Without the variable the path returns 404. With a password set, `/metrics` requires it like the rest of the API (send it as a bearer token).

| Metric | Type | Labels |
|---|---|---|
| `open_notebook_http_requests_total` | counter | `method`, `path` (route template), `status` |
| `open_notebook_http_request_duration_seconds` | histogram | `method`, `path` |
| `open_notebook_jobs` | gauge | `status` (background jobs, read from the database) |
| `open_notebook_model_calls_total` | counter | `kind`, `feature`, `provider`, `status` (calls made by the API process) |
| `open_notebook_model_tokens_total` | counter | `provider`, `direction` |
| `open_notebook_usage_events` | gauge | `kind`, `local`, `provider`, `status` (recorded events of the last 24 hours, API and worker) |

The counters cover the API process only and reset when it restarts. Calls made by the worker (embedding, source processing, podcasts) appear in `open_notebook_usage_events`, which is read from the database. Labels never contain content, ids or URLs.

---

## API

| Endpoint | Returns |
|---|---|
| `GET /api/privacy/status` | Whether local-only mode and recording are on, whether each is locked by the environment, the retention period |
| `PUT /api/privacy/settings` | Changes `local_only_mode`, `recording_enabled`, `retention_days`. 422 when the environment locks the value |
| `GET /api/privacy/summary?days=30` | Requests and bytes per destination host, local and external totals, refusals |
| `GET /api/privacy/ledger` | The ledger, newest first. Filters: `destination` (`all`, `local`, `external`), `provider`, `start`, `end`; paging: `limit`, `offset` |
| `GET /api/usage/summary?start=&end=` | Totals, and totals per day, per provider and model, and per feature |
| `GET /api/usage/events` | Model calls, newest first, paged |

Variables: [Environment Reference → Privacy and usage](environment-reference.md#privacy-and-usage). Design: [ADR-020](../7-DEVELOPMENT/decisions/ADR-020-privacy-ledger-and-local-only.md).
