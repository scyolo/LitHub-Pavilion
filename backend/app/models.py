"""ORM models for local metadata and collection state; timestamps use ISO8601 UTC text."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Base(DeclarativeBase):
    pass


class Venue(Base):
    __tablename__ = "venues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    abbr: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    dblp_stream: Mapped[str | None] = mapped_column(Text, unique=True)
    dblp_toc_pattern: Mapped[str | None] = mapped_column(Text)
    issn: Mapped[str | None] = mapped_column(Text, unique=True)
    openalex_source_id: Mapped[str | None] = mapped_column(Text, unique=True)
    s2_venue: Mapped[str | None] = mapped_column(Text)  # S2 bulk 兜底过滤用的 venue 名（如 ICLR）
    type: Mapped[str] = mapped_column(Text)  # conf | journal
    ccf_level: Mapped[str] = mapped_column(Text)
    ccf_area: Mapped[str] = mapped_column(Text, default="人工智能")
    active: Mapped[int] = mapped_column(Integer, default=1)

    __table_args__ = (
        CheckConstraint("type IN ('conf','journal')", name="ck_venues_type"),
        CheckConstraint("ccf_level IN ('A','B')", name="ck_venues_level"),
    )


class Paper(Base):
    __tablename__ = "papers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dblp_key: Mapped[str | None] = mapped_column(Text, unique=True)
    dblp_mdate: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, default="dblp")
    openalex_id: Mapped[str | None] = mapped_column(Text, unique=True)
    publisher_key: Mapped[str | None] = mapped_column(Text, unique=True)  # canonical official article URL
    title: Mapped[str] = mapped_column(Text)
    title_zh: Mapped[str | None] = mapped_column(Text)
    title_zh_machine: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    title_norm: Mapped[str] = mapped_column(Text)
    abstract: Mapped[str | None] = mapped_column(Text)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"))
    venue = relationship("Venue", lazy="joined")
    year: Mapped[int] = mapped_column(Integer)
    ccf_level: Mapped[str] = mapped_column(Text)
    ccf_area: Mapped[str] = mapped_column(Text, default="人工智能")
    doi: Mapped[str | None] = mapped_column(Text, unique=True)
    arxiv_id: Mapped[str | None] = mapped_column(Text, unique=True)
    s2_id: Mapped[str | None] = mapped_column(Text, unique=True)
    citation_count: Mapped[int] = mapped_column(Integer, default=0)
    # Existing databases and schema-v1 snapshots retain archive metadata, not file-serving behavior.
    pdf_status: Mapped[str] = mapped_column(Text, default="closed")
    pdf_path: Mapped[str | None] = mapped_column(Text)
    pdf_source: Mapped[str | None] = mapped_column(Text)
    official_url: Mapped[str] = mapped_column(Text)
    oa_url: Mapped[str | None] = mapped_column(Text)
    venue_confirmed: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str | None] = mapped_column(Text)
    publication_date: Mapped[str | None] = mapped_column(Text)
    enriched_at: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, default=utcnow_iso)
    updated_at: Mapped[str] = mapped_column(Text, default=utcnow_iso, onupdate=utcnow_iso)

    __table_args__ = (
        CheckConstraint(
            "source IN ('dblp','openalex','manual') AND ("
            "(source='dblp' AND dblp_key IS NOT NULL) OR "
            "(source='openalex' AND openalex_id IS NOT NULL) OR "
            "(source='manual' AND (doi IS NOT NULL OR arxiv_id IS NOT NULL OR publisher_key IS NOT NULL)))",
            name="ck_papers_source",
        ),
        CheckConstraint("pdf_status IN ('pending','downloaded','failed','closed')", name="ck_papers_pdf_status"),
        CheckConstraint("ccf_level IN ('A','B')", name="ck_papers_level"),
        CheckConstraint(
            "pdf_source IS NULL OR pdf_source IN ('arxiv','neurips','pmlr','openreview','anthology','cvf','aaai','ijcai','jmlr','other_oa')",
            name="ck_papers_pdf_source",
        ),
        CheckConstraint("year BETWEEN 2000 AND 2100", name="ck_papers_year"),
        Index("ix_papers_venue_year", "venue_id", "year"),
        Index("ix_papers_year", "year"),
        Index("ix_papers_title_norm", "title_norm"),
        Index("ix_papers_title_zh", "title_zh"),
        Index("ix_papers_created_at", "created_at"),
        Index("ix_papers_pdf_pending", "pdf_status", sqlite_where=text("pdf_status='pending'")),
    )


class Direction(Base):
    __tablename__ = "directions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    min_score: Mapped[float] = mapped_column(Float, default=2.0)
    enabled: Mapped[int] = mapped_column(Integer, default=1)


class DirectionRule(Base):
    __tablename__ = "direction_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    direction_id: Mapped[int] = mapped_column(ForeignKey("directions.id", ondelete="CASCADE"))
    keyword: Mapped[str] = mapped_column(Text)
    field: Mapped[str] = mapped_column(Text, default="both")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    enabled: Mapped[int] = mapped_column(Integer, default=1)

    __table_args__ = (
        CheckConstraint("field IN ('title','abstract','both')", name="ck_rules_field"),
        Index("ix_rules_direction_enabled", "direction_id", "enabled"),
    )


class DirectionVenue(Base):
    __tablename__ = "direction_venues"

    direction_id: Mapped[int] = mapped_column(ForeignKey("directions.id", ondelete="CASCADE"), primary_key=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id", ondelete="CASCADE"), primary_key=True)
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    enabled: Mapped[int] = mapped_column(Integer, default=1)

    __table_args__ = (Index("ix_direction_venues_venue", "venue_id"),)


class PaperDirection(Base):
    __tablename__ = "paper_directions"

    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True)
    direction_id: Mapped[int] = mapped_column(ForeignKey("directions.id", ondelete="CASCADE"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(Text, default="rule")
    created_at: Mapped[str] = mapped_column(Text, default=utcnow_iso)

    __table_args__ = (CheckConstraint("source IN ('rule','manual')", name="ck_pd_source"),)


class Author(Base):
    __tablename__ = "authors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text)
    name_norm: Mapped[str] = mapped_column(Text, unique=True)


class PaperAuthor(Base):
    __tablename__ = "paper_authors"

    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True)
    author_order: Mapped[int] = mapped_column(Integer)

    __table_args__ = (Index("ix_paper_authors_author", "author_id", "paper_id"),)


class CrawlLog(Base):
    __tablename__ = "crawl_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(Text)
    task_type: Mapped[str] = mapped_column(Text)
    venue_id: Mapped[int | None] = mapped_column(ForeignKey("venues.id"))
    year: Mapped[int | None] = mapped_column(Integer)  # NULL for aggregate and legacy logs
    status: Mapped[str] = mapped_column(Text)
    papers_new: Mapped[int] = mapped_column(Integer, default=0)
    papers_updated: Mapped[int] = mapped_column(Integer, default=0)
    pdf_downloaded: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[str] = mapped_column(Text)
    finished_at: Mapped[str | None] = mapped_column(Text)  # running 中为 NULL

    __table_args__ = (
        CheckConstraint(
            "task_type IN ('weekly','backfill','pdf_backlog','reclassify','monthly')", name="ck_logs_task"
        ),
        CheckConstraint("status IN ('running','success','partial','failed')", name="ck_logs_status"),
        Index("ix_logs_task_started", "task_type", "started_at"),
    )


class CrawlState(Base):
    __tablename__ = "crawl_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope_key: Mapped[str] = mapped_column(Text, unique=True)
    cursor: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text, default=utcnow_iso, onupdate=utcnow_iso)


FTS_DDL = [
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS authors_search_fts USING fts5(
        name_tokens, tokenize='ascii'
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_paper_authors_author ON paper_authors(author_id, paper_id)
    """,
    """
    CREATE TRIGGER IF NOT EXISTS authors_search_fts_ai AFTER INSERT ON authors BEGIN
      INSERT INTO authors_search_fts(rowid, name_tokens)
      VALUES (new.id, api_author_search_terms(new.name));
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS authors_search_fts_au AFTER UPDATE OF name ON authors BEGIN
      DELETE FROM authors_search_fts WHERE rowid = old.id;
      INSERT INTO authors_search_fts(rowid, name_tokens)
      VALUES (new.id, api_author_search_terms(new.name));
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS authors_search_fts_ad AFTER DELETE ON authors BEGIN
      DELETE FROM authors_search_fts WHERE rowid = old.id;
    END
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5(
        title, abstract,
        content='papers', content_rowid='id',
        tokenize='porter unicode61'
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS papers_fts_ai AFTER INSERT ON papers BEGIN
      INSERT INTO papers_fts(rowid, title, abstract)
      VALUES (new.id, new.title, coalesce(new.abstract, ''));
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS papers_fts_au AFTER UPDATE OF id, title, abstract ON papers BEGIN
      INSERT INTO papers_fts(papers_fts, rowid, title, abstract)
      VALUES ('delete', old.id, old.title, coalesce(old.abstract, ''));
      INSERT INTO papers_fts(rowid, title, abstract)
      VALUES (new.id, new.title, coalesce(new.abstract, ''));
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS papers_fts_ad AFTER DELETE ON papers BEGIN
      INSERT INTO papers_fts(papers_fts, rowid, title, abstract)
      VALUES ('delete', old.id, old.title, coalesce(old.abstract, ''));
    END
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS paper_titles_fts USING fts5(
        title_norm, content='papers', content_rowid='id', tokenize='porter unicode61'
    )
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS paper_titles_vocab USING fts5vocab(paper_titles_fts, 'row')
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS paper_localized_fts USING fts5(
        terms, tokenize='unicode61'
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS paper_localized_fts_ai AFTER INSERT ON papers BEGIN
      INSERT INTO paper_localized_fts(rowid, terms)
      VALUES (new.id, api_localized_search_terms(new.title_zh));
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS paper_localized_fts_au AFTER UPDATE OF title_zh ON papers BEGIN
      DELETE FROM paper_localized_fts WHERE rowid = old.id;
      INSERT INTO paper_localized_fts(rowid, terms)
      VALUES (new.id, api_localized_search_terms(new.title_zh));
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS paper_localized_fts_ad AFTER DELETE ON papers BEGIN
      DELETE FROM paper_localized_fts WHERE rowid = old.id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS paper_titles_fts_ai AFTER INSERT ON papers BEGIN
      INSERT INTO paper_titles_fts(rowid, title_norm) VALUES (new.id, new.title_norm);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS paper_titles_fts_au AFTER UPDATE OF title_norm ON papers BEGIN
      INSERT INTO paper_titles_fts(paper_titles_fts, rowid, title_norm)
      VALUES ('delete', old.id, old.title_norm);
      INSERT INTO paper_titles_fts(rowid, title_norm) VALUES (new.id, new.title_norm);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS paper_titles_fts_ad AFTER DELETE ON papers BEGIN
      INSERT INTO paper_titles_fts(paper_titles_fts, rowid, title_norm)
      VALUES ('delete', old.id, old.title_norm);
    END
    """,
]


class PaperConference(Base):
    """Evidence-backed conference presentation/publication association, not a duplicate paper."""
    __tablename__ = 'paper_conferences'
    paper_id: Mapped[int] = mapped_column(ForeignKey('papers.id'), primary_key=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey('venues.id'), primary_key=True)
    event_year: Mapped[int] = mapped_column(Integer, primary_key=True)
    evidence_url: Mapped[str] = mapped_column(Text)
    evidence_sha256: Mapped[str] = mapped_column(Text)
    verified_at: Mapped[str] = mapped_column(Text, default=utcnow_iso)
    __table_args__ = (CheckConstraint('event_year BETWEEN 2000 AND 2100', name='ck_paper_conference_year'),)
