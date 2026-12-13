#!/usr/bin/env python3
"""Back up an Open Notebook installation into one archive.

Run from the repository root (the data folder is ./data), with the same
environment the API uses (SURREAL_URL, SURREAL_USER, SURREAL_PASSWORD, ...):

    uv run python scripts/backup.py
    uv run python scripts/backup.py --label before-upgrade
    uv run python scripts/backup.py --list

The archive is written to data/backups/. See docs/5-CONFIGURATION/backup-restore.md.
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv()


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"


async def _run(args: argparse.Namespace) -> int:
    from open_notebook.backup.service import (
        BACKUPS_FOLDER,
        ENCRYPTION_NOTE,
        create_backup,
        list_backups,
    )

    if args.list:
        backups = list_backups()
        if not backups:
            print(f"No backups in {BACKUPS_FOLDER}")
        for info in backups:
            status = "" if info.valid else f"  [unreadable: {info.error}]"
            print(f"{info.name}  {_human(info.size)}  {info.created_at or ''}{status}")
        return 0

    info = await create_backup(label=args.label)
    path = os.path.join(BACKUPS_FOLDER, info.name)
    print(f"Backup written: {path} ({_human(info.size)})")
    print(f"  schema version {info.schema_version}, app version {info.app_version}")
    print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(info.counts.items())))
    if info.counts.get("credentials"):
        print("\n" + ENCRYPTION_NOTE)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--label", help="short label added to the file name")
    parser.add_argument("--list", action="store_true", help="list existing backups")
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args))
    except Exception as e:  # noqa: BLE001 - a CLI reports and exits
        print(f"Backup failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
