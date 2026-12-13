# Subscribe in a Podcast App

Open Notebook can publish your generated episodes as a private podcast feed. Add the feed link to a podcast app and new episodes appear there on their own.

---

## Get a feed link

1. Open **Podcasts** and choose **Subscribe in a podcast app**.
2. Choose which episodes the feed carries:
   - **All episodes**: every episode you generate.
   - **A notebook**: only episodes generated from that notebook. An episode belongs to a notebook when all of its content was picked from that one notebook, or when it was made by that notebook's [briefing](feeds-and-briefings.md#briefings).
3. Choose **Create link**, then **Copy**.
4. In your podcast app, choose "Add a show by URL" (the wording differs between apps) and paste the link.

> **Copy the link when it is shown.** Open Notebook stores only a fingerprint of the link, so it cannot show it again. If you lose it, choose **Replace link** to get a new one.

Each feed has one link. You can have one feed for all episodes and one per notebook.

---

## Who can listen

**Anyone who has the link can read the feed and download its episodes.** The link works without your Open Notebook password, because podcast apps cannot sign in. Treat it like a password:

- Share it only with people who should hear the episodes.
- **Replace link** makes a new link and stops the old one at once. Every app that used the old link needs the new one.
- **Turn off feed** stops the link at once. Episodes stay in Open Notebook.

The link gives access to that feed's episodes and nothing else: not your notebooks, sources, notes or settings. The dialog shows when a podcast app last fetched the feed.

---

## The podcast app must reach your server

A podcast app downloads the feed from the address in the link.

- An app on the same computer or the same network can use the address you see in your browser.
- A phone outside your network, and apps that fetch feeds from their own servers (Apple Podcasts and Spotify do), need a public address. Put Open Notebook behind a reverse proxy with HTTPS and set `OPEN_NOTEBOOK_PUBLIC_URL` to that address, for example `https://notebook.example.com`. Feed links then start with it. See [Reverse Proxy](../5-CONFIGURATION/reverse-proxy.md).

The links live under `/feeds/`, outside `/api/`. The bundled frontend forwards `/feeds/*` to the API the same way it forwards `/api/*`. If your reverse proxy routes `/api/` straight to port 5055, route `/feeds/` there too.

---

## What the feed contains

- Completed episodes with audio, newest first, up to 200.
- Title, description, publication date, duration and file size for each episode.
- Audio supports seeking and resuming (HTTP range requests).

Episodes that failed or are still generating are left out.

---

## Troubleshooting

| Problem | Cause and fix |
|---------|---------------|
| The app says the feed is invalid or cannot be found | The link was replaced or turned off, or it was copied incompletely. Create a new link |
| The link starts with `localhost` or an internal name | Set `OPEN_NOTEBOOK_PUBLIC_URL` to the address the app should use, restart, and replace the link |
| The feed loads in the browser but not in the app | The app (or its servers) cannot reach your server. It needs a public HTTPS address |
| An episode is missing from a notebook's feed | It was generated from more than one notebook, or before notebook feeds existed. It is in the **All episodes** feed |
