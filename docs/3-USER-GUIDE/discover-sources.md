# Discover Sources

Discover sources searches the web and academic catalogs for material on a topic and lets you pick what to add. **Nothing is added until you choose it.**

---

## Run a search

1. Open a notebook and choose **Add Source → Discover sources**.
2. Type a topic or a question.
3. Tick the services to search.
4. Choose **Search**. The search runs in the background; you can close the dialog and come back to it under **Previous searches**.
5. Tick the results you want and choose **Add selected**. Each one becomes a URL source and is processed like any source you add by hand.

Results that are already in the notebook are left out. A result you added is marked **Added** and cannot be added twice.

### Suggest search queries with AI

With this option, your Chat Model turns the question into a few search queries before searching. It is sent the question and the titles of the notebook's sources, nothing else. Without it, your text is searched as typed and no AI model is used.

### Write a research report afterwards

Tick this before **Add selected**. Once the added sources have been processed, Open Notebook answers your question from them and saves the answer as a note with references. This uses the same models as [Ask](search.md) (a Chat Model and an Embedding Model). The report waits up to 15 minutes for the sources; sources that failed to process are left out.

---

## The services

| Service | Finds | Setup |
|---------|-------|-------|
| arXiv | Preprints in physics, mathematics, computer science and more | None |
| OpenAlex | Scholarly works across all fields | None |
| Crossref | Published articles and books with a DOI | None |
| Semantic Scholar | Academic papers across all fields | None. Without an API key it often answers "rate limited"; try again later |
| SearXNG | The web, through a SearXNG instance you run | The instance's address in Settings |

More web search services (Brave, Tavily, Serper, Exa, Google Programmable Search, DuckDuckGo, Kagi, Jina, Firecrawl, Bing-compatible) can be set up in **Settings → Web search** and then appear here too; see [Web Search Providers](web-search.md).

**What leaves your machine:** only the search words, sent to the services you ticked. The content of your sources and notes is never sent to them. When a service fails or limits requests, the dialog says which one and shows the results of the others.

---

## Settings

**Settings → Source discovery** holds:

- **SearXNG address**: the address of your instance, for example `http://localhost:8888`. Leave it empty to turn SearXNG off.
- **Services offered by default**: the services that are ticked when the dialog opens.

### Run SearXNG

[SearXNG](https://docs.searxng.org/) is a self-hosted search engine that queries other search engines for you. Open Notebook needs its JSON output, which is off in a default installation.

[`examples/docker-compose-searxng.yml`](../../examples/docker-compose-searxng.yml) starts an instance with JSON enabled on `http://localhost:8888`:

```bash
cd examples
docker compose -f docker-compose-searxng.yml up -d
```

Change `secret_key` in `examples/searxng/settings.yml` before you start it. Then enter the address in **Settings → Source discovery**. If Open Notebook itself runs in Docker, use an address its container can reach, such as `http://searxng:8080` on a shared Docker network.

For an existing instance, add `json` to `search.formats` in its `settings.yml`:

```yaml
search:
  formats:
    - html
    - json
```

Without it, SearXNG answers `403 Forbidden` and the dialog reports that the JSON format is not enabled.

---

## Troubleshooting

| Problem | Cause and fix |
|---------|---------------|
| SearXNG shows "Needs setup in Settings" | No address is saved. Add it in **Settings → Source discovery** |
| "rate limiting requests (429)" | The service limits anonymous use. Wait a few minutes or untick it |
| No results | Try fewer or different words, or more services. Academic catalogs match titles and abstracts, not whole questions; "Suggest search queries with AI" helps here |
| A result is skipped with "… is on this machine or a private network" | Results are chosen by the search service, so only links on the public internet are added, plus pages on your SearXNG's own host. Add the page by hand if you want it |
| An added source failed | The page could not be extracted (paywall, PDF behind a login). Open the source to see why |
| The report says it failed | No added source finished processing, or a model is missing. The message names the reason |
