# Studio and Artifacts

The **Studio** tab of a notebook turns its sources into finished pieces: a mind map, a timeline, a slide deck, a briefing, a study guide, an FAQ, a comparison table, flashcards or a quiz. Each generated piece is an **artifact**.

---

## Generating an Artifact

1. Open a notebook and switch the middle column from **Notes** to **Studio** (on a phone, the **Studio** tab).
2. Click **Generate** and pick a type.
3. Choose which sources to use. All of the notebook's sources are selected to begin with.
4. Optionally say what to focus on ("only chapter two", "write for beginners").
5. Click **Generate**.

Generation runs in the background, so the worker must be running. The artifact appears in the list as *Queued*, then *Generating*, then opens when ready. This usually takes under a minute; long sources take longer.

Very long sources are shortened to fit the model: the available space is shared between the selected sources in proportion to their length. Selecting fewer sources gives each one more room.

## Built-in Types

| Type | You get | Export |
|------|---------|--------|
| Mind map | A Mermaid mind map of the main ideas | Markdown |
| Timeline | Dated events in order, each linked to its passage | Markdown, JSON, CSV |
| Slide deck | Slides with bullets and speaker notes, shown in a viewer | Markdown, JSON, HTML, PowerPoint |
| Briefing document | A structured summary | Markdown |
| Study guide | Key concepts, terms and review questions | Markdown |
| FAQ | Questions and answers | Markdown |
| Comparison table | A table comparing items across criteria | Markdown, JSON, CSV |
| Flashcards | Question and answer cards, added to [Study Mode](study-mode.md) | Markdown, JSON, CSV |
| Quiz | Multiple-choice, short-answer and fill-in-the-blank questions | Markdown, JSON |

In the slide viewer, use the arrow keys, Page Up and Page Down, Home and End. The HTML export is a single file that works offline, with the same keys.

## Working with an Artifact

Open an artifact from the Studio list. From there you can:

- **Export** it in the formats listed above.
- **Regenerate** it with the same type, sources and instructions. The previous content is replaced.
- **Delete** it.

Where an item (a timeline event, a flashcard, a quiz question) quotes a source, **Source passage** opens that source with the quoted passage highlighted. The link appears only when the quoted text was found in the source; a quote the model invented is dropped.

## When Generation Fails

A failed artifact shows the reason. The common ones:

- **The output did not match the type's format.** For JSON types, the output is validated against the type's schema. If it fails, the model is asked once to repair it; if the repair fails too, the artifact fails with the validation error. Try again, use a stronger model, or select fewer sources.
- **The answer was cut off.** The model ran out of output tokens. Select fewer sources or ask for something shorter.
- **No model is configured.** Set a default chat model under **Models**.

---

## Artifact Types

**Manage → Artifact types** lists the types the Generate menu offers. A type is a definition, not code:

| Field | Meaning |
|-------|---------|
| Identifier | A stable name such as `glossary`. Cannot be changed later. |
| Title, Description | What the Generate menu shows. |
| Prompt | What you want the model to produce. The sources and the format rules are added for you. |
| Output format | Markdown, a Mermaid diagram, or JSON. |
| Displayed as | The renderer: Document, Diagram, Timeline, Slides, Table, Flashcards, Quiz, or Raw JSON. |
| JSON Schema | For JSON types: the shape the output must have. |
| Model | Optional. The default chat model is used when unset. |

You can edit the built-in types or add your own. A new Markdown type needs only a prompt. A JSON type shown with one of the built-in renderers must produce the shape that renderer reads; the simplest way is to copy the schema of the matching built-in type.

**Restore built-in types** brings back built-in types you deleted. Types you edited or created are not touched; to reset an edited built-in type, delete it and restore.

Deleting a type does not delete artifacts already generated from it.
