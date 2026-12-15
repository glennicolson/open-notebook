# Verified Citations

After a chat or Ask answer finishes, Open Notebook checks each citation against the text the model was given and marks the result on the citation.

This page explains what the marks mean and, just as important, what they do not.

---

## What You See

Each citation carries a small mark:

| Mark | Meaning |
|------|---------|
| Green check | **Verified.** The cited item contains a passage with the same content words as the sentence. |
| Amber warning triangle | **Partly supported.** Some of the sentence is in the cited passage; some is not, or a number differs. |
| Red cross | **Unsupported.** No passage of the cited item matches the sentence. |
| Grey slashed circle | **Not found.** The cited item was not in the context the model was given, so the citation cannot be checked. |
| Amber clock (beside the other mark) | **May be out of date.** The source was [re-synced](more-ways-to-add-sources.md) after the answer and the cited passage changed. Verify the answer again to check it against the new text. |

Under the answer, a summary line reads, for example, **7 of 9 cited statements verified**, followed by counts for anything flagged: partly supported, unsupported, citations not found, quotes not found, citations that may be out of date, and uncited statements.

**Underline unsupported and uncited statements** switches on a wavy underline for those sentences in the answer.

**Click a citation** to open the source at the passage that supports the sentence. The passage is highlighted and scrolled into view. When there is no supporting passage, the source opens at the top as before.

---

## What "Verified" Means

The check is mechanical. For each sentence that has a citation, it:

1. takes the text of the cited items, as it was supplied to the model;
2. looks for the passage that shares the most meaningful words with the sentence, giving numbers extra weight;
3. looks up any quoted text, word for word.

A sentence is **verified** when a passage covers most of its content words. With an embedding model configured, a passage that says the same thing in different words can also count.

## What It Does Not Mean

- **It does not mean the statement is true.** A source can be wrong, and the check never looks beyond your sources.
- **It does not check reasoning.** A sentence can reuse a passage's words and still draw a conclusion the passage does not support. The check does not detect negation: "the lamp was not lit in 1874" matches a passage saying it was.
- **It can be too strict.** A faithful paraphrase in different words may be marked partly supported or unsupported, especially without an embedding model.
- **Uncited is a hint, not a verdict.** A sentence is flagged as uncited when it looks factual (it contains a number or names) and has no citation. Plenty of true, harmless sentences match that description.
- **It is tuned for English.** Other languages work, with less accuracy.

Treat a green check as "the citation points at relevant text" and read the passage when the claim matters. Treat a red cross as "check this one first".

---

## Settings

**Settings → Citation verification**:

- **Verify citations**: on by default. Needs no model call.
- **Use embedding similarity**: on by default; used only when an embedding model is configured. Adds one embedding request per answer.
- **Flag uncited statements**: on by default.
- **Ask a model when the check is unsure**: off by default. Sends cited sentences and their passages to a language model for a second opinion. It costs tokens, and the model can be wrong too. You can choose which model.

---

## Limits

- Answers written before this feature have no marks.
- In notebook chat, the check uses the context selection at the moment the answer finishes. If you change the selection while an answer is streaming, the check may not match what the model saw.
- If a source is edited or re-processed later, the highlight may no longer line up; the source then opens without one.
- A citation of an insight opens the insight; passage highlighting applies to source text.

See [Citations](citations.md) for how citations work in general.
