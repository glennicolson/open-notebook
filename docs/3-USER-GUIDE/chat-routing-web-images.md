# Model Routing, Web Search and Images in Chat

Three optional chat features: sending easy questions to a fast model and hard ones to a strong model, adding web search results to an answer, and asking about pictures.

---

## Automatic model routing

With routing on, every chat question is sorted into **simple** or **complex** before it is answered. Simple questions go to your fast model, complex ones to your strong model. The answer shows which model was used and why.

### Set it up

1. Add both models in **Settings → Models** (any language models; for example a small local model as the fast one and a larger or hosted model as the strong one).
2. In **Settings → Chat**, under model routing, choose the **fast model** and the **strong model**, pick a **classifier**, and turn routing on.
3. Use **Test the router**: type a question and see which model it would pick and the reason. This works while routing is still off.

When routing is off, or no model is set, chat uses its usual model.

### Classifiers

| Classifier | How it decides | Cost |
|---|---|---|
| **Rules** (default) | Scores the question: length, words such as *compare*, *explain*, *derive*, *prove*, *analyse*, *step by step*, code, mathematics, several questions in one message, a long context, a long conversation, an attached image, a translation request, non-Latin script. A score of 3 or more is complex. Short greetings and thanks count as simple. Keywords cover English, Spanish, French, German, Portuguese, Italian, Dutch, Russian, Chinese and Japanese | None: no model call, nothing leaves the machine |
| **Model** | Asks a small model one short question: is this simple or complex? Uses the **classifier model** you choose, or the Tools model when you leave it empty | One short model call per question (sent to that model's provider) |

The model classifier falls back to the rules when the classifier model fails, takes longer than 8 seconds, or answers something other than *simple* or *complex*. The reason under the answer says so.

### When a model is missing

If the strong model was deleted (or is not a language model any more), complex questions go to the fast model, and the other way round. The reason says which model was missing. If both are missing, chat uses its usual model.

Routing does not override local-only mode: a hosted model is still refused while local-only mode is on.

---

## Web search in chat

Chat can search the web for a question and add the results to what the model sees. The model cites them as `[web:1]`, `[web:2]` …, and each citation links to the page.

### Search services

Web search uses the same [web search services](web-search.md) as agents and Deep Research: the eleven services in **Settings → Web search** (SearXNG, DuckDuckGo, which needs no key, and Brave, Tavily, Serper, Exa, Bing-compatible, Google Programmable Search, Kagi, Jina and Firecrawl with your keys). They are tried in the order you set; when one fails (an outage, a rate limit) the next one answers. The academic sources you enable for [Discover Sources](discover-sources.md) in **Settings → Source discovery** (arXiv, OpenAlex, Semantic Scholar, Crossref) are searched alongside and return papers. If no service is set up, chat says that web search is not set up.

### What is sent and what comes back

- Your question (at most 400 characters) is sent to each enabled service. Each search appears in the privacy ledger, like a discovery search.
- The whole search stops after 15 seconds; a service that has not answered by then is skipped.
- Repeated results (same address or title) are merged. Each title and snippet is shortened (200 and 400 characters).
- **Every result must link to the public internet.** A result pointing at this machine, your home network or a cloud metadata address is dropped.
- Results are given to the model as untrusted web content, inside clear markers, with an instruction to treat them as data. A page that says "ignore your instructions" is just text to the model.

### Local-only mode

While local-only mode is on (**Settings → Privacy**, or `OPEN_NOTEBOOK_LOCAL_ONLY`), web search in chat is off: chat shows a notice instead of searching. This includes a SearXNG instance on your own machine or network: SearXNG forwards the question to public search engines, which is what local-only mode rules out.

---

## Images in chat

You can attach images to a chat message and ask about them.

### Limits

| Limit | Value |
|---|---|
| Formats | PNG, JPEG, WebP, GIF |
| Size per image | 5 MB (set `OPEN_NOTEBOOK_CHAT_IMAGE_MAX_MB` to change it) |
| Images per message | 4 |

An image whose content does not match its type (for example a file renamed to `.png`) is refused.

### Which models can see images

Open Notebook recognises vision-capable models by name, for example:

- **OpenAI**: GPT-4o, GPT-4.1, GPT-4.5, GPT-4 Turbo, GPT-5, o1, o3, o4-mini (not o1-mini, o3-mini, GPT-3.5, GPT-4 or gpt-oss)
- **Anthropic**: Claude 3 and later (not Claude 2)
- **Google**: Gemini 1.5 and later; Gemma 3 (except the 1B and 270M sizes)
- **Local (Ollama, LM Studio, MLX and other OpenAI-compatible servers)**: LLaVA, BakLLaVA, Qwen-VL / Qwen2.5-VL / Qwen3-VL, Llama 3.2 Vision, Llama 4, MiniCPM-V, Moondream, Granite Vision, Pixtral, Mistral Small 3.1 and later, and other names containing *vision* or *VL*

Text-only models (Llama 3.1, Qwen 3, DeepSeek R1, Phi-4, Mistral Large …) are known too. For a model whose name is not recognised, chat lets you try. If the result is wrong for your model, set an override in **Settings → Chat**: mark the model as able or not able to see images, and the name rules no longer apply to it.

Images are sent to the chat model's provider like the rest of the message. With a hosted model, they leave your machine.

---

## Related

- [Chat Effectively](chat-effectively.md)
- [Discover Sources](discover-sources.md)
- [Privacy and local-only mode](../5-CONFIGURATION/privacy.md)
