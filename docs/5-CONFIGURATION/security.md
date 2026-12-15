# Security Configuration

Password protection, credential encryption and production hardening.

Open Notebook's built-in protection is basic: one shared password, no user accounts, CORS open to every origin by default. Treat it as a lock on the door, not as enterprise security. For anything reachable from the internet, put it behind HTTPS and a firewall (see [Production hardening](#production-hardening)).

With the shipped compose file, put `OPEN_NOTEBOOK_ENCRYPTION_KEY` and `OPEN_NOTEBOOK_PASSWORD` in a `.env` file next to `docker-compose.yml`. That file also reads `SURREAL_USER` and `SURREAL_PASSWORD`. Everything else goes in the `open_notebook` service's `environment:` block. Editing the compose file is a valid alternative for the key and password. Apply changes with `docker compose up -d`. From source, put them in `.env`. Full list: [Environment Reference](environment-reference.md#security-and-access).

---

## API Key Encryption

AI provider keys saved in **Manage → Models** are encrypted before they are stored in SurrealDB, using Fernet (AES-128-CBC with HMAC-SHA256). The Fernet key is derived from `OPEN_NOTEBOOK_ENCRYPTION_KEY` with PBKDF2-HMAC-SHA256 (600,000 iterations).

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

- **The key has no default.** Without it you can't save credentials: **Manage → Models** shows "Encryption key not configured" and the API logs `OPEN_NOTEBOOK_ENCRYPTION_KEY not set. API key encryption will fail until this is configured.`
- **Use a generated value.** Any string is accepted, but PBKDF2 only slows down guessing; it can't save a short, common or published passphrase.
- **Replace the placeholder.** The shipped `docker-compose.yml` falls back to `change-me-to-a-secret-string` when no key is set. That value is public, so while it is in use the API **refuses to save provider credentials** (create, edit and the environment-variable migration answer `422` with instructions, shown in the UI), logs a warning at startup, and **Manage → Models** shows a banner. Credentials saved under the placeholder by an older version can still be read and used; after you set a private key they show **Decryption Error** and must be re-created.
- **Don't change it once credentials are saved.** Keys encrypted with the old value can't be decrypted with the new one. Each affected credential shows **Decryption Error** in Manage → Models; delete and re-create it. There is no key-rotation command.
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
| **Stored login** (recommended) | In the database, as a salted scrypt hash. The password itself is stored nowhere and cannot be read back | In the app (Settings → Login) or with a terminal command |
| **Configured password** | In plain text, in `.env`, `docker-compose.yml` or a Docker secret | `OPEN_NOTEBOOK_PASSWORD`, optionally with `OPEN_NOTEBOOK_USERNAME` |

With neither, authentication is off: anyone who can reach ports 8502 or 5055 can use the app and its stored provider keys. Set a login for any deployment reachable from something other than your own machine: a cloud host, a shared LAN, a reverse proxy on the internet. The API logs a warning at startup while there is none.

If both exist, the configured password is the one in force and the stored login is ignored (the API log says so). To move from a configured password to a stored login, remove `OPEN_NOTEBOOK_PASSWORD` and `OPEN_NOTEBOOK_USERNAME` from the configuration, restart, and create the login as below.

### The stored login

**Create it in the app.** Open Settings → Login, choose a username and a password of at least 10 characters, and enter the **setup code**. The setup code is a one-time code the API writes to `login-setup-code` in its data folder when it starts without a login. The page shows the file's path, never the code:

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

**Change it** in Settings → Login: enter the current password, then a new username, a new password, or both. Saving signs out every other device.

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

**Adding one.** Open Settings → Passkeys **at the address you use every day**, enter the current password, give the passkey a name and choose *Add a passkey*. The browser asks for your fingerprint, face or key.

- With the first passkey the app shows **ten recovery codes, once**. Save them somewhere other than the device that holds the passkey (a password manager, a printout). Each code signs in one time, after the password, when no passkey is at hand.
- Adding the first passkey signs every other device out. Add a second passkey on another device if you can: it is the comfortable spare.

**Where passkeys work.** Browsers offer them only on `https://` pages and on `http://localhost`. A passkey also belongs to the address it was added at: one added at `https://notebook.example.com` does not work at `http://localhost:8502` or at another name for the same server. Settings shows the address next to each passkey. At any other address the sign-in page says where the passkeys work and takes a recovery code instead. If you open the app as `http://192.168.x.x:8502`, put it behind HTTPS first ([reverse proxy](reverse-proxy.md)).

**Signing in.** Username and password as before; then the browser asks for the passkey by itself. *Use a recovery code instead* is under the button.

**Removing one.** Settings → Passkeys → *Remove*, with the current password. Every device is signed out, because a lost device is the usual reason. Removing the last passkey switches the second step off and deletes the recovery codes.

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

A password in the configuration (`OPEN_NOTEBOOK_PASSWORD`) is still one admin without an account row; it takes precedence, and with it nobody else can sign in. Remove it to use accounts.

### Access keys

An **access key** lets a script or an AI agent (the [MCP server](mcp-integration.md)) use the API as you, without your password. Make one on the Account page under *Access keys*: a name, what it may do, optionally which notebooks and when it expires, and your current password. The key (`onk_…`) is shown **once**; the server keeps only a hash.

```bash
curl -H "Authorization: Bearer onk_..." http://localhost:5055/api/notebooks
```

- **Scopes**: `read`, `write`, `admin`, never more than your role allows. If your role is lowered or your account disabled, your keys follow at once.
- A key limited to notebooks sees only those (and nothing outside notebooks that would show others).
- A key can never manage accounts, keys, passkeys, sessions or single sign-on, read or change credentials, make or restore backups, or share. Those need you, signed in.
- The Account page shows when each key was last used. *Revoke* ends it at once. Admins see every key in Settings → Users.

### Read-only share links

Editors can make a **read-only link** to a notebook, to one Studio artifact, or to a snapshot of a chat (*Share* → *Links*, or *Share link* on an artifact). Anyone with the link can read what it shows without signing in: notes, source titles and their web links, finished Studio artifacts, or the chat messages. It never shows source text or files, other notebooks, settings or credentials.

- Links are off until someone makes one. Each can expire, and *Revoke* stops it at once. The link is shown once; the server keeps a hash.
- The page tells search engines not to index it, is not cached, and sends no referrer.
- Requests to links are limited per address: `OPEN_NOTEBOOK_SHARE_RATE_LIMIT` per minute (default 60).
- Anyone who gets the link can read it and pass it on: share it like a password, and revoke it when it is no longer needed.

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
| Sign out everywhere | Settings → Login → **Sign out everywhere** (`POST /api/auth/sessions/revoke-all`) ends every session, this one included. Use it after losing a device |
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

- Keep the image current: `docker compose pull && docker compose up -d`.
- Back up `./notebook_data` and `./surreal_data`, and encrypt the backups if your sources are sensitive.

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
| Rate limiting, lockout | Failed logins per client address, kept in the database; signed-in callers per session or key, in memory per API process |
| Stolen session | Lasts at most 30 days. It cannot change the login or passkeys, restore a backup, or send a saved provider key to a new address without the password or the key itself; it can still read and change notebooks and use the stored credentials through the app |
| Audit log | In the database, readable by admins; someone with database access can still change it |
| Single sign-on | OpenID Connect only (no SAML), one provider |

---

## Troubleshooting

### I forgot the password

With a stored login, set a new one from a terminal on the server: `make login` (Docker: `docker compose exec open_notebook uv run python scripts/login.py set`). With a configured password, read or change `OPEN_NOTEBOOK_PASSWORD` in the configuration.

### I lost the device with my passkey

Sign in with the password and one of the recovery codes, then remove the passkey in Settings → Passkeys and add a new one. Without a code, run `make login-passkeys-off` on the server ([Passkeys](#passkeys-a-second-step)).

### The passkey prompt does not appear, or says there is no passkey

The page must be open at the address the passkey was added at, over `https` (or at `localhost`). Settings → Passkeys shows that address. A browser profile or device that does not hold the passkey cannot answer: use a recovery code, or add a passkey on that device once you are in.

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

## Reporting Security Issues

Don't open a public issue. Use GitHub's private vulnerability reporting, as described in [SECURITY.md](../../SECURITY.md).

---

## Related

- [Reverse Proxy](reverse-proxy.md) — HTTPS setup
- [Environment Reference](environment-reference.md) — all variables
- [Developer security notes](../7-DEVELOPMENT/security.md) — threat model and implementation details
