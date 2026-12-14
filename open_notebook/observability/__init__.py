"""
Local observability and the privacy ledger.

One event is recorded for every model call (LLM, embedding, text-to-speech,
speech-to-text) and every outbound content-processing request (URL fetch,
remote extraction engine). The same event carries the usage fields (tokens,
latency, outcome) and the egress fields (destination host, whether it is
local, how much was sent). Nothing leaves the machine: events are written to
the `usage_event` table in the user's own SurrealDB.

Modules:
- context: who is asking (feature, notebook, source, note)
- destinations: where a call goes and whether that is a local address
- local_only: the local-only switch and its enforcement
- recorder: fire-and-forget event writer, retention pruning
- langchain_callback: usage handler for LangChain chat models
- esperanto_hook: instruments every model Esperanto creates
- extraction: egress policy and ledger for content-core extraction
- store: read queries behind /api/usage and /api/privacy
- metrics: Prometheus text exposition

See docs/5-CONFIGURATION/privacy.md and ADR-020.
"""
