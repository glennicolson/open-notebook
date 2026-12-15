# Citations - Verify AI Answers

Chat and Ask answers include references to the items they are based on, so you can check a claim against your own material.

---

## What a Citation Points To

The model is told to cite items by their record ID, such as `source:abc123`, `note:def456` or `insight:ghi789`. A citation always points to a **whole item**:

- a **source** (its full extracted text),
- a **note**, or
- an **insight** (a transformation's output for a source).

The citation itself names the whole item. After an answer finishes, Open Notebook checks each citation and, where it finds the supporting passage, a click opens the source with that passage highlighted: see [Verified Citations](verified-citations.md).

## Where You See Them

- **Notebook chat and source chat**: inline numbers like **[1]**, with a **References** list at the end of the answer. Click a number or a reference to open the item in a dialog.
- **Ask**: inline links in the answer; click one to open the item.
- **Notes**: a note's preview shows a compact citation (`[source]`, `[note]`, `[insight]`) instead of the marker the model wrote; click one to open the item. The note card in the notes column shows the same compact citation as plain text. Note that a citation written inside a code block stays exactly as typed.

If a cited item was deleted after the answer was written, the dialog says *This content no longer exists*.

Transformations don't produce citations; an insight is the transformation's output for one known source.

---

## Opening a Citation in the Original

When a citation opens a source with its passage highlighted, and the source came from a PDF, an audio or video file, or a YouTube video, you can also see the passage in the original.

### PDF files

The source dialog opens on **Original PDF**: the uploaded PDF, at the page holding the passage, with the passage highlighted. Use the arrows to move between pages, and **Extracted text** to switch back to the text Open Notebook extracted (with the same passage highlighted).

The passage is found by its words, ignoring line breaks, hyphenation and punctuation; when the first words match but the rest was reflowed differently, the highlight starts at the right place but may cover a little more or less than the passage. If the passage can't be found in the PDF (for example a scanned PDF without a text layer, or a passage from a table the extractor rearranged), or the file was removed, the dialog says so and shows the extracted text instead.

Only uploaded PDFs have this view; PDFs added by URL show the extracted text.

### Audio, video and YouTube

When a recording is transcribed, Open Notebook keeps the time of each transcript segment, if the transcription has one:

- **YouTube videos**: always, from the video's transcript.
- **Uploaded audio and video files**: when the Speech-to-Text model returns timed segments. OpenAI-style Whisper models do; models that return plain text only (such as `gpt-4o-transcribe`) give no timestamps.
- **Voice recordings** (**Record**, see [Voice and mobile](voice-and-mobile.md)): from the recording's transcript.

When the transcription names who spoke (providers with speaker labels), the citation shows the speaker next to the time, for example `12:34 · Speaker 2`.

A cited passage from such a source then shows when it was said:

- **Uploaded audio or video**: the source dialog shows a player that starts at the passage. Click the `12:34` chip to jump back there. The file is downloaded in full before it plays, so a long video takes a moment.
- **YouTube**: the embedded video starts at the passage, and **Open at 12:34** opens it on YouTube at that point.

Sources transcribed before this feature have no timestamps; to get them, add the file or video again as a new source.

The timestamps are stored with the source (its transcript segments) and deleted with it. The player only plays files inside the uploads folder, and only audio and video files.

---

## Checking a Claim

1. Click the citation next to the claim.
2. Read the opened item and find the supporting text.
3. If you can't find it, ask a follow-up in notebook chat (or the source's own chat): "Where exactly in that source does it say this? Quote the passage." Ask answers can't be followed up; take the question to chat with the cited source in context.

Things that make citations more reliable:

- **Ask for them.** "Cite the source for each claim" in your question.
- **Put the right content in context.** In notebook chat, a source at *Insights only* can only be cited through its title and insights. If you need claims backed by the full text, set it to *Full content*.
- **Prefer specific questions.** Broad summaries tend to cite less.

The model chooses what to cite, so a citation can be missing or point to the wrong item. Treat citations as a pointer to check, not as proof.

---

## Keeping Cited Answers

- **Save to note** (notebook chat) and **Save to Notebooks** (Ask) save the answer text, including its references. See [Working with Notes](working-with-notes.md).
- **Copy to clipboard** copies the answer text.

There is no export or share feature for citations.
