# ADR-020: A small scheduler loop in the worker, driven by a `schedule` table

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: watchers and briefings ("living notebooks")

## Context

Watchers (RSS, watched folders, Zotero) and briefings need to run on their own: every N minutes, or daily or weekly at a local time. Until now every background job in Open Notebook was started by a user action.

Jobs run through surreal-commands ([ADR-004](ADR-004-background-workers.md)). Version 1.3.1 has no delayed or recurring jobs: `submit_command()` queues a command to run as soon as a worker picks it up, and there is no "run at" field. Its worker is a single `asyncio.run(listen_for_commands())` that imports the `commands` package first.

Requirements: no new service to deploy, survive restarts, tolerate two processes running the loop at once, and after downtime run each missed schedule once, not once per missed slot.

## Decision

**A `schedule` table says when things are due, and a small asyncio loop claims due rows and submits the matching command.** Code: `open_notebook/scheduler/` (`spec.py`, `store.py`, `runner.py`); table: migration 42.

- **Spec.** Each row holds a `spec` (`interval` in minutes, `daily` at `HH:MM`, or `weekly` on a weekday at `HH:MM`), an IANA `timezone` and `next_run_at` (UTC). Daily and weekly times are wall-clock times in that timezone, so a 07:30 briefing stays at 07:30 across daylight-saving changes. Full cron syntax is deliberately not supported.
- **Claim.** A tick selects rows with `enabled = true AND next_run_at <= now`. For each it issues one `UPDATE … SET claim_seq += 1, next_run_at = <next> … WHERE claim_seq = <value read> AND enabled = true`. The statement is one SurrealDB transaction, so of several processes holding the same due row exactly one matches; the others get no row back (or a retriable transaction conflict) and skip it. There is no lock to expire and nothing to clean up after a crash.
- **Catch-up once.** The next run is always computed from *now*, in the same statement as the claim. A schedule that missed 72 hourly slots runs once and is next due an hour later.
- **Work stays a command.** The loop only decides when. It submits `run_watcher` or `run_briefing`, which run as ordinary jobs. Both use `max_attempts: 1`, like podcast generation, because a retry could add the same items or write the same briefing twice; the next tick is the retry. Watchers also de-duplicate per item (`watcher_item`, unique on watcher and external id), so an overlap adds nothing twice.
- **Where it runs.** `OPEN_NOTEBOOK_SCHEDULER` chooses: `worker` (default) starts the loop in a daemon thread when the worker process imports `commands`; `api` starts it as a task in the API's lifespan; `off` disables it, leaving "Run now" as the only trigger. `OPEN_NOTEBOOK_SCHEDULER_INTERVAL` sets the tick in seconds (default 30, minimum 5).

The worker gets a thread with its own event loop because surreal-commands owns the worker's loop and offers no startup hook. Database calls open one connection each ([ADR-003](ADR-003-streamlit-to-nextjs.md)), so the two loops share nothing.

## Alternatives considered

- **APScheduler, Celery beat or cron**: a new dependency or a new process for three schedule shapes, and each still needs a claim to be safe with two instances.
- **Self-resubmitting commands** (a job that sleeps and queues its successor): holds a worker slot while sleeping and the chain ends silently when a job is lost.
- **Loop in the API by default**: the API can run with several workers or replicas and does not need background work to serve requests. The worker is already required and is where background work belongs. The claim makes either choice safe; `api` remains available as a setting.
- **Time-based lock (`locked_until`)**: needs a timeout long enough for the slowest job, and a crash delays the next run by that timeout. The compare-and-set has neither problem because the claim only covers submitting the command.
- **Upstream delayed jobs in surreal-commands**: the right long-term home. This loop is small enough to delete if that arrives.

## Consequences

- No worker (or `OPEN_NOTEBOOK_SCHEDULER=off`) means nothing runs on schedule. The feeds panel shows the next run time and the last result, and "Run now" still queues the job.
- Resolution is the tick interval: a job due at 07:30:00 starts by 07:30:30 with the default.
- If the claim succeeds and submitting the command fails, that run is skipped. The error is stored on the schedule row and the next tick period tries again; there is no immediate retry.
- A schedule whose spec can no longer be computed is disabled with the error recorded, so it cannot be "due" forever.
- Tests: `tests/test_scheduler.py` covers the arithmetic, the claim rule and catch-up with an in-memory table; `tests/test_scheduler_live_claim.py` runs the same race against a real SurrealDB when `OPEN_NOTEBOOK_TEST_SURREAL_URL` is set.
