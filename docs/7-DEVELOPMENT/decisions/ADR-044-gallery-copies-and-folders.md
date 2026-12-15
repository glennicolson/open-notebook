# ADR-044: An instance gallery, full notebook copies and nested folders

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-028](ADR-028-user-accounts-and-access-keys.md), [ADR-029](ADR-029-notebook-permissions-and-share-links.md), [ADR-042](ADR-042-permissions-follow-the-request.md)

## Context

With accounts, a notebook reaches other people only by sharing it person by person (ADR-029) or through an unlisted share link. Teams asked for a place to put "the good notebooks" for everyone, for a way to start from someone's notebook without editing theirs, and for a public showcase. Collections were a flat list of names, unique across the instance, which does not scale past a few dozen notebooks.

Constraints: the permission model has one place that decides a notebook role (`api/permissions.notebook_roles`) and a route-walking test that every route must pass (ADR-042); anything public must go through the same rate limits and read-only rendering as share links; sources own their uploaded files (deleting a source unlinks its file).

## Decision

**Featured notebooks.** `notebook.featured` (migration 59) is set by the owner only (`PUT /api/notebooks/{id}/featured`). `notebook_roles` gives every signed-in account `viewer` on a featured notebook it has no better role on. It is deliberately *not* added to `accessible_notebook_ids`: featured notebooks do not appear in other people's notebook lists, searches or library chat; they are reached from the Gallery page. Share links and access keys see no difference (links have their own scope; keys may not change featuring, see below).

**Copies are real copies.** `open_notebook/gallery/duplicate.py` copies the notebook row (owner = the copier, `copied_from` recorded, featured cleared), its chat settings, sources (new records, with insights and embedding chunks, and the uploaded file copied to a new path in the uploads folder), notes (citations remapped with the bundle `remap_ids`), finished Studio outputs with versions and their files (copied under the new output's folder, keeping the `v<n>` layout), flashcards of copied outputs, tags, and optionally chats with their checkpoints. Chats are personal: only chats the copier may see (`can_see_chat_session`) are copied. Sharing, links, gallery entry, feeds, briefings, schedules, widgets, podcast episodes, the knowledge graph and review history are not. Every created record and file is journaled; any failure deletes them, so a failed copy leaves nothing behind. Copying needs viewer on the notebook (checked first, so outsiders get 404) and the right to create notebooks (`require_can_create`, so viewer accounts get 403; the UI explains this).

**Gallery entries ride on share links.** Publishing (`POST /api/notebooks/{id}/gallery`, owner only) creates an ordinary read-only notebook share link labelled *Gallery* and a `gallery_entry` (title, summary, pinned, hidden, position, the link and its token). The token is kept in plain text on the entry because its whole purpose is to be listed publicly; the share link itself stays stored only as a hash. The public page opens entries through the existing `/shared/<token>` page, so nothing new renders notebook content without a login. Unpublishing, or an admin removing the entry, revokes the link; a revoked or expired link takes the entry off the public page (`link_alive`). An event deletes a notebook's entry with the notebook.

**The public page is off by default.** `gallery_settings:main.public_enabled` defaults to false; only admins change it (`PUT /api/admin/gallery/settings`). `GET /api/gallery/public` is the only new unauthenticated route: excluded from the auth middleware, listed in `PUBLIC` in `tests/test_route_permissions.py`, rate limited with the share-link limiter, answering 404 while off, `noindex` and no-store headers, and listing only non-hidden entries with a live link. It returns titles, summaries, notebook names and link paths; no ids, owners or emails. The frontend page is `/public-gallery`, outside the dashboard layout, with `noindex` and `no-referrer` metadata.

**Admins curate.** `GET /api/admin/gallery`, `PATCH` / `DELETE /api/admin/gallery/entries/{id}` (pin, hide, position, remove) need `require_admin`. Hidden entries disappear from the public page and from non-admins' in-app gallery.

**Access keys** may not call `/api/notebooks/{id}/featured` or `/api/notebooks/{id}/gallery` (`KEY_FORBIDDEN_PATTERNS`): both widen who can read a notebook, which stays a decision made by a person. Every change is audited (`notebook.featured`, `notebook.unfeatured`, `gallery.published`, `gallery.unpublished`, `gallery.settings`, `gallery.curated`, `gallery.removed`, `notebook.duplicated`).

**Folders are nested collections.** `collection.parent` and `collection.position` (migration 59); the instance-wide unique name index becomes unique per `(parent, name)`. The existing collections API keeps working (new fields are optional); new routes move a folder (`POST /collections/{id}/move`), return its path, and move a notebook between folders. Moves refuse cycles (a folder into itself or a descendant) and depths over 12. Deleting a folder moves its subfolders to its parent. The sidebar shows the tree; folders and notebook cards are dragged with HTML5 drag and drop using private MIME types, and the notebooks page follows `?folder=<id>` with a breadcrumb.

## Consequences

- A featured notebook is readable by every account, including viewers; owners decide this per notebook and can undo it.
- Turning on the public page exposes the published notebooks' notes and Studio outputs to anyone who can reach the instance. The admin toggle, the per-entry hide, the link revocation and the rate limit are the controls; there is no separate gallery password.
- Copies duplicate files on disk. A large notebook copy takes time and space proportional to its uploads and Studio files; it runs inside the request.
- Collection names that clashed only across different parents are now allowed; code that assumed one collection per name must look at the parent too.

## Library items published to the instance

**Context.** Agents, transformations, artifact types and podcast profiles (episode and speaker) were instance-wide and admin-only (agents: private per author). With several people on one instance, people want their own prompts and profiles without asking an admin, and to share good ones.

**Decision.** Each of these records carries `created_by` (an account id, or none) and `visibility` (`private` | `instance`), plus `copied_from` on copies (migration 59).

- A new item made with an account is `private`; the creator may ask for `instance` when creating. Without accounts (open, environment login) items stay `instance` and ownerless, so single-user installs see no change.
- Rows from before the migration are `instance` and owned by nobody, except agents that already had an author, which stay `private` (they were private before).
- Read/use: `instance` items, your own items, and everything for admins (to look after the instance). Someone else's private item is "not found" (404) everywhere: lists, get, run/execute, source and insight transformations, automatic (`apply_default`) transformations on new sources (filtered by the acting user), agent runs, artifact generation and uploads, podcast generation (both profiles), bundle catalog/export, MCP.
- Change/delete: the owner; for ownerless items, admins. Admins may also unpublish or delete any item (moderation), but never publish someone else's private item and never edit its contents.
- Create/copy: editors and admins (`can_create_notebooks`), checked in a dependency (`api.library_access.creator`) so viewers get 403 before body validation. Copy (`POST /api/shared-items/{kind}/{id}/copy`, also podcast "Duplicate") makes a private copy owned by the copier with `copied_from`.
- Publish/unpublish (`PUT /api/shared-items/{kind}/{id}/visibility`) is audited.
- All checks live in `api/library_access.py` and take the caller via `caller()`, so routes called from MCP are checked as the request's caller (ADR-042).
- Accepted limitation: names stay unique instance-wide (existing unique indexes), so a name clash can reveal that a private item of that name exists.

**Usage analytics privacy.** Views of share links, chat widgets and gallery entries are counted in `share_view_day` (kind, target, notebook, UTC day, views; migration 60) — no IP, user agent, cookie, referrer or time, so a count can't be tied to a visitor. Notebook visits (`notebook_visit`) are recorded only for signed-in accounts opening a notebook they don't own (id, display name, visits with a 30-minute gap, first/last time); share-link, access-key and environment-login callers are not recorded. Comments per day are read from the `comment` table. Owners see their notebook's numbers (`notebook_access(owner)`), admins see instance-wide activity (`require_admin`). Counting never raises into the request. Rows go with the notebook (cleanup event in migration 60).

**Consequences.** Editors can build and share their own library; admins lose the ability to silently rewrite others' items. Clients must handle 404 for items that became private.
