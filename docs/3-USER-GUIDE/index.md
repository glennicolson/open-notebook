# User Guide - How to Use Open Notebook

Step-by-step instructions for each feature. If you want to understand how things work first (notebooks, sources, insights, context levels), read [Core Concepts](../2-CORE-CONCEPTS/index.md).

---

## Before You Start

Open Notebook needs at least one AI provider and default models. Follow [AI Providers → Connect a provider](../4-AI-PROVIDERS/index.md#connect-a-provider) to add a provider in **Settings → Models**, add its models and set the **Default Model Assignments**. [API Configuration](api-configuration.md) covers the rest of the Models page.

What each feature needs:

| Feature | Models needed |
|---------|---------------|
| Notebook chat, source chat | Chat Model |
| Transformations (insights) | Transformation Model, or the Chat Model if none is set |
| Ask | Chat Model and Embedding Model |
| Vector search | Embedding Model |
| Text search | None |
| Uploaded audio and video files, YouTube videos without a transcript | Speech-to-Text Model (YouTube videos with a transcript don't need one) |
| Podcasts | The language and text-to-speech models chosen in the episode and speaker profiles |
| Reranking chat passages (optional) | Reranker Model, see [Rerankers](../5-CONFIGURATION/ai-providers.md#rerankers); without one, passages keep their search order |

---

## The Guides

| Guide | What it covers |
|-------|----------------|
| [Interface Overview](interface-overview.md) | The sidebar, the notebook page, the source view, keyboard shortcuts |
| [API Configuration](api-configuration.md) | Connecting AI providers, syncing models, default model assignments |
| [Adding Sources](adding-sources.md) | The Add Source wizard, file types, processing status, failures |
| [Discover Sources](discover-sources.md) | Searching the web and academic catalogs for sources, SearXNG setup, research reports |
| [Feeds and Briefings](feeds-and-briefings.md) | RSS, folder and Zotero feeds that add sources on their own, scheduled briefings |
| [Connectors](connectors.md) | Google Drive, Notion, GitHub, GitLab, Confluence, Paperless-ngx, Obsidian, Dropbox and OneDrive: setup step by step, syncing |
| [More Ways to Add Sources](more-ways-to-add-sources.md) | Website crawl, rich paste, folders, images and Kindle books, checking sources for updates, Google Takeout import |
| [Web Search Providers](web-search.md) | Brave, Tavily, Serper, Exa, Google, DuckDuckGo, Kagi, Jina, Firecrawl and SearXNG: keys, order, privacy |
| [Deep Research](deep-research.md) | Multi-round cited research reports, scheduled research with podcast, email and webhook delivery |
| [Agents, Tools and Flows](agents.md) | Tool-using chat with approval cards, custom agents, flows, MCP servers, browsing, email and calendar |
| [Content Processing Engines](content-processing-engines.md) | How files and URLs are extracted (Docling, Firecrawl, Jina, Crawl4AI, OCR) |
| [Transformations](transformations.md) | Generating insights from sources, built-in and custom transformations |
| [Chat Effectively](chat-effectively.md) | Notebook chat, context levels, sessions, model choice, source chat |
| [How Chat Answers](chat-answer-settings.md) | Whole sources or retrieval, relevance scores and threshold, reranking, documents-only mode, custom instructions and presets, regenerate, the thinking trace, answers that finish in the background, export |
| [Model Routing, Web Search and Images in Chat](chat-routing-web-images.md) | Fast and strong models chosen per question, web results in answers, asking about images |
| [Chat Memory](chat-memory.md) | Facts the assistant remembers about you across chats, and how to forget them |
| [Knowledge Graph](knowledge-graph.md) | Building a notebook's entity graph, what graph mode in chat does, time and cost |
| [Citations](citations.md) | Reading and checking the references in AI answers, opening them in the original PDF or at the timestamp of a recording |
| [Verified Citations](verified-citations.md) | What the status mark on a citation means, and what it does not |
| [Studio and Artifacts](studio-artifacts.md) | Mind maps, timelines, slide decks, study guides and your own artifact types |
| [Study Mode](study-mode.md) | Flashcards with spaced repetition, quizzes, Anki export |
| [Working with Notes](working-with-notes.md) | Writing notes and saving AI answers |
| [Editing Notes Together](co-editing.md) | Live co-editing with others' cursors, and who is viewing a notebook |
| [Comments and Notifications](comments.md) | Comment threads on notes, source passages, Studio items and chat answers, @mentions, the notification bell |
| [Search and Ask](search.md) | Text and vector search, and Ask across your knowledge base |
| [Creating Podcasts](creating-podcasts.md) | Generating episodes, episode and speaker profiles |
| [Voice, Mobile and Quick Capture](voice-and-mobile.md) | Dictation, spoken answers, voice mode, Ask the hosts, meeting recorder, installing the app, sharing to it |
| [Subscribe in a Podcast App](podcast-feed.md) | The private podcast feed, replacing and turning off its link |
| [Working Across Notebooks](working-across-notebooks.md) | Tags, collections, Library chat over several notebooks, merging notebooks |
| [Accounts, Sharing and Access Keys](accounts-and-sharing.md) | Your account, people and roles, sharing notebooks, read-only links, access keys for agents |
| [Gallery and Copies](gallery-and-copies.md) | Featuring a notebook for everyone, the public gallery page, duplicating notebooks, copying from the gallery |
| [Sharing Agents, Transformations and Profiles](shared-library-items.md) | Publishing your agents, transformations, artifact types and podcast profiles to everyone, using and copying others' |
| [Usage of Shared Notebooks](usage-analytics.md) | Views of share links, widgets and gallery entries, who opened a notebook, comment activity, the admin Activity page |
| [Moving Notebooks In and Out](portable-notebooks.md) | Exporting a notebook as a zip, importing bundles and files from other tools |
| [Apps and Integrations](apps-and-integrations.md) | AI assistants over MCP, the browser, Obsidian, Emacs, desktop and mobile apps, website chat widgets, the Telegram bot, sharing prompts as bundles |

---

## Your First 15 Minutes

1. **Create a notebook.** Sidebar **New → Notebook** (or **Notebooks → New Notebook**). Give it a name and a short description; the description is sent to the AI in notebook Chat.
2. **Add a source.** In the notebook, **Add Source → Add Source**, then choose **Add URL**, **Upload File** or **Enter Text**. On the Process step, keep the pre-selected transformation and embedding, and click **Done**. Processing runs in the background; the card shows **Queued**, **Processing**, then **Completed**. See [Adding Sources](adding-sources.md).
3. **Chat.** In the Chat column, type a question and press **Ctrl+Enter** (**⌘+Enter** on Mac). Click a numbered reference in the answer to open what it cites.
4. **Keep the answer.** Click the **Save to note** icon under the answer. It appears in the Notes column.
5. **Ask across everything.** Open **Ask and Search**, stay on **Ask (beta)**, type a question and click **Ask**. Save the answer with **Save to Notebooks**.

---

## Which Feature for Which Task?

| Task | Use |
|------|-----|
| Explore a few sources with follow-up questions | [Notebook Chat](chat-effectively.md) |
| Ask one question across everything | [Ask](search.md#ask) |
| Find a passage or term you remember | [Text search](search.md#search) |
| Find content about an idea, whatever the wording | [Vector search](search.md#search) |
| Get the same summary or extraction for each source | [Transformations](transformations.md) |
| Listen to your research | [Podcasts](creating-podcasts.md) |

---

## Getting Help

- **Something fails or shows an error?** → [Troubleshooting](../6-TROUBLESHOOTING/index.md)
- **How does it work?** → [Core Concepts](../2-CORE-CONCEPTS/index.md)
- **Not installed yet?** → [Installation](../1-INSTALLATION/index.md)
