# Chat Memory

Chat memory keeps short facts about you that you ask the assistant to remember ("I prefer metric units", "I cite in APA style", "I teach year-9 chemistry") and adds the relevant ones to later chats, in any notebook.

Memory is **off until you turn it on**. Nothing is captured or used before that.

---

## Turn it on

1. Open **Manage → Memory** in the sidebar (the page lives at **Settings → Memory**, `/settings/memory`).
2. Tick **Use long-term memory**.
3. Optional: untick **Save from chat** if you only want to add memories by hand, and set **Memories per answer** (1–20, default 5).

## Save a memory from chat

Write the request as its own sentence in a chat message:

| Language | Examples |
|---|---|
| English | "Remember that I prefer short answers." · "Please remember: my thesis is due in June." · "Don't forget that I live in Leeds." · "Note that I work night shifts." · "Keep in mind that I'm a beginner." |
| German | "Merk dir, dass ich Vegetarier bin." · "Vergiss nicht, dass …" |
| French | "Souviens-toi que …" · "N'oublie pas que …" · "Retiens que …" |
| Spanish / Catalan | "Recuerda que …" · "No olvides que …" · "Recorda que …" |
| Italian | "Ricorda che …" · "Non dimenticare che …" |
| Portuguese | "Lembre-se de que …" · "Não esqueça que …" |
| Polish, Russian, Turkish | "Zapamiętaj, że …" · "Запомни, что …" · "Şunu hatırla: …" |
| Chinese, Japanese | "请记住：…" · "覚えておいて：…" |

The words after the trigger are stored as you wrote them (up to 1,000 characters). Questions are not requests: "Do you remember the paper?" stores nothing. A fact you already stored is not stored twice.

Detection is plain pattern matching in Open Notebook itself. **Saving a memory makes no extra AI call.**

## Forget something

- In chat: "Forget that I live in Leeds." (also "vergiss, dass …", "oublie que …", "olvida que …", "dimentica che …", "zapomnij, że …", "забудь, что …"). The closest stored memory is deleted. If nothing is close enough, nothing is deleted. "Forget it" and "forget everything" are ignored on purpose.
- On the Memory page: untick a memory to pause it (kept, not used), click the pencil to edit it, or the bin to delete it. **Delete all** asks for confirmation and cannot be undone.

## How memories are used

When memory is on, each chat message gets up to **Memories per answer** of your enabled memories added to the prompt:

- If you have no more memories than that number, all of them are used.
- Otherwise the most relevant ones are picked: by meaning when an embedding model is set (see below), else by matching words, and the newest ones fill any remaining places.

## Privacy

- Memories are stored in this instance's database (table `chat_memory`) and nowhere else. They are included in backups like the rest of your data.
- They leave the machine only as part of a chat prompt, sent to the chat model you chose, like your notes and sources do.
- If a **default embedding model** is set, each new or edited memory is embedded, and when you have more memories than fit in one answer your question is embedded too, to rank them by meaning. This is a model call to your embedding provider: it appears in **Privacy** and **Usage** under the feature `memory`, and **local-only mode refuses it** when the provider is not local. A refused or failed embedding does not lose the memory: it is kept and found by word matching instead.
- Nothing is embedded before you turn memory on.
- Turning memory off stops capture and use at once; it does not delete what is stored. Use **Delete all** for that.

## Related

- [Chat Effectively](chat-effectively.md)
- [Privacy: the ledger and local-only mode](../5-CONFIGURATION/privacy.md)
