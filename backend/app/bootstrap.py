"""Idempotent SQLite initialization; existing settings and paper records are never replaced."""
import csv
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Base, Direction, DirectionRule, FTS_DDL, Venue


def _rows(directory: Path, filename: str):
    with (directory / filename).open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def seed_missing(session: Session, directory: Path) -> None:
    for row in _rows(directory, "venues.csv"):
        existing = session.query(Venue).filter(Venue.abbr == row["abbr"]).one_or_none()
        if existing is not None:
            # Repair only these historical built-in defaults, not local overrides.
            if existing.abbr == "CL" and existing.dblp_stream == "journals/cl":
                existing.dblp_stream = row["dblp_stream"]
            if existing.abbr == "ECML-PKDD" and existing.ccf_area == "人工智能":
                existing.ccf_area = row["ccf_area"]
            # Runtime discovery may have populated these fields. Only fill an
            # empty mapping from the seed; never overwrite user configuration.
            if not existing.issn and row.get("issn"):
                existing.issn = row["issn"]
            if not existing.s2_venue and row.get("s2_venue"):
                existing.s2_venue = row["s2_venue"]
            if not existing.openalex_source_id and row.get("openalex_source_id"):
                existing.openalex_source_id = row["openalex_source_id"]
            continue
        if row["ccf_level"] not in ("A", "B") or row["type"] not in ("conf", "journal"):
            raise ValueError("Seed contains a venue outside the configured A/B scope")
        session.add(Venue(
            abbr=row["abbr"], name=row["name"], dblp_stream=row["dblp_stream"] or None,
            dblp_toc_pattern=row.get("dblp_toc_pattern") or None,
            issn=row.get("issn") or None, openalex_source_id=row.get("openalex_source_id") or None,
            s2_venue=row.get("s2_venue") or None, type=row["type"], ccf_level=row["ccf_level"],
            ccf_area=row.get("ccf_area") or "人工智能", active=int(row.get("active", "1")),
        ))
    from app.services.topic_index import refresh_topic_name
    for row in _rows(directory, "directions.csv"):
        direction = session.query(Direction).filter(Direction.code == row["code"]).one_or_none()
        if direction is None:
            session.add(Direction(code=row["code"], name=row["name"], min_score=float(row["min_score"]), enabled=int(row["enabled"])))
        else:
            refresh_topic_name(direction, row)
    session.flush()
    from app.services.topic_index import superseded_keywords
    directions = {direction.code: direction.id for direction in session.query(Direction).all()}
    for row in _rows(directory, "direction_rules.csv"):
        re.compile(row["keyword"])
        direction_id = directions[row["direction_code"]]
        predecessors = superseded_keywords(row["direction_code"], row["keyword"])
        if predecessors and session.query(DirectionRule.id).filter(DirectionRule.direction_id == direction_id, DirectionRule.keyword.in_(predecessors)).first():
            continue
        exists = session.query(DirectionRule.id).filter(DirectionRule.direction_id == direction_id, DirectionRule.keyword == row["keyword"]).first()
        if not exists:
            session.add(DirectionRule(direction_id=direction_id, keyword=row["keyword"], field=row["field"], weight=float(row["weight"]), enabled=int(row["enabled"])))
    from app.services.topic_index import refresh_topic_venues
    refresh_topic_venues(session, directory)
    session.commit()


def _backup(engine) -> None:
    database = make_url(str(engine.url)).database
    if not database or database == ":memory:" or not Path(database).is_file():
        return
    directory = Path(database).parent / "backups"
    directory.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    with sqlite3.connect(database) as source, sqlite3.connect(directory / f"before-schema-update-{stamp}.db") as target:
        source.backup(target)


def initialize_database(engine, seeds_dir: Path | None = None) -> None:
    if engine.dialect.name != "sqlite":
        raise RuntimeError("This release requires SQLite with FTS5; PostgreSQL needs a search adapter")
    existing = inspect(engine)
    if existing.has_table("venues") and "s2_venue" not in {column["name"] for column in existing.get_columns("venues")}:
        _backup(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE venues ADD COLUMN s2_venue TEXT")
    if existing.has_table("crawl_logs") and "year" not in {column["name"] for column in existing.get_columns("crawl_logs")}:
        _backup(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE crawl_logs ADD COLUMN year INTEGER")
    if existing.has_table("papers") and "publisher_key" not in {column["name"] for column in existing.get_columns("papers")}:
        from app.migrations import migrate_publisher_identity
        _backup(engine)
        migrate_publisher_identity(engine)
    if existing.has_table("papers"):
        columns = {column["name"] for column in inspect(engine).get_columns("papers")}
        if not {"title_zh", "title_zh_machine"} <= columns:
            _backup(engine)
            with engine.begin() as connection:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                if "title_zh" not in columns:
                    connection.exec_driver_sql("ALTER TABLE papers ADD COLUMN title_zh TEXT")
                if "title_zh_machine" not in columns:
                    connection.exec_driver_sql("ALTER TABLE papers ADD COLUMN title_zh_machine INTEGER NOT NULL DEFAULT 0")
                connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_papers_title_zh ON papers(title_zh)")
    if existing.has_table("venues"):
        mapping = next(column for column in inspect(engine).get_columns("venues") if column["name"] == "dblp_stream")
        if not mapping["nullable"]:
            from app.migrations import migrate_optional_dblp_stream
            _backup(engine)
            migrate_optional_dblp_stream(engine)
    with engine.connect() as connection:
        authors_exist = existing.has_table("authors")
        author_index_exists = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='authors_search_fts'").first() is not None
        reverse_index_exists = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='ix_paper_authors_author'").first() is not None
    if authors_exist and (not author_index_exists or not reverse_index_exists):
        _backup(engine)
    Base.metadata.create_all(engine)
    current = inspect(engine)
    for table in Base.metadata.sorted_tables:
        present = {column["name"] for column in current.get_columns(table.name)}
        missing = set(table.columns.keys()) - present
        if missing:
            raise RuntimeError(f"Unsupported legacy schema in {table.name}: {', '.join(sorted(missing))}; back up and migrate before startup")
    with engine.begin() as connection:
        # SQLite's legacy transaction mode does not begin for DDL. Keep new
        # author tables, triggers and their backfill atomic if rebuilding fails.
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        fts_exists = connection.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type='table' AND name='papers_fts'").first() is not None
        titles_exist = connection.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_titles_fts'").first() is not None
        localized_exists = connection.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_localized_fts'").first() is not None
        from app.services.author_search import author_search_terms
        from app.services.search_tokens import localized_search_terms, localized_title_key

        connection.connection.driver_connection.create_function(
            "api_author_search_terms", 1, author_search_terms, deterministic=True)
        connection.connection.driver_connection.create_function(
            "api_localized_search_terms", 1, localized_search_terms, deterministic=True)
        connection.connection.driver_connection.create_function(
            "api_localized_title_key", 1, localized_title_key, deterministic=True)
        old_trigger = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='papers_fts_au'"
        ).scalar()
        if old_trigger and 'AFTER UPDATE ON papers' in old_trigger:
            connection.exec_driver_sql('DROP TRIGGER papers_fts_au')
        for statement in FTS_DDL:
            connection.exec_driver_sql(statement)
        if not author_index_exists:
            from app.services.author_search import rebuild_author_search

            rebuild_author_search(connection)
        if not fts_exists:
            connection.exec_driver_sql("INSERT INTO papers_fts(papers_fts) VALUES('rebuild')")
        if not titles_exist:
            connection.exec_driver_sql("INSERT INTO paper_titles_fts(paper_titles_fts) VALUES('rebuild')")
            connection.exec_driver_sql("INSERT INTO paper_titles_fts(paper_titles_fts, rank) VALUES('integrity-check', 1)")
        if not localized_exists:
            connection.exec_driver_sql("""
                INSERT INTO paper_localized_fts(rowid, terms)
                SELECT id, api_localized_search_terms(title_zh) FROM papers WHERE title_zh IS NOT NULL
            """)
    with Session(engine) as session:
        seed_missing(session, Path(seeds_dir or settings.seeds_dir))
