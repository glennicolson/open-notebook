# Working Across Notebooks

Notebooks keep projects apart. These tools are for the moments when you need to see past one of them: labelling things that belong together, asking one question of several notebooks, and joining two notebooks into one.

## Tags

A tag is a short label you can put on **notebooks, sources and notes**. Tags are shared: the tag `biology` on a notebook and on a source is the same tag.

- **Add or change tags:** use **Edit tags** on a notebook card, in a notebook's menu, or on a source. Type to pick an existing tag or create a new one.
- **Filter:** the Notebooks page and the Sources page have a tag filter; the Search page can narrow its results to items carrying a tag.
- Tag names are case-insensitive and stored in lower case (`Deep Work` and `deep work` are one tag). An item can carry up to 24 tags.

Deleting a tag (API: `DELETE /api/tags/{id}`) removes the label everywhere; the items themselves are untouched.

## Collections

A collection is a named group of notebooks, such as *Thesis* or *Client work*. A notebook can be in several collections. Use **Manage collections** on the Notebooks page to create one and choose its notebooks, then filter the list by collection.

Tags and collections overlap on purpose: tags are quick and apply to anything; collections are a deliberate grouping of notebooks, and are a natural scope for Library chat.

### Folders

Collections are also folders, and folders nest: a folder can sit inside another, as deep as twelve levels. The **Folders** tree in the sidebar (under Notebooks) shows them; click a folder to list its notebooks, with a breadcrumb (*Notebooks › Research › Physics*) and its subfolders above the list.

- **New folder**: the folder-plus button next to *Folders* in the sidebar.
- **Nest a folder**: drag it onto another folder in the sidebar, the breadcrumb or the subfolder list. Drop it on *Folders* (or *Notebooks* in the breadcrumb) to bring it back to the top level. A folder cannot go inside itself or one of its own subfolders.
- **Move a notebook**: drag its card onto a folder. Dragged from inside a folder, it leaves that folder; dragged from the full list, it is added to the folder (a notebook can still be in several).
- Names are unique among the folders in the same place: two *Drafts* folders can exist under different parents.
- Deleting a folder keeps its notebooks and moves its subfolders up one level.

Viewers see the folders but cannot rearrange them.

## Library chat

**Library chat** (in the sidebar) is a chat that reads from more than one notebook. When you start a session you choose its scope:

| Scope | Reads from |
|-------|-----------|
| Whole library | Every notebook |
| Notebooks | The notebooks you pick |
| Tag | Every notebook carrying that tag, as it is when you ask |
| Collection | The notebooks in that collection, as it is when you ask |

It works differently from notebook chat. A notebook chat sends the sources and notes you ticked. A library chat has too much to send, so for **each message** it searches the scope (vector search and text search) and sends the best-matching passages: up to 12 sources or notes, a few passages each. Answers cite them the same way (`[source:…]`, `[note:…]`), and clicking a citation opens that source or note.

Good to know:

- Retrieval follows your wording. Ask specific questions; "summarize everything" only sees what the search returns.
- With an embedding model configured and sources embedded, retrieval is semantic. Without one it falls back to keyword search, which only finds passages that share words with your question.
- A tag or collection scope that currently matches no notebook gives the model no context; it does not silently widen to the whole library.
- For a researched, multi-step answer over the whole knowledge base, [Ask](search.md#ask) is still the better tool. Library chat is for a conversation.

## Merge notebooks

Open the notebook you want to keep, choose **Merge another notebook into this one…**, and pick the other notebook.

- Its **sources, notes and chat sessions move** into this notebook. Nothing is copied or re-processed.
- A source that was already in both notebooks is kept **once**.
- The other notebook's tags and collections are added to this one.
- Optionally the other, now empty, notebook is deleted. Left unticked, it stays as an empty notebook.

The merge is a single database transaction: if anything fails, both notebooks are exactly as they were. There is no undo button afterwards, so [export](portable-notebooks.md) or [back up](../5-CONFIGURATION/backup-restore.md) first if you are unsure.

## API

| Action | Endpoint |
|--------|----------|
| List / create tags | `GET` / `POST /api/tags` |
| Tags of one item | `GET` / `PUT /api/tags/items/{id}` (`{"tags": ["biology"]}`) |
| Tags of all items | `GET /api/tags/assignments?type=notebook` |
| Collections | `GET` / `POST /api/collections`, `PUT` / `DELETE /api/collections/{id}` |
| Folders | `POST /api/collections` takes `parent_id`; `POST /api/collections/{id}/move` (`{"parent_id": ...}`), `GET /api/collections/{id}/path`, `POST /api/collections/{id}/notebooks` (`{"notebook_id": ..., "from_collection_id": ...}`), `DELETE /api/collections/{id}/notebooks/{notebook_id}` |
| Library chat sessions | `GET` / `POST /api/library-chat/sessions`, `GET` / `PUT` / `DELETE /api/library-chat/sessions/{id}` |
| Preview what a question retrieves | `POST /api/library-chat/context` |
| Send a message (SSE) | `POST /api/library-chat/execute/stream` |
| Merge | `POST /api/notebooks/{id}/merge` (`{"source_notebook_id": "...", "delete_source_notebook": false}`) |
