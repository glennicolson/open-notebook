# Accounts, Sharing and Access Keys

Open Notebook can be used by several people, each with their own account, and by AI agents through access keys. Security details and settings are in [Security](../5-CONFIGURATION/security.md#accounts-and-roles).

## Your account

**Settings → Account** has everything about you:

- **Profile**: your display name and e-mail address (used to match you when signing in with your organisation's login).
- **Password**: change it with the current one. Every other device is signed out.
- **Passkeys** and **Authenticator app**: a second step after the password. Either one gives you ten recovery codes, shown once; keep them somewhere safe.
- **Sessions**: the devices signed in as you. Sign one out, or all of them.
- **Access keys**: see below.

## People (admins)

**Settings → Users** lists the accounts. *Add a person* creates an account and shows a setup link with a one-time code: send it to them, and they choose their own password. Roles:

- **Admin**: everything, including settings, models, credentials and backups.
- **Editor**: creates notebooks and works in those shared with them.
- **Viewer**: reads and chats with the notebooks shared with them.

From the same page an admin can change a role, disable an account, reset a password (a new setup code), sign a person out, or delete them and give their notebooks to someone else. The **Audit log** tab shows who signed in and changed what; **Single sign-on** connects an OpenID Connect provider.

## Sharing a notebook

In a notebook, **Share** shows who has access. The owner (and admins) can add people as **viewer** or **editor**, remove them, or give the notebook to someone else. A notebook nobody shared is private to its owner (and visible to admins). Your chat sessions are yours alone, even in a shared notebook.

### Read-only links

Under **Share → Links**, an editor can make a link that anyone can open **without an account**: it shows the notebook's notes, source titles and web links, and finished Studio artifacts, read only. A Studio artifact has its own **Share link** for just that artifact. Links can expire and can be revoked at any time. Anyone who has a link can pass it on, so revoke links you no longer need.

## Access keys for agents and scripts

An access key (`onk_…`) lets a program use Open Notebook as you, without your password. Make one under **Settings → Account → Access keys**:

1. Give it a name (for example "Claude Desktop").
2. Choose what it may do: **read**, **write** (add sources and notes, chat), **admin**. It never gets more than your role.
3. Optionally limit it to some notebooks and give it an expiry.
4. Copy the key: it is shown only once.

Use it as the bearer token (`Authorization: Bearer onk_…`), or put it in `OPEN_NOTEBOOK_PASSWORD` for the [MCP server](../5-CONFIGURATION/mcp-integration.md). The list shows when each key was last used; **Revoke** stops it immediately. Keys cannot manage accounts, keys or credentials, or touch backups.
