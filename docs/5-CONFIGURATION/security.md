# Security Configuration

Password protection, credential encryption and production hardening.

Open Notebook's built-in protection is basic: one shared password, no user accounts, CORS open to every origin by default. Treat it as a lock on the door, not as enterprise security. For anything reachable from the internet, put it behind HTTPS and a firewall (see [Production hardening](#production-hardening)).

With the shipped compose file, put `OPEN_NOTEBOOK_ENCRYPTION_KEY` and `OPEN_NOTEBOOK_PASSWORD` in a `.env` file next to `docker-compose.yml`. That file also reads `SURREAL_USER` and `SURREAL_PASSWORD`. Everything else goes in the `open_notebook` service's `environment:` block. Editing the compose file is a valid alternative for the key and password. Apply changes with `docker compose up -d`. From source, put them in `.env`. Full list: [Environment Reference](environment-reference.md#security-and-access).

---

## API Key Encryption

AI provider keys saved in **Settings → Models** are encrypted before they are stored in SurrealDB, using Fernet (AES-128-CBC with HMAC-SHA256). The Fernet key is derived from `OPEN_NOTEBOOK_ENCRYPTION_KEY` with PBKDF2-HMAC-SHA256 (600,000 iterations).

Generate a unique value for each installation. With Docker Compose, put it in `.env` in place of `<generated-key>`:

```bash
openssl rand -hex 32                                   # macOS, Linux
```

```powershell
[guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")   # Windows PowerShell
```

```text
OPEN_NOTEBOOK_ENCRYPTION_KEY=<generated-key>
```

Editing the same line in `docker-compose.yml` is a valid alternative.

Don't copy an example value from any guide, including this one.

- **The key has no default.** Without it you can't save credentials: **Settings → Models** shows "Encryption key not configured" and the API logs `OPEN_NOTEBOOK_ENCRYPTION_KEY not set. API key encryption will fail until this is configured.`
- **Use a generated value.** Any string is accepted, but PBKDF2 only slows down guessing; it can't save a short, common or published passphrase.
- **Replace the placeholder.** The shipped `docker-compose.yml` falls back to `change-me-to-a-secret-string` when no key is set. That value is public, so while it is in use the API **refuses to save provider credentials** (create, edit and the environment-variable migration answer `422` with instructions, shown in the UI), logs a warning at startup, and **Settings → Models** shows a banner. Credentials saved under the placeholder by an older version can still be read and used; after you set a private key they show **Decryption Error** and must be re-created.
- **Don't change it once credentials are saved.** Keys encrypted with the old value can't be decrypted with the new one. Each affected credential shows **Decryption Error** in Settings → Models; delete and re-create it. There is no key-rotation command.
- **Keep it apart from your backups.** A database backup plus the key gives access to every stored provider key.

### Docker secrets

Both secrets can be read from files. The `_FILE` variant is checked first:

```yaml
environment:
  - OPEN_NOTEBOOK_PASSWORD_FILE=/run/secrets/app_password
  - OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE=/run/secrets/encryption_key
```

### Upgrading to PBKDF2 (v1.15.0)

Before v1.15.0 the Fernet key was derived with a single unsalted SHA-256 hash. Since v1.15.0:

- New and edited credentials are written in the PBKDF2 format (values prefixed with `pbkdf2v1:`).
- Credentials written by older versions keep working; they are decrypted with the old derivation.
- A one-time call rewrites the old values into the new format:

```bash
# Back up the database first (see below)
curl -X POST http://localhost:5055/api/credentials/migrate-encryption \
  -H "Authorization: Bearer your_password"   # omit the header if no password is set
```

The response lists the credentials that were `migrated`, `skipped` (already in the new format) and any `errors`. Running it again changes nothing. A credential that can't be decrypted (for example because the key changed) is left untouched and reported as an error. There is no button for this in the UI.

> **Back up the database before migrating, and don't downgrade afterwards.** Versions older than 1.15.0 can't read `pbkdf2v1:` values. This already applies to any credential you add or edit on 1.15.0, migrated or not. To go back to an older version, restore a backup taken before the upgrade. Backup steps: [Advanced → Backup & Restore](advanced.md#backup--restore).

Run the migration as a single admin, while nobody is editing credentials. When `OPEN_NOTEBOOK_PASSWORD` is unset, this endpoint is open to anyone who can reach the API, like every other endpoint.

### Plaintext keys from very old versions

Values that are not encrypted at all (from versions before credential encryption existed) are still read as-is. Saving the credential again encrypts it.

---

## Password Protection

Open Notebook has user accounts with roles ([below](#accounts-and-roles)). The first account, the admin, is created in one of two ways:

| | Where the password is kept | How you set it |
|---|---|---|
| **Stored login** (recommended) | In the database, as a salted scrypt hash. The password itself is stored nowhere and cannot be read back | In the app (Settings → Account → Login) or with a terminal command |
| **Configured password** | In plain text, in `.env`, `docker-compose.yml` or a Docker secret | `OPEN_NOTEBOOK_PASSWORD`, optionally with `OPEN_NOTEBOOK_USERNAME` |

With neither, authentication is off: anyone who can reach ports 8502 or 5055 can use the app and its stored provider keys. Set a login for any deployment reachable from something other than your own machine: a cloud host, a shared LAN, a reverse proxy on the internet. The API logs a warning at startup while there is none.

If both exist, the configured password is the one in force and the stored login is ignored (the API log says so). To move from a configured password to a stored login, remove `OPEN_NOTEBOOK_PASSWORD` and `OPEN_NOTEBOOK_USERNAME` from the configuration, restart, and create the login as below.

### The stored login

**Create it in the app.** Open Settings → Account → Login, choose a username and a password of at least 10 characters, and enter the **setup code**. The setup code is a one-time code the API writes to `login-setup-code` in its data folder when it starts without a login. The page shows the file's path, never the code:

```bash
# Docker
docker compose exec open_notebook cat /app/data/login-setup-code
# From source, in the repository root
cat data/login-setup-code
```

The code is there because until a login exists the app is open, and whoever creates the login owns the instance. Reaching the page must not be enough; reading a file on the server is. The file is readable by its owner only and is deleted as soon as a login exists.

**Or create it from a terminal**, which needs no code:

```bash
# Docker
docker compose exec open_notebook uv run python scripts/login.py set
# From source
make login          # or: uv run python scripts/login.py set
```

It asks for the username and the password (typed twice, not shown). The password is never taken from the command line. For automation, pipe it in: `scripts/login.py set --username NAME --password-stdin`.

**Change it** in Settings → Account → Login: enter the current password, then a new username, a new password, or both. Saving signs out every other device.

**Forgot the password?** Run the same `set` command again. Whoever can run it can already read the database, so it does not ask for the old password. Everyone is signed out.

**Turn it off** with `make login-remove` (`scripts/login.py remove`); `make login-status` says whether a login is set and where it comes from.

What to know:

- The stored login is the first admin account. Add more people in Settings → Users ([Accounts and roles](#accounts-and-roles)).
- The username ignores case and surrounding spaces. A wrong username and a wrong password get the same answer and both count toward the [lockout](#failed-login-lockout).
- **The password is not a bearer token.** The server cannot compare a value it does not have, so `Authorization: Bearer <password>` is always refused with a stored login. Scripts sign in at `POST /api/auth/login` and send the session token. The [MCP server](mcp-integration.md) works with an [access key](#access-keys) instead.
- A change made from the terminal reaches a running API within about 15 seconds.
- [Backups](backup-restore.md) contain the hash, not the password. Restoring a backup keeps the login the installation has now; an installation without one takes the backup's.
- If the database cannot be reached, the API answers `503` rather than letting requests through.

### Passkeys: a second step

A stored login can ask for a **passkey** after the password: Touch ID or Face ID, Windows Hello, a phone, or a security key. While at least one passkey is registered, the password alone does not sign in, so a password that leaked or was guessed is not enough.

**Adding one.** Open Settings → Account → Passkeys **at the address you use every day**, enter the current password, give the passkey a name and choose *Add a passkey*. The browser asks for your fingerprint, face or key.

- With the first passkey the app shows **ten recovery codes, once**. Save them somewhere other than the device that holds the passkey (a password manager, a printout). Each code signs in one time, after the password, when no passkey is at hand.
- Adding the first passkey signs every other device out. Add a second passkey on another device if you can: it is the comfortable spare.

**Where passkeys work.** Browsers offer them only on `https://` pages and on `http://localhost`. A passkey also belongs to the address it was added at: one added at `https://notebook.example.com` does not work at `http://localhost:8502` or at another name for the same server. Settings shows the address next to each passkey. At any other address the sign-in page says where the passkeys work and takes a recovery code instead. If you open the app as `http://192.168.x.x:8502`, put it behind HTTPS first ([reverse proxy](reverse-proxy.md)).

**Signing in.** Username and password as before; then the browser asks for the passkey by itself. *Use a recovery code instead* is under the button.

**Removing one.** Settings → Account → Passkeys → *Remove*, with the current password. Every device is signed out, because a lost device is the usual reason. Removing the last passkey switches the second step off and deletes the recovery codes.

**Lost every passkey and the codes?** From a terminal on the server:

```bash
make login-passkeys-off USERNAME=name
# Docker
docker compose exec open_notebook uv run python scripts/login.py passkeys-off --username name
```

That removes that account's passkeys, authenticator app and recovery codes and signs it out everywhere; the password then signs in alone again. `make login-status` lists the passkeys.

What to know:

- The server stores a public key per passkey and hashes of the recovery codes. Neither can be used to sign in. [Backups](backup-restore.md) contain the same, and a restore keeps the passkeys the installation has now.
- A wrong passkey answer or recovery code counts toward the [lockout](#failed-login-lockout), like a wrong password.
- Passkeys belong to the stored login. A password in the configuration (below) takes precedence over it and is not asked for a passkey.
- Scripts that sign in at `POST /api/auth/login` with the password get no session once a passkey exists. Use an [access key](#access-keys) for automation.

Design and rationale: [ADR-026](../7-DEVELOPMENT/decisions/ADR-026-passkeys-as-second-step.md).

### A password in the configuration

Use this when the login must come from the deployment's configuration (an unattended install, a Docker secret, the MCP server). The password then sits in that configuration as plain text; anyone who can read the file has the login. Without `OPEN_NOTEBOOK_PASSWORD` (or `OPEN_NOTEBOOK_PASSWORD_FILE`) and without a stored login, authentication is off. While the password is unset, the API logs a warning at startup and the **Settings** page shows a banner.

With Docker Compose, set it in the same `.env` file, using a different value from the key. Editing `docker-compose.yml` is a valid alternative.

```text
OPEN_NOTEBOOK_PASSWORD=<generated-password>
```

Generate the password the same way as the key (`openssl rand -hex 32`, or the PowerShell command above), and use a different value for each. Non-ASCII passwords work; API clients must send them UTF-8 encoded.

### Adding a username

By default the login asks for the password only. To have it ask for a username as well, set one next to the password:

```text
OPEN_NOTEBOOK_USERNAME=<a name of your choice>
OPEN_NOTEBOOK_PASSWORD=<generated-password>
```

- It is still **one shared login** for the whole instance, not an account: everyone who signs in sees the same notebooks. Its value is a second thing an attacker has to guess, and a login form password managers recognise.
- The username is compared ignoring case and surrounding spaces. A wrong username and a wrong password get the same answer ("Invalid username or password") and both count toward the lockout.
- Without a password the username does nothing, and the API log says so at startup.
- Adding, changing or removing the username signs everyone out, like a password change.
- **The password alone is no longer a bearer token.** With a username set, `Authorization: Bearer <password>` is refused whatever `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` says, because it would skip the username. Scripts must sign in at `POST /api/auth/login` with both and send the session token. The [MCP server](mcp-integration.md) sends the bare password, so it cannot connect to an instance that has a username.
- `OPEN_NOTEBOOK_USERNAME_FILE` reads it from a file, like the password.

### How the UI handles it

1. The login page asks for the password on first visit and sends it once, to `POST /api/auth/login`.
2. The API answers with a random **session token**. The browser keeps that token in `localStorage` (key `auth-storage`), so the login survives closing the browser. The password itself is never stored.
3. **Sign Out** revokes the session on the server and clears the token. Clearing site data for the app removes the token from that browser.

Anyone with access to that browser profile can read the stored token and use the app until the session expires or is signed out, but they do not learn the password. Don't log in from shared machines. A browser that logged in with a version before login sessions has the password removed from its storage on the first page load after the upgrade, and asks you to sign in once more.

### Accounts and roles

Each person can have their own account. The stored login from before this version became the first **admin**, with its passkeys and recovery codes; signing in is unchanged.

| Role | Can |
|---|---|
| **Admin** | Everything: every notebook, users, settings, models, credentials, backups and restore, the privacy switch, the audit log, single sign-on |
| **Editor** | Create notebooks; change those they own or that are shared with them as editor; read those shared with them as viewer |
| **Viewer** | Read the notebooks shared with them, and chat with them; create nothing |

**Adding a person.** Settings → Users → *Add a person*: a username, a role, optionally a name and e-mail. The app shows a **setup link with a one-time code**, valid for 7 days. Send it to them yourself; they open it, choose a password, and are signed in. *Reset password* makes a new code the same way, and the old password stops working at once. *Disable* and *Sign out* end their sessions; *Delete* asks who gets their notebooks.

**Sharing a notebook.** In the notebook, *Share*: add people as viewer or editor, or give the notebook to someone else (you stay an editor). Only the owner and admins can share. A notebook that is not shared is visible to its owner and to admins only. Chats are personal: nobody else sees your chat sessions, even in a shared notebook.

**From a terminal**: `make login` creates an admin or resets an admin's password; `uv run python scripts/login.py passkeys-off --username NAME` removes one account's passkeys, app and recovery codes; `make login-status` lists the accounts.

**What else follows the notebook.** Everything that lives in a notebook is checked against the same roles: Studio artifacts and their versions, podcasts, voice recordings, the knowledge graph, deep-research runs, connector syncs, crawls, captures from the browser extension and other apps, and chat widgets. Library-wide features (Library Chat, Ask, search, deep research over the library, the knowledge graph across notebooks, the client API, the built-in MCP server's tools, asking a podcast's hosts) only see notebooks you can read; tag counts only count what you can read.

**Personal to each account**: chat sessions, chat memory, chat presets, voice recordings in progress, research runs, agent conversations and their approvals, and custom agents and flows (an agent or flow made before accounts, or by the configured login, is shared; others can be passed on by exporting them). The **Usage** page shows each person their own model calls; admins see everyone's.

**Admin-only**: connectors and their sign-ins, MCP servers, plugins and tool settings, webhooks, e-mail and calendar settings, web search keys, the code sandbox and its image build, the Telegram bot, the reranker, chat routing, image and vision model settings, importing prompt and profile bundles, and deep-research schedules that deliver by e-mail. A chat widget is managed by its notebook's owner (or an admin).

A test walks every API route and fails when a new one is neither public by design, admin-only, nor checked against the caller (`tests/test_route_permissions.py`).

A password in the configuration (`OPEN_NOTEBOOK_PASSWORD`) is still one admin without an account row; it takes precedence, and with it nobody else can sign in. Remove it to use accounts.

### Access keys

An **access key** lets a script or an AI agent (the [MCP server](mcp-integration.md)) use the API as you, without your password. Make one on the Account page under *Access keys*: a name, what it may do, optionally which notebooks and when it expires, and your current password. The key (`onk_…`) is shown **once**; the server keeps only a hash.

```bash
curl -H "Authorization: Bearer onk_..." http://localhost:5055/api/notebooks
```

- **Scopes**: `read`, `write`, `admin`, never more than your role allows. If your role is lowered or your account disabled, your keys follow at once.
- A key limited to notebooks sees only those (and nothing outside notebooks that would show others).
- A key can never manage accounts, keys, passkeys, authenticator apps, sessions or single sign-on, read or change credentials, make or restore backups, share, or manage connectors, webhooks, MCP servers, plugins, e-mail and calendar settings, the Telegram bot or chat widgets. Those need you, signed in.
- A key's notebook limit also holds for the built-in MCP server's tools and the client API (`/api/clients/*`). A read-only key may use both to read; their writing tools refuse it.
- The Account page shows when each key was last used. *Revoke* ends it at once. Admins see every key in Settings → Users.

### Read-only share links

Editors can make a **read-only link** to a notebook, to one Studio artifact, or to a snapshot of a chat (*Share* → *Links*, or *Share link* on an artifact). Anyone with the link can read what it shows without signing in: notes, source titles and their web links, finished Studio artifacts, or the chat messages. It never shows source text or files, other notebooks, settings or credentials.

- Links are off until someone makes one. Each can expire, and *Revoke* stops it at once. The link is shown once; the server keeps a hash.
- The page tells search engines not to index it, is not cached, and sends no referrer.
- Requests to links are limited per address: `OPEN_NOTEBOOK_SHARE_RATE_LIMIT` per minute (default 60).
- Anyone who gets the link can read it and pass it on: share it like a password, and revoke it when it is no longer needed.
- A link, like a chat widget's key, reads its one notebook and nothing else: the code behind the page runs with only that notebook visible.

### Authenticator app

Instead of, or as well as, a passkey, an account can ask for a six-digit code from an authenticator app (any TOTP app). Account page → *Authenticator app*: enter your password, scan the QR code, type a code to confirm. The first second step comes with ten recovery codes and signs your other devices out. Each code works once. The secret is encrypted with `OPEN_NOTEBOOK_ENCRYPTION_KEY`, so it needs a private key (not the public placeholder).

### Single sign-on (OpenID Connect)

Off unless an admin sets it up in Settings → Users → *Single sign-on*. Register Open Notebook with your provider (Microsoft Entra ID, Google Workspace, Okta, Keycloak, Authentik …) as a web application with the redirect address shown on that page (`https://<your address>/auth/oidc/callback`), then enter the issuer, client id and client secret. The secret is stored encrypted.

- **Who may sign in**: allowed e-mail domains and addresses (empty means anyone the provider signs in). People are matched to an existing account by a verified e-mail address; with *Create accounts* on, new people get an account with the default role (viewer unless you choose editor).
- The sign-in uses PKCE, `state` and `nonce`, and checks the ID token's signature, issuer, audience and expiry.
- An account with a passkey or an authenticator app still answers that step after the provider.
- The issuer must be `https://`.

### Audit log

Admins see an **audit log** in Settings → Users → *Audit log*: sign-ins and failed ones, sign-outs, password and second-step changes, users and roles, sharing and share links, access keys, credentials, backups and restores, the privacy switch and settings. Each entry has the time, who (and through which key), what, the result and the client address, never a password, token, key or code. Filter it and export CSV. Entries are kept 365 days by default; change it there (7 to 3650 days).

### API rate limit

Every signed-in session and access key may make `OPEN_NOTEBOOK_API_RATE_LIMIT` requests a minute (default 600) with bursts of `OPEN_NOTEBOOK_API_RATE_BURST` (default 120); beyond that the API answers `429` with `Retry-After`. `0` switches the limit off. The counts are in memory, per API process. Without a login nothing is limited.

### Login sessions

| | |
|---|---|
| Lifetime | 7 days without use (`OPEN_NOTEBOOK_SESSION_TTL_HOURS`, default `168`). Each use extends it, so an active browser stays signed in |
| Absolute limit | 30 days after sign-in (`OPEN_NOTEBOOK_SESSION_MAX_DAYS`, default `30`, never shorter than the lifetime above), however often the session is used. A copied token therefore stops working on its own |
| Storage | The `auth_session` table in SurrealDB. Only a keyed hash of the token is stored, so a database copy does not let anyone sign in, and restarting the API does not sign users out |
| Sign out | Revokes that one session |
| Sign out everywhere | Settings → Account → Login → **Sign out everywhere** (`POST /api/auth/sessions/revoke-all`) ends every session, this one included. Use it after losing a device |
| Changing the password | Invalidates every session; everyone signs in again |

A validated session is trusted for up to 30 seconds before the API asks the database again. If you run several API processes, a sign-out can take that long to reach the others.

### Failed login lockout

The API counts wrong passwords per client address. After 5 failures (`OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS`) it answers `429 Too Many Requests` with a `Retry-After` header for 30 seconds (`OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS`). Every further failure doubles the wait, up to 15 minutes. A successful login clears the count. Sessions that are already signed in keep working during a lockout.

The count is per address as the API sees it. The API server (uvicorn) takes the client address from `X-Forwarded-For` when the request comes from `127.0.0.1`, which is how the bundled UI proxy (port 8502) reaches it, and the UI proxy passes the header on. So:

- With a reverse proxy in front that **replaces** `X-Forwarded-For` with the real client address (Caddy and most proxies do this for untrusted clients), the count is per device.
- Without one, each browser's address reaches the API through the UI proxy, so the count is per device too.
- A proxy that **passes on** the header a client sent lets that client choose its own address. It could then avoid the lockout, or lock out someone else's address. Make sure your proxy overwrites the header.

`OPEN_NOTEBOOK_TRUST_FORWARDED_FOR=true` additionally reads the right-most `X-Forwarded-For` entry when the API is reached from another address (a proxy on another host). Leave it off otherwise.

The counters are also written to the database (`auth_lockout`, keyed by a hash of the address), so restarting the API does not reset a lockout.

### How the API checks it

Every request must send `Authorization: Bearer <token>`, where the token is one of:

**An [access key](#access-keys)** (`onk_…`), for scripts and agents.

**A session token.** Log in once, then reuse the token:

```bash
TOKEN=$(curl -s -X POST http://localhost:5055/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"password": "your_password"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')

curl -H "Authorization: Bearer $TOKEN" http://localhost:5055/api/notebooks

# When done
curl -X POST -H "Authorization: Bearer $TOKEN" http://localhost:5055/api/auth/logout
```

**The password itself (deprecated).** Scripts and MCP clients written before login sessions send the password as the bearer token. This still works while `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER` is `true`, which is the default for now:

```bash
curl -H "Authorization: Bearer your_password" http://localhost:5055/api/notebooks
```

Once your clients log in through `POST /api/auth/login`, set `OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER=false` so the password is only ever accepted by the login endpoint. A future release will change the default to `false`. Wrong passwords sent this way count toward the same lockout as failed logins.

Without the header the API answers `401 {"detail": "Missing authorization header"}`. A wrong password gives `{"detail": "Invalid password"}`, and an unknown, expired or signed-out session gives `{"detail": "Invalid or expired session"}`.

These paths work without a password:

| Path | Purpose |
|------|---------|
| `/` | API banner |
| `/health` | Health check, returns `{"status": "healthy"}` |
| `/docs`, `/redoc`, `/openapi.json` | API documentation |
| `/api/auth/status` | Tells the UI whether a password is required |
| `/api/auth/login` | Exchanges the password for a session token |
| `/api/auth/setup-account`, `/api/auth/login/*`, `/api/auth/oidc/start`, `/api/auth/oidc/callback` | Account setup with a one-time code, the second step, single sign-on |
| `/api/shared/onl_…` | [Read-only share links](#read-only-share-links) |
| `/api/config` | Version, update check and database status |

### API client examples

These examples send the password as the bearer token (deprecated, see above). A session token from `POST /api/auth/login` goes in the same header.

```bash
# Create a notebook
curl -X POST http://localhost:5055/api/notebooks \
  -H "Authorization: Bearer your_password" \
  -H "Content-Type: application/json" \
  -d '{"name": "My Notebook", "description": "Research notes"}'

# Upload a file as a source (multipart form)
curl -X POST http://localhost:5055/api/sources \
  -H "Authorization: Bearer your_password" \
  -F "type=upload" \
  -F "file=@document.pdf"
```

```python
import requests

headers = {"Authorization": "Bearer your_password"}
notebooks = requests.get("http://localhost:5055/api/notebooks", headers=headers).json()
```

Full API documentation: `http://localhost:5055/docs` on your instance, or [API Reference](../7-DEVELOPMENT/api-reference.md).

---

## Production Hardening

### Network exposure

- **Don't publish SurrealDB, and give it a strong password.** The shipped compose file binds it to `127.0.0.1:8000`. It uses `root`/`root` unless you set `SURREAL_USER` and `SURREAL_PASSWORD` (in `.env`, which the compose file passes to both services). Change it even when the database only listens on localhost: SurrealDB answers browser requests from any website (`Access-Control-Allow-Origin: *`), so with the default password a web page you open on the same machine can read and change the whole database, login and stored credentials included. See [Changing the database password](#changing-the-database-password).
- **The app ports are published on `127.0.0.1` by default.** The shipped compose file and the examples under `examples/` read `OPEN_NOTEBOOK_BIND_ADDRESS` (default `127.0.0.1`) for ports 8502 and 5055. Set it to `0.0.0.0` or one interface address only after setting a password. A compose file downloaded before this default existed publishes on all interfaces: check its `ports:` lines.
- **Put a reverse proxy with HTTPS in front** and keep the app ports on localhost so only the proxy can reach them. The session token travels in a header on every request and the password in the login request, so plain HTTP exposes both. See [Reverse Proxy](reverse-proxy.md).

```yaml
services:
  open_notebook:
    ports:
      - "${OPEN_NOTEBOOK_BIND_ADDRESS:-127.0.0.1}:8502:8502"   # the shipped default
      - "${OPEN_NOTEBOOK_BIND_ADDRESS:-127.0.0.1}:5055:5055"
```

```bash
# UFW example: allow only SSH and the reverse proxy
sudo ufw allow ssh
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Docker publishes ports by editing iptables directly, which can bypass UFW rules. Binding to `127.0.0.1` as above is the reliable way to keep a port private.

### CORS Origins

While `CORS_ORIGINS` is unset, the default depends on the password:

- **No password** (neither `OPEN_NOTEBOOK_PASSWORD` nor `OPEN_NOTEBOOK_PASSWORD_FILE`): the API accepts browser cross-origin requests only from `localhost`, `127.0.0.1` and `[::1]`, and from pages on the same host name the browser used to reach the API (any port). The default UI on port 8502 calls the API on port 5055 of that same host, so it keeps working from this machine, the LAN or a VPS. This stops pages from other sites you visit from reading an unauthenticated API's answers through your browser. Other pages served from the same host name are allowed, and it does not protect against DNS rebinding. It is not authentication: simple cross-site requests (a form POST, for example) still reach the API, so set a password for anything reachable from another machine.
- **Password set:** the API accepts cross-origin requests from any origin (`*`).

The API logs which default is in effect at startup. For internet-facing deployments, list the exact origins that load the UI:

```bash
CORS_ORIGINS=https://notebook.example.com
# Several origins, comma-separated
CORS_ORIGINS=https://notebook.example.com,http://192.168.1.10:8502
```

Include the scheme and any non-default port. Restart the API after changing it (`docker compose up -d`). With the default wildcard, the API does not allow credentialed cross-origin requests; once you list origins, it does, for those origins only. Error responses carry CORS headers only for allowed origins.

By default the UI calls the API on port 5055 of the host you opened it from, which is a different origin from port 8502, so CORS applies to every install. The defaults above allow that case. If the UI starts failing with CORS errors, the origin you are browsing from is not allowed. That happens without a password when the UI and the API are served from different host names (for example `notebook.example.com` and `api.example.com` behind a reverse proxy): add the UI origin to `CORS_ORIGINS`, or set a password.

### Container user

The `lfnovo/open_notebook` images run the API, the worker, the frontend, supervisord and (in the `-single` image) SurrealDB as an unprivileged user, `opennotebook` (uid and gid `1000`), not as root.

The container still **starts** as root, for two short steps in its entrypoint (`scripts/docker-entrypoint.sh`), and then gives up root for good before any of those programs start:

1. **It hands your data folders to uid 1000.** Images before this change ran as root, so an existing `./notebook_data` (and `/mydata` in the single image) is owned by root. When the entrypoint finds a file there that belongs to another user, it runs `chown -R 1000:1000` on that folder once and logs `Giving /app/data to opennotebook`. Nothing to do on your side; on a Linux host the folder then shows up as owned by uid 1000.
2. **It installs Chromium's system libraries** when `OPEN_NOTEBOOK_ENABLE_CRAWL4AI=true` (an `apt` step). The Python packages and the browser itself are installed as `opennotebook`.

Variations:

| You want | Do this |
|---|---|
| No root at all, even at start (Kubernetes `runAsNonRoot`, `cap_drop: ALL`) | Start the container as uid 1000: `user: "1000:1000"` in compose, or `runAsUser: 1000`. The data volume must already be writable by that uid (`sudo chown -R 1000:1000 notebook_data` once for an existing folder). Local Crawl4AI cannot install its system libraries this way; use `CRAWL4AI_API_URL` |
| The old behaviour (everything as root) | Set `OPEN_NOTEBOOK_RUN_AS_ROOT=true`. Useful with rootless Docker or Podman, where "root" in the container is already your own unprivileged user and a chown to uid 1000 would hand the files to a sub-uid |
| A different uid | Build the image with `--build-arg APP_UID=<uid> --build-arg APP_GID=<gid>` |

If the ownership change fails (a read-only mount, NFS with root squash), the entrypoint logs a warning and continues; fix the ownership on the host or use one of the rows above.

The `surrealdb` service in the shipped compose file is a separate image and still runs as root (`user: root`) so it can write to its bind mount.

### Changing the database password

SurrealDB creates its root user from `--user`/`--pass` only when the database has none yet. For an existing database, change the stored password first, then the configuration:

```bash
# 1. Pick a password of letters and digits (a leading "-" would be read as an option).
NEW=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32)
# 2. Change it in the database, signed in with the current one.
curl -s -u root:root -H 'Accept: application/json' -X POST \
  --data "DEFINE USER OVERWRITE root ON ROOT PASSWORD '$NEW' ROLES OWNER;" \
  http://127.0.0.1:8000/sql
# 3. Put it in .env as SURREAL_PASSWORD=..., then recreate the containers.
docker compose up -d
```

Check that the old password is refused afterwards (`curl -u root:root ... /sql` answers `401`).

### Security headers

Every page is sent with `Content-Security-Policy: frame-ancestors 'none'` and `X-Frame-Options: DENY` (no other site can frame the app), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` and a `Permissions-Policy` that turns off the camera, microphone, location, payment and USB. Neither the page server nor the API names its software (`X-Powered-By`, `Server`). The web app also sends a script policy, `script-src 'self' 'nonce-…' 'strict-dynamic'`, with a new nonce for every page: a script injected into a page does not run. The policy is set by the frontend's proxy (`frontend/src/proxy.ts`); a reverse proxy that adds its own `Content-Security-Policy` must not replace it.

### Installed app and service worker

The installable app registers a service worker (`/sw.js`, production builds only, and only on `https://` or `localhost`). It keeps the app shell on the device and nothing else:

- **Cached**: Next.js's versioned static files, the icons, the manifest and the offline page.
- **Never cached**: anything under `/api/` or `/feeds/`, `/config`, page data, requests to other sites, any request other than `GET`, any request carrying an `Authorization` header, and any answer marked `no-store` or `private`, setting a cookie or not `200`. Pages always come from the server; the offline page is shown only when it cannot be reached.
- **Shared items** (Web Share Target) are kept in a cache only this site can read until Quick capture picks them up, then removed.

These rules are unit tested against the shipped file (`frontend/src/lib/pwa/sw.test.ts`). `/sw.js` is served with `Cache-Control: no-cache` so a change reaches browsers on the next visit. Set `NEXT_PUBLIC_DISABLE_SERVICE_WORKER=true` at build time to not register it (and remove one registered before). See [ADR-040](../7-DEVELOPMENT/decisions/ADR-040-voice-and-mobile-capture.md).

### Voice and recording limits

Audio is accepted only from a signed-in session, only as an audio type, and within limits the API enforces whatever the browser sends:

| Limit | Default | Variable |
|---|---|---|
| One dictated message | 10 MB, 120 s | `OPEN_NOTEBOOK_VOICE_CLIP_MAX_MB`, `OPEN_NOTEBOOK_VOICE_CLIP_MAX_SECONDS` |
| Text read aloud per request | 4000 characters | `OPEN_NOTEBOOK_VOICE_SPEAK_MAX_CHARS` |
| One recording part | 24 MB | `OPEN_NOTEBOOK_RECORDING_PART_MAX_MB` |
| An uploaded recording | 100 MB | `OPEN_NOTEBOOK_RECORDING_UPLOAD_MAX_MB` |
| A whole recording | 240 minutes | `OPEN_NOTEBOOK_RECORDING_MAX_MINUTES` |

Uploads are read in pieces and refused as soon as they pass the limit. Recording parts live under `data/recordings/<id>/` until transcribed. Nothing in the voice features fetches a URL.

### Other measures

```yaml
services:
  open_notebook:
    security_opt:
      - no-new-privileges:true
    deploy:
      resources:
        limits:
          memory: 4G
```

### Links the server fetches

Open Notebook fetches pages on the server, from inside your network. A link you type may point at that network (a NAS, a local wiki): that is the request. Links chosen by someone else may not:

- **Feed entries and search results** must point at the public internet, unless the link is on the host of the feed or of your SearXNG instance. Otherwise whoever writes the feed could make the server read your router's admin page or another local service into a notebook.
- **A public page stays public.** When a link's host is on the public internet, the fetch refuses any address on this machine or your network, including a redirect to one and a DNS answer that changes after the check.
- Engines that fetch elsewhere are unaffected: Jina and Firecrawl fetch from their own servers. A self-hosted Crawl4AI or Firecrawl fetches from wherever it runs, and only the first address is checked.
- Feeds, Zotero attachments and search-service answers are size-limited while they download, so a huge or endlessly streaming response is cut off.

### Connectors, website crawls and re-sync

These fetch on your behalf too, and are off until you use them:

- **Connectors** ([Connectors](../3-USER-GUIDE/connectors.md)) do nothing until you add one with credentials you created in that service. Tokens, OAuth client secrets and OAuth tokens are stored encrypted with `OPEN_NOTEBOOK_ENCRYPTION_KEY` and never returned by the API (only whether each one is set). The address of a self-hosted service (GitLab, Confluence, Paperless-ngx, GitHub Enterprise) goes through the same URL check as any address you type, and changing it requires entering the token again, so a stolen session cannot send a saved token to a server of its choosing. OAuth sign-in uses a single-use state that expires after 10 minutes, PKCE, and a redirect address that must end in `/settings/connectors/oauth`.
- **Content inside connector items is never fetched.** Links in a Notion page, README, issue or Confluence page stay text. Pagination links a service hands back (Paperless `next`, Microsoft Graph `nextLink`) are followed only on that service's own host, and OneDrive download links must be on the public internet and get no token.
- **The Obsidian connector** reads only inside `OPEN_NOTEBOOK_WATCH_DIRS`, with the same rules as folder feeds: real paths, no symbolic links, no hidden folders.
- **A website crawl** stays on the start address's host, does not follow a redirect to another host, reads `robots.txt`, makes one request at a time (at least 0.5 s apart), and stops at 5 link hops and 200 pages of at most 5 MB each. When the start address is public, every page and redirect must be public as well.
- **Checking a source for updates** fetches it again from where it came from, with the same rules as the first time: a feed item or a search result stays public-only.
- Connector downloads are capped at 100 MB per file, imported text at 5 million characters, and a Google Takeout zip at 20,000 files and 2 GB unpacked; paths inside the zip that try to leave it are skipped.

### Agents, tools and outgoing requests

Agents, deep research, webhooks, email and calendar make Open Notebook act on its own behalf. Each of these is off or asks first until you change it:

- **Tool permissions.** Every agent tool has a level in **Settings → Agent tools**: always allow, ask each time, or never. Tools that write, send email or contact another service ask by default, with an approval card in the chat; a tool set to never is not offered to the model at all. Flows ask before their first run for every step whose tool is set to ask. See [Agents](../3-USER-GUIDE/agents.md#tools-and-their-permissions).
- **Untrusted text.** Web pages, search results and MCP tool output reach the model wrapped as untrusted content, with instructions to treat it as data. That lowers the risk of prompt injection; it does not remove it, which is why sending and writing still need approval.
- **Links chosen by someone else.** Web search results, pages read by deep research and pages opened by the browse tool must be on the public internet (except your own SearXNG host), as described above. Downloads are size-limited (3 MB per page) and time-limited.
- **Browse.** Off by default and needs the optional `browse` extra. It never submits forms (only GET and HEAD requests leave the page), refuses downloads, blocks requests to this machine and your network, gives a page 20 seconds and allows 10 pages per turn.
- **MCP servers.** HTTP and SSE servers may be on your network (like a model server, it is your own choice); redirects are not followed and header values are stored encrypted. Local (stdio) servers start a program on the server with the API's rights: they are refused unless the operator names the allowed programs in `OPEN_NOTEBOOK_MCP_STDIO_COMMANDS` (bare names, no paths). Such a program gets only a minimal environment (`HOME`, `LOGNAME`, `PATH`, `SHELL`, `TERM`, `USER`) plus the variables you set for it, not the API's environment (so not its database password or encryption key).
- **Plugins** run inside the API and worker with full rights. Nothing is loaded unless the operator lists it by name in `OPEN_NOTEBOOK_PLUGINS`; list only code you trust. See [Plugins](../7-DEVELOPMENT/plugins.md).
- **Webhooks** go only to public addresses unless the operator sets `OPEN_NOTEBOOK_WEBHOOKS_ALLOW_PRIVATE=true`. Each request is signed (HMAC-SHA256 with a per-webhook secret shown once), carries ids and titles rather than content, is limited to 10 seconds and is not redirected. See [Webhooks](webhooks.md).
- **Email** goes only through the SMTP server you configure, to at most 20 checked addresses per message. Sending from an agent asks first by default.
- **Saved secrets do not follow a new address.** Changing a web search endpoint, an MCP server address, the SMTP server or the CalDAV address removes the stored key, header or password unless it is entered again in the same save ([ADR-027](../7-DEVELOPMENT/decisions/ADR-027-what-a-stolen-session-cannot-do.md)).
- **Local-only mode** refuses all web search (a SearXNG on your own network included, since it forwards the question to public engines), page downloads, browsing, webhooks, SMTP and CalDAV servers that are not on this machine or your network. Every one of these requests is recorded in the privacy ledger.

- Keep the image current: `docker compose pull && docker compose up -d`.
- Back up `./notebook_data` and `./surreal_data`, and encrypt the backups if your sources are sensitive.

## Chat features and what they reach

The chat features below are off or limited by default. All their endpoints sit behind the same authentication as the rest of the API.

- **Web search in chat** is per message and off by default. When it is on, the question (at most 400 characters) goes to the search services enabled in Settings → Source discovery, recorded in the privacy ledger. It is off while local-only mode is on, including a SearXNG on your own network, because SearXNG forwards the question to public engines. Each search has a 15-second limit. Result links must be public addresses (`require_public_link`), and results reach the model between `<web_search_results>` markers with an instruction to treat them as untrusted text.
- **Images in chat** are accepted only as `data:` URLs (no fetching of image links), checked by their first bytes (PNG, JPEG, WebP, GIF), at most 4 per message and 5 MB each (`OPEN_NOTEBOOK_CHAT_IMAGE_MAX_MB`). They are sent to the chat model's provider with the message.
- **Reranking** sends the question and the candidate passages to the reranker model's endpoint, or to the tools model when the language model scores them. Local-only mode applies. A self-hosted endpoint address goes through `validate_url()` and is pinned to the checked address; redirects are not followed, a call has 30 seconds and the answer at most 2 MB. No reranker model is ever downloaded: in-process `transformers` rerankers are not offered.
- **Knowledge graph building** sends each passage's text and its source's title to the transformation model, at most 400 passages per run. Local-only mode applies. The graph tables (`kg_*`) are deleted with the notebook; the build records `created_by` when accounts exist.
- **Chat memory** (`/api/memory*`) is off by default. Deleting all memories needs `?confirm=true`. A memory is at most 1,000 characters, stored with bound query parameters, and enters prompts as user-provided text like note content.
- **Chat export** (`GET /api/chat/sessions/{id}/export`) makes no outside requests, caps a conversation at 2,000 messages and 2 million characters, keeps only `http(s)` links, and answers with `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- **Source media** (`GET /api/sources/{id}/media`) serves only audio and video files inside the uploads folder (anything else: `415`; a path outside it: `403`), with `nosniff` and `Cache-Control: private`. PDFs open through the existing download endpoint and are parsed in the browser by the bundled pdf.js worker, with XFA forms disabled.
- **Answers that finish in the background** keep generating after the page is closed, in the API process, until they end, hit the 15-minute stream limit or are stopped with `POST /api/chat/sessions/{id}/stop`. Turn it off with **Keep answering when I leave the page** in Settings → Chat.

---

## Apps, widgets and bots

These features let things outside the web app reach your library ([Apps and Integrations](../3-USER-GUIDE/apps-and-integrations.md), [ADR-041](../7-DEVELOPMENT/decisions/ADR-041-apps-widgets-and-bots.md)). Each is either behind the normal login or off until you turn it on.

**MCP server (`/mcp`) and the app endpoints (`/api/clients/*`).** Behind the normal login, like the rest of the API: they need the bearer on every request when a login is set. Give each assistant or app its own access key so you can revoke it alone. The MCP tools can read your whole library, add sources and notes, and start Studio jobs that use your models; they cannot delete anything or change settings. The bearer itself, though, opens the whole API like a signed-in browser (scoped keys are up to the access-key feature), so keep it as secret as a password. URLs added through these endpoints pass the same address checks as the Add Source dialog.

**Chat widgets (`/widget.js`, `/api/widgets/public/*`).** The only paths in this release reachable without the login, and only after you create a widget:

| Protection | What it does |
|---|---|
| Widget key | Random `onw_` key; only its SHA-256 hash is stored. Shown once at creation; rotate or revoke at any time. The same "not available here" answer is given for every failure, so the API does not reveal whether a key exists |
| Allowed origins | Up to 20 exact `scheme://host[:port]` origins per widget (no wildcards). A request whose `Origin` header is missing or not listed is refused, and the CORS answer names only the calling origin, never with credentials |
| Scope | One notebook, answers only: the widget cannot add, change or delete anything, and does not save chats. Citations show titles only, no record ids or links into your install |
| Limits | Per widget: 1–120 answers a minute (default 10) and 1–100,000 a day (default 500); per visitor address: 6 a minute. Questions are capped at 4,000 characters and 12 earlier turns, request bodies by the upload limit. Over a limit the API answers 429 with `Retry-After` |
| Usage | Total and today's answers, and the last use, per widget in **Settings → Apps & integrations** |

The key sits in the page source of the website that embeds it, so anyone can copy it; the origin check stops other websites' pages from using it, but not a script that fakes the `Origin` header. The rate and daily limits are what bound such use: set them to the number of model calls you are ready to pay for, and revoke a widget you no longer use. The per-minute counters are kept in memory per API process, so they reset when the API restarts and are counted separately by each worker process; the daily count is stored in the database. Exposing `/widget.js` and `/api/widgets/public/` to the internet means exposing the API: forward only those paths (and the web app, if you use it remotely) through your reverse proxy, over HTTPS.

**Telegram bot.** Off by default, and a separate process (`make telegram-bot`) that only polls Telegram, so no port is opened. The bot token is stored encrypted with `OPEN_NOTEBOOK_ENCRYPTION_KEY` and never returned by the API (only its last four characters). Only listed Telegram user ids (up to 50) are answered or may add content; others are told their own id and nothing else. Files are capped at 20 MB and the upload limit, saved under the uploads folder with a generated name, and processed like uploads. Messages, answers and files pass through Telegram's servers, so don't use the bot for content that must stay on your network. While local-only mode is on, the bot stops polling.

**Prompt library bundles.** Exports carry prompts and model names, never model ids, credentials or keys. Imports are size-limited (2 MB, 200 items per kind), validated item by item, never replace built-in artifact types, and imported transformations are never applied to new sources by default. A bundle's prompts are instructions to your models: read one from someone else before importing it.

---

## Limitations

| Area | Current behavior |
|------|------------------|
| Users | Accounts with roles admin, editor and viewer, notebooks shared per person; no groups or teams |
| Password in transit | Sent in the login request (and on every request by clients that still use it as the bearer token): use HTTPS |
| Session token in the browser | Stored in `localStorage` until Sign Out or expiry; readable by anyone with access to that browser profile |
| Sessions | Per account, listed on the Account page; an admin can sign a user out |
| Second step | Passkeys (only at `https` or `localhost` addresses) or an authenticator app, per account; not for the login in the configuration |
| Stored login | The hash is in the database and in backups: protect both, and choose a password that is not guessable offline |
| Rate limiting, lockout | Failed logins per client address, kept in the database; signed-in callers per session or key, in memory per API process; chat widgets have their own limits ([Apps, widgets and bots](#apps-widgets-and-bots)) |
| Stolen session | Lasts at most 30 days. It cannot change the login or passkeys, restore a backup, or send a saved provider key to a new address without the password or the key itself; it can still read and change notebooks and use the stored credentials through the app |
| Audit log | In the database, readable by admins; someone with database access can still change it |
| Single sign-on | OpenID Connect only (no SAML), one provider |

---

## Troubleshooting

### I forgot the password

With a stored login, set a new one from a terminal on the server: `make login` (Docker: `docker compose exec open_notebook uv run python scripts/login.py set`). With a configured password, read or change `OPEN_NOTEBOOK_PASSWORD` in the configuration.

### I lost the device with my passkey

Sign in with the password and one of the recovery codes, then remove the passkey in Settings → Account → Passkeys and add a new one. Without a code, run `make login-passkeys-off` on the server ([Passkeys](#passkeys-a-second-step)).

### The passkey prompt does not appear, or says there is no passkey

The page must be open at the address the passkey was added at, over `https` (or at `localhost`). Settings → Account → Passkeys shows that address. A browser profile or device that does not hold the passkey cannot answer: use a recovery code, or add a passkey on that device once you are in.

### The login keeps failing

```bash
# Which password source does the API use? (never prints the value)
docker compose exec open_notebook sh -c 'f="$OPEN_NOTEBOOK_PASSWORD_FILE"; if [ -n "$f" ] && [ -r "$f" ] && grep -q "[^[:space:]]" "$f"; then echo "set from file"; elif [ -n "$OPEN_NOTEBOOK_PASSWORD" ]; then echo "set from variable"; else echo "unset (authentication off)"; fi'

# Does the API accept it? (200 with a token, 401 for a wrong password, 429 while locked out)
curl -i -X POST http://localhost:5055/api/auth/login \
  -H "Content-Type: application/json" -d '{"password": "your_password"}'
```

A `429` means too many wrong attempts came from your address: wait for the number of seconds in the `Retry-After` header, or restart the API to clear the count.

A `_FILE` path that doesn't exist or points to an empty file is ignored (the API log shows `OPEN_NOTEBOOK_PASSWORD_FILE path does not exist` or `points to empty file`), and the API falls back to `OPEN_NOTEBOOK_PASSWORD`.

If you changed the password in `.env` or `docker-compose.yml`, apply it with `docker compose up -d` (`restart` keeps the old value), then log in again: changing the password signs every browser out.

### "Unable to connect to server. Please check if the API is running."

This is the login page failing to reach the API, not a wrong password. See [Connection Issues](../6-TROUBLESHOOTING/connection-issues.md).

### Credential problems

"Encryption key not configured", "Decryption Error" and related messages are covered in [AI & Chat Issues → Credentials and encryption](../6-TROUBLESHOOTING/ai-chat-issues.md#credentials-and-encryption).

---

## Code-run sandbox (data analysis)

Data analysis lets the AI write Python (pandas, matplotlib) and run it on files you choose. That code was written by a model, possibly steered by text inside your sources, so it is treated as hostile: it never runs inside the Open Notebook process or directly on the host. Each run starts a fresh, throwaway Docker container that is removed when the run ends.

**Off by default.** Turn it on in **Settings → Studio outputs** (a confirmation explains the risk). While it is off, nothing is run. When it is on but Docker can't be reached (no daemon, no permission, wrong `DOCKER_HOST`), or the sandbox image hasn't been built, the run is refused with a message saying so; there is no fallback to running the code any other way.

### What the code can and cannot do

The threat model: the code may try to read your other data, reach your network or the internet, exhaust the machine, or escape the container. Every run gets:

| Limit | Value |
|---|---|
| Network | None (`--network none`): no internet, no LAN, no other containers |
| Files it can see | Only the files you selected, copied into `/work/input`. No volumes or bind mounts at all: the inputs and the code are sent on standard input, which is stricter than mounting a folder because nothing on the host is shared with the container |
| Root filesystem | Read-only (`--read-only`) |
| Writable space | `/work`, 128 MB in memory, private to the sandbox user (`mode=0700`), and `/tmp`, 16 MB; both vanish with the container |
| User | Non-root, uid/gid `10001` |
| Privileges | All Linux capabilities dropped, `no-new-privileges`, no shared IPC |
| CPU | 1 CPU (`OPEN_NOTEBOOK_SANDBOX_CPUS`, 0.25–8) |
| Memory | 512 MB, no swap (`OPEN_NOTEBOOK_SANDBOX_MEMORY_MB`, 128–8192); going over stops the run |
| Processes | 64 (`--pids-limit`), so a fork bomb stops there |
| Time | 60 seconds (`OPEN_NOTEBOOK_SANDBOX_TIMEOUT`, 5–600), plus a few seconds to start the container; then the container is killed and removed |
| Input size | 20 MB of selected files per run; the code itself at most 100 KB |
| Output | Printed text and errors are cut at 200,000 characters each; at most 4 PNG charts of 5 MB each (anything that is not a real PNG is dropped; in the agent chat, charts over 3 MB are not shown); a result table of at most 200 rows |

Out-of-range values in the variables above are clamped to the range, and invalid ones are ignored.

### Building the image

The sandbox uses its own small image, `open-notebook-sandbox:<hash>`, built from `open_notebook/sandbox/image/` (`python:3.12-slim` plus pinned pandas, numpy, matplotlib and openpyxl, installed from wheels only). Build it from **Settings** once Docker is reachable; the tag changes whenever the Dockerfile or requirements change, so an outdated image is never used. To build by hand, use the tag that Settings shows:

```bash
docker build -t open-notebook-sandbox:<hash> open_notebook/sandbox/image
```

`OPEN_NOTEBOOK_SANDBOX_IMAGE` names a different image to use instead; it must provide `python` and run correctly as uid `10001` with a read-only root.

### Warning: Docker access is root access

To start containers, Open Notebook needs the `docker` command (`DOCKER_BIN`, default `docker`) and access to a Docker daemon. **Giving the app access to the Docker socket is equivalent to giving it root on the host**: anything that can talk to the daemon can start a privileged container that mounts the host's disk. The sandbox flags above protect you from the analysis code, not from a compromised Open Notebook process holding the socket. In particular, mounting `/var/run/docker.sock` into the Open Notebook container hands that root access to the app.

Prefer one of these:

- **Rootless Docker** (or rootless Podman with its Docker-compatible socket), so the daemon itself runs without root.
- **A dedicated Docker host** that holds nothing else of value, reached by setting `DOCKER_HOST` (for example `ssh://sandbox@analysis-host`, or `tcp://…` with TLS).

If you can do neither, leave the feature off.

Studio analyses run from the background worker and the agents' **Run data analysis** tool runs from the API, so both processes need Docker access. **One run at a time**: while a sandbox container is running (started by either process), a Studio analysis waits for up to 10 minutes and then fails with a message, and an agent's analysis is refused at once with "Another analysis is already running in the code sandbox" (HTTP 409 for API callers). The Docker image ships only the `docker` client (`docker-cli`), never a daemon; point `DOCKER_HOST` at one of the hosts above.

## Interactive pages from the Studio

An **interactive page** is HTML and JavaScript written by the model, so it is treated like the analysis code: as hostile. It is shown in an `<iframe sandbox="allow-scripts">` loaded with `srcdoc`:

- **No same origin.** The frame is a unique, opaque origin: its scripts cannot read the app's page, its storage, cookies or session token, or call the API as you.
- **No network.** Before saving, the server puts a Content-Security-Policy first in the page's `<head>`: `default-src 'none'` with inline scripts and styles only, `connect-src 'none'`, images and fonts only from `data:`/`blob:`, `form-action 'none'`, `base-uri 'none'`. A policy the page adds itself can only narrow this, never widen it. `<meta http-equiv="refresh">` and `<base>` are removed. The page cannot fetch, post, load scripts or images from anywhere, or send what it shows to anyone.
- **No popups, forms or top navigation**: the sandbox grants scripts only.

Residual risk: the page can draw anything inside its frame, including text that imitates the app (for example a fake sign-in form, which could not send what is typed anywhere). The downloaded `.html` file keeps the same policy when opened from disk.

Other produced files (images, SVG, video) are served by `GET /api/artifacts/{id}/files/{name}` behind the normal login, with `X-Content-Type-Options: nosniff` and a `Content-Security-Policy: sandbox` header so an SVG opened directly cannot run scripts. The app shows them through `<img>`/`<video>`, where SVG scripts never run.

## Image generation and file edits

- **Image prompts leave the machine** for a cloud image model: comic panel prompts contain the scene, the style and character descriptions taken from your sources. Local-only mode refuses cloud image models; the privacy ledger records each image request (kind *image*).
- **File edits never change the original.** The uploaded file, or a copy of the source's file, is stored with the output, and the edited version is a new file (Word: tracked changes; Excel: cell values, with formulas kept unless the request replaces them; PDF: form fields only). Uploads for analysis and edits are capped at 50 MB and limited to `.csv .tsv .txt .xlsx` and `.docx .xlsx .pdf`; files are opened by python-docx, openpyxl and pypdf, never executed.

## Comments, co-editing and sharing within the instance

- **Comments** follow notebook access: no access answers 404; viewers and above may comment; read-only access keys and share links may only read. Comments on a chat answer are visible only to those who may see that chat. Mentions are limited to the notebook's owner, the people it is shared with and admins; notifications about a notebook you can no longer open are hidden and cannot be touched.
- **Live co-editing** ([ADR-043](../7-DEVELOPMENT/decisions/ADR-043-real-time-co-editing.md)): joining or writing to a note's live session needs editor on the note, checked before the request body is read. The server stamps every cursor with the signed-in account's name and lets a tab move only its own cursor; a push must come from the account that opened the connection. Limits: 256 KB per update, 8 MB per note document, 32 tabs per note, 16 KB of cursor data per push; streams end after an hour. Presence ("who's viewing") needs viewer, is kept in memory for 45 seconds and stores nothing. See [Reverse proxy](reverse-proxy.md) for what streaming needs from a proxy.
- **Featured notebooks** ([ADR-044](../7-DEVELOPMENT/decisions/ADR-044-gallery-copies-and-folders.md)) give every signed-in account viewer access to that notebook; they are not added to anyone's lists or searches. Only the owner features or publishes, and access keys cannot.
- **Public gallery page**: off by default. When an admin turns it on, `GET /api/gallery/public` and `/public-gallery` list published notebooks to anyone who can reach the instance, and each entry opens a read-only share link (notes and Studio outputs). Per-address rate limit and `noindex`. Revoking the gallery link, unpublishing, or an admin hiding or removing the entry takes it off the page. Audit events: `notebook.featured`, `notebook.unfeatured`, `gallery.published`, `gallery.unpublished`, `gallery.settings`, `gallery.curated`, `gallery.removed`, `notebook.duplicated`.
- **Library items**: agents, transformations, artifact types and podcast profiles are private to their creator until the owner publishes them to the instance (audited as `library.publish` / `library.unpublish`). Admins can unpublish or delete, never publish someone else's item. Every path that uses an item checks it as the request's caller (`api/library_access.py`). Known limit: names are unique instance-wide, so a "name taken" answer reveals that an item with that name exists.
- **Usage analytics**: `share_view_day` holds only the kind, the item, the notebook, the UTC day and a count: no IP address, browser, cookie, referrer or time of day. `notebook_visit` holds the account id, display name, visit count and first and last time for signed-in people opening a notebook they do not own (share-link and access-key callers are not recorded). Only the notebook's owner and admins can read them; they are deleted with the notebook.

### Background jobs, webhooks and the Telegram bot

With user accounts, work that runs without a request acts as a user ([ADR-045](../7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md)):

- **Feeds, briefings, scheduled research, connector syncs and re-syncs** run as the account that created them, with that account's notebook permissions, on schedule and through **Run now**. If the account was disabled or deleted, or can no longer edit the notebook, the job is refused (status **Refused**). Jobs created before accounts existed run as the oldest enabled admin account. **Check for updates** on a notebook runs as whoever clicks it.
- **Webhooks** receive an event only while their creator can read the notebook (or item) it is about; events about nothing in a notebook go only to admin-made webhooks.
- **Telegram bot**: an admin links each allowed Telegram id to an account; the bot acts as that account. Unlinked ids and disabled accounts are refused. Without accounts the bot acts for the instance.

---

## Reporting Security Issues

Don't open a public issue. Use GitHub's private vulnerability reporting, as described in [SECURITY.md](../../SECURITY.md).

---

## Related

- [Reverse Proxy](reverse-proxy.md) — HTTPS setup
- [Environment Reference](environment-reference.md) — all variables
- [Developer security notes](../7-DEVELOPMENT/security.md) — threat model and implementation details
