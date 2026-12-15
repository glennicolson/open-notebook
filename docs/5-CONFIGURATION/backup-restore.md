# Backup & Restore

Open Notebook can write everything it stores into one archive and put it back later, on the same machine or another one.

## What a backup contains

One `.tar.gz` file, written to `data/backups/` (in Docker: `./notebook_data/backups/` on the host):

| Path in the archive | Contents |
|---------------------|----------|
| `manifest.json` | App version, database schema version, creation time, record counts per table, and a SHA-256 checksum for every file in the archive |
| `database/export.surql` | SurrealDB's own export of the namespace and database: notebooks, sources, notes, insights, embeddings, chat sessions and chat history, models, credentials, podcast profiles and episodes |
| `files/uploads/` | Uploaded source files |
| `files/podcasts/` | Generated podcast audio |
| `files/artifacts/` | Files Studio outputs produced: images, comic pages, videos, edited documents, and their earlier versions |
| `files/sqlite-db/` | A chat history file from a older version, if one is still on disk |

Not included: caches (`data/tiktoken-cache`), other backups, and your `.env` / `docker-compose.yml`.

### Credentials and the encryption key

Provider API keys are stored encrypted, and they stay encrypted in the backup. **The backup does not contain the encryption key.** To use the stored credentials after a restore, the installation must run with the same `OPEN_NOTEBOOK_ENCRYPTION_KEY` that was set when the backup was made. Keep that key somewhere safe and separate from the backups. If it is lost, everything else restores normally and the credentials have to be entered again; restore tells you when it cannot decrypt them.

Everything else in the archive (source text, notes, chats) is not encrypted. Treat the file like the data it holds.

## Make a backup

**In the app:** Settings → Backup & restore → **Create backup**. The backup runs in the background; when it finishes it appears in the list, where you can download or delete it.

**From the command line** (same environment as the API):

```bash
make backup                      # or: uv run python scripts/backup.py
make backup LABEL=before-upgrade # adds a label to the file name
uv run python scripts/backup.py --list
```

**In Docker:**

```bash
docker compose exec open_notebook uv run python scripts/backup.py
ls notebook_data/backups/
```

**With the API:**

```bash
curl -X POST http://localhost:5055/api/backup            # -> {"job_id": "command:..."}
curl http://localhost:5055/api/commands/jobs/<job_id>    # status
curl http://localhost:5055/api/backup                    # list
curl -OJ http://localhost:5055/api/backup/<name>/download
```

Backups are made while the app is running. Copy them off the machine: a backup that sits on the same disk as the data does not protect against losing that disk.

## Restore

Restoring **replaces** the database with the one in the backup. Files in the backup are copied back into the data folder; files already there that the backup does not contain are left alone.

Two checks run before anything is changed:

1. **Schema version.** A backup made by a newer version of Open Notebook than the one you are running is refused: upgrade first, then restore. A backup from an older version is restored and then migrated forward automatically.
2. **Existing data.** If the database already holds notebooks, sources, notes, chats, credentials or models, restore refuses unless you confirm (`--force` on the command line, the confirmation box in the app, `force=true` in the API). When you do confirm, a safety backup of the current state is written first (`...-pre-restore.tar.gz`), so the step can be undone by restoring that file.

The archive is also verified against its manifest. If a file is missing, added or changed, restore stops before touching the database. If the database import itself fails, the previous database is put back.

**The current password is asked for.** While a login is set, restoring needs its current password (the field in the restore dialog, `current_password` in the API), the same way changing the login does: a browser left signed in is not enough to replace every record.

**Only this version's database code is accepted.** A backup is a database script, and besides records it carries the database's definitions: events, functions, field expressions, users. After the import and the migrations, the restored database must define exactly what this version of Open Notebook defines. A backup that adds or changes any of them (an event on the login table, say) is refused with the list of what differs, and the previous database is put back. Backups made by Open Notebook always pass this check.

**The login is kept.** A [stored login](security.md#the-stored-login) belongs to the installation, together with its [passkeys and recovery codes](security.md#passkeys-a-second-step): restoring a backup does not bring back an older password, removed passkeys or used codes, and does not switch the login or its second step off, and the app keeps asking for the current login while the database is being replaced. An installation that has no login takes the one in the backup. You are signed out by a restore and sign in again with the current login.

> **Restart after every restore.** Restoring replaces the database underneath the running app. The API keeps working, but the background worker stops receiving jobs until it is restarted: source processing, embedding, podcasts and new backups stay queued. Restart Open Notebook (`docker compose restart`, or `make stop-all && make start-all`) once the restore has finished. The restore result repeats this.

**In the app:** Settings → Backup & restore → **Restore** next to a backup in the list, or **Restore from file** to upload an archive.

**From the command line:**

```bash
uv run python scripts/restore.py backup.tar.gz --show   # print the manifest, change nothing
make restore FILE=backup.tar.gz                         # into an empty database
make restore FILE=backup.tar.gz FORCE=1                 # replace existing data
```

Stop the API and worker first if you can. Jobs that were queued or running when the backup was made are marked as failed after a restore rather than run again.

**With the API:**

```bash
curl -X POST http://localhost:5055/api/restore -F "backup_name=<name>" -F "force=true"
curl -X POST http://localhost:5055/api/restore -F "file=@backup.tar.gz"
# With a login: send the session token and the current password
curl -X POST http://localhost:5055/api/restore -H "Authorization: Bearer $TOKEN" \
  -F "backup_name=<name>" -F "force=true" -F "current_password=<password>"
```

Uploads through the API are limited by `OPEN_NOTEBOOK_MAX_UPLOAD_SIZE_MB` (100 MB by default). For a larger archive, copy it into `data/backups/` and restore it by name, or use the command line.

### Moving to another machine

1. On the old machine: make a backup and copy the file over.
2. On the new machine: install Open Notebook, set the **same** `OPEN_NOTEBOOK_ENCRYPTION_KEY`, start it once so the database exists.
3. Put the file in `data/backups/` (or upload it in Settings) and restore.

Sources keep working when the data folder is in a different place: restore updates stored file paths that no longer exist to the restored copy in the uploads folder.

## Requirements and limits

- Backup and restore talk to SurrealDB over its HTTP endpoint, derived from `SURREAL_URL` (`ws://host:8000/rpc` → `http://host:8000`). The database user needs permission to export and import the database; the default root user has it. Embedded URLs (`mem://`, `rocksdb://`) are not supported.
- Restore empties the database named in `SURREAL_DATABASE` (every table, function and analyzer in it) and loads the backup into it. The database itself is kept, and nothing outside it is touched.
- A restore needs free disk space for the archive, its extracted contents, and a temporary export of the current database.
- There is no built-in schedule. For nightly backups, run `scripts/backup.py` from cron and prune old files yourself.

The file-level method (stop the containers and archive the data directories) still works and is described in [Advanced Configuration](advanced.md#backup--restore).
