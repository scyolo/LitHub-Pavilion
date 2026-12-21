"""论文接口：列表筛选、详情和手工 CRUD；仅提供来源链接，不托管 PDF。"""
from typing import NamedTuple
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import and_, func, literal_column, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.filtering import PAPER_SORT_COLUMNS, PAPER_SORTS, PaperFilters, bad_request, paper_filters, paper_query
from app.api.schemas import PaperCreateRequest, PaperPatchRequest
from app.api.serializers import abstract_text, arxiv_url, authors_for, directions_for, doi_url, paper_card, paper_links
from app.models import Author, Direction, Paper, PaperAuthor, PaperDirection, Venue

router = APIRouter(prefix="/api/papers", tags=["papers"])

_bad_request = bad_request


class _BrowseWindow(NamedTuple):
    filters: PaperFilters
    sort: str
    offset: int
    ids: tuple[int, ...]
    total: int
    data_version: int
    total_changes: int


def _browse_page(db, query, filters, sort, page, size):
    # data_version is meaningful on the same connection only. Reading it in the
    # ranking statement ties the saved IDs and total to that SQLite snapshot.
    if db.autoflush:
        db.flush()
    connection = db.connection()
    driver = connection.connection.driver_connection
    version = literal_column("(SELECT data_version FROM pragma_data_version)")
    offset = (page - 1) * size
    cached = connection.info.get("paper_browse_window")
    if (cached and not driver.in_transaction and cached.total_changes == driver.total_changes
            and (cached.filters, cached.sort) == (filters, sort) and cached.offset <= offset
            and min(offset + size, cached.total) <= cached.offset + len(cached.ids)):
        ids = cached.ids[offset - cached.offset:offset - cached.offset + size]
        # Recheck the revision in the card SELECT itself. Another connection may
        # commit between requests or while this request is entering the pool.
        if ids:
            items = (db.query(Paper).filter(Paper.id.in_(ids), version == cached.data_version)
                     .order_by(*PAPER_SORTS[sort]).all())
            if len(items) == len(ids):
                return cached.total, items
        elif connection.exec_driver_sql("PRAGMA data_version").scalar_one() == cached.data_version:
            return cached.total, []

    ranked = (query.with_entities(Paper.id, PAPER_SORT_COLUMNS[sort].label("sort_key"),
                                  func.count().over().label("total"))
              .order_by(*PAPER_SORTS[sort]).offset(offset).limit(100).cte("ranked"))
    rank_order = (ranked.c.sort_key.desc(), ranked.c.id.desc())
    visible = select(ranked.c.id).order_by(*rank_order).limit(size).correlate(None)
    rows = (db.query(ranked.c.id, ranked.c.total, version, Paper).select_from(ranked)
            .outerjoin(Paper, and_(Paper.id == ranked.c.id, ranked.c.id.in_(visible)))
            .order_by(*rank_order).all())
    if not rows:
        return (query.count() if page > 1 else 0), []
    ids = tuple(row[0] for row in rows)
    total, data_version = rows[0][1:3]
    if not driver.in_transaction:
        # Keep one small window per pooled connection. Never retain uncommitted
        # IDs, as a rollback need not change SQLite's total_changes counter.
        connection.info["paper_browse_window"] = _BrowseWindow(
            filters, sort, offset, ids, total, data_version, driver.total_changes)
    return total, [row[3] for row in rows[:size]]


@router.get("")
def list_papers(
    filters: PaperFilters = Depends(paper_filters),
    sort: str = "publication_desc",
    page: int = 1,
    size: int = 20,
    db: Session = Depends(get_db),
):
    if page < 1 or not 1 <= size <= 100:
        raise _bad_request("page>=1 且 1<=size<=100")
    if sort not in PAPER_SORTS:
        raise _bad_request("sort 仅支持 publication_desc|year_desc|citation_desc|created_desc")
    query = paper_query(db, filters)
    total, items = _browse_page(db, query, filters, sort, page, size)
    ids = [paper.id for paper in items]
    directions = directions_for(db, ids)
    authors = authors_for(db, ids)
    result = {
        "total": total,
        "page": page,
        "size": size,
        "items": [paper_card(p, directions, authors) for p in items],
    }
    from app.services.accepted_publications import attach_accepted_references

    return attach_accepted_references(db, result, '', filters)


@router.post("", status_code=201)
def create_paper(body: PaperCreateRequest, db: Session = Depends(get_db)):
    venue = db.query(Venue).filter(
        Venue.abbr == body.venue_abbr, Venue.ccf_level.in_(("A", "B")),
        Venue.type.in_(("conf", "journal")),
    ).one_or_none()
    if venue is None:
        raise _bad_request("venue_abbr 不在配置的 A/B 来源中")
    doi_link = doi_url(body.doi)
    doi = unquote(doi_link.removeprefix("https://doi.org/")) if doi_link else None
    arxiv_link = arxiv_url(body.arxiv_id)
    arxiv_id = arxiv_link.removeprefix("https://arxiv.org/abs/") if arxiv_link else None
    if body.dblp_key and (not venue.dblp_stream or not body.dblp_key.startswith(venue.dblp_stream + "/")):
        raise _bad_request("dblp_key 与所选 venue 不匹配")
    for column, value in ((Paper.dblp_key, body.dblp_key), (Paper.doi, doi), (Paper.arxiv_id, arxiv_id)):
        if value and db.query(Paper.id).filter(column == value).first():
            raise HTTPException(409, detail={"code": "DUPLICATE", "message": "该论文标识已存在"})
    paper = Paper(
        source="dblp" if body.dblp_key else "manual",
        dblp_key=body.dblp_key, title=body.title, title_norm=_norm_title(body.title),
        venue_id=venue.id, year=body.year, ccf_level=venue.ccf_level, ccf_area=venue.ccf_area,
        doi=doi, arxiv_id=arxiv_id,
        official_url=doi_link or arxiv_link or "https://dblp.org/rec/" + body.dblp_key,
        oa_url=arxiv_link,
        pdf_status="closed",
        venue_confirmed=0,
    )
    db.add(paper)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, detail={"code": "DUPLICATE", "message": "该论文标识已存在"}) from exc
    db.refresh(paper)
    return JSONResponse(status_code=201, content={"id": paper.id, "verification_status": "pending"}, headers={"Location": f"/api/papers/{paper.id}"})


def _norm_title(title: str) -> str:
    from app.cleaning import normalize_title

    return normalize_title(title)



@router.get("/{paper_id}")
def get_paper(paper_id: int, db: Session = Depends(get_db)):
    paper = paper_query(db, PaperFilters()).filter(Paper.id == paper_id).one_or_none()
    if paper is None:
        raise HTTPException(status_code=404, detail={"code": "PAPER_NOT_FOUND", "message": "论文不存在"})
    venue = paper.venue
    directions = (
        db.query(PaperDirection, Direction)
        .join(Direction, PaperDirection.direction_id == Direction.id)
        .filter(PaperDirection.paper_id == paper.id)
        .all()
    )
    authors = (
        db.query(PaperAuthor, Author)
        .join(Author, PaperAuthor.author_id == Author.id)
        .filter(PaperAuthor.paper_id == paper.id)
        .order_by(PaperAuthor.author_order)
        .all()
    )
    return {
        "id": paper.id,
        "title": paper.title,
        "title_zh": paper.title_zh,
        "title_zh_machine": bool(paper.title_zh_machine),
        "title_norm": paper.title_norm,
        "abstract": abstract_text(paper.abstract),
        "authors": [{"name": a.name, "order": pa.author_order} for pa, a in authors],
        "venue": {"abbr": venue.abbr, "name": venue.name, "type": venue.type, "level": venue.ccf_level},
        "directions": [
            {"code": d.code, "name": d.name, "score": pd.score, "source": pd.source}
            for pd, d in directions
        ],
        "year": paper.year,
        "citation_count": paper.citation_count,
        "pdf_status": paper.pdf_status,
        "pdf_source": paper.pdf_source,
        "mode": "links",
        **paper_links(paper),
        "doi": paper.doi,
        "arxiv_id": paper.arxiv_id,
        "dblp_key": paper.dblp_key,
        "venue_confirmed": paper.venue_confirmed,
        "publication_date": paper.publication_date,
        "note": paper.note,
        "created_at": paper.created_at,
        "updated_at": paper.updated_at,
    }


@router.patch("/{paper_id}")
def patch_paper(paper_id: int, body: PaperPatchRequest, db: Session = Depends(get_db)):
    paper = db.query(Paper).filter(Paper.id == paper_id).one_or_none()
    if paper is None:
        raise HTTPException(status_code=404, detail={"code": "PAPER_NOT_FOUND", "message": "论文不存在"})
    if body.directions is not None:
        codes = set(body.directions)
        found = db.query(Direction).filter(Direction.code.in_(codes)).all()
        if len(found) != len(codes):
            raise _bad_request("存在未知 direction code")
        existing = db.query(PaperDirection).filter(PaperDirection.paper_id == paper_id).all()
        keep_ids = {direction.id for direction in found}
        existing_ids = {row.direction_id for row in existing}
        for row in existing:
            if row.direction_id in keep_ids:
                row.source = "manual"
            else:
                db.delete(row)
        for direction in found:
            if direction.id not in existing_ids:
                db.add(PaperDirection(paper_id=paper_id, direction_id=direction.id, score=0.0, source="manual"))
    if "note" in body.model_fields_set:
        paper.note = body.note
    if "title_zh" in body.model_fields_set:
        paper.title_zh = (body.title_zh.strip() or None) if body.title_zh else None
        paper.title_zh_machine = 0
    db.commit()
    directions = (
        db.query(Direction.code)
        .join(PaperDirection, PaperDirection.direction_id == Direction.id)
        .filter(PaperDirection.paper_id == paper_id)
        .all()
    )
    return {"id": paper_id, "directions": sorted(code for (code,) in directions)}


@router.delete("/{paper_id}", status_code=204)
def delete_paper(paper_id: int, db: Session = Depends(get_db)):
    paper = db.query(Paper).filter(Paper.id == paper_id).one_or_none()
    if paper is None:
        raise HTTPException(status_code=404, detail={"code": "PAPER_NOT_FOUND", "message": "论文不存在"})
    # 删除元数据不删除文件；已有存档可由用户检查后单独清理。
    db.delete(paper)
    db.commit()
