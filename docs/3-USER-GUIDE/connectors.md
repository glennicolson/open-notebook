# Connectors

A connector links Open Notebook to an account somewhere else (Google Drive, Notion, GitHub, GitLab, Confluence, Paperless-ngx, an Obsidian vault on the server, Dropbox or OneDrive) so that you can add what is there as sources, and keep those sources up to date.

Nothing is connected until you set it up. Each connector uses credentials **you** create in that service: your own token, or your own OAuth app. Open Notebook does not ship an app of its own and sends nothing to any service you have not connected.

---

## How it works

1. **Settings → Sources & connectors → Add connector.** Choose the service, fill in its address if it has one, and paste the token (or the OAuth client ID and secret, then click **Authorize**). **Test connection** checks the credentials and shows the account they belong to.
2. **In a notebook: Add Source → Add from connector.** Pick the connector, browse to the folders, pages, repositories or tags you want, tick them, and click **Add and sync now**. Everything they contain is imported as sources through the normal pipeline (extraction, embedding, the default transformations).
3. **Keep in sync automatically** (on by default). The selection is checked again on a schedule (every 6 hours unless you change it). New items are added. Items that changed are updated **in place**: the source keeps its id, its notes and the chats that cite it. **Syncs in this notebook** lists each selection with its last result; **Sync now** runs it at once.

Good to know:

- **Credentials are stored encrypted** with `OPEN_NOTEBOOK_ENCRYPTION_KEY`, like AI provider keys, and are never shown again or returned by the API. Leave a secret field blank when you edit a connector to keep the stored value.
- **Changing a connector's address** (a self-hosted GitLab, Confluence or Paperless address) asks for the token again, so a saved token is never sent to a new place.
- **Deleting a sync or a connector** stops syncing. The sources already added stay in the notebook.
- **Links inside imported content are never followed.** A link in a Notion page, a README or a Confluence page is kept as text; the server does not fetch it.
- Each run imports at most **50 new items** by default (up to 500); the rest come in the following runs.
- Scheduled syncs run in the background worker, like feeds. Without a running worker nothing syncs on its own (**Sync now** still queues the job).
- **A sync runs as the person who set it up** (with user accounts), on schedule and through **Sync now**: if that person can no longer edit the notebook, or their account was disabled or deleted, the sync is **refused**. **Check for updates** on a notebook runs as whoever clicks it. See [ADR-045](../7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md).

**The OAuth address.** Google Drive, Dropbox and OneDrive sign in through OAuth. When you create the OAuth app in that service you must enter a *redirect URI*. It is the address you open Open Notebook at, followed by `/settings/connectors/oauth`, for example:

```
https://notebook.example.org/settings/connectors/oauth
http://localhost:8502/settings/connectors/oauth
```

Google, Dropbox and Microsoft accept `http://` only for `localhost`; for any other address Open Notebook must be served over `https` (see [Reverse Proxy](../5-CONFIGURATION/reverse-proxy.md)). Authorize from the same address you entered.

---

## Google Drive

Imports Google Docs (as Markdown), Sheets (as CSV), Slides (as text) and files Open Notebook can read (PDF, Word, PowerPoint, images, audio...) from the folders and files you pick, including shared drives.

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project (or pick one).
2. **APIs & Services → Library**: search for **Google Drive API** and click **Enable**.
3. **APIs & Services → OAuth consent screen** (Google Auth Platform): fill in an app name and your email. Audience **External** (or **Internal** in a Google Workspace). Under **Data access**, add the scope `https://www.googleapis.com/auth/drive.readonly`. While the app is in **Testing**, add your Google account under **Test users**.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**. Application type **Web application**. Under **Authorized redirect URIs** add your address followed by `/settings/connectors/oauth` (see above). Click **Create** and copy the **Client ID** and **Client secret**.
5. In Open Notebook: **Settings → Sources & connectors → Add connector → Google Drive**, paste the client ID and secret, save, then click **Authorize** and allow access.

> While the consent screen is in **Testing**, Google ends the authorization after 7 days and you must click **Authorize** again. To avoid that, set the app's publishing status to **In production**. For an app only you use, Google shows an "unverified app" warning that you can pass; verification is not needed.

In **Add from connector**, browse **My Drive** or paste a folder or file link.

---

## Notion

Imports pages (with their nested blocks) and database rows (one source per row, with its properties at the top).

1. Go to [notion.so/profile/integrations](https://www.notion.so/profile/integrations) and click **New integration**. Type **Internal**, pick the workspace. Under **Capabilities** keep **Read content** (nothing else is needed). Save.
2. Copy the **Internal Integration Secret**.
3. In Notion, open each page or database you want to import, click **•••** → **Connections** → add your integration. Child pages are included automatically.
4. In Open Notebook: **Add connector → Notion**, paste the secret.

In **Add from connector**, search for pages and databases the integration can see, or paste a page link. **Include child pages** follows sub-pages.

---

## GitHub and GitLab

Imports repository files matched by glob patterns (default `**/*.md`), the README, and optionally the most recent issues with their comments. Text and code files become text sources; PDFs and Office files are processed like uploads.

**GitHub**

1. **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.**
2. Pick an expiry and **Repository access** (all repositories or only some). Under **Permissions → Repository permissions**, set **Contents: Read-only** and, if you want issues, **Issues: Read-only**. **Metadata: Read-only** is added automatically.
3. Copy the token. In Open Notebook: **Add connector → GitHub**, paste it. For GitHub Enterprise Server, set **API address** to `https://YOUR-HOST/api/v3`.

**GitLab**

1. **User settings → Access tokens → Add new token** (or a project or group access token). Scope **read_api**. Role **Reporter** or higher for project tokens.
2. In Open Notebook: **Add connector → GitLab**, set **GitLab address** for a self-managed instance (default `https://gitlab.com`), paste the token.

In **Add from connector**, pick a repository, optionally a branch (empty: the default branch), and the file patterns, for example `docs/**/*.md` or `**/*.rst`. Files over 20 MB are skipped.

---

## Confluence

Imports the pages of spaces you pick, or single pages (optionally with their child pages), converted to Markdown. Attachments are not imported.

**Confluence Cloud**

1. Go to [id.atlassian.com/manage-profile/security/api-tokens](https://id.atlassian.com/manage-profile/security/api-tokens) and click **Create API token**. Copy it.
2. In Open Notebook: **Add connector → Confluence**. **Confluence address**: `https://YOUR-SITE.atlassian.net/wiki`. **Deployment**: `cloud`. **Account email**: the email of the Atlassian account. Paste the token.

**Confluence Data Center / Server** (7.9 or later)

1. In Confluence: your profile picture → **Settings → Personal Access Tokens → Create token**. Copy it.
2. In Open Notebook: **Add connector → Confluence**, the address of your Confluence (for example `https://wiki.example.org`), **Deployment**: `server`, leave the email empty, paste the token.

---

## Paperless-ngx

Imports documents by tag, by search query or one by one. Paperless has already read (OCRed) each document, so its text is imported as it is: no file is downloaded and nothing is OCRed again.

1. In Paperless-ngx: your user menu → **My Profile** → **API Auth Token** → generate (or copy) the token.
2. In Open Notebook: **Add connector → Paperless-ngx**, the address you open Paperless at (for example `http://paperless.local:8000`), paste the token.

In **Add from connector**, tick tags, or search for documents. A document's `modified` time is its version: edit it in Paperless and the next sync updates the source.

---

## Obsidian vault

Imports the Markdown notes of a vault that is on the **server** (a synced folder, a mounted share), as they are written: front matter and `[[wikilinks]]` are kept, so the notes still point at each other. The title is the front matter `title`, or the file name. Attachments (PDF, images, Office files) are optional.

This uses the same allow-list as folder feeds:

1. The operator lists the folder that contains the vault (or a parent) in `OPEN_NOTEBOOK_WATCH_DIRS` (several folders separated by commas) and restarts Open Notebook. With Docker, mount the vault into the container first, read-only is enough:

   ```yaml
   services:
     open_notebook:
       volumes:
         - /path/on/host/MyVault:/vaults/MyVault:ro
       environment:
         - OPEN_NOTEBOOK_WATCH_DIRS=/vaults
   ```

2. In Open Notebook: **Add connector → Obsidian vault**, **Vault folder**: the path as the server sees it (`/vaults/MyVault`).

Hidden folders (`.obsidian`, `.trash`) and symbolic links are skipped, and nothing outside the vault folder is read. A note's modification time and size are its version.

---

## Dropbox

Imports files from the folders or paths you pick.

1. Go to [dropbox.com/developers/apps](https://www.dropbox.com/developers/apps) → **Create app**. Choose **Scoped access**, then **Full Dropbox** (or **App folder** to limit it to one folder), and a name.
2. **Permissions** tab: tick `account_info.read`, `files.metadata.read` and `files.content.read`, then **Submit**.
3. **Settings** tab: under **OAuth 2 → Redirect URIs** add your address followed by `/settings/connectors/oauth`. Copy the **App key** and **App secret**.
4. In Open Notebook: **Add connector → Dropbox**, paste the app key and secret, save, then **Authorize**.

In **Add from connector**, browse folders, or type paths such as `/Research/Papers`.

---

## OneDrive

Imports files from OneDrive (personal, or OneDrive for Business) folders and files you pick.

1. In the [Azure portal](https://portal.azure.com/): **Microsoft Entra ID → App registrations → New registration**.
   - **Supported account types**: *Accounts in any organizational directory and personal Microsoft accounts* (or only your organization).
   - **Redirect URI**: platform **Web**, your address followed by `/settings/connectors/oauth`.
2. **Certificates & secrets → New client secret**. Copy its **Value** (shown once).
3. **API permissions → Add a permission → Microsoft Graph → Delegated permissions**: `Files.Read`, `User.Read` and `offline_access`.
4. Copy the **Application (client) ID** from **Overview**.
5. In Open Notebook: **Add connector → OneDrive**. **Tenant**: `common` (personal and work accounts), `consumers` (personal only) or your tenant ID. Paste the client ID and the secret value, save, then **Authorize**.

Microsoft sends downloads from its own file servers; those links must be on the public internet and get no token.

---

## Troubleshooting

| Message | What to do |
|---|---|
| *not authorized (or its access ran out)* | Click **Authorize** on the connector again. For Google, see the 7-day note above |
| *The authorization could not be matched* | Start **Authorize** again from the same address you registered as redirect URI, within 10 minutes |
| *The redirect address must end with /settings/connectors/oauth* | The address you opened Open Notebook at is used as redirect URI; open it at the registered address |
| *answered 401 / 403* | The token is wrong, expired, or lacks a permission listed above |
| *Folder watching is not enabled* (Obsidian) | `OPEN_NOTEBOOK_WATCH_DIRS` is not set, or the vault is outside it |
| A sync shows **partial** | Some items failed (the reason is shown); the others were added. Failed items are tried again next run |

Related: [More Ways to Add Sources](more-ways-to-add-sources.md) (crawl, paste, Takeout import, checking for updates), [Feeds and Briefings](feeds-and-briefings.md), [Security → Links the server fetches](../5-CONFIGURATION/security.md#links-the-server-fetches).
