# ADR-037: Deep research as a background job with a fixed loop; scheduled research on the shared scheduler

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-020](ADR-020-privacy-ledger-and-local-only.md) (privacy ledger, local-only), [ADR-023](ADR-023-scheduler-loop-in-the-worker.md) (scheduler), discovery (`open_notebook/discovery/`)

## Context

Users want "deep research": a question answered by several rounds of searching and reading, ending in a long report with citations, and the same research repeated on a schedule. It has to work with any chat model the person configured (including small local ones), run longer than an HTTP request, be cancellable, show progress, and respect the privacy rules: pages chosen by a search engine are not the user's request, and local-only mode must hold.

There was one web search integration (SearXNG, in discovery) and no general web search interface for other features.

## Decision

**A fixed, code-driven loop in a background command, not a free-running agent.** `open_notebook/research/service.py` (`DeepResearch`), command `deep_research`, table `research_run` (migration 52):

1. **Plan**: one model call turns the question into `breadth` queries (`prompts/research/plan.jinja`).
2. **Search** each query with `web_search()` (configured web providers, in order, falling back on failure) and/or the notebook's vector search (text search when no embedding model).
3. **Read** the best new results: download through `fetch_page_text()` (public addresses only via `require_public_link`, final URL re-checked after redirects, 3 MB cap, ledger entry), then one model call per page to take notes (`read.jinja`), dropping pages the model calls "NOT RELEVANT".
4. **Reflect**: one call answers `DONE` or proposes follow-up queries not yet searched (`reflect.jinja`). Repeat up to `depth` rounds.
5. **Report**: one call writes Markdown citing the numbered notes (`report.jinja`); it is saved as a note. Pages stay on the run so the person can add chosen ones as sources (`ingest_source(..., public_only=True)`); `auto_add_sources` adds the most-cited ones.

Between steps the job checks `cancel_requested` and a wall-clock budget; when the budget runs out it writes the report from what it has. Each step is appended to `steps` (`UPDATE … SET steps += $step`), which the UI polls. Limits are clamped server-side (breadth ≤ 6, depth ≤ 4, ≤ 40 pages, ≤ 60 minutes). The command uses `max_attempts: 1`: a retry would bill a second run and write a second note.

**Web search is one shared helper.** Ten providers were added next to SearXNG (`open_notebook/discovery/web_providers.py`), keeping the existing `SearchProvider.search(query, limit, settings, client)` interface. Keys live in the credential store as service secrets (`provider = "service:websearch"`, `open_notebook/domain/service_secret.py`), so they get the existing encryption and never leave the API. `search_config()` builds the settings dict; `web_search()` applies the ledger, local-only and the public-link filter for every caller (discovery, research, agents).

**Scheduled research reuses the ADR-023 scheduler.** A `research_schedule` row plus a `schedule` row of kind `research`; the scheduler submits `run_scheduled_research`. The spec gains a `cron` kind (five fields, our own ~150-line parser in `scheduler/cron.py`, minimum 5 minutes between runs), evaluated as wall-clock time in the schedule's timezone like daily/weekly. Delivery: always a note; optionally a podcast (the briefing feature's episode submission), email (SMTP) and the `research.finished` webhook event. A delivery failure keeps the note and records status `partial`.

## Alternatives considered

- **Letting the tool-calling agent do research** (ADR-038's loop with web tools): depends on strong tool-calling models, gives no bounded cost or time, and its progress is hard to show. The fixed loop works with any chat model and its cost is predictable (about `1 + pages + rounds + 1` calls).
- **A third-party deep-research package** (gpt-researcher and similar): brings its own provider layer and HTTP stack, bypassing the privacy ledger, local-only and the SSRF rules.
- **A cron library** (croniter): a dependency for five fields; schedules also need the timezone handling ADR-023 already has.
- **Storing search keys in a settings record**: plaintext at rest and outside the re-encryption on key change; the credential store already solves both.

## Consequences

- Reports are only as good as the configured chat model, and page notes are capped (12,000 characters in, 200 words out) to fit small context windows.
- DuckDuckGo works without a key but scrapes an HTML page and can be rate limited; the docs say so and the fallback order covers it.
- Local-only mode turns deep research into library-only research (with a warning step), even when SearXNG runs locally: SearXNG forwards each question to public engines. (Changed in the permission sweep; before, a local SearXNG was allowed outside chat.)
- Tests: `tests/test_deep_research.py` (loop with fake search, pages and model; cancel; budget; local-only; schedules and delivery), `tests/test_web_search_providers.py`, `tests/test_cron_schedule.py`.
