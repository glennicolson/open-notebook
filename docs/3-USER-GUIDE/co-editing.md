# Editing Notes Together

Several people can edit the same note at the same time. Each person sees the others' changes as they type, and the others' cursors and selections, each marked with the person's name. Nobody's edit is lost, even when two people type in the same sentence at once.

## Who can edit live

- You need **editor** (or owner) rights on the notebook the note is in. See [Accounts, Sharing and Access Keys](accounts-and-sharing.md).
- People with **viewer** rights see the note as before and can still see who is editing it, but cannot join the live session.
- Without accounts (a single shared login, or no login), everyone who opens the note edits it live together.

## Editing a note live

1. Open a notebook and click a note. Existing notes open in the live editor.
2. Under the title, the line next to the people icon says who else is in the note, with a coloured badge for each of them. Their cursors in the text have the same colour and show their name.
3. Type as usual. The text is saved for you a couple of seconds after you stop typing, and at least every ten seconds while people keep typing. The note's search index is updated once when the last person closes it.
4. **Save** saves the title. The text is already saved, so Save never overwrites what someone else has just typed.

If your connection drops, the editor says it is reconnecting. Keep typing: your changes are kept in the browser and sent, merged with everyone else's, as soon as the connection is back.

Notes that are being created are not shared until they are saved the first time.

## Who is viewing a notebook

At the top of a notebook, next to the Share button, an eye icon with small round badges shows the other people who have the notebook open right now. Hover over it to see their names. You do not appear in your own list. Someone who closes the notebook, or whose browser has been silent for about 45 seconds, disappears from it.

Presence is only "right now": nothing about who looked at what is stored.

## If a note was changed elsewhere

When the note's text is changed outside the live editor (by an agent, the API, a restore), people in the live session get the new text at once, and a session that starts later starts from it.

## Running behind a reverse proxy

Live editing uses server-sent events through the normal HTTPS address, not WebSockets. A reverse proxy must not buffer those streams, and the API must run as a single process (or route each note to the same process). See [Reverse Proxy → Live co-editing and streaming](../5-CONFIGURATION/reverse-proxy.md#live-co-editing-and-streaming).

## Related

- [Working with Notes](working-with-notes.md)
- [Accounts, Sharing and Access Keys](accounts-and-sharing.md)
- Design: [ADR-043](../7-DEVELOPMENT/decisions/ADR-043-real-time-co-editing.md)
