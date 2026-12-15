# Feeds and Briefings

A feed adds new sources to a notebook on its own. A briefing is a note that summarizes what was added since the last briefing. Both are set up per notebook: open the notebook, choose **Add Source → Feeds & briefings**.

Feeds and briefings run from the background worker. If the worker is not running, nothing is fetched (the same is true for source processing and podcasts).

---

## Feeds

Choose **Add feed**, pick a type, and give it a name.

| Type | Watches | Needs |
|------|---------|-------|
| RSS or Atom feed | New entries of a website's feed | The feed URL |
| Folder on the server | New files in a folder on the machine that runs Open Notebook | `OPEN_NOTEBOOK_WATCH_DIRS` set by the operator |
| Zotero library | New items of a Zotero user or group library, or of one collection | A Zotero API key |

For each feed you choose how often it is checked (from every 15 minutes to once a day) and how many new items one check may add (1 to 50, default 10). A new item becomes a source in the notebook and is processed like any source you add by hand, including your default transformations.

Each feed shows its state, when it last ran, how many sources it has added and when it runs next. Use the buttons on a feed to **run it now**, **pause** or **resume** it, or **delete** it. Deleting a feed keeps the sources it already added. When a check fails, the feed shows the error and tries again at the next interval.

An item is added once. If you delete a source that a feed added, the feed does not add it again.

### RSS or Atom feed

Enter the address of the feed itself (often ending in `.xml`, `/feed` or `/rss`), not of the website. The first check adds only the newest items, up to the limit you set; older entries are skipped. Each entry's link is added as a URL source, so the article is extracted by your [content processing engine](content-processing-engines.md).

Whoever writes a feed chooses its links, so a link must point at the public internet: an entry linking to `localhost`, `192.168.x.x` or a name that resolves to an address on your network is skipped, once, with a note on the feed. Links on the feed's own host are the exception, so a feed served from your own network (a local wiki, a NAS) can still add its own pages. A feed download stops at 5 MB.

### Folder on the server

Folder watching is off until the operator lists the folders that may be watched:

```bash
OPEN_NOTEBOOK_WATCH_DIRS=/data/inbox,/data/papers
```

In Docker, mount the folder into the container first and list the path inside the container. A feed can then watch one of these folders or any folder below it. Paths outside them are refused.

- Files with these extensions are added: `.pdf`, `.txt`, `.md`, `.markdown`, `.html`, `.htm`, `.docx`, `.pptx`, `.xlsx`, `.epub`. Audio and video files are skipped.
- Subfolders are included. Hidden files, symbolic links and files larger than the upload limit are skipped.
- Files are copied into Open Notebook; the originals are never changed or deleted.
- A file is added once, by its path. Editing a file does not add it again.

### Zotero library

1. Create an API key at [zotero.org/settings/keys](https://www.zotero.org/settings/keys). Read-only access to the library is enough. The same page shows your user ID. A group's ID is the number in its web address.
2. In **Add feed**, choose **Zotero library**, pick **My library** or **Group library**, and enter the library ID and the key. To watch one collection, also enter its collection key (the code at the end of the collection's web address).

For each new item, Open Notebook adds the item's stored PDF when it has one, otherwise the item's URL, otherwise its DOI link. Items with none of these are skipped. The API key is stored encrypted and is never shown again.

---

## Briefings

Open the **Briefing** tab of the same dialog.

| Setting | Meaning |
|---------|---------|
| Write a briefing on a schedule | Turns the schedule on or off |
| How often, Day, Time, Timezone | Daily or weekly, at a time in the timezone you name (for example `Europe/Paris`) |
| Skip the briefing when nothing new was added | No note is written for a period without new sources. On by default |
| Also make a short podcast episode | Turns the briefing into a 3 to 5 minute episode with the `daily_briefing` episode profile |

A briefing covers the sources added to the notebook since the previous briefing (up to 25 of them). It is saved as a note in the notebook. **Run now** writes one immediately, whether the schedule is on or not; while the notebook has no briefing yet, it covers the sources the notebook already holds, so you can try it on a notebook you have been filling for a while. A schedule starts from the moment you set it up and does not reach back.

Briefings need a Chat Model. The podcast option also needs the models of the `daily_briefing` episode profile; edit that profile in **Podcasts → Templates**. The episode appears in the notebook's [podcast feed](podcast-feed.md), so a podcast app subscribed to it receives each briefing.

If Open Notebook was stopped at the scheduled time, the briefing runs once when it starts again, not once for every time it missed.

---

## Settings for operators

| Variable | Default | Meaning |
|----------|---------|---------|
| `OPEN_NOTEBOOK_WATCH_DIRS` | none | Folders that folder feeds may read, separated by commas. Unset means folder feeds are off |
| `OPEN_NOTEBOOK_SCHEDULER` | `worker` | Where the scheduler runs: `worker` (the background worker), `api` (the API process) or `off` |
| `OPEN_NOTEBOOK_SCHEDULER_INTERVAL` | `30` | Seconds between checks for due feeds and briefings (minimum 5) |

**Who a feed or briefing runs as.** With user accounts, a feed or briefing runs as the person who set it up, with that person's notebook permissions, whether it runs on schedule or through **Run now** (Run now itself needs edit rights on the notebook). If that person can no longer edit the notebook, or their account was disabled or deleted, the run stops before doing anything and the status says **Refused**; an editor of the notebook can delete it and set it up again. Feeds and briefings made before accounts existed run as the oldest admin account. See [ADR-045](../7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md).

With `OPEN_NOTEBOOK_SCHEDULER=off`, feeds and briefings only run when you choose **Run now**. It is safe to run several workers: a due feed or briefing is claimed by one of them. See [ADR-023](../7-DEVELOPMENT/decisions/ADR-023-scheduler-loop-in-the-worker.md) for how it works.

---

## Troubleshooting

| Problem | Cause and fix |
|---------|---------------|
| A feed never runs | The worker is not running, or the scheduler is off. The dialog says so when it is off |
| "Folder watching is off" | `OPEN_NOTEBOOK_WATCH_DIRS` is not set, or the folders it lists do not exist where Open Notebook runs |
| A Zotero feed reports an access error | The key was revoked or cannot read that library. Create a new key and add the feed again |
| "Skipped …: … is on this machine or a private network" | The entry links to an address on your network and the feed is somewhere else. This is deliberate (see [RSS or Atom feed](#rss-or-atom-feed)). Add the page by hand if you want it |
| Added sources stay in "failed" | The source was added but could not be processed. Open it to see why; see [Adding Sources](adding-sources.md) |
| A feed or briefing says **Refused** | The person who set it up can no longer edit this notebook, or their account was disabled or deleted. Set it up again as someone who can |
| The briefing was skipped | Nothing was added since the last one. Turn off "Skip the briefing when nothing new was added" to get a note anyway |
