# Moving Notebooks In and Out

A notebook can leave Open Notebook as one zip file and come back from one. The same import also takes a plain zip of documents, which is how you bring over material from other tools such as Google NotebookLM.

For a copy of *everything* (all notebooks, settings and credentials), use [Backup & Restore](../5-CONFIGURATION/backup-restore.md) instead.

## Export a notebook

Open the notebook's menu and choose **Export notebook**. You get `<notebook name>.zip` containing:

| In the zip | What it is |
|------------|-----------|
| `notebook.json` | Everything in a versioned, machine-readable form: the notebook, its sources (metadata, full text, insights), notes, chat sessions with their messages, tags, Studio artifacts and flashcards |
| `files/` | The original uploaded files, where they still exist |
| `README.md`, `sources/*.md`, `notes/*.md`, `chats/*.md`, `studio/*.md` | The same content as Markdown, with YAML front matter and `[[wiki links]]`. `studio/` holds the Studio artifacts that are text (guides, briefings, mind maps); flashcards, quizzes and tables are data and live in `notebook.json`. `studio-files/` holds the files of the current version of each output (infographic SVG, comic page, video, diagram, edited document) |

The Markdown tree is there for people and for other tools: unzip it and open the folder as an [Obsidian](https://obsidian.md) vault. Citations in notes and chats (`[source:abc]`) become links to the source's page.

Not in the bundle:

- **Embeddings.** They depend on the embedding model of the installation that made them. Import rebuilds them.
- **Podcasts** generated from the notebook, and **credentials or model settings**.
- **Source Chat conversations** (chats opened on a single source). Notebook chats are included.
- **Study history**: the review log behind "reviewed today" and the streak, and quiz attempts. Each flashcard does keep its own schedule (when it is next due).
- **Feeds, briefing settings and discovery runs** of the notebook, and Studio artifacts that failed or were still generating.

The bundle is not encrypted. It contains the full text of your sources.

## Import a notebook

On the Notebooks page choose **Import notebook**, pick a zip, and optionally give the new notebook a name.

### From an Open Notebook bundle

A zip that contains this app's `notebook.json` is imported as a bundle:

- A **new notebook** is always created. Importing the same bundle twice gives two notebooks; nothing is merged or overwritten. (To combine notebooks afterwards, use *Merge another notebook into this one* in the notebook menu.)
- Sources, notes, insights and chat sessions get **new ids**, and citations inside notes, insights and chat messages are rewritten to point at the new records.
- Original files are stored again in the uploads folder.
- Every source, note and insight is **queued for embedding** in the background, so search and "Ask" work once the worker has caught up. This needs an embedding model to be configured.
- Studio artifacts and flashcards are re-created, citing the new sources. Flashcards keep their schedule, so a deck you were studying carries on where it was.
- Tags come along. Collections are not re-created.

A bundle written by a newer version of the format is refused with a message asking you to upgrade first.

### From a zip of files (for example from Google NotebookLM)

Any other zip is treated as a folder of documents:

- **Markdown and text files** (`.md`, `.markdown`, `.txt`) become text sources. If a file starts with YAML front matter, its `title` and `url` are used.
- Markdown and text files inside a folder called **`notes/`** become notes instead.
- **Every other file** (PDF, Word, audio, …) is stored as an upload and processed like a file you added by hand: text extraction, then embedding.
- The notebook is named after the zip unless you type a name.

To bring a notebook over from Google NotebookLM: download or collect its source documents, save any notes you want to keep as Markdown or text files in a `notes/` folder, zip the lot and import it.

> **Google Takeout archives are not supported.** We could not confirm from documentation what a NotebookLM export inside a Takeout archive looks like, so the importer does not try to interpret one. If you have such an archive, unzip it and import the source files as described above.

### Limits

- The upload is limited by `OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB` (100 MB by default; see the [Environment Reference](../5-CONFIGURATION/environment-reference.md)).
- A zip may hold at most 5,000 entries and 2 GB unpacked. Entries with absolute paths, `..`, or links are rejected and nothing is imported.

## API

```bash
# Export
curl -OJ http://localhost:5055/api/notebooks/<notebook_id>/export

# Import (bundle or zip of files)
curl -X POST http://localhost:5055/api/notebooks/import \
  -F "file=@Research.zip" -F "name=Research (imported)"
```

The import response lists what was created (`sources`, `notes`, `insights`, `chat_sessions`, `files`), how many jobs were queued, and anything skipped.
