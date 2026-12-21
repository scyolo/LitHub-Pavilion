"""FTS5 英文全文检索：参数绑定、有限词数、共享 scope 和稳定排序。"""
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Float, Integer, and_, bindparam, func, literal, or_, select, text, union_all
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.filtering import PAPER_SORTS, PaperFilters, bad_request, paper_filters, paper_query
from app.api.serializers import authors_for, directions_for, paper_card
from app.models import Author, Direction, Paper, PaperAuthor, PaperDirection
from app.cleaning import normalize_title
from app.services.fuzzy_terms import expand_tokens, title_vocabulary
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
    """Use one localized FTS posting to bound normalized-title verification."""
    tokens = localized_tokens(q)
    if not tokens:
        return False
    # Any indexed token in an exact title is a safe candidate filter. Pick the
    # longest to keep common CJK bigrams and short ASCII fragments bounded.
    token = max(tokens, key=len)
    expression = '"' + token.replace('"', '""') + '"'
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
    scoped = paper_query(db, filters)
    fast_research_english_only = False
    if research:
        groups = research_groups or []
        if not groups:
            raise bad_request("研究方向检索词为空")
        localized_only = [group["localized"] for group in groups if group["english"] is None and group["localized"] is not None]
        use_cte = False
        if localized_only:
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
