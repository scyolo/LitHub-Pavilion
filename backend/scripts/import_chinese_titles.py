"""Preview or import terminology-preserving Chinese paper titles.

The default command is read-only. Pass --apply to initialize the additive
title_zh column and write the reviewed seed after exact identity checks.
"""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings
from app.db import _make_engine, db_file_path
from app.services.chinese_title_import import (
    apply_title_import,
    load_translation_seed,
    plan_title_import,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEED = ROOT / "seeds" / "chinese_titles.json"


def _database_path(value: Path) -> Path:
    path = Path(value).expanduser()
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected an existing regular SQLite database file")
    return path.resolve()


def _readonly(path: Path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def _has_title_column(path: Path) -> bool:
    with closing(_readonly(path)) as connection:
        return "title_zh" in {row[1] for row in connection.execute("PRAGMA table_info(papers)")}


def _create_backup(path: Path) -> Path:
    directory = path.parent / "backups"
    directory.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = directory / f"before-chinese-title-import-{stamp}.db"
    try:
        with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(target)) as backup:
            source.backup(backup)
            if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Chinese-title import backup failed quick_check")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def import_machine_titles(cache: Path, database: Path, *, apply=False) -> dict:
    from app.bootstrap import initialize_database
    from app.services.chinese_title_import import _CJK

    path = _database_path(database)
    with closing(_readonly(_database_path(cache))) as source:
        candidates = {}
        for title, translated in source.execute('SELECT title, title_zh FROM translations'):
            if translated is None:
                continue
            if (not isinstance(translated, str) or not _CJK.search(translated) or len(translated) > 1000
                    or '<unk>' in translated or title in candidates):
                raise ValueError(f'Invalid translation for {title!r}')
            candidates[title] = translated.strip()
    with closing(_readonly(path)) as source:
        updates = [(candidates[title], paper_id, title) for paper_id, title in source.execute(
            'SELECT id, title FROM papers WHERE title_zh IS NULL') if title in candidates]
    result = {'updates': len(updates), 'applied': 0}
    if not apply or not updates:
        return result
    result['backup'] = str(_create_backup(path))
    engine = _make_engine('sqlite:///' + path.as_posix())
    try:
        initialize_database(engine, settings.seeds_dir)
        with engine.begin() as connection:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            count = connection.exec_driver_sql(
                'UPDATE papers SET title_zh=?, title_zh_machine=1 WHERE id=? AND title=? AND title_zh IS NULL',
                updates).rowcount
            if count != len(updates):
                raise RuntimeError('Source papers changed during import. Run the preview again.')
            result['applied'] = count
    finally:
        engine.dispose()
    return result


def run(seed_path: Path, database: Path, *, apply: bool = False, replace: bool = False) -> dict:
    seed = load_translation_seed(seed_path)
    path = _database_path(database)
    with closing(_readonly(path)) as connection:
        preview = plan_title_import(connection, seed["entries"], replace=replace)
    result = {"seed": str(Path(seed_path).resolve()), "database": str(path), "policy": seed["policy"],
              "apply": apply, "preview": preview, "backup": None}
    if preview["conflicts"]:
        return result
    if not apply:
        return result

    # Reuse the application's backed-up additive migration and ensure current
    # FTS triggers/indexes exist before the translated values are written.
    had_title_column = _has_title_column(path)
    # Existing translated-title columns need an explicit pre-import backup.
    # On a legacy schema initialize_database creates and verifies its own full
    # backup immediately before adding the column.
    if had_title_column:
        result["backup"] = str(_create_backup(path))
    schema_backups = {item.name for item in (path.parent / "backups").glob("before-schema-update-*.db")}
    engine = _make_engine("sqlite:///" + path.as_posix())
    try:
        from app.bootstrap import initialize_database

        initialize_database(engine, settings.seeds_dir)
        if not had_title_column:
            backups = path.parent / "backups"
            candidates = sorted((item for item in backups.glob("before-schema-update-*.db")
                                 if item.name not in schema_backups),
                                key=lambda item: item.stat().st_mtime, reverse=True)
            result["backup"] = str(candidates[0]) if candidates else None
            if result["backup"] is None:
                raise RuntimeError("Schema upgrade completed without a discoverable safety backup")
        with engine.connect() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            driver = connection.connection.driver_connection
            current = plan_title_import(driver, seed["entries"], replace=replace)
            result["preview"] = current
            if current["conflicts"]:
                connection.rollback()
                return result
            applied = apply_title_import(driver, seed["entries"], replace=replace)
            connection.commit()
            result["applied"] = len(applied["updates"])
            result["unchanged"] = len(applied["unchanged"])
    finally:
        engine.dispose()
    return result


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    inputs.add_argument("--machine-cache", type=Path, help="Fill missing translations from the offline cache")
    parser.add_argument("--database", type=Path, default=db_file_path())
    parser.add_argument("--apply", action="store_true", help="write after full identity validation (default is dry run)")
    parser.add_argument("--replace", action="store_true", help="allow replacing different existing Chinese titles")
    args = parser.parse_args()
    if args.database is None:
        parser.error("An existing SQLite database is required")
    try:
        if args.machine_cache:
            if args.replace:
                parser.error('--replace only applies to reviewed seeds')
            print(json.dumps(import_machine_titles(args.machine_cache, args.database, apply=args.apply)))
            return
        result = run(args.seed, args.database, apply=args.apply, replace=args.replace)
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["preview"]["conflicts"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
