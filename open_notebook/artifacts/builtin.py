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
