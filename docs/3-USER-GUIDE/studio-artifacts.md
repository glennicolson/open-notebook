# Studio and Artifacts

The **Studio** tab of a notebook turns its sources into finished pieces: a mind map, a timeline, a slide deck, a briefing, a study guide, an FAQ, a report, a comparison table, flashcards, a quiz, an infographic, a comic, a narrated video, an interactive page or a diagram. It can also analyse a data file and edit a Word, Excel or PDF-form file. Each generated piece is an **artifact**, and every artifact keeps its versions.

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
| Report | A long-form report with sections and a conclusion | Markdown |
| Infographic | A one-page visual summary: key numbers, sections with icons, a takeaway; optionally an illustration from the image model | SVG, PNG, JSON |
| Comic | A panel script drawn with the image model and laid out as a page | PNG, PDF, JSON |
| Video overview | A narrated slideshow rendered as an MP4 | MP4, JSON |
| Interactive page | A single-file page (explainer, quiz, timeline explorer) shown in a locked-down frame | HTML |
| Diagram | A box-and-arrow diagram in Excalidraw format | Excalidraw, SVG, JSON |
| Data analysis | An answer to a question about a CSV or Excel file: code, chart, table, explanation | CSV, PNG, JSON |
| File edit | A new copy of a Word, Excel or PDF-form file with the requested changes | the edited file |

Every type except the file edit can also be exported as a **Word document** or **PDF**, built from its Markdown version (a comic's script, a video's narration, an analysis with its table and code).

In the slide viewer, use the arrow keys, Page Up and Page Down, Home and End. The HTML export is a single file that works offline, with the same keys.

## Outputs with images, video and code

These outputs do more than write text, and some need extra setup. The generate dialog says what is missing before you start.

- **Infographic.** Works with the chat model alone: the model plans the sections, key numbers and icons, and the server draws the SVG from a template. With an image model set (see [Image generation](../5-CONFIGURATION/ai-providers.md#image-generation)) and **Add an illustration** on, it adds one generated picture. **Download PNG** in the viewer saves a high-resolution image; the export menu has the SVG.
- **Comic.** Needs an image model. The model writes a script (style, characters with a fixed description, up to 12 panels with captions and dialogue); each panel is drawn with the same style and character descriptions so characters stay recognisable, and the panels are laid out on a page with the captions and speech set in real text. A panel the provider refuses is drawn as a placeholder.
- **Video overview.** Needs a text-to-speech model (the default one, or one chosen in the dialog). Choose **Explainer** (about 3–6 minutes, landscape) or **Short** (under a minute, vertical). The model writes slides and a narration for each; every slide is narrated with the speech model and the video is rendered with the ffmpeg that ships with the app. Progress (narration, rendering) shows while it runs. Play it in the viewer or download the MP4.
- **Interactive page.** A self-contained page with its own scripts. It runs in a sandboxed frame that cannot reach the network or the rest of the app ([why it is safe](../5-CONFIGURATION/security.md#interactive-pages-from-the-studio)). Passages it quotes from your sources are listed under it, with links when the quote was found.
- **Diagram.** Shown as an image in the viewer. Download the `.excalidraw` file to edit it at excalidraw.com or with Obsidian's Excalidraw plugin.
- **Data analysis.** Off until you turn on **Settings → Studio outputs → Run AI-written code** and build the sandbox image there (Docker required; read [the sandbox section](../5-CONFIGURATION/security.md#code-run-sandbox-data-analysis) first). Pick a CSV/TSV/Excel source or upload a file, and ask a question. The model writes Python (pandas, matplotlib) which runs in a throwaway container with no network; if it fails, the model gets one try to fix it. You see the explanation, the chart, the result table and the code.
- **File edit.** Pick a source whose original file is still kept, or upload one (`.docx`, `.xlsx`, or a PDF with form fields), and say what to change. You get a **new** file: Word changes appear as tracked changes you can accept or reject in Word, Excel keeps formulas unless you ask to replace them (charts and images in the workbook may be lost), PDF form fields are filled in. The original is never changed. Uploaded source files are deleted after processing by default (**Settings → Delete files after processing**); upload the file again in that case.

Generated files (images, video, edited documents) are stored in `data/artifacts/` and are included in [backups](../5-CONFIGURATION/backup-restore.md) and in [notebook bundles](portable-notebooks.md).

## Working with an Artifact

Open an artifact from the Studio list. From there you can:

- **Export** it in the formats listed above.
- **Regenerate** it with the same type, sources and instructions. This makes a new version; the previous one stays under **Versions**.
- **Revise** it under **Versions**: say what to change ("shorter", "add a slide on costs", "make panel 3 funnier"). The model gets the current version and your request and returns a whole new version. A comic or infographic reuses the images whose prompts did not change.
- **Compare** two versions line by line, and **Restore** an older one (this adds a new version with the old content, so nothing is lost).
- **Delete** it, with all its versions and files.

The newest 50 versions of each artifact are kept; older ones, and files no kept version uses, are deleted when a new version is made. The operator can change the number with `OPEN_NOTEBOOK_ARTIFACT_VERSIONS_KEEP` (1-1000).

Where an item (a timeline event, a flashcard, a quiz question) quotes a source, **Source passage** opens that source with the quoted passage highlighted. The link appears only when the quoted text was found in the source; a quote the model invented is dropped.

## When Generation Fails

A failed artifact shows the reason. The common ones:

- **The output did not match the type's format.** For JSON types, the output is validated against the type's schema. If it fails, the model is asked once to repair it; if the repair fails too, the artifact fails with the validation error. Try again, use a stronger model, or select fewer sources.
- **The answer was cut off.** The model ran out of output tokens. Select fewer sources or ask for something shorter.
- **No model is configured.** Set a default chat model under **Models**. Comics also need an image model, videos a text-to-speech model.
- **The sandbox is off or Docker is unreachable** (data analysis). See **Settings → Studio outputs**.

---

## Artifact Types

**Manage → Artifact types** lists the types the Generate menu offers. A type is a definition, not code:

| Field | Meaning |
|-------|---------|
| Identifier | A stable name such as `glossary`. Cannot be changed later. |
| Title, Description | What the Generate menu shows. |
| Prompt | What you want the model to produce. The sources and the format rules are added for you. |
| Output format | Markdown, a Mermaid diagram, JSON, or HTML (an interactive page). |
| Displayed as | The renderer: Document, Diagram, Timeline, Slides, Table, Flashcards, Quiz, Raw JSON, or one of the produced outputs (Infographic, Comic, Video, Interactive page, Excalidraw diagram, Data analysis, File edit). A type with a produced renderer is produced exactly like the built-in one, so its schema must match. |
| JSON Schema | For JSON types: the shape the output must have. |
| Model | Optional. The default chat model is used when unset. |

You can edit the built-in types or add your own. A new Markdown type needs only a prompt. A JSON type shown with one of the built-in renderers must produce the shape that renderer reads; the simplest way is to copy the schema of the matching built-in type.

**Restore built-in types** brings back built-in types you deleted. Types you edited or created are not touched; to reset an edited built-in type, delete it and restore.

Deleting a type does not delete artifacts already generated from it.
