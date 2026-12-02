"""统计接口：共享论文 scope，所有论文计数在 SQL 中聚合，不载入全表。"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, literal
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.filtering import PaperFilters, has_oa_link, paper_filters, paper_query, venue_scope
from app.api.serializers import abstract_text, has_direct_url
from app.models import CrawlLog, Direction, Paper, PaperDirection, Venue

router = APIRouter(prefix="/api/stats", tags=["stats"])


def _count_if(condition):
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def _directions(db: Session, query) -> list[dict]:
    counts = dict(
        query.with_entities(PaperDirection.direction_id, func.count(Paper.id))
        .join(PaperDirection, PaperDirection.paper_id == Paper.id)
        .group_by(PaperDirection.direction_id)
        .all()
    )
    return _direction_items(db, counts)


def _direction_items(db: Session, counts) -> list[dict]:
    return [
        {"code": d.code, "name": d.name, "paper_count": counts.get(d.id, 0)}
        for d in db.query(Direction).order_by(Direction.code)
        if d.enabled == 1 or counts.get(d.id)
    ]


def _facets(db, query, filters, current_year):
    # SQLite's unlimited LIMIT prevents flattening this CTE into both aggregates.
    admitted = query.with_entities(Paper.id, Paper.venue_id, Paper.year, Paper.ccf_level).limit(-1).cte("admitted")
    venue_years = (db.query(admitted.c.venue_id, admitted.c.year, admitted.c.ccf_level, func.count())
                   .group_by(admitted.c.venue_id, admitted.c.year, admitted.c.ccf_level))
    directions = (db.query(literal(None), PaperDirection.direction_id, literal(None), func.count())
                  .select_from(admitted).join(PaperDirection, PaperDirection.paper_id == admitted.c.id)
                  .group_by(PaperDirection.direction_id))
    annual = {year: {"year": year, "A": 0, "B": 0, "total": 0} for year in range(2023, current_year + 1)}
    years_by_venue = {}
    direction_counts = {}
    for venue_id, bucket, level, count in venue_years.union_all(directions):
        if venue_id is None:
            direction_counts[bucket] = count
        else:
            years_by_venue.setdefault(venue_id, []).append({"year": bucket, "count": count})
            if bucket in annual:
                annual[bucket][level] += count
                annual[bucket]["total"] += count

    from app.services.conference_scope import associated_counts
    linked_counts = associated_counts(db, filters)
    configured = db.query(Venue).filter(*venue_scope(filters)).order_by(Venue.type, Venue.ccf_level, Venue.abbr).all()
    venues = []
    for venue in configured:
        if filters.venue is not None and venue.abbr != filters.venue:
            continue
        years = sorted(years_by_venue.get(venue.id, []), key=lambda row: row["year"])
        venues.append({
            "id": venue.id, "abbr": venue.abbr, "name": venue.name, "type": venue.type,
            "level": venue.ccf_level, "ccf_area": venue.ccf_area, "active": venue.active,
            "paper_count": sum(row["count"] for row in years), "years": years,
            **({"associated_paper_count": linked_counts[venue.abbr]} if linked_counts.get(venue.abbr) else {}),
        })
    return {"annual": list(annual.values()), "directions": _direction_items(db, direction_counts),
            "venues": venues, "configured_venues": len(configured)}


def _last_crawl(db: Session) -> dict | None:
    run = (
        db.query(CrawlLog)
        .filter(CrawlLog.venue_id.is_(None), CrawlLog.task_type.in_(("weekly", "backfill")))
        .order_by(CrawlLog.started_at.desc(), CrawlLog.id.desc())
        .first()
    )
    if run is None:
        return None
    failed_units = (
        db.query(func.count(CrawlLog.id))
        .filter(
            CrawlLog.run_id == run.run_id, CrawlLog.venue_id.isnot(None),
            CrawlLog.status.in_(("failed", "partial")),
        )
        .scalar()
    )
    return {
        "run_id": run.run_id,
        # 老采集器可能给部分失败的总日志写 success；只修正展示，不回写日志。
        "status": "partial" if run.status == "success" and failed_units else run.status,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "papers_new": run.papers_new,
        "papers_updated": run.papers_updated,
        "failed_units": failed_units,
        "error": run.error,
    }


@router.get("/dashboard")
def dashboard(filters: PaperFilters = Depends(paper_filters), db: Session = Depends(get_db), facets_only: bool = False):
    """真实本地论文统计，过滤维度之间 AND，direction 多 code 之间 OR。

    annual.year 使用数据库论文归属年 Paper.year，不是入库日期 created_at，
    也不从 DBLP key 推断出版年；2023 至当前 UTC 年补齐零计数。
    recent_count 是最近 7 天 created_at 入库数，不使用 publication_date。
    directions 为可重叠多标签计数，不能相加当作论文总数。
    configured_venues 按 level/type 配置范围计数（含停采 venue）；venues 的
    paper_count/years 与所有其它论文指标使用同一过滤结果，可包含零数据项。
    last_crawl 为最近 weekly/backfill 总日志，failed_units 包括 failed/partial 子日志。
    facets_only 仅返回探索页使用的年份、方向与来源统计。
    """
    now = datetime.now(timezone.utc)
    generated_at = now.isoformat()
    query = paper_query(db, filters)
    facets = _facets(db, query, filters, now.year)
    if facets_only:
        return facets
    oa = has_oa_link(db)
    connection = db.connection().connection.driver_connection
    connection.create_function("api_has_abstract", 1, lambda value: int(abstract_text(value) is not None), deterministic=True)
    connection.create_function("api_has_direct", 6, has_direct_url, deterministic=True)
    direct = func.api_has_direct(Paper.oa_url, Paper.arxiv_id, Paper.doi, Paper.publisher_key, Paper.official_url, Paper.dblp_key) == 1
    # SQLite julianday 会处理 UTC/时区偏移；避免 ISO 字符串格式影响七天边界。
    recent = func.julianday(Paper.created_at).between(
        func.julianday((now - timedelta(days=7)).isoformat()), func.julianday(generated_at),
    )
    summary = query.with_entities(
        func.count(Paper.id).label("total"),
        _count_if(oa).label("with_oa_link"),
        _count_if(direct).label("with_direct_link"),
        _count_if(func.api_has_abstract(Paper.abstract) == 1).label("with_abstract"),
        _count_if(Paper.venue_confirmed == 1).label("confirmed_count"),
        _count_if(recent).label("recent_count"),
        _count_if(Paper.ccf_level == "A").label("level_a"),
        _count_if(Paper.ccf_level == "B").label("level_b"),
        _count_if(Venue.type == "conf").label("conf"),
        _count_if(Venue.type == "journal").label("journal"),
        func.count(func.distinct(Paper.venue_id)).label("venues_with_papers"),
    ).one()
    return {
        **facets,
        "generated_at": generated_at,
        "total": summary.total,
        "with_oa_link": summary.with_oa_link,
        "with_direct_link": summary.with_direct_link,
        "with_abstract": summary.with_abstract,
        "confirmed_count": summary.confirmed_count,
        "recent_count": summary.recent_count,
        "by_level": {"A": summary.level_a, "B": summary.level_b},
        "by_type": {"conf": summary.conf, "journal": summary.journal},
        "venues_with_papers": summary.venues_with_papers,
        "last_crawl": _last_crawl(db),
    }


@router.get("/venue-topics")
def venue_topics(filters: PaperFilters = Depends(paper_filters), db: Session = Depends(get_db)):
    """Per-venue multi-label counts, distinct from the CCF disciplinary area."""
    query = paper_query(db, filters)
    source_name = literal(filters.venue) if filters.include_associated and filters.venue else Venue.abbr
    rows = (query.with_entities(source_name, Direction.code, func.count(Paper.id))
            .join(PaperDirection, PaperDirection.paper_id == Paper.id)
            .join(Direction, Direction.id == PaperDirection.direction_id)
            .group_by(source_name, Direction.code).all())
    values = {abbr: [] for (abbr,) in db.query(Venue.abbr).filter(*venue_scope(filters)).all()}
    for abbr, code, count in rows:
        values[abbr].append({"code": code, "paper_count": count})
    for topics in values.values():
        topics.sort(key=lambda item: (-item["paper_count"], item["code"]))
    return {"items": values}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    """保留旧响应字段，同时使用与新接口相同的 A/B scope 和 OA 判定。"""
    query = paper_query(db, PaperFilters())
    total, pdf_archived, with_link = query.with_entities(
        func.count(Paper.id), _count_if(Paper.pdf_status == "downloaded"), _count_if(has_oa_link(db)),
    ).one()
    by_direction = {row["code"]: row["paper_count"] for row in _directions(db, query)}
    by_level = {"A": 0, "B": 0}
    by_level.update(dict(query.with_entities(Paper.ccf_level, func.count(Paper.id)).group_by(Paper.ccf_level).all()))
    by_year = dict(query.with_entities(Paper.year, func.count(Paper.id)).group_by(Paper.year).order_by(Paper.year).all())
    last_run = (
        db.query(CrawlLog.started_at)
        .filter(CrawlLog.task_type == "weekly", CrawlLog.venue_id.is_(None))
        .order_by(CrawlLog.started_at.desc(), CrawlLog.id.desc())
        .first()
    )
    return {
        "total": total,
        "by_direction": by_direction,
        "by_level": by_level,
        "by_year": by_year,
        "pdf_archived": pdf_archived,
        "with_oa_link": with_link,
        "last_crawl_at": last_run[0] if last_run else None,
    }
