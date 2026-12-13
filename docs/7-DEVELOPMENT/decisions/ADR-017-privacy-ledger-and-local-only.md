# ADR-017: Model calls are recorded and local-only mode is enforced at the model factory

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [PDR-002](PDR-002-provider-agnostic-core.md), [VISION.md](../../../VISION.md) (privacy-focused, self-hosted)

## Context

Open Notebook calls itself privacy-focused, but a user had no way to see where their content went, or to make "nothing leaves my machine" a rule instead of a habit of picking the right models. Content leaves through several doors: models created by our own code, models created by libraries from a config we hand them (podcast-creator, content-core's speech-to-text), content-core's URL engines and Docling's image description, and LangSmith tracing. A check written at each call site would miss the next call site someone adds.

The same choke points are where usage (tokens, latency, errors) can be measured, which the project also lacked.

## Decision

**Every model is built through Esperanto's `AIFactory`, so that is where calls are recorded and where local-only mode is enforced. Outbound requests that do not pass through it are governed at the one function that starts them.**

- `open_notebook/observability/esperanto_hook.py` wraps `AIFactory.create_language/embedding/speech_to_text/text_to_speech/create_reranker` once, at import of `open_notebook.ai.models`. A model built by any code in the process, ours or a library's, comes back guarded. The guard reads the model's resolved endpoint (`base_url`, `azure_endpoint`).
- Local-only mode is checked when a model is built **and** when it is called, so a model built before the switch was turned on is refused too. LangChain models, which call the provider themselves, are checked by a callback handler attached in `provision_langchain_model`.
- A destination is local when it is loopback, a private range, a name resolving only to such addresses, or listed in `OPEN_NOTEBOOK_LOCAL_ONLY_ALLOWED_HOSTS` (`observability/destinations.py`). Anything that cannot be classified is not local. If the saved setting cannot be read, the call is not made. A refusal is `LocalOnlyError`, a `ConfigurationError` (HTTP 422, permanent job failure) that names the provider and the host.
- The switch is `local_only_mode` on the content-settings record, read from the database at each async choke point because the API and the worker are separate processes. `OPEN_NOTEBOOK_LOCAL_ONLY` in the environment wins and locks the UI toggle.
- content-core extraction is governed in `observability/extraction.py`, called from the source graph right before `extract_content`: `auto` becomes a direct fetch, a hosted URL engine or a remote Docling vision endpoint is refused. LangSmith tracing to a non-local endpoint is switched off in the process.
- **Fetching the URL the user added is allowed in local-only mode.** That request is what the user asked for. It is recorded in the ledger as external.
- One table, `usage_event` (migration 32), holds one row per call with both the usage fields and the egress fields. It never holds content: sizes and a 16-hex-character SHA-256 prefix only. Rows are written by a background thread from a queue (`observability/recorder.py`); a failed write is dropped and logged at debug. Retention defaults to 90 days and is pruned hourly by the writer.
- Prometheus metrics are hand-written text at `GET /metrics`, off unless `OPEN_NOTEBOOK_METRICS_ENABLED` is set.

## Alternatives considered

- **Check at each call site** (graphs, commands, podcast service): rejected; it does not cover models that libraries build, and it fails open when a new call site forgets.
- **Block at the network layer** (patch `httpx`/`socket`, or require an egress proxy): rejected as the built-in mechanism. It would also stop the URL fetch the user asked for, cannot name the provider in the error, and breaks SDKs with their own transports. The docs recommend an `internal` Docker network to users who want a guarantee outside the application.
- **Classify by provider name** ("Ollama is local, OpenAI is not"): rejected; Ollama can be remote and an OpenAI-compatible endpoint is usually local. The endpoint decides.
- **Separate tables for usage and for the ledger**: rejected; both describe the same call, and two writers would drift.
- **Store prompts for debugging, or a full content hash**: rejected; the ledger must be safe to show and to back up. A short hash is enough to spot a repeat.
- **`prometheus_client`**: not adopted; a new dependency for six metric families.
- **Ship a price table for cost estimates**: rejected; prices change and differ per contract. The Usage page multiplies by prices the user types, kept in the browser.

## Consequences

- A new way of creating a model is covered without anyone remembering to cover it, as long as it uses Esperanto. A new outbound path that does not (a new content-core engine, a direct `httpx` call that carries content) must be added to `observability/extraction.py` or call `enforce_destination` itself. Reviewers should ask of any new outbound request: is it in the ledger, and is it refused in local-only mode?
- The hook replaces methods on a third-party class. An Esperanto release that renames a factory method or the endpoint attributes would leave that model type unrecorded; `tests/test_local_only.py` asserts the hook is installed and that each model type is refused, so the upgrade fails in CI instead of failing open.
- Local-only mode costs one settings read per model provision, and one DNS lookup per new host every five minutes.
- The guarantee is by destination address. A local proxy that forwards to a cloud service is local to us. Requests that carry no user content (model discovery, connection checks against a model-list endpoint, the version check) are neither refused nor recorded. [privacy.md](../../5-CONFIGURATION/privacy.md#known-limits) lists the limits for users.
- Model-call counters at `/metrics` cover the API process only; worker activity is exposed through a gauge read from `usage_event`.
- Recording is on by default. It is local, and it can be turned off in the UI or with `OPEN_NOTEBOOK_USAGE_TRACKING=false`; turning it off does not weaken local-only mode.
