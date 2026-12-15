"""The agents' ``run_data_analysis`` tool, backed by the Studio code sandbox.

The agent's model writes the Python itself (``code``) and may pass a small
CSV or JSON table (``data``), which the code reads from ``input/data.csv`` or
``input/data.json``. The code runs through :func:`run_python`, so every
sandbox rule applies: off until **Settings → Studio outputs → Run AI-written
code** is on, Docker and the sandbox image required, no network, limits on
time, memory and output, and one run at a time (a busy sandbox is reported
to the model instead of queueing inside a chat turn).

Charts the code saves as PNG files are shown in the agent chat as
``chart`` attachments (inline images); the model gets the printed output,
the result table and the names of the charts.
"""

import base64
import json
from typing import Any, Dict, List

from open_notebook.exceptions import ConfigurationError, InvalidInputError

MAX_CHARTS = 4
MAX_CHART_BYTES = 3 * 1024 * 1024
MAX_TABLE_ROWS = 50
MAX_STDOUT_CHARS = 8000


def _input_files(data: Any) -> Dict[str, bytes]:
    if not isinstance(data, str) or not data.strip():
        return {}
    text = data.strip()
    if text[:1] in ("{", "["):
        try:
            json.loads(text)
            return {"data.json": text.encode("utf-8")}
        except ValueError:
            pass
    return {"data.csv": text.encode("utf-8")}


def _table_text(table: Dict[str, Any]) -> str:
    rows: List[List[Any]] = [table.get("columns") or []]
    rows.extend((table.get("rows") or [])[:MAX_TABLE_ROWS])
    lines = [" | ".join(str(cell) for cell in row) for row in rows]
    more = len(table.get("rows") or []) - MAX_TABLE_ROWS
    if more > 0:
        lines.append(f"... {more} more rows")
    return "\n".join(lines)


async def agent_analysis_runner(ctx: Any, args: Dict[str, Any]) -> str:
    """Run the model's Python in the sandbox; return what the model should read."""
    from open_notebook.artifacts.settings import load_output_settings
    from open_notebook.sandbox.service import run_python

    if not (await load_output_settings()).sandbox_enabled:
        raise ConfigurationError(
            "Data analysis runs AI-written code in a sandbox, which is off. The "
            "person can turn it on under Settings → Studio outputs (Docker is "
            "required)."
        )
    code = str(args.get("code") or "").strip()
    if not code:
        raise InvalidInputError(
            "Pass the Python to run in `code`. It can read `input/data.csv` or "
            "`input/data.json` (from `data`), print results, save charts with "
            "matplotlib as PNG files in the working directory, and set "
            "`result_table = [[header...], [row...], ...]` for a table."
        )
    files = _input_files(args.get("data"))
    result = await run_python(code, files)

    parts: List[str] = []
    if result.ok:
        parts.append("The code ran in the sandbox.")
    else:
        parts.append(f"The code failed: {result.error or 'unknown error'}")
        if result.stderr:
            parts.append(f"stderr:\n{result.stderr[-2000:]}")
    if result.stdout:
        parts.append(f"Printed output:\n{result.stdout[-MAX_STDOUT_CHARS:]}")
    if result.table:
        parts.append(f"Result table:\n{_table_text(result.table)}")

    shown: List[str] = []
    for name, png in list(result.images.items())[:MAX_CHARTS]:
        if len(png) > MAX_CHART_BYTES:
            continue
        ctx.attachments.append(
            {
                "kind": "chart",
                "name": name,
                "title": str(args.get("task") or "")[:200],
                "png_base64": base64.b64encode(png).decode("ascii"),
            }
        )
        shown.append(name)
    if shown:
        parts.append(
            "Charts shown to the person in the chat: "
            + ", ".join(shown)
            + ". Refer to them; do not paste image data."
        )
    return "\n\n".join(parts)
