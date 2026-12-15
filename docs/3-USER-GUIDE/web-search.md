# Web Search Providers

Web search is used by [Discover Sources](discover-sources.md), [Deep Research](deep-research.md), scheduled research, the agents' **Web search** tool and [web search in chat](chat-routing-web-images.md#web-search-in-chat). You choose which search services it may use in **Settings → Web search**.

---

## The providers

| Provider | Key needed | Extra setting | Notes |
|----------|-----------|---------------|-------|
| SearXNG | No | The instance's address | Self-hosted; see [Run SearXNG](discover-sources.md#run-searxng). Off in local-only mode like the others |
| DuckDuckGo | No | None | Reads DuckDuckGo's plain HTML results page. Fine for light use; heavy use gets rate limited |
| Brave Search | Yes | None | [brave.com/search/api](https://brave.com/search/api/) |
| Tavily | Yes | None | [docs.tavily.com](https://docs.tavily.com/) |
| Serper | Yes | None | Google results through [serper.dev](https://serper.dev/) |
| Exa | Yes | None | [docs.exa.ai](https://docs.exa.ai/) |
| Bing-compatible | Yes | Endpoint (default `https://api.bing.microsoft.com`) | Any service that answers the Bing Web Search v7 API. Microsoft retired the public Bing Search APIs; use a compatible service's address |
| Google Programmable Search | Yes | Search engine id (`cx`) | [Custom Search JSON API](https://developers.google.com/custom-search/v1/overview) |
| Kagi | Yes | None | [Kagi Search API](https://help.kagi.com/kagi/api/search.html) (closed beta) |
| Jina Search | Yes | None | `s.jina.ai` |
| Firecrawl | Yes | Base address (default `https://api.firecrawl.dev`) | Hosted or your own Firecrawl server |

## Set up

1. Open **Settings → Web search**.
2. For each service you want, paste its API key and fill in its extra setting if it has one. Keys are stored encrypted with your other credentials (they need `OPEN_NOTEBOOK_ENCRYPTION_KEY`, see [Security](../5-CONFIGURATION/security.md#api-key-encryption)). The page shows only that a key is saved, never the key.
3. Tick the services to use, and put them in order. A search goes to the first one; when it fails (an outage, a rate limit) the next one is tried.

Changing a service's endpoint or base address removes its saved key unless you enter the key again in the same save, so a saved key never follows a new address.

## What leaves your machine

Only the search words go to the search service. Each search is recorded in the [privacy ledger](../5-CONFIGURATION/privacy.md) with the service's host.

The links in the results are chosen by the search service, not by you. Before Open Notebook reads or adds one, it must point at the public internet; results that point at this machine or your network are dropped, except pages on the host of your own SearXNG.

**Local-only mode** turns web search off everywhere: in chat, agents, deep research and source discovery, and for SearXNG on your own machine or network too. A SearXNG instance does not search anything itself; it passes your question on to public search engines, so the question still leaves your network. The refusal is listed in the privacy ledger.

## Troubleshooting

| Problem | Fix |
|---------|-----|
| "No web search provider is set up" | Tick at least one configured service in **Settings → Web search**. DuckDuckGo needs no key |
| "… has no API key" | Save the key for that service, or untick it |
| DuckDuckGo returns nothing or fails | It limits automated use. Add a keyed service after it in the order |
| "Local-only mode is on, so web search is off" | Web search sends your question to the internet, even through SearXNG. Turn off local-only mode in Settings → Privacy to search the web |
