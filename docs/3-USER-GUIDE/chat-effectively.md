# Chat Effectively - Conversations with Your Research

Notebook chat is a conversation with an AI model about the sources and notes you put in context. This page covers how to use it. How the context is built, and how Chat differs from Ask, is explained in [AI Context & RAG](../2-CORE-CONCEPTS/ai-context-rag.md).

---

## Quick Start

1. Open a notebook. The **Chat with Notebook** column is on the right (on a phone, the **Chat** tab).
2. Check what's in context: the panel above the message box shows how many sources and notes are included and an estimated token count.
3. Type your question in **Ask anything about your sources...** and press **Ctrl+Enter** (**⌘+Enter** on Mac). Plain **Enter** adds a new line.
4. Click a numbered reference in the answer to open the source, note or insight it cites.

The first message creates a chat session automatically.

---

## Choosing What the AI Sees

Every source and note in the notebook has a context level. Chat sends the selected content with **every** message, so this is where you control quality, cost and what a cloud provider receives.

**Per item:** click the **context icon** on a source or note card to cycle through its levels. Hover it to see the current one.

| Level | Sources | Notes |
|-------|---------|-------|
| **Not included in chat** | Not sent | Not sent |
| **Insights only** | Title and insights (only offered when the source has insights) | — |
| **Full content** | Title, insights and full text | Title and content |

**All at once:** the **Context** menu in each column header.
- Sources: **Include all (insights only)** (sources without insights are left out), **Include all (full content)**, **Exclude all from context**.
- Notes: **Include all in context**, **Exclude all from context**.

Things to know:

- When you open a notebook, sources with insights start at *Insights only*, other sources at *Full content*, and notes are included.
- Your choices are **not saved**. Reloading the page resets them to the defaults.
- To make *Insights only* available for a source, generate an insight for it ([Transformations](transformations.md)).

**Choosing levels:**

- Use *Full content* for the few sources you are reading closely or quoting.
- Use *Insights only* for background sources. It's much smaller and usually enough for orientation.
- Exclude anything unrelated to the current question. Less noise gives better answers.
- If the context is very large (over about 105,000 tokens), Open Notebook switches to your **Large Context Model**.

---

## Sessions

A session is one conversation; its messages are saved and reloaded when you come back. Click **Sessions** to open **Chat Sessions**, where you can create a session (give it a title), switch to another one, rename it or delete it. Each session remembers the conversation, not the context selection.

## Choosing the Model

The model button next to the message box opens **Model Configuration**. Pick a model to use for this session instead of your **Chat Model** default, or click **Reset to Default**. Only language models you have added in **Settings → Models** are listed.

---

## Working With Answers

Under each AI answer:

- **Copy to clipboard** copies the answer text.
- **Save to note** saves it as an **AI Generated** note in this notebook, with a generated title. There is no dialog; the note appears in the Notes column.

**References** are the numbered links in the answer. They point to whole items (a source, note or insight), not to pages or passages. See [Citations](citations.md) for how to check them.

---

## Asking Good Questions

- **Be specific.** "What sample size and method did the 2024 survey use?" gets a better answer than "Tell me about the survey."
- **Name the sources** when several are in context: "Compare how the Smith paper and the OECD report define productivity."
- **Ask for the format you want:** a table, a bullet list, a short paragraph.
- **Ask for references** when you plan to verify: "Cite the source for each claim."
- **Follow up.** The model sees the whole session, so "Expand on the second point" works.

---

## Source Chat

Each source also has its own chat. Open the source and click **Chat with Sources**: the source page shows the content on the left and the chat on the right, with its own sessions and model choice.

Source chat always uses that source's full text and insights; there are no context levels. Long sources are truncated to fit about 50,000 tokens, so questions about the later parts of a very long document may not be answerable there; use notebook chat with the source at *Full content* instead (large contexts switch to your Large Context Model). **Save to note** is not available in source chat (the source isn't tied to one notebook); use **Copy to clipboard**. Answer length and style, documents-only mode and the model's thinking work as in notebook chat; see [Source chat answer settings](chat-answer-settings.md#source-chat).

---

## When Something Goes Wrong

| Symptom | What to do |
|---------|-----------|
| *The model returned an empty response...* | Retry, or pick another model. Reasoning models with a small output limit can spend everything on thinking. The failed question is not kept in the session, so retrying doesn't duplicate it |
| Answers ignore a source | Check its context icon; it may be excluded or at *Insights only* with thin insights |
| Slow or expensive | Reduce context: exclude sources, use *Insights only*, or start a new session (the whole session history is sent too) |
| *The AI provider took too long to respond...* | The request hit the backend timeout (`ESPERANTO_LLM_TIMEOUT`, 180 seconds by default). Retry, use a faster model, reduce context, or raise the timeout |
| *No model configured...* | Set the Chat Model in **Settings → Models → Default Model Assignments** |

More in [AI & Chat Issues](../6-TROUBLESHOOTING/ai-chat-issues.md).

---

## Exporting a chat

Any chat session can be downloaded as a file: notebook chat, Library Chat and source chat. Open the session and use the **Export** menu in the chat header, then pick a format:

| Format | What you get |
|--------|--------------|
| **Markdown (.md)** | Title and details (chat type, notebook or source, dates), then each turn as **You** / **Assistant**. The model's reasoning, when it was kept, sits in a collapsed *Thinking* block |
| **JSON (.json)** | The same conversation as structured data, for scripts and archives (schema below) |
| **PDF (.pdf)** | A printable document with basic formatting (headings, lists, bold, code) and the citations listed under each answer |

**Citations become numbered footnotes.** A citation such as `[source:abc]` turns into `[^1]` (Markdown) or `[1]` (PDF). The footnote gives the cited source's, note's or insight's title and, when the answer kept the passage it was based on, a short quote from it and its relevance score. Web results give their address. Numbers run through the whole conversation, so a source cited in several answers keeps the same number. A citation whose item has since been deleted is kept and marked *not found*.

**Limits.** Exports are capped at 2,000 messages and 2 million characters; a longer session is refused with a message saying so. Attached images are not included (their type is listed in the JSON).

**PDF fonts.** To draw non-Latin text (Cyrillic, Greek, Chinese, Japanese, Arabic, …) the PDF needs a TrueType font with those characters. Open Notebook looks for DejaVu Sans, Noto Sans, Liberation or Arial Unicode in the usual Linux and macOS font folders. Set `OPEN_NOTEBOOK_PDF_FONT` to the path of a `.ttf` file to choose one yourself (in Docker, mount the font into the container and point the variable at it). Without such a font the PDF still downloads, but characters outside Western European alphabets show as `?`. Markdown and JSON exports are always full Unicode.

**JSON schema.** `format` is `"open-notebook-chat"` and `version` is `1`. `session` holds `id`, `title`, `kind` (`notebook`, `source` or `library`), `parent` (`{id, type, name}` or `null`), `scope` (Library Chat only), `created`, `updated` and `message_count`. Each entry of `messages` has `id`, `role` (`user` or `assistant`), `content` (as stored, citation markers included), `timestamp` (or `null`), `citations` (a list of `{number, ref_id, type, title, found, url, excerpt, score}`) and `meta` (retrieved passages, reasoning, model route and web results when the answer has them). New fields may be added within version 1; existing ones keep their meaning.

From a script, the same files come from `GET /api/chat/sessions/{session_id}/export?format=markdown|json|pdf` with your access token.
