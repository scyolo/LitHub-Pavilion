import { stemmer } from "stemmer";
import { publicationSortKey, safeExternalUrl } from "../lib/presentation.js";
import { expandTokens } from "./fuzzy-terms.js";
import { keywordQuery, queryTopic } from "./query-aliases.js";
import { createConferenceScope, includesAssociated } from './conference-scope.js';
import { acceptedTitleParams, attachAcceptedReferences, validateAcceptedReferences } from './accepted-publications.js';
import { authorTokens, matchingAuthors, compareAuthorNames } from './author-search.js';
import { hasChinese, localizedTokens, localizedTitleKey, resolveResearchQuery, researchTokenGroups, researchMetadata } from './research-query.js';
import researchContract from './research_concepts.json' with { type: 'json' };

import { readerError } from "./reader-errors.js";
export { readerError } from "./reader-errors.js";

export function parseParams(params = {}, search = false) {
  const values = Object.fromEntries(Object.entries(params).filter(([, value]) => value !== "" && value != null));
  for (const [key, allowed] of Object.entries({ level: ["A", "B"], type: ["conf", "journal"], access: ["oa", "official"], pdf_status: ["pending", "downloaded", "failed", "closed"], match: ["auto", "keywords", "exact", "fuzzy", "author"] })) {
    if (values[key] !== undefined && !allowed.includes(values[key])) throw readerError(`${key} 参数不正确`);
  }
  if (values.year !== undefined && !/^[1-9][0-9]{3}$/.test(String(values.year))) throw readerError("year 必须是四位年份");
  if (values.include_associated !== undefined && ![true, false, 1, 0, '1', '0', 'true', 'false'].includes(values.include_associated)) throw readerError('include_associated 参数不正确');
  const directions = values.direction === undefined ? [] : [...new Set(String(values.direction).split(",").map((code) => code.trim()))];
  if (directions.some((code) => !code)) throw readerError("direction 必须是非空 code");
  const venue = values.venue === undefined ? null : String(values.venue).trim();
  if (venue === "") throw readerError("venue 必须是非空缩写");
  const page = Number(values.page ?? 1), size = Number(values.size ?? 20);
  if (!Number.isSafeInteger(page) || page < 1 || !Number.isSafeInteger(size) || size < 1 || size > 100) throw readerError("page>=1 且 1<=size<=100");
  const sort = values.sort ?? (search ? "relevance" : "publication_desc");
  if (!["publication_desc", "created_desc", "year_desc", "citation_desc", ...(search ? ["relevance"] : [])].includes(sort)) throw readerError("不支持的论文排序");
  return { ...values, directions, venue, page, size, sort };
}

export function queryTokens(q, exactTitle = false) {
  if (typeof q !== "string" || q.length > 2000) throw readerError("完整标题最多 2000 字符");
  if (hasChinese(q)) {
    if (exactTitle) return [];
    if (q.length > 300) throw readerError("中文关键词最多 300 字符；更长输入请选择完整标题");
    const tokens = localizedTokens(q);
    if (tokens.length > researchContract.max_groups || tokens.length > researchContract.max_alternatives) {
      throw readerError(`研究方向过多，请缩短查询（最多 ${researchContract.max_groups} 个检索条件、${researchContract.max_alternatives} 个同义词）`);
    }
    return tokens;
  }
  const tokens = normalizedTitle(q).match(/[A-Za-z0-9]+/g) || [];
  if (!tokens.length || /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u{20000}-\u{323af}]/u.test(q)) {
    if (exactTitle && tokens.length) return [];
    throw readerError("请输入英文关键词或已收录的中文方向名称", 400, "EMPTY_QUERY");
  }
  if (q.length > 300 || tokens.length > 24) {
    if (exactTitle) return [];
    throw readerError("关键词最多 300 字符、24 个英文词条；更长输入必须是已收录的完整标题");
  }
  return [...new Set(tokens.map((token) => stemmer(token.toLowerCase())))];
}

export function normalizedTitle(value) {
  return value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}

export function createSnapshotEngine({ manifest, catalog, papers, preparedIndex }) {
  if (manifest.schema_version !== 1 || !Number.isFinite(Date.parse(manifest.generated_at)) || !Array.isArray(papers) || papers.length !== manifest.paper_count || !Array.isArray(catalog?.venues) || !Array.isArray(catalog?.directions) || !Array.isArray(catalog?.logs)) throw readerError("静态快照格式不正确，请重新导出", 503, "INVALID_SNAPSHOT");
  const byId = new Map(), venueMap = new Map(catalog.venues.map((venue) => [venue.abbr, venue]));
  const conferenceScope = createConferenceScope(catalog);
  validateAcceptedReferences(catalog.accepted_papers || [], catalog.venues);
  for (const paper of papers) {
    if (!Number.isSafeInteger(paper.id) || paper.id <= 0 || byId.has(paper.id) || !venueMap.has(paper.venue) || !["A", "B"].includes(paper.level) || !["conf", "journal"].includes(paper.venue_type) || typeof paper.title !== "string" || (paper.title_zh != null && typeof paper.title_zh !== "string") || !Array.isArray(paper.directions) || !Array.isArray(paper.authors) || !Array.isArray(paper.direction_details)) throw readerError("静态快照含重复或无效论文", 503, "INVALID_SNAPSHOT");
    for (const field of ["official_url", "oa_url"]) if (paper[field] && !safeExternalUrl(paper[field])) throw readerError("静态快照含不安全的论文链接", 503, "INVALID_SNAPSHOT");
    byId.set(paper.id, paper);
  }
  const timestamp = Date.parse(manifest.generated_at), currentYear = new Date(timestamp).getUTCFullYear();
  const timestamps = new Map(papers.map((paper) => [paper.id, Date.parse(paper.created_at) || 0]));
  const publicationDates = new Map(papers.map((paper) => [paper.id, publicationSortKey(paper)]));
  const dashboards = new Map();
  const exactTitles = new Map();
  for (const paper of papers) {
    for (const title of [localizedTitleKey(paper.title), ...(paper.title_zh ? [localizedTitleKey(paper.title_zh)] : [])]) {
      if (!exactTitles.has(title)) exactTitles.set(title, []);
      exactTitles.get(title).push(paper.id);
    }
  }
  let index;
  function searchIndex() {
    if (index) return index;
    if (preparedIndex) {
      index = { ...preparedIndex, exactTitles, titleTokens: new Map(papers.map((paper) => [paper.id, (normalizedTitle(paper.title).match(/[a-z0-9]+/g) || []).map((term) => stemmer(term))])) };
      return index;
    }
    const postings = new Map(), lengths = new Map(), titleTokens = new Map();
    let totalLength = 0;
    for (const paper of papers) {
      const terms = `${paper.title} ${paper.abstract || ""}`.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
      lengths.set(paper.id, terms.length);
      totalLength += terms.length;
      const titleTerms = (normalizedTitle(paper.title).match(/[a-z0-9]+/g) || []).map((term) => stemmer(term));
      titleTokens.set(paper.id, titleTerms);
      const frequency = new Map();
      for (const term of terms) {
        const token = /^[a-z0-9]+$/.test(term) ? stemmer(term) : term;
        frequency.set(token, (frequency.get(token) || 0) + 1);
      }
      // Title TF has the same 8:1 weight as the live FTS5 endpoint.
      for (const token of titleTerms) frequency.set(token, (frequency.get(token) || 0) + 7);
      for (const token of localizedTokens(paper.title_zh)) frequency.set(token, (frequency.get(token) || 0) + 8);
      for (const [token, count] of frequency) {
        if (!postings.has(token)) postings.set(token, new Map());
        postings.get(token).set(paper.id, count);
      }
    }
    index = { postings, lengths, titleTokens, exactTitles, averageLength: totalLength / Math.max(1, papers.length) || 1 };
    return index;
  }
  function matches(paper, filters) {
    return conferenceScope.matches(paper.id, paper.venue, filters)
      && (!filters.level || includesAssociated(filters) && filters.venue || paper.level === filters.level)
      && (!filters.year || paper.year === Number(filters.year))
      && (!filters.pdf_status || paper.pdf_status === filters.pdf_status)
      && (!filters.directions.length || filters.directions.some((code) => paper.directions.includes(code)))
      && (!filters.queryTopic || paper.directions.includes(filters.queryTopic))
      && (!filters.access || (filters.access === "oa" ? Boolean(paper.oa_url) : !paper.oa_url));
  }
  function compare(sort, scores, priorities = new Map()) {
    return (a, b) => {
      let difference;
      if (sort === "relevance") difference = priorities.get(a.id) - priorities.get(b.id) || scores.get(a.id) - scores.get(b.id);
      else if (sort === "publication_desc") difference = publicationDates.get(b.id).localeCompare(publicationDates.get(a.id));
      else if (sort === "year_desc") difference = b.year - a.year;
      else if (sort === "citation_desc") difference = (b.citation_count || 0) - (a.citation_count || 0);
      else difference = timestamps.get(b.id) - timestamps.get(a.id);
      return difference || b.id - a.id;
    };
  }
  function listing(params, isSearch) {
    const filters = parseParams(params, isSearch);
    const rewritten=isSearch?keywordQuery(params?.q):undefined;
    if(isSearch&&(params.match||'auto')==='auto'&&rewritten!==params.q){
      const canonical=listing({...params,q:rewritten,match:'keywords'},true);
      if(canonical.total)return {...canonical,query_rewrite:rewritten};
      let original;
      try{original=listing({...params,match:'keywords'},true);}
      catch(error){if(error.status!==400||error.code!=='EMPTY_QUERY')throw error;}
      if(original?.total)return original;
      return {...listing({...params,q:rewritten,match:'auto'},true),query_rewrite:rewritten};
    }
    const selectedTopic=isSearch?queryTopic(params.q,params.match||'auto',catalog.directions):null;
    const research = isSearch && !selectedTopic && !exactTitles.has(localizedTitleKey(params.q || ''))
      ? resolveResearchQuery(params.q, params.match || 'auto') : null;
    filters.queryTopic=selectedTopic?.code||null;
    if(selectedTopic&&filters.sort==='relevance')filters.sort='publication_desc';
    let candidates = papers;
    let matchMode = isSearch ? (params.match || "auto") : null;
    let expansions = [];
    const scores = new Map(), priorities = new Map();
    const matchedAuthors = new Map();
    const authorSearch = isSearch && matchMode === 'author';
    if (authorSearch) {
      authorTokens(params.q);
      if (filters.sort === 'relevance') filters.sort = 'publication_desc';
      candidates = papers.filter(paper => {
        const names = matchingAuthors(paper.authors, params.q).sort(compareAuthorNames);
        if (!names.length) return false;
        matchedAuthors.set(paper.id, names);
        scores.set(paper.id, 0); priorities.set(paper.id, 0);
        return true;
      });
    } else if (selectedTopic) {
      matchMode='topic';
      for(const paper of papers){scores.set(paper.id,0);priorities.set(paper.id,0);}
    } else if (isSearch) {
      const exactTitle = typeof params.q === 'string' ? localizedTitleKey(params.q) : '';
      if (matchMode === 'auto' && hasChinese(params.q) && exactTitles.has(exactTitle)) matchMode = 'exact';
      const knownTitle = exactTitles.has(exactTitle) && (!hasChinese(params.q) || matchMode === 'auto');
      const tokens = research ? [...new Set(researchTokenGroups(research).flat())] : queryTokens(params.q, matchMode === "exact" || knownTitle);
      if (matchMode === "exact") {
        candidates = (exactTitles.get(exactTitle) || []).map(id => byId.get(id));
        for (const paper of candidates) { scores.set(paper.id, 0); priorities.set(paper.id, 0); }
      } else {
      const { postings, lengths, titleTokens, averageLength } = tokens.length ? searchIndex() : { postings: new Map() };
      const phrase = (exactTitle.match(/[A-Za-z0-9]+/g) || []).map((token) => stemmer(token.toLowerCase()));
      let tokenGroups = research ? researchTokenGroups(research) : tokens.map(token => [token]);
      if (matchMode === "fuzzy" && tokens.length && !hasChinese(params.q)) {
        if (preparedIndex?.tokenGroups) tokenGroups = preparedIndex.tokenGroups;
        else {
          const vocabulary = new Map();
          for (const title of titleTokens.values()) for (const term of new Set(title)) vocabulary.set(term, (vocabulary.get(term) || 0) + 1);
          tokenGroups = expandTokens(tokens, vocabulary, 4, exactTitle.match(/[a-z0-9]+/g) || []);
        }
        expansions = tokenGroups.map((terms, index) => ({ token: tokens[index], alternatives: terms.slice(1) })).filter(row => row.alternatives.length);
      }
      const groups = tokenGroups.map(terms => {
        const merged = new Map();
        for (const term of terms) for (const [id, frequency] of postings.get(term) || []) merged.set(id, Math.max(merged.get(id) || 0, frequency));
        return merged;
      }).sort((a, b) => a.size - b.size);
      candidates = [];
      for (const id of groups[0]?.keys() || []) {
        if (!byId.has(id) || !groups.every((group) => group.has(id))) continue;
        let score = 0;
        for (const group of groups) {
          const frequency = group.get(id);
          const idf = Math.max(1e-6, Math.log(((preparedIndex?.documentCount ?? papers.length) - group.size + 0.5) / (group.size + 0.5)));
          score -= idf * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * lengths.get(id) / averageLength));
        }
        const title = titleTokens.get(id);
        if (research) {
          const titleSet = new Set(title);
          const allGroupsInTitle = tokenGroups.every(terms => terms.some(term => titleSet.has(term)));
          const anyGroupInTitle = allGroupsInTitle || tokenGroups.some(terms => terms.some(term => titleSet.has(term)));
          priorities.set(id, normalizedTitle(byId.get(id).title) === exactTitle ? 0 : allGroupsInTitle ? 1 : anyGroupInTitle ? 2 : 3);
        } else {
          const phraseMatch = title.some((_, start) => phrase.every((token, i) => title[start + i] === token));
          const strict = tokens.every(token => postings.get(token)?.has(id));
          priorities.set(id, normalizedTitle(byId.get(id).title) === exactTitle ? 0 : phraseMatch ? 1 : tokens.every((token) => title.includes(token)) ? 2 : strict ? 3 : 4);
        }
        scores.set(id, score);
        candidates.push(byId.get(id));
      }
      // Unicode/math symbols can tokenize differently from normalized titles.
      // Exact title identity must not be lost behind the word-index predicate.
      for (const id of exactTitles.get(exactTitle) || []) {
        if (!scores.has(id)) {
          candidates.push(byId.get(id));
          scores.set(id, 0);
        }
        priorities.set(id, 0);
      }
      if (matchMode === "auto" && !research && !hasChinese(params.q) && !candidates.some(paper => matches(paper, filters)) && !preparedIndex && tokens.length) return listing({ ...params, match: "fuzzy" }, true);
      if (matchMode === "auto") matchMode = research ? "research" : "keywords";
      }
    }
    const rows = candidates.filter((paper) => matches(paper, filters)).sort(compare(filters.sort, scores, priorities));
    return { total: rows.length, page: filters.page, size: filters.size, ...(isSearch ? { match_mode: matchMode, query_expansions: expansions, ...researchMetadata(research) } : {}), ...(authorSearch ? {effective_sort: filters.sort} : {}), ...(selectedTopic?{query_topic:{code:selectedTopic.code,name:selectedTopic.name},effective_sort:filters.sort}:{}), items: rows.slice((filters.page - 1) * filters.size, filters.page * filters.size).map((paper) => {
      const { abstract, authors, direction_details, arxiv_id, dblp_key, updated_at, ...card } = paper;
      return isSearch ? { ...card, score: Number(scores.get(paper.id).toFixed(4)), ...(authorSearch ? {matched_authors: matchedAuthors.get(paper.id)} : {}) } : card;
    }) };
  }
  function dashboard(params = {}) {
    const filters = parseParams(params);
    const key = JSON.stringify(filters);
    if (dashboards.has(key)) return dashboards.get(key);
    const rows = papers.filter((paper) => matches(paper, filters));
    const by_level = { A: 0, B: 0 }, by_type = { conf: 0, journal: 0 };
    const annual = Array.from({ length: Math.max(0, currentYear - 2023 + 1) }, (_, i) => ({ year: i + 2023, A: 0, B: 0, total: 0 }));
    const directionCounts = new Map(), venueCounts = new Map(), venueYears = new Map();
    let with_direct_link = 0, with_oa_link = 0, with_abstract = 0, confirmed_count = 0, recent_count = 0;
    for (const paper of rows) {
      by_level[paper.level]++; by_type[paper.venue_type]++;
      with_oa_link += Number(Boolean(paper.oa_url));
      with_direct_link += Number(Boolean(paper.oa_url || paper.official_url));
      with_abstract += Number(Boolean(paper.abstract));
      confirmed_count += Number(Boolean(paper.venue_confirmed));
      const created = timestamps.get(paper.id);
      recent_count += Number(created >= timestamp - 7 * 86400000 && created <= timestamp);
      const year = annual[paper.year - 2023];
      if (year) { year[paper.level]++; year.total++; }
      for (const code of new Set(paper.directions)) directionCounts.set(code, (directionCounts.get(code) || 0) + 1);
      venueCounts.set(paper.venue, (venueCounts.get(paper.venue) || 0) + 1);
      if (!venueYears.has(paper.venue)) venueYears.set(paper.venue, new Map());
      const years = venueYears.get(paper.venue);
      years.set(paper.year, (years.get(paper.year) || 0) + 1);
    }
    const configured = catalog.venues.filter((venue) => (!filters.level || venue.level === filters.level) && (!filters.type || venue.type === filters.type));
    const result = {
      generated_at: manifest.generated_at, total: rows.length, with_oa_link, with_abstract, confirmed_count, recent_count, by_level, by_type, annual,
      directions: catalog.directions.map((direction) => ({ ...direction, paper_count: directionCounts.get(direction.code) || 0 })).filter((direction) => direction.enabled || direction.paper_count),
      configured_venues: configured.length, venues_with_papers: venueCounts.size, last_crawl: catalog.last_crawl,
      venues: configured.filter((venue) => !filters.venue || venue.abbr === filters.venue).map((venue) => ({ ...venue, paper_count: venueCounts.get(venue.abbr) || 0,
        years: [...(venueYears.get(venue.abbr) || new Map())].sort(([a], [b]) => a - b).map(([year, count]) => ({ year, count })) })),
    };
    const associationFilters = {...filters, venue: null, level: null, type: null, include_associated: false};
    result.venues = conferenceScope.decorate(result.venues, id => byId.has(id) && matches(byId.get(id), associationFilters));
    if (catalog.overview?.version >= 3) result.with_direct_link = with_direct_link;
    if (dashboards.size >= 32) dashboards.clear();
    dashboards.set(key, result);
    return result;
  }
  return {
    latest: (params = {}) => listing({ ...params, page: 1, size: 5, sort: "publication_desc" }, false),
    papers: (params = {}) => attachAcceptedReferences(catalog, listing(params, false), '', params),
    search: (params = {}) => { const selected = acceptedTitleParams(catalog, params); return attachAcceptedReferences(catalog, listing(selected, true), params.q, selected); },
    verifyTitleCoverage: () => {
      const failures = [];
      let checked = 0;
      for (const [, ids] of exactTitles) {
        const title = byId.get(ids[0]).title;
        try {
          const found = new Set();
          for (let page = 1; page <= Math.ceil(ids.length / 100); page++) {
            const result = listing({ q: title, page, size: 100 }, true);
            for (const row of result.items) found.add(row.id);
          }
          for (const id of ids) {
            if (found.has(id)) checked++;
            else failures.push({ id, title, reason: '完整标题结果缺少该论文' });
          }
        } catch (error) {
          for (const id of ids) failures.push({ id, title, reason: error.message });
        }
      }
      return { checked, unique_titles: exactTitles.size, failures };
    },
    paper: (id) => {
      const paper = /^\d+$/.test(String(id)) ? byId.get(Number(id)) : null;
      if (!paper) throw readerError("论文不存在", 404, "PAPER_NOT_FOUND");
      return { ...paper, venue: { abbr: paper.venue, name: paper.venue_name, type: paper.venue_type, level: paper.level }, directions: paper.direction_details, mode: "snapshot" };
    },
    dashboard,
    directions: () => ({ items: dashboard().directions.filter((direction) => direction.enabled) }),
    venues: (params = {}) => ({ items: dashboard(params).venues }),
    stats: () => { const result = dashboard(); return { ...result, by_direction: Object.fromEntries(result.directions.map((d) => [d.code, d.paper_count])), by_year: Object.fromEntries(result.annual.map((year) => [year.year, year.total])), pdf_archived: 0, last_crawl_at: catalog.last_crawl?.started_at }; },
    crawlLogs: (page = 1) => { const params = parseParams({ page, size: 10 }); return { total: catalog.logs.length, page: params.page, size: 10, items: catalog.logs.slice((page - 1) * 10, page * 10) }; },
    crawlStatus: () => ({ running: false, read_only: true, schedule: null, mode: "snapshot", generated_at: manifest.generated_at, revision: manifest.revision }),
    trigger: () => { throw readerError("静态网站为只读，请在本地 Docker 中管理采集", 405, "READ_ONLY"); },
  };
}
