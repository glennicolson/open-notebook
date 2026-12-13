#!/usr/bin/env python3
"""Restore an Open Notebook installation from a backup archive.

Run from the repository root, with the same environment the API uses. Stop the
API and the worker first if you can; start them again afterwards.

    uv run python scripts/restore.py data/backups/open-notebook-backup-....tar.gz
    uv run python scripts/restore.py backup.tar.gz --force      # replace existing data
    uv run python scripts/restore.py backup.tar.gz --show       # print the manifest only

A backup from a newer schema is refused. A database that already holds data is
only replaced with --force, and a safety backup of it is written first.
See docs/5-CONFIGURATION/backup-restore.md.
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()


async def _run(args: argparse.Namespace) -> int:
    from open_notebook.backup.service import manifest_text, restore_backup

    if not os.path.isfile(args.file):
        print(f"No such file: {args.file}", file=sys.stderr)
        return 2
    if args.show:
        print(manifest_text(args.file))
        return 0

    result = await restore_backup(
        args.file, force=args.force, safety_backup=not args.no_safety_backup
    )
    print(f"Restored {result.backup_name}")
    print(
        f"  schema version {result.schema_version_before} -> "
        f"{result.schema_version_after}"
    )
    print(
        f"  {result.records_restored} records in {result.tables_restored} tables, "
        f"{result.files_restored} files"
    )
    if result.safety_backup:
        print(f"  previous state saved as {result.safety_backup}")
    if result.interrupted_jobs:
        print(f"  {result.interrupted_jobs} unfinished job(s) marked as failed")
    for warning in result.warnings:
        print(f"  warning: {warning}")
    print("Restart the API and the worker.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", help="path to a backup archive (.tar.gz)")
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace a database that already holds data",
    )
    parser.add_argument(
        "--no-safety-backup",
        action="store_true",
        help="with --force, do not back up the current state first",
    )
    parser.add_argument(
        "--show", action="store_true", help="print the manifest and exit"
    )
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args))
    except Exception as e:  # noqa: BLE001 - a CLI reports and exits
        print(f"Restore failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
