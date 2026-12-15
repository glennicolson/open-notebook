"""Example Open Notebook plugin: estimate the reading time of a text.

Load it with:

    OPEN_NOTEBOOK_PLUGINS_DIR=/path/to/examples/plugins
    OPEN_NOTEBOOK_PLUGINS=reading_time

The agents then have a tool ``plugin_reading_time__estimate``. It only reads
the text it is given, so it declares ``risk="read"`` (allowed without asking
by default). See docs/7-DEVELOPMENT/plugins.md.
"""

from typing import Any, Dict

from pydantic import BaseModel, Field

WORDS_PER_MINUTE = 230


class EstimateArgs(BaseModel):
    text: str = Field(..., description="The text to measure", max_length=200_000)


async def estimate(ctx: Any, args: Dict[str, Any]) -> str:
    words = len(args["text"].split())
    minutes = max(1, round(words / WORDS_PER_MINUTE))
    return f"{words} words, about {minutes} minute(s) of reading."


def register(api: Any) -> None:
    api.add_tool(
        "estimate",
        "Estimate how long a text takes to read.",
        EstimateArgs,
        estimate,
        risk="read",
        label="Reading time",
    )
