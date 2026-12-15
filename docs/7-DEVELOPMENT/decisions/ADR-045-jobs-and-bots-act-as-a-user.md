# ADR-045: Scheduled jobs, webhooks and the Telegram bot act as a user

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-023](ADR-023-scheduler-loop-in-the-worker.md), [ADR-028](ADR-028-user-accounts-and-access-keys.md), [ADR-029](ADR-029-notebook-permissions-and-share-links.md), [ADR-039](ADR-039-webhooks-and-outbound-integrations.md), [ADR-041](ADR-041-apps-widgets-and-bots.md), [ADR-042](ADR-042-permissions-follow-the-request.md)

## Context

ADR-042 made the caller travel with each request in a context variable, so library searches and router functions called from tools are checked as that caller. Code that runs outside a request had no caller: feeds (watchers), briefings, scheduled research, connector syncs, notebook re-syncs and webhook deliveries ran in the worker, and the Telegram bot in its own process. With no principal they acted for the whole instance: a feed set up by an editor could write into any notebook, scheduled research searched every notebook, a webhook heard about every notebook, and every allow-listed Telegram user could read and add to everything.

## Decision

- **One helper, one context variable.** `api/run_as.py` turns a stored account id into a `Principal` and enters `use_principal(...)`, the same context variable the auth middleware sets. `run_as(created_by, notebook_id=..., needed="editor")` also checks that the account still has that role on the job's notebook. `run_job(target_id)` finds the creator of a watcher, briefing, schedule or connector sync (`job_creator`), and `webhook_job(delivery_id)` does the same for a delivery. `commands/__init__.py` imports `api.run_as` so the worker registers the permission resolver of `open_notebook/access.py`.
- **Record who made it.** Watchers, briefings and schedules store `created_by = acting_user_id()` when created (migration 60 adds the fields); an update keeps the first value (`created_by = created_by OR $created_by`). Connector syncs and webhooks already stored it.
- **Who a job runs as.**
  - A job with `created_by` runs as that account. A missing, disabled or deleted account, or one that lost the needed role on the notebook, makes the job **refuse**: it does nothing, and the row's `last_status` becomes `refused` with a short reason in `last_error`.
  - A job without `created_by` (made before accounts or by the configured login) runs as an admin: the oldest enabled admin account, else the configured environment login.
  - With no login configured (open mode), jobs run as the instance, as before.
- **"Run now" runs as the creator.** The route already checks that the requester may edit the notebook; the job itself then runs as its creator, exactly as on schedule, so a job never does more on a click than it does on its own and its result does not depend on who clicked. The one exception is **Check for updates** on a notebook (a manual re-sync, which has no stored job): it runs as the requester, passed to the command as `run_as`.
- **Webhooks deliver only what their creator can read.** `emit_event` skips a webhook whose creator cannot read a notebook the event names, or the source, note, episode or artifact it is about; an event about none of these goes only to admin-made webhooks. The delivery command checks again when it runs, so a creator disabled after the event was queued is not delivered to.
- **The Telegram bot acts as a linked account.** An admin links each allow-listed Telegram id to an account (`telegram_user_link`, admin-only routes `PUT/DELETE /api/telegram/links/{telegram_id}`, audited as `telegram.link` / `telegram.unlink`; `/api/telegram` stays in `KEY_FORBIDDEN_PATTERNS`). Each update is handled inside `use_principal(<that account>)`: `/notebooks` lists the account's notebooks, questions search only them, adding needs editor and the new source is owned by the account. An allowed id without a link gets a polite refusal while accounts exist; a disabled or deleted account is refused. Removing an id from the allow-list removes its link. In open mode the bot works as before.

## Consequences

- A job made by someone who later loses access stops working instead of leaking or writing; the UI shows **Refused**, and an editor must set it up again. There is no transfer of jobs between accounts yet.
- Legacy jobs keep working after accounts are turned on, as an admin; an admin can delete and recreate them to narrow them.
- New background work that acts for someone must store `created_by` and run inside `run_as(...)` / `run_job(...)`; the tests in `tests/test_jobs_act_as_creator.py` show the pattern.
- `tests/test_route_permissions.py` now sends valid bodies (formats, patterns, lengths, multipart files) and no longer accepts 422, so every route that takes notebook data is really reached by the outsider and must answer 403 or 404.
