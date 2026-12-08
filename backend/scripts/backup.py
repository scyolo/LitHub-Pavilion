"""Create a new SQLite snapshot and keep only the newest backups.

Each backup is a full 800+ MB copy, so an unbounded directory grows by that much
per run. Retention keeps the newest `--keep` files (default 5) and never deletes
the pre-reindex safety copy. Archives outside the backups directory are untouched.
"""
import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.db import db_file_path

DEFAULT_KEEP = 5
PROTECTED_PREFIX = "before-"


def prune(directory: Path, keep: int) -> list[Path]:
    if keep < 1:
        raise ValueError("--keep must be at least 1")
    candidates = sorted(
        (path for path in directory.glob("lithub-*.db") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    removed = []
    for path in candidates[keep:]:
        path.unlink()
        removed.append(path)
    for suffix in ("-wal", "-shm"):
        for path in directory.glob(f"*{suffix}"):
            if path.is_file() and not path.with_suffix("").name.startswith(PROTECTED_PREFIX):
                path.unlink()
                removed.append(path)
    return removed


def main():
    parser = argparse.ArgumentParser(description="Back up the SQLite database and prune old copies")
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP,
                        help=f"number of newest backups to keep (default {DEFAULT_KEEP})")
    parser.add_argument("--no-prune", action="store_true", help="create the backup without pruning")
    args = parser.parse_args()

    source = db_file_path()
    if source is None or not source.is_file():
        raise SystemExit("No existing SQLite database to back up")
    directory = source.parent / "backups"
    directory.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = directory / f"lithub-{stamp}.db"
    with sqlite3.connect(source) as connection, sqlite3.connect(target) as backup:
        connection.backup(backup)
        if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup quick_check failed")
    print(target.resolve())
    if not args.no_prune:
        for path in prune(directory, args.keep):
            print(f"pruned {path.name}")


if __name__ == "__main__":
    main()
