"""Built-in artifact types, seeded into the database on first use.

A type is data, not code: a prompt, an output format, a JSON Schema for JSON
output and the id of the frontend renderer that draws it. Users edit these
records or add their own; nothing here is special-cased by the pipeline.
"""

from typing import Any, Dict, List

_PASSAGE_FIELDS: Dict[str, Any] = {
    "source_id": {
        "type": "string",
        "description": "id attribute of the source this came from",
    },
    "quote": {
        "type": "string",
        "description": "Short passage copied word for word from that source",
    },
}

BUILTIN_TYPES: List[Dict[str, Any]] = [
    {
        "name": "mind_map",
        "title": "Mind map",
        "description": "The main ideas of the sources as a branching diagram.",
        "output_format": "mermaid",
        "renderer": "mermaid",
        "prompt": (
            "Draw a Mermaid `mindmap` of the sources. The first line is `mindmap`. The second line "
            "is the root: the overall subject, in a few words. Under it, indent two spaces per "
            "level: 4 to 7 main branches, each with 2 to 5 sub-branches, at most three levels "
            "deep. Each node is a short phrase of plain words."
        ),
    },
    {
        "name": "timeline",
        "title": "Timeline",
        "description": "Dated events from the sources, in order.",
        "output_format": "json",
        "renderer": "timeline",
        "prompt": (
            "Extract the dated events the sources describe and list them in chronological order. "
            "Use the date as the source gives it (a year, a month, a full date or a period). "
            "Include only events the sources actually date."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "events"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "events": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["date", "title"],
                        "properties": {
                            "date": {"type": "string", "minLength": 1},
                            "title": {"type": "string", "minLength": 1},
                            "description": {"type": "string"},
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
            },
        },
    },
    {
        "name": "slide_deck",
        "title": "Slide deck",
        "description": "A short presentation of the sources, with speaker notes.",
        "output_format": "json",
        "renderer": "slides",
        "prompt": (
            "Write a presentation of the sources: 6 to 12 slides. Each slide has a short title "
            "and 2 to 5 bullets of one line each. Put what the presenter would say in `notes`. "
            "Start with what the material is about and end with the main takeaways."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "slides"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "subtitle": {"type": "string"},
                "slides": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["title", "bullets"],
                        "properties": {
                            "title": {"type": "string", "minLength": 1},
                            "bullets": {"type": "array", "items": {"type": "string"}},
                            "notes": {"type": "string"},
                        },
                    },
                },
            },
        },
    },
    {
        "name": "briefing",
        "title": "Briefing document",
        "description": "A structured summary for someone who has not read the sources.",
        "output_format": "markdown",
        "renderer": "markdown",
        "prompt": (
            "Write a briefing document: a one-paragraph executive summary, then the key points "
            "under clear headings, then open questions or disagreements between the sources, if "
            "any. Be specific: names, numbers and dates from the sources."
        ),
    },
    {
        "name": "study_guide",
        "title": "Study guide",
        "description": "Key concepts, terms and review questions.",
        "output_format": "markdown",
        "renderer": "markdown",
        "prompt": (
            "Write a study guide: the key concepts with a short explanation each, a glossary of "
            "important terms, and 8 to 12 review questions (without answers) that test "
            "understanding and not recall of wording."
        ),
    },
    {
        "name": "faq",
        "title": "FAQ",
        "description": "The questions a reader would ask, answered from the sources.",
        "output_format": "markdown",
        "renderer": "markdown",
        "prompt": (
            "Write an FAQ: 8 to 15 questions a newcomer would ask about this material, each as a "
            "`###` heading followed by an answer of two to four sentences drawn from the sources."
        ),
    },
    {
        "name": "comparison_table",
        "title": "Comparison table",
        "description": "The things the sources discuss, compared side by side.",
        "output_format": "json",
        "renderer": "table",
        "prompt": (
            "Compare the main items the sources discuss (options, approaches, products, periods, "
            "authors: whatever the material is about). The first column names the item; the "
            "other columns are the 3 to 6 dimensions that matter most. Every row has one cell "
            "per column. Write 'not stated' where the sources say nothing."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "columns", "rows"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "columns": {
                    "type": "array",
                    "minItems": 2,
                    "items": {"type": "string"},
                },
                "rows": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
    {
        "name": "flashcards",
        "title": "Flashcards",
        "description": "Question and answer cards for spaced-repetition review.",
        "output_format": "json",
        "renderer": "flashcards",
        "prompt": (
            "Write 12 to 25 flashcards covering the most important facts and concepts. One fact "
            "per card. The front is a specific question; the back is a short answer. Avoid "
            "yes/no questions and cards that can only be answered by remembering the wording. "
            "For every card give the `source_id` it came from and a `quote` that shows the answer."
        ),
        "json_schema": {
            "type": "object",
            "required": ["cards"],
            "properties": {
                "title": {"type": "string"},
                "cards": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["front", "back"],
                        "properties": {
                            "front": {"type": "string", "minLength": 1},
                            "back": {"type": "string", "minLength": 1},
                            "tags": {"type": "array", "items": {"type": "string"}},
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
            },
        },
    },
    {
        "name": "quiz",
        "title": "Quiz",
        "description": "Multiple-choice, short-answer and fill-in-the-blank questions.",
        "output_format": "json",
        "renderer": "quiz",
        "prompt": (
            "Write a quiz of 8 to 12 questions mixing three types. `multiple_choice`: four "
            "`options`, and `answer` is exactly one of them. `short_answer`: `answer` is a few "
            "words. `fill_blank`: `question` is a sentence with ___ where the missing words go, "
            "and `answer` is those words. Give a one-sentence `explanation` for each, the "
            "`source_id` it came from and a `quote` that shows the answer."
        ),
        "json_schema": {
            "type": "object",
            "required": ["questions"],
            "properties": {
                "title": {"type": "string"},
                "questions": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["type", "question", "answer"],
                        "properties": {
                            "type": {
                                "enum": [
                                    "multiple_choice",
                                    "short_answer",
                                    "fill_blank",
                                ]
                            },
                            "question": {"type": "string", "minLength": 1},
                            "options": {"type": "array", "items": {"type": "string"}},
                            "answer": {"type": "string", "minLength": 1},
                            "explanation": {"type": "string"},
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
            },
        },
    },
]


# --- Studio outputs beyond text (ADR-033) ------------------------------------
# These types are drawn or produced on the server after the model's JSON is
# validated: the renderer id picks the producer in
# open_notebook/artifacts/producers.py. Their prompts and schemas are as
# editable as the ones above; the producer reads only the fields it needs.

_INFOGRAPHIC_ICONS = [
    "book", "building", "chart", "check", "clock", "flask", "gear", "globe",
    "heart", "idea", "leaf", "money", "people", "shield", "target", "warning",
]  # fmt: skip

_SLIDE_ITEM: Dict[str, Any] = {
    "type": "object",
    "required": ["title", "bullets", "narration"],
    "properties": {
        "title": {"type": "string", "minLength": 1},
        "bullets": {"type": "array", "items": {"type": "string"}},
        "narration": {"type": "string", "minLength": 1},
        **_PASSAGE_FIELDS,
    },
}

BUILTIN_TYPES += [
    {
        "name": "report",
        "title": "Report",
        "description": "A full written report on the sources, ready to export to Word or PDF.",
        "output_format": "markdown",
        "renderer": "markdown",
        "prompt": (
            "Write a report on the sources: a title (`#`), an executive summary, an "
            "introduction, sections with `##` headings covering the main findings with "
            "specific names, numbers and dates, a conclusion, and a short list of open "
            "questions. Use tables where they help compare things."
        ),
    },
    {
        "name": "infographic",
        "title": "Infographic",
        "description": "A one-page visual summary: key numbers, sections with icons, a takeaway.",
        "output_format": "json",
        "renderer": "infographic",
        "prompt": (
            "Plan an infographic of the sources. Give a short title and subtitle, up to "
            "four key numbers (a value such as '42%' or '1969' and a short label), three "
            "to six sections (a heading of a few words, one or two plain sentences, and the "
            "best-fitting icon), and a one-sentence takeaway. Every key number and section "
            "gives the `source_id` it came from and a `quote` that shows it. Describe, in "
            "`illustration_prompt`, one simple illustration that would suit the header "
            "(no text in it)."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "sections"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "subtitle": {"type": "string"},
                "palette": {"enum": ["teal", "plum", "gold", "sage"]},
                "key_numbers": {
                    "type": "array",
                    "maxItems": 4,
                    "items": {
                        "type": "object",
                        "required": ["value", "label"],
                        "properties": {
                            "value": {"type": "string", "minLength": 1},
                            "label": {"type": "string", "minLength": 1},
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
                "sections": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 8,
                    "items": {
                        "type": "object",
                        "required": ["heading", "text"],
                        "properties": {
                            "heading": {"type": "string", "minLength": 1},
                            "text": {"type": "string", "minLength": 1},
                            "icon": {"enum": _INFOGRAPHIC_ICONS},
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
                "takeaway": {"type": "string"},
                "illustration_prompt": {"type": "string"},
            },
        },
    },
    {
        "name": "comic",
        "title": "Comic",
        "description": "A short comic that tells what the sources say. Needs an image model.",
        "output_format": "json",
        "renderer": "comic",
        "prompt": (
            "Write a comic of 4 to 8 panels that explains the most important idea of the "
            "sources to a curious reader. Describe one consistent visual `style` (drawing "
            "technique, colours, mood). List the recurring `characters` with a precise "
            "visual description each (age, clothes, hair, colours) so every panel draws them "
            "the same way. For each panel give the `scene` to draw (who, where, what they "
            "do; no text in the picture), an optional short `caption`, and at most three "
            "short lines of `dialogue`. Facts must come from the sources: give the "
            "`source_id` and a `quote` for each panel that states one."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "style", "panels"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "style": {"type": "string", "minLength": 1},
                "characters": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "description"],
                        "properties": {
                            "name": {"type": "string", "minLength": 1},
                            "description": {"type": "string", "minLength": 1},
                        },
                    },
                },
                "panels": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 12,
                    "items": {
                        "type": "object",
                        "required": ["scene"],
                        "properties": {
                            "scene": {"type": "string", "minLength": 1},
                            "caption": {"type": "string"},
                            "dialogue": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "required": ["speaker", "text"],
                                    "properties": {
                                        "speaker": {"type": "string"},
                                        "text": {"type": "string"},
                                    },
                                },
                            },
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
            },
        },
    },
    {
        "name": "video_overview",
        "title": "Video overview",
        "description": "A narrated slideshow video (MP4). Needs a text-to-speech model.",
        "output_format": "json",
        "renderer": "video",
        "prompt": (
            "Write a narrated slideshow of the sources. Each slide has a short title, 1 to 4 "
            "bullets of a few words and the `narration` a presenter speaks over it: natural "
            "spoken sentences, no lists, no markdown. Start with what the material is about "
            "and end with the takeaways. Give the `source_id` and a `quote` for each slide "
            "that states a fact."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "slides"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "subtitle": {"type": "string"},
                "slides": {"type": "array", "minItems": 1, "items": _SLIDE_ITEM},
            },
        },
    },
    {
        "name": "interactive_site",
        "title": "Interactive page",
        "description": "A single interactive web page (explainer, quiz or timeline explorer).",
        "output_format": "html",
        "renderer": "site",
        "prompt": (
            "Build one self-contained interactive web page that teaches the sources: for "
            "example an explainer with expandable sections, a self-check quiz with instant "
            "feedback, or a timeline explorer. Pick what suits the material unless the user "
            "asks for one. Write clean, accessible HTML with inline CSS and inline "
            "JavaScript only: no external scripts, fonts, images or links, no network "
            "requests, no forms that submit anywhere. End the page with a 'Sources' section "
            "that quotes the passages you used, each as "
            '<blockquote data-source-id="SOURCE ID">exact quote</blockquote>.'
        ),
    },
    {
        "name": "diagram",
        "title": "Diagram",
        "description": "An editable Excalidraw diagram of how the ideas connect.",
        "output_format": "json",
        "renderer": "diagram",
        "prompt": (
            "Draw a diagram of how the main things in the sources connect: a process, a "
            "system, causes and effects, or how concepts relate. Use 5 to 20 nodes with "
            "short labels (`kind`: process for steps, entity for things or actors, decision "
            "for choices, note for side remarks) and edges with a short label where it "
            "helps. Node ids are short slugs. Give the `source_id` and a `quote` for each "
            "node that the sources state."
        ),
        "json_schema": {
            "type": "object",
            "required": ["title", "nodes", "edges"],
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "direction": {"enum": ["right", "down"]},
                "nodes": {
                    "type": "array",
                    "minItems": 2,
                    "items": {
                        "type": "object",
                        "required": ["id", "label"],
                        "properties": {
                            "id": {"type": "string", "minLength": 1},
                            "label": {"type": "string", "minLength": 1},
                            "kind": {"enum": ["process", "entity", "decision", "note"]},
                            **_PASSAGE_FIELDS,
                        },
                    },
                },
                "edges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["from", "to"],
                        "properties": {
                            "from": {"type": "string"},
                            "to": {"type": "string"},
                            "label": {"type": "string"},
                        },
                    },
                },
            },
        },
    },
    {
        "name": "data_analysis",
        "title": "Data analysis",
        "description": "Ask a question about a CSV or Excel source: code, chart and table. Needs the sandbox.",
        "output_format": "json",
        "renderer": "analysis",
        "prompt": (
            "Write Python that answers the user's question about the data file. Use pandas "
            "to read it from the path given, compute the answer, put the result table in a "
            "pandas DataFrame named `result_table` (at most 50 rows) and, when a chart helps, "
            "draw one with matplotlib and save it with `plt.savefig('chart.png', dpi=120, "
            "bbox_inches='tight')`. Print the key numbers. No network access, no files other "
            "than the input and chart.png."
        ),
        "json_schema": {
            "type": "object",
            "required": ["code"],
            "properties": {
                "code": {"type": "string", "minLength": 1},
                "approach": {"type": "string"},
            },
        },
    },
    {
        "name": "file_edit",
        "title": "Edit a file",
        "description": "Change a Word, Excel or PDF-form file as you ask; you get a new file.",
        "output_format": "json",
        "renderer": "file_edit",
        "prompt": (
            "Make the changes the user asks for to the document described below, and only "
            "those. Keep everything else as it is. Return the edits in the format given, "
            "plus a one-paragraph `summary` of what you changed."
        ),
        "json_schema": {
            "type": "object",
            "required": ["edits"],
            "properties": {
                "summary": {"type": "string"},
                "edits": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
]
