# Gallery and Copies

Two ways to pass a notebook on without sharing it person by person:

- **Featured**: everyone with an account on this Open Notebook can read it and copy it.
- **Published to the gallery page**: a read-only link that, once an admin turns the page on, is listed on a public page anyone can open without signing in.

And one way to start from an existing notebook: **Duplicate** makes a full, separate copy that belongs to you.

Featuring and publishing need [accounts](accounts-and-sharing.md); duplicating works on any install.

## Duplicate a notebook

Open the notebook and choose **Duplicate** in its **Actions** (⋯) menu. Give the copy a name (the default is "*name* (copy)") and choose whether to bring the chats along.

The copy has its own:

| Copied | How |
|--------|-----|
| Sources | New source records with their text, insights and search chunks. An uploaded file is copied to a new file, so deleting either notebook never removes the other's file. |
| Notes | With their citations pointing at the copied sources. |
| Studio outputs | Finished (and failed) outputs, with their earlier versions and files. Outputs still being generated are skipped. |
| Flashcards | Those belonging to copied outputs. Your review history starts fresh. |
| Settings and tags | Chat settings for the notebook, and the tags on the notebook, its sources and notes. |
| Chats | Optional. Only chats you can see: chats are personal, so that is your own (admins also get chats from before accounts existed). |

Not copied: who the notebook is shared with, share links, the gallery entry, the featured mark, feeds, briefings, schedules, widgets, podcast episodes and the knowledge graph (build it again in the copy).

The copy records which notebook it came from. You need to be able to read the original and to create notebooks: a **viewer** account cannot make copies.

## Feature a notebook (accounts)

The owner chooses **Gallery** in the notebook's **Actions** (⋯) menu and ticks **Feature for everyone signed in**. From then on:

- every signed-in account can open the notebook read-only (as a viewer), from the **Gallery** page in the sidebar;
- it does not appear in their own notebook list or searches: it stays the owner's notebook;
- editors (and admins) can click **Copy to my notebooks** to get their own copy. Chats are personal and are not copied from someone else's notebook.

Viewer accounts can read featured notebooks but cannot copy them; the Gallery page says so. Ask an admin for the editor role if you need a copy.

Untick the box to stop featuring it; people lose read access unless the notebook is also shared with them.

## Publish to the public gallery page

In the same **Gallery** dialog, **Publish** asks for a title and a short summary, then makes a read-only [share link](accounts-and-sharing.md) for the notebook (labelled *Gallery*) and adds it to the gallery. The link opens the same read-only page as any notebook share link: notes and Studio outputs, no sources, chats or settings.

- **The public page is off by default.** Until an admin turns it on, published entries are only listed on the in-app Gallery page, and the public page answers "not available".
- **Unpublish** removes the entry and revokes its link. Revoking the link from the sharing dialog, or letting it expire, also takes the entry off the public page.
- **Edit** changes the title and summary; the link stays the same.

## For admins: curate the gallery

Admins see **Curate the gallery** at the bottom of the Gallery page:

- **Public gallery page**: on or off, and its title. The page lives at `/public-gallery` on your Open Notebook address.
- For each entry: **pin** it to the top, **hide** it (it disappears from the public page and from other people's Gallery page, but stays published), **move** it up or down, or **remove** it (which also revokes its link).

Every change (featuring, publishing, unpublishing, settings, curation, copies) is written to the [audit log](../5-CONFIGURATION/security.md).

## Security notes

- The public gallery page needs no login. When it is on, anyone who can reach your Open Notebook and knows the address can list the published notebooks and read their notes and Studio outputs. It is rate limited per address and tells search engines not to index it.
- Only a notebook's owner can feature or publish it; access keys (for agents and scripts) cannot do either.
- Featuring gives every account read access to that one notebook. Turn it off to take that back.

## API

| Action | Endpoint |
|--------|----------|
| Gallery (featured + published) | `GET /api/gallery` |
| One notebook's gallery state | `GET /api/notebooks/{id}/gallery` |
| Feature / unfeature (owner) | `PUT /api/notebooks/{id}/featured` (`{"featured": true}`) |
| Publish / update, unpublish (owner) | `POST` / `DELETE /api/notebooks/{id}/gallery` (`{"title": "...", "summary": "..."}`) |
| Duplicate | `POST /api/notebooks/{id}/duplicate` (`{"name": "...", "include_chats": true}`) |
| Admin: entries and settings | `GET /api/admin/gallery`, `PUT /api/admin/gallery/settings` |
| Admin: pin, hide, order, remove | `PATCH` / `DELETE /api/admin/gallery/entries/{id}` |
| Public page data (no login; 404 while off) | `GET /api/gallery/public` |

See also: [Working across notebooks](working-across-notebooks.md) for folders, and [ADR-044](../7-DEVELOPMENT/decisions/ADR-044-gallery-copies-and-folders.md) for the design.
