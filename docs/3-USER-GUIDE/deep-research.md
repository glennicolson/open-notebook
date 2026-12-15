# Deep Research and Scheduled Research

**Deep research** answers a question with a long, cited report. It plans searches, reads the pages it finds, takes notes, decides what is still missing, searches again, and finally writes a report that cites each source by number. The report is saved as a note in the notebook.

**Scheduled research** runs a saved question on a schedule (daily, weekly, every N minutes or a cron expression) and delivers the result to a notebook, and optionally as a podcast episode, an email or a webhook event.

Both need a **Chat Model**. Searching the web needs a [web search provider](web-search.md); searching your notebook's own sources works without one (vector search needs an **Embedding Model**, otherwise text search is used).

---

## Run deep research

1. Open **Research** in the sidebar and choose a notebook.
2. Type the question.
3. Adjust the settings if you want:

| Setting | Default | Meaning |
|---------|---------|---------|
| Breadth | 3 | Searches per round |
| Depth | 2 | Rounds. After each round the model reviews its notes and either stops or proposes follow-up searches |
| Time budget | 10 minutes | When it runs out, the report is written from what was found so far |
| Pages read at most | 12 | Across all rounds |
| Pages per search | 2 | How many new results of each search are read |
| Use the web / Use this notebook | both on | Where to search |
| Web search services | none ticked | Which of the services set up in **Settings → Web search** this run uses. With none ticked, all of them are used, in the order set there |
| Add most-cited pages as sources | 0 | After the report, add the N web pages it cites most as sources |

4. Click **Start**. The run continues in the background (the worker must be running); the page shows each step as it happens: the planned searches, each search, each page read, the review and the report.

**Cancel** stops the run at the next step; nothing is saved. A run that found nothing relevant ends with a message instead of an empty report.

### The report and its sources

The report starts with a short answer, develops it in sections and ends with a numbered **Sources** list. Each `[n]` in the text refers to that list. The report is saved as a note titled "Deep research: …".

Under the report, the pages that were read are listed with the notes taken on each. Tick the ones you want and click **Add selected as sources** to add them to the notebook (they are processed like any added URL). Only pages on the public internet can be added this way.

### What leaves your machine

- The question and your notebook's text go only to your chat model.
- The search words go to the web search service.
- Pages are downloaded from their sites. Only public addresses are fetched, the download is size-limited, and the page text is sent to your chat model for note-taking.

Every search, page and model call is listed in the [privacy ledger](../5-CONFIGURATION/privacy.md). In **local-only mode** the web parts are refused, a SearXNG on your own network included (it forwards each question to public search engines): a run that also uses the notebook goes on with the notebook alone and says so in its steps.

Text from web pages is handled as information only: the prompts tell the model to ignore instructions found in pages, and nothing a page says can make the research send, delete or change anything.

---

## Scheduled research

In **Research → Schedules**, click **New schedule**:

| Field | Meaning |
|-------|---------|
| Name, notebook, query | What to research and where the result goes |
| Mode | **Deep research** (a full run as above) or **Search** (one web search; the results not already in the notebook are listed in a note) |
| When | Daily or weekly at a time, every N minutes, or a cron expression such as `0 7 * * mon-fri`, in the timezone you choose. Runs are at least 5 minutes apart |
| Podcast | Also start a podcast episode from the result, with the episode profile you choose (default: the briefing profile) |
| Email to | Send the result to these addresses. Needs [email set up](../5-CONFIGURATION/email-and-calendar.md) |
| Add sources | In Search mode, add the first N new results as sources |

Every finished run sends a `research.finished` event to the [webhooks](../5-CONFIGURATION/webhooks.md) that subscribe to it.

**Run now** runs a schedule immediately, even when it is turned off. Each schedule shows its next run, the last result and the last error. When delivery partly fails (for example the email could not be sent), the note is still saved and the status says **partial**.

Cron syntax: five fields (minute, hour, day of month, month, day of week). `*`, numbers, ranges `1-5`, lists `1,15`, steps `*/15` and names `jan`-`dec`, `sun`-`sat` are supported; day of week 0 and 7 are Sunday. When both day of month and day of week are restricted, a day matching either runs, as in classic cron.

With user accounts, a schedule runs as the person who created it: it searches only the notebooks that person can read and writes into its notebook only while that person can still edit it; otherwise the run is **refused** and says why. **Run now** runs it the same way, as its creator. Schedules created before accounts existed run as the oldest admin account ([ADR-045](../7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md)).

Schedules run in the worker ([ADR-023](../7-DEVELOPMENT/decisions/ADR-023-scheduler-loop-in-the-worker.md)): without a running worker nothing runs on schedule.
