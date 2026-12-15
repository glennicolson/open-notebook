# Email and Calendar

Open Notebook can send email (agents' **Send email** tool, scheduled research delivery) through an SMTP server you choose, and create calendar events in a CalDAV calendar. Both are set up in **Settings → Email and calendar**. Passwords are stored encrypted with your other credentials and are never shown again; the page only says that one is saved.

---

## Email (SMTP)

| Field | Example |
|-------|---------|
| SMTP server | `smtp.example.com` (host name only) |
| Port | `587` with STARTTLS, `465` with SSL |
| Security | **STARTTLS** (default), **SSL**, or **None** (only for a server on your own network) |
| Email username, Email password | The account's login. Leave the username empty for a server that needs no login |
| Sender address, sender name | What recipients see in **From** |

Click **Send test email** to check the settings.

Changing the SMTP server removes the saved password unless you enter it again in the same save, so a saved password never goes to a new server.

### Gmail and Outlook

Open Notebook sends through SMTP rather than the Gmail or Microsoft Graph APIs, which need an OAuth app registration per installation:

- **Gmail / Google Workspace**: server `smtp.gmail.com`, port 587, STARTTLS, your address as user name and an [app password](https://support.google.com/accounts/answer/185833) (requires 2-step verification).
- **Outlook.com / Microsoft 365**: server `smtp.office365.com` (or `smtp-mail.outlook.com`), port 587, STARTTLS. Microsoft 365 tenants must allow SMTP AUTH for the mailbox; where they do not, use a relay service (Mailgun, SendGrid, Amazon SES, your provider's SMTP) instead.

### Limits

At most 20 recipients per message, a subject of 300 characters and a body of 200,000 characters. Addresses are checked and line breaks in addresses or subjects are refused, so no extra header can be smuggled in. In **local-only mode**, only an SMTP server on this machine or your network can be used.

---

## Calendar

Without any setup, the agent's **Calendar file (ICS)** tool gives you an `.ics` file to download and import into any calendar app. `POST /api/integrations/calendar/ics` does the same for scripts.

To create events directly, fill in **CalDAV**:

| Field | Example |
|-------|---------|
| Calendar address | The calendar *collection* URL, e.g. `https://cloud.example.com/remote.php/dav/calendars/alice/personal/` (Nextcloud) |
| Calendar username, Calendar password | The CalDAV login; use an app password where the service offers one (iCloud, Fastmail, Nextcloud) |

Events are created with an HTTP `PUT` of one `.ics` file into that collection, never overwriting an existing one. The calendar address may be on your own network. Changing it removes the saved password unless you enter it again.
