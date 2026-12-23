"""FTS5 英文全文检索：参数绑定、有限词数、共享 scope 和稳定排序。"""
import heapq
import re
from typing import Literal, NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Float, Integer, and_, bindparam, func, literal, or_, select, text, union_all
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.filtering import PAPER_SORTS, PaperFilters, bad_request, paper_filters, paper_query
from app.api.serializers import authors_for, directions_for, paper_card
from app.models import Author, Direction, Paper, PaperAuthor, PaperDirection
from app.cleaning import normalize_title
from app.services.fuzzy_terms import expand_tokens, title_vocabulary
from app.services import publication_admission
from app.services.search_tokens import stemmer
from app.services.query_aliases import keyword_query, query_topic
from app.services.research_query import (
    literal_research_groups,
    compile_research_match,
    resolve_research_query,
)
from app.services.search_tokens import localized_title_key, localized_tokens

router = APIRouter(prefix="/api/search", tags=["search"])

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


MAX_TITLE_QUERY = 2000
_FAST_PATH_MIN_PAPERS = 10000
_DEFAULT_ELIGIBLE_METADATA = publication_admission._eligible_metadata
_UNFILTERED = PaperFilters()


class _EligibilitySnapshot(NamedTuple):
    data_version: int
    total_changes: int
    ineligible: frozenset[int]


def _connection_ineligible_ids(db) -> frozenset[int] | None:
    """Connection-scoped ineligible paper IDs bound to SQLite data_version."""
    if db.bind.dialect.name != "sqlite":
        return None
    if publication_admission._eligible_metadata is not _DEFAULT_ELIGIBLE_METADATA:
        return None
    if db.autoflush:
        db.flush()
    connection = db.connection()
    driver = connection.connection.driver_connection
    if driver.in_transaction:
        return None
    data_version, total_papers = connection.exec_driver_sql(
        "SELECT (SELECT data_version FROM pragma_data_version), (SELECT count(*) FROM papers)"
    ).one()
    cached: _EligibilitySnapshot | None = connection.info.get("search_ineligible_snapshot")
    if (cached is not None
            and cached.data_version == data_version
            and cached.total_changes == driver.total_changes):
        return cached.ineligible
    if total_papers < _FAST_PATH_MIN_PAPERS:
        return None
    eligible_fn = publication_admission._eligible_metadata
    ineligible = set()
    cursor = driver.execute(
        "SELECT p.id, p.venue_confirmed, p.ccf_level, v.ccf_level, v.type, "
        "p.title, p.doi, p.publisher_key, p.dblp_key, v.dblp_stream "
        "FROM papers p LEFT JOIN venues v ON v.id = p.venue_id"
    )
    for pid, confirmed, p_level, v_level, v_type, title, doi, pub_key, dblp_key, stream in cursor:
        if (confirmed != 1
                or p_level not in ("A", "B")
                or v_level not in ("A", "B")
                or v_type not in ("conf", "journal")
                or p_level != v_level
                or not eligible_fn(title, doi, pub_key, dblp_key, stream)):
            ineligible.add(pid)
    frozen = frozenset(ineligible)
    if not driver.in_transaction:
        connection.info["search_ineligible_snapshot"] = _EligibilitySnapshot(
            data_version=data_version,
            total_changes=driver.total_changes,
            ineligible=frozen,
        )
    return frozen


def _fetch_title_norms(driver, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    result = {}
    ordered = sorted(ids)
    for start in range(0, len(ordered), 900):
        chunk = ordered[start:start + 900]
        placeholders = ",".join("?" * len(chunk))
        for pid, title_norm in driver.execute(
            f"SELECT id, title_norm FROM papers WHERE id IN ({placeholders})", chunk
        ):
            result[pid] = title_norm or ""
    return result


def _fast_unfiltered_relevance(db, q, match_expr, page, size, *, research=False,
                               research_groups=None, ineligible: frozenset[int]):
    driver = db.connection().connection.driver_connection
    offset = (page - 1) * size
    needed = offset + size
    if research and research_groups:
        all_localized_only = all(
            group["english"] is None and group["localized"] is not None for group in research_groups
        )
        if all_localized_only:
            localized_all = " AND ".join(group["localized"] for group in research_groups)
            eligible = [
                (pid, score)
                for pid, score in driver.execute(
                    "SELECT rowid, bm25(paper_localized_fts) FROM paper_localized_fts "
                    "WHERE paper_localized_fts MATCH ?",
                    (localized_all,),
                )
                if pid not in ineligible
            ]
            total = len(eligible)
            if offset >= total:
                return total, [], {}
            top = heapq.nsmallest(needed, eligible, key=lambda row: (row[1], -row[0]))[offset:]
            return total, [row[0] for row in top], {row[0]: row[1] for row in top}
        group_sets = []
        for group in research_groups:
            ids_set = set()
            if group["english"] is not None:
                ids_set.update(
                    row[0] for row in driver.execute(
                        "SELECT rowid FROM papers_fts WHERE papers_fts MATCH ?",
                        (group["english"],),
                    )
                )
            if group["localized"] is not None:
                ids_set.update(
                    row[0] for row in driver.execute(
                        "SELECT rowid FROM paper_localized_fts WHERE paper_localized_fts MATCH ?",
                        (group["localized"],),
                    )
                )
            if not ids_set:
                return 0, [], {}
            group_sets.append(ids_set)
        group_sets.sort(key=len)
        matched = group_sets[0]
        for other in group_sets[1:]:
            matched &= other
            if not matched:
                return 0, [], {}
        matched -= ineligible
        total = len(matched)
        if offset >= total:
            return total, [], {}
        if match_expr is not None:
            bm25_map = dict(
                driver.execute(
                    "SELECT rowid, bm25(papers_fts, 8.0, 1.0) FROM papers_fts WHERE papers_fts MATCH ?",
                    (match_expr,),
                )
            )
            if all(group["english"] for group in research_groups):
                title_hits = {
                    row[0] for row in driver.execute(
                        "SELECT rowid FROM papers_fts WHERE papers_fts MATCH ?",
                        ("title : (" + match_expr + ")",),
                    )
                }
            else:
                title_hits = set()
        else:
            localized_match = " AND ".join(group["localized"] for group in research_groups)
            bm25_map = dict(
                driver.execute(
                    "SELECT rowid, bm25(paper_localized_fts) FROM paper_localized_fts "
                    "WHERE paper_localized_fts MATCH ?",
                    (localized_match,),
                )
            )
            title_hits = set()
        top_ids = heapq.nsmallest(
            needed,
            matched,
            key=lambda pid: (0 if pid in title_hits else 1, bm25_map.get(pid, 0.0), -pid),
        )[offset:]
        return total, top_ids, {pid: bm25_map.get(pid, 0.0) for pid in top_ids}

    exact_title = normalize_title(q)
    scores: dict[int, float | None] = {}
    for pid, sc in driver.execute(
        "SELECT rowid, bm25(papers_fts, 8.0, 1.0) FROM papers_fts WHERE papers_fts MATCH ?",
        (match_expr,),
    ):
        if pid not in ineligible:
            scores[pid] = sc
    title_fts_ids = {
        row[0] for row in driver.execute(
            "SELECT rowid FROM paper_titles_fts WHERE paper_titles_fts MATCH ?",
            (match_expr,),
        )
        if row[0] not in ineligible
    }
    for pid in title_fts_ids:
        scores.setdefault(pid, None)
    exact_ids = {
        row[0] for row in driver.execute(
            "SELECT id FROM papers WHERE title_norm = ?",
            (exact_title,),
        )
        if row[0] not in ineligible
    }
    for pid in exact_ids:
        scores.setdefault(pid, None)
    total = len(scores)
    if offset >= total:
        return total, [], {}
    title_phrase = 'title : "' + ' '.join(_TOKEN_RE.findall(exact_title)) + '"'
    title_phrase_ids = {
        row[0] for row in driver.execute(
            "SELECT rowid FROM papers_fts WHERE papers_fts MATCH ?",
            (title_phrase,),
        )
    }
    single_literal = match_expr == '"' + exact_title + '"'
    if single_literal:
        title_terms_ids = title_phrase_ids
    else:
        title_terms_ids = {
            row[0] for row in driver.execute(
                "SELECT rowid FROM papers_fts WHERE papers_fts MATCH ?",
                ('title : (' + match_expr + ')',),
            )
        }
    needle = " " + exact_title + " "
    norm_phrase_ids = set()
    extra_norm_candidates = title_fts_ids - exact_ids - title_phrase_ids
    if extra_norm_candidates:
        for pid, norm in _fetch_title_norms(driver, extra_norm_candidates).items():
            if needle in (" " + norm + " "):
                norm_phrase_ids.add(pid)

    def rank_key(item):
        pid, sc = item
        if pid in exact_ids:
            prio = 0
        elif pid in norm_phrase_ids or pid in title_phrase_ids:
            prio = 1
        elif pid in title_fts_ids or (not single_literal and pid in title_terms_ids):
            prio = 2
        else:
            prio = 3
        return (prio, 0 if sc is None else 1, 0.0 if sc is None else sc, -pid)

    top = heapq.nsmallest(needed, scores.items(), key=rank_key)[offset:]
    return total, [pid for pid, _ in top], dict(top)


def _build_match_expr(q: str, *, exact_title=False) -> str | None:
    if len(q) > MAX_TITLE_QUERY:
        raise bad_request('完整标题最多 2000 字符')
    tokens = _TOKEN_RE.findall(normalize_title(q))
    if _CJK_RE.search(q) and exact_title:
        return None
    if not tokens or _CJK_RE.search(q):
        if exact_title and tokens:
            return None
        raise HTTPException(
            status_code=400,
            detail={"code": "EMPTY_QUERY", "message": "请输入英文关键词或已收录的中文方向名称"},
        )
    if len(q) > 300 or len(tokens) > 24:
        if exact_title:
            return None
        raise bad_request("关键词最多 300 字符、24 个英文词条；更长输入必须是已收录的完整标题")
    terms = ["\"" + tok + "\"" for tok in tokens]
    return " AND ".join(terms)


def search_predicate(q: str, match_expr: str | None, *, exact_chinese=False):
    exact = Paper.title_norm == normalize_title(q) if not _CJK_RE.search(q) else False
    exact_zh = _localized_exact_predicate(q) if exact_chinese or _CJK_RE.search(q) else False
    if match_expr is None:
        return or_(exact, exact_zh)
    # A normalized title index covers scientific Unicode without scanning the
    # entire paper table for every keystroke or weakening token boundaries.
    # IN already deduplicates the three streams into one rowid lookup.
    return Paper.id.in_(union_all(
        select(Paper.id).where(exact) if exact is not False else select(Paper.id).where(False),
        select(Paper.id).where(exact_zh) if exact_zh is not False else select(Paper.id).where(False),
        text("SELECT rowid FROM papers_fts WHERE papers_fts MATCH :match_q").columns(rowid=Integer),
        text("SELECT rowid FROM paper_titles_fts WHERE paper_titles_fts MATCH :match_q").columns(rowid=Integer),
    ))


def _localized_exact_predicate(q: str):
    """Use localized FTS postings to bound normalized-title verification."""
    tokens = localized_tokens(q)
    if not tokens:
        return False
    # Every indexed token in an exact title must appear in the document.
    # Bounding to the 16 longest tokens keeps long titles fast and safe.
    selected = sorted(dict.fromkeys(tokens), key=lambda value: (-len(value), value))[:16]
    expression = " AND ".join('"' + token.replace('"', '""') + '"' for token in selected)
    candidates = text(
        "SELECT rowid FROM paper_localized_fts WHERE paper_localized_fts MATCH :localized_exact"
    ).bindparams(bindparam("localized_exact", value=expression)).columns(rowid=Integer)
    return and_(
        Paper.id.in_(candidates),
        func.api_localized_title_key(Paper.title_zh) == localized_title_key(q),
    )



def _filter_localized_research_ids(db, candidate_ids: set[int], groups: list[dict]) -> set[int]:
    """Narrow a small localized candidate set across English and localized FTS."""
    remaining = set(candidate_ids)
    if not remaining:
        return remaining
    en_stmt = text(
        "SELECT rowid FROM papers_fts WHERE papers_fts MATCH :expr AND rowid IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    zh_stmt = text(
        "SELECT rowid FROM paper_localized_fts WHERE paper_localized_fts MATCH :expr AND rowid IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    for group in groups:
        ids_list = sorted(remaining)
        matched = set()
        if group["english"] is not None:
            matched.update(row[0] for row in db.execute(en_stmt, {"expr": group["english"], "ids": ids_list}).all())
        if group["localized"] is not None:
            matched.update(row[0] for row in db.execute(zh_stmt, {"expr": group["localized"], "ids": ids_list}).all())
        remaining &= matched
        if not remaining:
            break
    return remaining


def _search_page(db, filters, q, match_expr, sort, page, size, *, research=False,
                 research_groups=None, exact_chinese=False):
    if filters == _UNFILTERED and sort == "relevance" and (
        (research and research_groups) or (not research and match_expr is not None)
    ):
        ineligible = _connection_ineligible_ids(db)
        if ineligible is not None:
            return _fast_unfiltered_relevance(
                db, q, match_expr, page, size,
                research=research, research_groups=research_groups, ineligible=ineligible,
            )
    scoped = paper_query(db, filters)
    fast_research_english_only = False
    fast_research_localized_only = False
    if research:
        groups = research_groups or []
        if not groups:
            raise bad_request("研究方向检索词为空")
        all_localized_only = all(group["english"] is None and group["localized"] is not None for group in groups)
        localized_only = [group["localized"] for group in groups if group["english"] is None and group["localized"] is not None]
        use_cte = False
        if all_localized_only:
            fast_research_localized_only = True
            localized_all = " AND ".join(group["localized"] for group in groups)
            if sort != "relevance":
                localized_fts = text(
                    "SELECT rowid AS paper_id FROM paper_localized_fts WHERE paper_localized_fts MATCH :localized_q"
                ).columns(paper_id=Integer)
                query = scoped.filter(Paper.id.in_(localized_fts)).params(localized_q=localized_all)
            else:
                query = scoped
        elif localized_only:
            loc_expr = " AND ".join(localized_only)
            loc_ids = {
                row[0] for row in db.execute(
                    text("SELECT rowid FROM paper_localized_fts WHERE paper_localized_fts MATCH :loc_q LIMIT 501"),
                    {"loc_q": loc_expr},
                ).all()
            }
            if not loc_ids:
                return 0, [], {}
            if len(loc_ids) <= 500:
                mixed_groups = [group for group in groups if group["english"] is not None]
                matched_ids = _filter_localized_research_ids(db, loc_ids, mixed_groups)
                if not matched_ids:
                    return 0, [], {}
                query = scoped.filter(Paper.id.in_(sorted(matched_ids)))
            else:
                use_cte = True
        elif match_expr is not None:
            any_localized = " OR ".join(group["localized"] for group in groups if group["localized"] is not None)
            loc_ids = {
                row[0] for row in db.execute(
                    text("SELECT rowid FROM paper_localized_fts WHERE paper_localized_fts MATCH :loc_q LIMIT 501"),
                    {"loc_q": any_localized},
                ).all()
            } if any_localized else set()
            if len(loc_ids) <= 500:
                extra_ids = _filter_localized_research_ids(db, loc_ids, groups) if loc_ids else set()
                english_fts = text(
                    "SELECT rowid AS paper_id FROM papers_fts WHERE papers_fts MATCH :research_en_all"
                ).columns(paper_id=Integer)
                if extra_ids:
                    query = scoped.filter(or_(
                        Paper.id.in_(english_fts),
                        Paper.id.in_(sorted(extra_ids)),
                    )).params(research_en_all=match_expr)
                else:
                    fast_research_english_only = True
                    query = scoped.filter(Paper.id.in_(english_fts)).params(research_en_all=match_expr)
            else:
                use_cte = True
        else:
            use_cte = True
        if use_cte:
            ctes, params = [], {}
            for index, expressions in enumerate(groups):
                name, english_key, localized_key = f"research_group_{index}", f"research_en_{index}", f"research_local_{index}"
                sources = []
                if expressions["english"] is not None:
                    sources.append(f"SELECT rowid AS paper_id FROM papers_fts WHERE papers_fts MATCH :{english_key}")
                    params[english_key] = expressions["english"]
                if expressions["localized"] is not None:
                    sources.append(f"SELECT rowid AS paper_id FROM paper_localized_fts WHERE paper_localized_fts MATCH :{localized_key}")
                    params[localized_key] = expressions["localized"]
                ctes.append(f"{name} AS ({' UNION '.join(sources)})")
            joins = " ".join(f"JOIN research_group_{index} USING (paper_id)" for index in range(1, len(ctes)))
            candidate_sql = text(
                "WITH " + ", ".join(ctes) + " SELECT paper_id FROM research_group_0 " + joins
            ).columns(paper_id=Integer)
            query = scoped.filter(Paper.id.in_(candidate_sql)).params(**params)
    else:
        query = scoped.filter(search_predicate(q, match_expr, exact_chinese=exact_chinese))
        if match_expr is not None:
            query = query.params(match_q=match_expr)
    candidates = query
    score = literal(0.0).label('score')
    if match_expr is None and not (research and research_groups):
        order = (Paper.id.desc(),) if sort == 'relevance' else PAPER_SORTS[sort]
    elif sort != 'relevance':
        order = PAPER_SORTS[sort]
    elif research and research_groups:
        if match_expr is not None:
            hits = text('''SELECT rowid AS paper_id, bm25(papers_fts, 8.0, 1.0) AS score
                FROM papers_fts WHERE papers_fts MATCH :match_q''')\
                .columns(paper_id=Integer, score=Float).subquery('hits')
            if fast_research_english_only:
                query = scoped.join(hits, hits.c.paper_id == Paper.id).params(match_q=match_expr)
            else:
                query = query.outerjoin(hits, hits.c.paper_id == Paper.id).params(match_q=match_expr)
        else:
            hits = text('''SELECT rowid AS paper_id, bm25(paper_localized_fts) AS score
                FROM paper_localized_fts WHERE paper_localized_fts MATCH :localized_q''')\
                .columns(paper_id=Integer, score=Float).subquery('hits')
            localized_match = " AND ".join(group["localized"] for group in research_groups)
            if fast_research_localized_only:
                query = scoped.join(hits, hits.c.paper_id == Paper.id).params(localized_q=localized_match)
                candidates = query
            else:
                query = query.outerjoin(hits, hits.c.paper_id == Paper.id).params(localized_q=localized_match)
        score = func.coalesce(hits.c.score, 0.0).label('score')
        order = (score.asc(), Paper.id.desc())
        if match_expr and all(group['english'] for group in research_groups):
            title_hits = text('SELECT rowid FROM papers_fts WHERE papers_fts MATCH :title_terms').columns(rowid=Integer)
            order = (Paper.id.in_(title_hits).desc(), *order)
            query = query.params(title_terms='title : (' + match_expr + ')')
    else:
        exact_title = normalize_title(q)
        # Read each postings list once. MIN skips the NULL placeholders for
        # title-only matches, preserving the global BM25 of every full-text hit.
        hits = text('''SELECT paper_id, min(score) AS score, max(title_hit) AS title_hit
            FROM (
                SELECT rowid AS paper_id, bm25(papers_fts, 8.0, 1.0) AS score, 0 AS title_hit
                  FROM papers_fts WHERE papers_fts MATCH :match_q
                UNION ALL SELECT rowid, NULL, 1 FROM paper_titles_fts WHERE paper_titles_fts MATCH :match_q
                UNION ALL SELECT id, NULL, 0 FROM papers WHERE title_norm = :exact_title
            ) GROUP BY paper_id''').columns(paper_id=Integer, score=Float, title_hit=Integer).subquery('hits')
        query = scoped.join(hits, hits.c.paper_id == Paper.id).params(match_q=match_expr)
        score = hits.c.score.label('score')
        title_phrase = 'title : "' + ' '.join(_TOKEN_RE.findall(exact_title)) + '"'
        title_terms = 'title : (' + match_expr + ')'
        # For a single literal, the title phrase already covers the title-AND tier.
        title_and = '' if match_expr == '"' + exact_title + '"' else (
            'WHEN papers.id IN (SELECT rowid FROM papers_fts WHERE papers_fts MATCH :title_terms) THEN 2 ')
        priority = text('''CASE
            WHEN papers.title_norm = :exact_title THEN 0
            WHEN (' ' || papers.title_norm || ' ') LIKE :normalized_phrase THEN 1
            WHEN papers.id IN (SELECT rowid FROM papers_fts WHERE papers_fts MATCH :title_phrase) THEN 1
            WHEN hits.title_hit = 1 THEN 2
            ''' + title_and + 'ELSE 3 END')
        query = query.params(exact_title=exact_title, normalized_phrase='% ' + exact_title + ' %',
                             title_phrase=title_phrase, title_terms=title_terms)
        order = (priority, text('score ASC'), Paper.id.desc())
    # The total and page share one eligibility/filter pass. An empty later page
    # still needs a count so it cannot be mistaken for a missing keyword match.
    rows = (query.with_entities(Paper.id, score, func.count().over().label('total'))
            .order_by(*order).offset((page - 1) * size).limit(size).all())
    total = rows[0][2] if rows else candidates.count() if page > 1 else 0
    ids = [row[0] for row in rows]
    page_scores = {row[0]: row[1] for row in rows}
    if ids and match_expr is not None and sort != 'relevance':
        # BM25 uses global term statistics even when rowid limits the output.
        # Date/year/citation sorting needs scores only for the displayed page.
        statement = text(
            'SELECT rowid, bm25(papers_fts, 8.0, 1.0) FROM papers_fts '
            'WHERE papers_fts MATCH :match_q AND rowid IN :page_ids'
        ).bindparams(bindparam('page_ids', expanding=True))
        page_scores.update(db.execute(statement, {'match_q': match_expr, 'page_ids': ids}).all())
    return total, ids, page_scores


def _search_authors(db, filters, q, sort, page, size):
    from app.services.author_search import author_match_expression, author_tokens

    expression = author_match_expression(author_tokens(q))
    availability = db.connection().exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='authors_search_fts'"
    )
    try:
        available=availability.first() is not None
    finally:
        availability.close()
    if not available:
        raise HTTPException(status_code=503, detail={
            'code': 'AUTHOR_INDEX_UNAVAILABLE', 'message': '作者索引尚未建立，请启用数据库初始化后重启本地后端'})
    matched = text("SELECT rowid FROM authors_search_fts WHERE authors_search_fts MATCH :author_match").columns(rowid=Integer)
    authorship = select(PaperAuthor.paper_id).where(PaperAuthor.author_id.in_(matched))
    query = paper_query(db, filters).filter(Paper.id.in_(authorship)).params(author_match=expression)
    actual_sort = "publication_desc" if sort == "relevance" else sort
    rows = (query.with_entities(Paper.id, func.count().over().label("total"))
            .order_by(*PAPER_SORTS[actual_sort]).offset((page - 1) * size).limit(size).all())
    total = rows[0][1] if rows else query.count() if page > 1 else 0
    ids = [row[0] for row in rows]
    by_id = {paper.id: paper for paper in db.query(Paper).filter(Paper.id.in_(ids)).all()} if ids else {}
    matched_names = {}
    if ids:
        names = (db.query(PaperAuthor.paper_id, Author.name).join(Author, Author.id == PaperAuthor.author_id)
                 .filter(PaperAuthor.paper_id.in_(ids), Author.id.in_(matched)).params(author_match=expression)
                 .order_by(PaperAuthor.paper_id, PaperAuthor.author_order, Author.id).all())
        for pid, name in names:
            if name not in matched_names.setdefault(pid, []):
                matched_names[pid].append(name)
    dirs, authors = directions_for(db, ids), authors_for(db, ids)
    return {"total": total, "page": page, "size": size,
            "items": [{**paper_card(by_id[pid], dirs, authors), "score": 0.0,
                       "matched_authors": sorted(matched_names.get(pid, []))} for pid in ids if pid in by_id],
            "match_mode": "author", "query_expansions": [], "effective_sort": actual_sort}


def _search_published(
    q: str = Query(..., max_length=MAX_TITLE_QUERY),
    filters: PaperFilters = Depends(paper_filters),
    sort: Literal["relevance", "publication_desc", "created_desc", "year_desc", "citation_desc"] = "relevance",
    page: int = 1,
    size: int = 20,
    db: Session = Depends(get_db),
    match: Literal['auto', 'keywords', 'exact', 'fuzzy', 'author'] = 'auto',
):
    if page < 1 or not 1 <= size <= 100:
        raise bad_request("page>=1 且 1<=size<=100")
    if match == 'author':
        return _search_authors(db, filters, q, sort, page, size)
    rewritten = keyword_query(q)
    if match == 'auto' and rewritten != q:
        canonical = _search_published(q=rewritten, filters=filters, sort=sort, page=page, size=size, db=db, match='keywords')
        if canonical['total']:
            return {**canonical, 'query_rewrite': rewritten}
        try:
            original = _search_published(q=q, filters=filters, sort=sort, page=page, size=size, db=db, match='keywords')
        except HTTPException as error:
            if error.status_code != 400 or not isinstance(error.detail, dict) or error.detail.get('code') != 'EMPTY_QUERY':
                raise
            original = None
        if original and original['total']:
            return original
        result = _search_published(q=rewritten, filters=filters, sort=sort, page=page, size=size, db=db, match='fuzzy')
        return {**result, 'query_rewrite': rewritten}
    selected_topic = query_topic(q, match, db.query(Direction).filter(Direction.enabled == 1).all()) if _CJK_RE.search(q) else None
    if selected_topic is not None:
        query = paper_query(db, filters).filter(Paper.id.in_(
            db.query(PaperDirection.paper_id).filter(PaperDirection.direction_id == selected_topic.id)))
        actual_sort = 'publication_desc' if sort == 'relevance' else sort
        rows = (query.with_entities(Paper.id, func.count().over().label('total'))
                .order_by(*PAPER_SORTS[actual_sort]).offset((page-1)*size).limit(size).all())
        total = rows[0][1] if rows else query.count() if page > 1 else 0
        ids = [row[0] for row in rows]
        by_id = {p.id: p for p in db.query(Paper).filter(Paper.id.in_(ids)).all()} if ids else {}
        papers = [by_id[pid] for pid in ids if pid in by_id]
        directions, authors = directions_for(db, ids), authors_for(db, ids)
        return {'total':total, 'page':page, 'size':size,
                'items':[{**paper_card(p, directions, authors), 'score':0.0} for p in papers],
                'match_mode':'topic', 'query_expansions':[], 'effective_sort':actual_sort,
                'query_topic':{'code':selected_topic.code, 'name':selected_topic.name}}
    chinese = bool(_CJK_RE.search(q))
    exact_title = normalize_title(q)
    extended = len(q) > 300 or len(_TOKEN_RE.findall(exact_title)) > 24 or chinese
    exists = False
    # A known Chinese title bypasses concept and bigram limits even if the
    # current venue/year filter excludes it. Explicit exact needs no preflight.
    if extended and match != 'exact' and len(q) <= MAX_TITLE_QUERY:
        predicate = _localized_exact_predicate(q) if chinese else Paper.title_norm == exact_title
        exists = paper_query(db, PaperFilters()).with_entities(Paper.id).filter(predicate).first() is not None
    if chinese and (match == 'exact' or (match == 'auto' and exists)):
        match = 'exact'
    elif chinese and len(q) <= 300:
        try:
            research = resolve_research_query(q, match)
            # Explicit keyword/fuzzy modes use literal Chinese bigrams, without
            # expanding research aliases or applying English spelling edits.
            groups = research['groups'] if research else literal_research_groups(q)
            research_match = compile_research_match(groups)
        except ValueError as error:
            raise bad_request(str(error)) from error
        total, ids, scores = _search_page(
            db, filters, q, research_match['english'], sort, page, size,
            research=True, research_groups=research_match['groups']
        )
        papers = db.query(Paper).filter(Paper.id.in_(ids)).all() if ids else []
        by_id = {paper.id: paper for paper in papers}
        dirs, authors = directions_for(db, ids), authors_for(db, ids)
        return {
            'total': total, 'page': page, 'size': size,
            'items': [{**paper_card(by_id[pid], dirs, authors), 'score': round(scores[pid] or 0.0, 4)}
                      for pid in ids if pid in by_id],
            'match_mode': 'research' if research else match,
            'query_expansions': [],
            **({'query_concepts': research['concepts'], 'query_rewrite': research['rewrite'],
                'query_unresolved': research['unresolved']} if research else {}),
        }
    elif chinese and len(q) <= MAX_TITLE_QUERY:
        raise bad_request('中文关键词最多 300 字符，更长输入请选择完整标题')
    match_expr = _build_match_expr(q, exact_title=exists or match == 'exact')
    if match == 'exact':
        match_expr = None
    match_mode = 'exact' if match == 'exact' else 'keywords'
    expansions = []
    total, ids, scores = 0, [], {}
    if match != 'fuzzy' or match_expr is None:
        total, ids, scores = _search_page(db, filters, q, match_expr, sort, page, size,
                                          exact_chinese=bool(_CJK_RE.search(q)))
    if match_expr is not None and (match == 'fuzzy' or (match == 'auto' and total == 0)):
        vocabulary = title_vocabulary(db)
        tokens = list(dict.fromkeys(stemmer(token) for token in _TOKEN_RE.findall(exact_title)))
        groups = expand_tokens(tokens, vocabulary, raw_tokens=_TOKEN_RE.findall(exact_title))
        expansions = [{'token': token, 'alternatives': terms[1:]} for token, terms in zip(tokens, groups, strict=True) if len(terms) > 1]
        match_expr = ' AND '.join('(' + ' OR '.join('"' + term + '"' for term in terms) + ')' for terms in groups)
        total, ids, scores = _search_page(db, filters, q, match_expr, sort, page, size)
        match_mode = 'fuzzy'
    papers = db.query(Paper).filter(Paper.id.in_(ids)).all() if ids else []
    by_id = {p.id: p for p in papers}
    dirs = directions_for(db, ids)
    authors = authors_for(db, ids)
    items = []
    for p in (by_id[i] for i in ids if i in by_id):
        card = paper_card(p, dirs, authors)
        card["score"] = round(scores[p.id] or 0.0, 4)  # 保留旧响应 bm25 字段。
        items.append(card)
    return {"total": total, "page": page, "size": size, "items": items,
            "match_mode": match_mode, "query_expansions": expansions}


@router.get('')
def search(
    q: str = Query(..., max_length=MAX_TITLE_QUERY),
    filters: PaperFilters = Depends(paper_filters),
    sort: Literal['relevance', 'publication_desc', 'created_desc', 'year_desc', 'citation_desc'] = 'relevance',
    page: int = 1,
    size: int = 20,
    db: Session = Depends(get_db),
    match: Literal['auto', 'keywords', 'exact', 'fuzzy', 'author'] = 'auto',
):
    from app.services.accepted_publications import REFERENCE_ROWS, accepted_references, match_accepted_references

    candidates = match_accepted_references(REFERENCE_ROWS, q, filters, match)
    references = accepted_references(db, candidates)
    actual_match = 'exact' if match == 'auto' and normalize_title(q) and match_accepted_references(references, q, filters, 'exact') else match
    result = _search_published(q=q, filters=filters, sort=sort, page=page, size=size, db=db, match=actual_match)
    topic = (result.get('query_topic') or {}).get('code')
    if topic:
        references = accepted_references(db, match_accepted_references(REFERENCE_ROWS, q, filters, match, topic))
    matched = match_accepted_references(references, q, filters, match, topic)
    return {**result, 'accepted_items': matched} if matched else result
