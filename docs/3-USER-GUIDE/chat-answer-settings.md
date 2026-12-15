# How Chat Answers: Retrieval, Settings and Answer Details

Notebook chat and Library Chat can send your sources whole or retrieve the passages most related to each question, follow your own instructions, and show what each answer rests on. This page covers those settings and what you see under an answer.

Where the settings are:

- **For one notebook**: the sliders button in the chat header opens **Chat settings for this notebook**. Anything left on **Default** follows the global settings.
- **For every notebook and Library Chat**: **Settings → Chat**. The same page holds instruction presets, [model routing](chat-routing-web-images.md#automatic-model-routing) and which models can read images.

---

## How the answer gets its context

| Mode | What the model is given |
|---|---|
| **Automatic** (default) | The sources and notes you ticked, whole, while they fit (24,000 tokens by default, set in Settings → Chat). Above that, retrieval as in **Hybrid**. |
| **Whole sources** | Always the ticked items, whole. Large notebooks may not fit the model. |
| **Hybrid retrieval** | The passages most related to the question, found by meaning (vector search) and by words (full-text search), the two rankings merged. Searches the ticked sources and notes, or the whole notebook when nothing is ticked. Short insights you ticked are kept. |
| **Knowledge graph** | Hybrid retrieval plus passages reached through the notebook's [knowledge graph](knowledge-graph.md). Without a graph it works like Hybrid. |

Retrieval settings:

- **Passages per answer** (top-k, 1 to 40, default 8).
- **Similarity threshold**: Off, Low (20%), Medium (35%) or High (50%). Passages scoring below it are left out. It needs an embedding model; with full-text search only, scores are relative and the threshold is not applied.
- **Reranking**: Off, **Reranker model** (set one as the default **Reranker** in Settings → Models), **Language model** (the tools model scores each passage), or **Automatic** (the reranker model when one is set and answers, otherwise the language model). Reranking re-orders the best 30 passages and its score becomes the passage's score.

Library Chat always retrieves, across the scope of the conversation.

## Answer only from my sources

**Answer only from the sources** (documents-only mode) tells the model to use only the given context (and web results, when web search is on for that message) and to say plainly when the answer is not there, instead of answering from general knowledge.

## Custom instructions and presets

**Custom instructions** are added to every answer in the notebook: a persona ("You are a patient biology tutor"), a format, a language, terms to use. Up to 4,000 characters. They do not override the citation rules.

**Presets** are named instructions you reuse: create them in Settings → Chat, or with **Save as preset** in a notebook's dialog. Choosing a preset uses its instructions instead of the notebook's own. Deleting a preset sets notebooks that used it back to their own instructions.

## Length and style of one answer

Under the message box:

- **Length**: Short, Normal, Long.
- **Style**: Plain, Academic, Explain simply, Bullet points.
- **Web**: also search the web for this message (see [Web search in chat](chat-routing-web-images.md#web-search-in-chat)).
- **Image**: attach up to 4 images, or paste one into the message box (see [Images in chat](chat-routing-web-images.md#images-in-chat)).
- **Agent** (notebook chat): switch the column to an [agent](agents.md#chat-with-an-agent) for this notebook, which can use tools such as web search, saving notes and data analysis with charts.

Length, style and web search stay set for the next messages; images go with one message.

## Source chat

[Source chat](chat-effectively.md#source-chat) offers **Length** and **Style** under the message box too, plus an **Only from the sources** switch: source chat has no notebook settings, so documents-only mode is set there, per conversation, starting from the global default in Settings → Chat. The global **custom instructions** (or preset) apply as well. The **Thinking** of a reasoning model is kept and shown under the answer as in notebook chat. Source chat always sends the source whole (no retrieval modes) and has no web search or images.

## What you see under an answer

- **Low relevance warning**: shown when nothing related was found, or the best passage scores below 30%. The answer may then rely on weak context: rephrase, tick other sources or lower the threshold.
- **Mode and model**: how the context was chosen and, with routing on, whether the fast or strong model answered.
- **Thinking**: for models that reason before answering, the reasoning, collapsed. While the answer is written it is open and fills in as it streams. It is kept with the answer, separate from it.
- **Passages used**: each passage with its source, its relevance score as a bar and percentage, and how it was found (vector, full text, hybrid, graph, web). Click one to open the source at that passage: in the PDF when the source is a PDF, at the moment in the recording (with a `12:34` time chip) for audio and video.
- **Retrieval steps**: what happened, in order: the scope searched, candidates from each search, fusion, reranking, the threshold and the passages kept.

## Regenerate, edit and resend

- **Regenerate** under the last answer writes it again with the current settings; the previous answer is replaced.
- **Edit** under your last question opens it for editing; **Save and resend** replaces the question and its answer.

Only the last turn can be regenerated or edited.

## Answers keep going when you leave

If you leave the page or close the tab while an answer is being written, it keeps being written on the server. When you open the conversation again, what was written so far appears and the rest follows. **Stop** stops it and keeps the partial answer.

This uses the API's memory: restarting Open Notebook while an answer is being written loses that answer (your question stays). To get the old behaviour (leaving stops the answer), turn off **Keep answering when I leave the page** in Settings → Chat.

## Export a conversation

**Export** in the chat header exports the current conversation as Markdown, JSON or PDF. Citations become footnotes in the PDF.

## Related

- [Chat Effectively](chat-effectively.md)
- [Knowledge Graph](knowledge-graph.md)
- [Model Routing, Web Search and Images in Chat](chat-routing-web-images.md)
- [Chat Memory](chat-memory.md)
- [Verified Citations](verified-citations.md)
