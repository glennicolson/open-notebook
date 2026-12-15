# More Ways to Add Sources

Besides the [Add Source wizard](adding-sources.md) and [connectors](connectors.md), a notebook's **Add Source** menu has:

- **Crawl a website**: a site, or a section of it, as sources.
- **Paste rich content**: something copied from a page, a document or an email, with its headings, lists, tables and links.
- **Add a folder**: a folder from your computer with its sub-folders, each file tagged with the folders it was in.
- **Check for updates**: refresh sources that came from the web or a connector, now or on a schedule.

And in **Settings → Sources & connectors**: how images are read, and **Import from Google Takeout**.

---

## Crawl a website

**Add Source → Crawl a website**, then:

| Setting | Meaning |
|---|---|
| **Start address** | The first page |
| **Link depth (0–5)** | How many links away from the start page to go. 0 reads only the start page |
| **Max pages (1–200)** | Stop after this many pages |
| **Stay in the same section** | Only follow links under the start address's path: from `https://example.org/docs/` it reads `/docs/...`, not `/blog/...` |
| **Delay (seconds)** | Time between two requests, at least 0.5 s |
| **Add as** | **One source per page**, or **One combined source** with a section per page |

The crawl runs in the background; the sources appear as it finishes. It is polite and contained:

- It reads `robots.txt` first and skips what it disallows, and waits the site's `Crawl-delay` when that is longer than yours.
- It makes one request at a time and stays on the start address's host (`www.` or not). A redirect to another site is not followed. Pages marked `nofollow` and links with `rel="nofollow"` are not followed.
- Only web pages are read; images, PDFs, archives and scripts are skipped.
- When the start address is on the public internet, every page must be too: links or redirects to this machine or your network are refused. You can still crawl an intranet wiki by starting from its own address.

Pages that need JavaScript to show their text are read as the server receives them; if the result is empty, add the important pages one by one with a [URL engine](content-processing-engines.md) that renders JavaScript.

---

## Paste rich content

**Add Source → Paste rich content** and paste (Cmd+V or Ctrl+V). When the clipboard carries formatting (from a browser, Word, Google Docs, an email), the source keeps the headings, lists, tables, emphasis and links as Markdown. Scripts, forms, embedded frames and images are dropped, and only `http`, `https` and `mailto` links are kept. The first heading becomes the title unless you type one. Plain text and Markdown work too. Up to 2 million characters.

---

## Add a folder

**Add Source → Add a folder**, then drop a folder on the box, or click **Choose a folder**. Every supported file inside (sub-folders included) is uploaded as a source, and tagged with the folders it was in: `Research/2024/paper.pdf` gets the tags `Research` and `Research/2024`, so you can filter by either on the Sources page. Hidden files and unsupported file types are skipped; up to 200 files at a time.

To keep a folder on the server in sync instead, use a [folder feed](feeds-and-briefings.md) or, for an Obsidian vault, the [Obsidian connector](connectors.md#obsidian-vault).

---

## Images, photos and scans

PNG, JPEG, WebP, HEIC/HEIF (iPhone photos), GIF (first frame), TIFF and BMP files can be added like any other file. How their text is read is set in **Settings → Sources & connectors → Image sources**:

- **Model that describes images**: a chat model that can see images (for example a GPT-4o-class, Claude, Gemini or a local vision model such as Qwen-VL or Llama 3.2 Vision). It transcribes the text in the image and describes what it shows (charts, diagrams, photos). The image is sent to that model's provider, scaled down to at most 2048 pixels on its longest side.
- **Also read text with local OCR**: reads the text on the server, sending nothing anywhere. When a model is set too, the OCR text is given to it as a hint. Local OCR needs the optional OCR package (below); the card says whether it is installed.

With neither, adding an image fails with a message saying what to set up. When Docling is the document engine (**Settings → Content Processing**), Docling reads images as before and these settings are not used.

**Installing local OCR.** It uses RapidOCR (ONNX Runtime and OpenCV; the recognition models come inside the package, nothing is downloaded when it runs). From source: `uv sync --extra ocr`, then restart the API and the worker. The standard Docker image does not include it, to keep the image small; use a vision model there, or build your own image with the extra.

---

## Kindle books

DRM-free MOBI, AZW and AZW3 files are read directly (no Calibre needed): the book's text becomes Markdown with its chapters and headings, and the book's own title is used. Books with DRM are refused with a message. The rare Huffman-compressed (HUFF/CDIC) books are refused too: convert them to EPUB first.

---

## Check sources for updates

A source that came from somewhere that can change can be checked again: a web page, a crawled page or site, a feed item, a file in a watched folder, a Zotero item, or a connector item. Uploaded files and typed or pasted text have nothing to check.

- **One source**: open it, **Details** tab, **Origin and updates → Check for updates**. The panel shows where the source came from, when it was last checked and changed, and the recent changes.
- **The whole notebook**: **Add Source → Check for updates**. **Check automatically** sets the notebook's policy: **Off**, **Daily** or **Weekly** (at 03:30 UTC; weekly on Sundays). **Check all now** checks every source of the notebook at once.

A check costs as little as the origin allows: a web page is asked "changed since?" with the `ETag` / `Last-Modified` it sent last time, a folder file is compared by its hash, Zotero and connectors by the item's version. Only when something changed is the content extracted again, and only when the extracted text differs is the source updated.

**An update is made in place**: the source keeps its id, its notebooks, notes that mention it and chats that cite it, and it is embedded again if it was embedded. Insights are not regenerated; run a transformation again if you want them to follow. The parts of the old text that changed are recorded, and a [verified citation](verified-citations.md) that pointed into a changed passage is recorded as possibly stale (`stale_passages` on its verification). The chat then marks that citation with a clock icon, **May be out of date**, and the answer's citation summary counts such citations; verifying the answer again checks it against the new text and clears the mark.

Scheduled checks run in the background worker, like feeds.

---

## Import from Google Takeout

You can bring your NotebookLM (Gemini Notebook) notebooks over:

1. Go to [takeout.google.com](https://takeout.google.com/), click **Deselect all**, tick **NotebookLM** (in a Google Workspace it may be called Gemini Notebook, and your administrator may need to allow it), and export. Download the zip.
2. In Open Notebook: **Settings → Sources & connectors → Import from Google Takeout**, choose the zip, **Import**.

Each notebook in the export becomes a notebook here:

| In the export | Becomes |
|---|---|
| Sources (HTML text, text, Markdown, PDF and Office files) | Sources, processed in the background |
| Links listed in the notebook's metadata | Web sources (public addresses only) |
| Notes | Notes |
| Chat history, saved responses | Notes |
| Audio Overviews | Not imported (listed as skipped) |
| Anything else | Listed as skipped, with the reason |

Google does not document the export's layout and has changed it before, so the importer is tolerant: it looks for the notebooks under the `NotebookLM` (or `Gemini Notebook`) folder and recognizes the parts by folder name. If your export imports badly, the skipped list says what it did not understand.

---

## Transcripts with timestamps

When an audio or video file is transcribed with a speech-to-text model that returns timed segments (OpenAI Whisper, Groq, a local Whisper server...), the segments are stored with the source (`transcript_segments`: start, end and text of each, in seconds), so a passage can be traced to the moment it was said. Long recordings split into parts get times counted from the start of the whole recording. Providers that return plain text only give no segments.

---

## Search only tables or figures

When Docling processes a document, its tables (as Markdown tables, with the table's caption) and figures (with their captions) are stored as separate search chunks of type `table` and `figure`. Search can be limited to them through the API: `POST /api/search` with `"chunk_types": ["table"]`. Sources processed before this version have only `text` chunks until they are embedded again.

Related: [Connectors](connectors.md), [Feeds and Briefings](feeds-and-briefings.md), [Security → Links the server fetches](../5-CONFIGURATION/security.md#links-the-server-fetches).
