#!/usr/bin/env python3
"""Write the API's OpenAPI schema to a file, without starting a server.

The frontend's API types are generated from this file
(`npm run generate:api` in frontend/), so the schema is committed and CI fails
when it no longer matches the code (see "Generated API types" in
docs/7-DEVELOPMENT/change-playbooks.md).

Importing `api.main` builds the FastAPI app but does not run its lifespan, so
no database, worker or network is needed.

Usage:
    uv run python scripts/export_openapi.py            # write the default file
    uv run python scripts/export_openapi.py --check    # exit 1 if it is stale
    uv run python scripts/export_openapi.py -o out.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "frontend" / "src" / "lib" / "api" / "openapi.json"


def build_schema() -> dict:
    """The app's OpenAPI document, as FastAPI would serve it at /openapi.json."""
    # Run from anywhere: `api` and `open_notebook` are imported from the repo.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    # A developer's .env must not leak into the import (api.main loads it).
    # The schema itself does not depend on the environment; an address that
    # nothing listens on makes sure a stray connection attempt cannot reach a
    # real database.
    os.environ["SURREAL_URL"] = "ws://127.0.0.1:9/rpc"

    from loguru import logger

    logger.remove()  # the import logs startup notices; keep stdout clean

    from api.main import app

    return app.openapi()


def render(schema: dict) -> str:
    """Stable text: sorted keys, so the file only changes when the API does."""
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"file to write (default: {DEFAULT_OUTPUT.relative_to(REPO_ROOT)})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit 1 if the file differs from the current schema",
    )
    args = parser.parse_args()

    text = render(build_schema())

    if args.check:
        current = (
            args.output.read_text(encoding="utf-8") if args.output.exists() else ""
        )
        if current != text:
            print(
                f"{args.output} is out of date. Run: make generate-api",
                file=sys.stderr,
            )
            return 1
        print(f"{args.output} is up to date")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
