# Study Mode

Study Mode turns a notebook's sources into flashcards and quizzes, and schedules flashcard reviews so that you see each card shortly before you would forget it.

---

## Getting Cards

1. In a notebook, open **Studio** and generate **Flashcards** (see [Studio and Artifacts](studio-artifacts.md)).
2. The cards are added to the notebook's deck. Each one remembers the source and passage it came from.

You can also write cards yourself: **Study → Cards → Add card**.

Generating flashcards again adds a new set. Regenerating an existing flashcards artifact replaces its cards that you have never reviewed and keeps the ones you have.

## Reviewing

Open **Study** in the sidebar. The page shows how many cards are due now, how many are new, what you reviewed today and your streak, overall and for each notebook.

Click **Study all due cards**, or **Study** on one notebook.

1. Read the front and try to answer.
2. **Show answer** (Space or Enter).
3. Grade yourself:

| Key | Grade | Use it when |
|-----|-------|-------------|
| 1 | Again | You did not remember. |
| 2 | Hard | You remembered, with effort. |
| 3 | Good | You remembered. |
| 4 | Easy | It was effortless. |

Each grade shows when the card will come back. **Source passage** under the answer opens the source at the passage the card was made from.

At most 20 new cards are introduced per day. Cards that are due are never held back.

### Scheduling

Scheduling uses **FSRS** (the Free Spaced Repetition Scheduler, version 6, with its default parameters) and aims for 90% recall. A new card goes through two short learning steps (1 minute, then 10 minutes) before it gets an interval in days. A card you forget goes back through one 10-minute step.

The parameters are the published defaults. They are not tuned to your own review history, and intervals are not randomised.

## Managing Cards

**Study → Cards** on a notebook lists its cards. You can:

- **Edit** a card. It keeps its schedule.
- **Suspend** a card to take it out of reviews without deleting it, and **resume** it later.
- **Delete** a card.

## Statistics

The Study page shows reviews per day for the last 30 days, the total, and **retention**: the share of reviews of already-learned cards that you graded Hard, Good or Easy.

The **streak** counts consecutive days with at least one review, in your browser's time zone. It survives until the end of the day after your last review.

---

## Quizzes

Generate a **Quiz** from Studio. Open it to answer its questions:

- **Multiple choice**: pick one option.
- **Short answer** and **fill in the blank**: type the answer. Case, punctuation and small typos are forgiven.

**Submit answers** shows your score. Tick **Show mistakes only** to review what you missed: each question shows your answer, the expected answer, an explanation, and a link to the source passage. **Try again** starts over. Your best score is shown above the quiz.

Typed answers are compared as text, so a correct answer worded very differently from the expected one is marked wrong. Read the explanation before trusting the score.

---

## Exporting

On the Study page, the download button next to a notebook exports its deck:

- **Anki deck (.apkg)**: import it in Anki with *File → Import*. Cards arrive as new cards; your review history here is not transferred. Suspended cards stay suspended.
- **Spreadsheet (.csv)**: front, back, tags, source, quoted passage, state and due date.
