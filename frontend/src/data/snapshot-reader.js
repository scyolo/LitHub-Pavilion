import { createSharedTasks, throwIfAborted } from "./shared-tasks.js";
import { createRankedReader } from "./snapshot-ranked.js";
import { createReaderCache } from "./reader-cache.js";
import { expandTokens, prepareVocabulary } from "./fuzzy-terms.js";
import { keywordQuery, queryTopic } from "./query-aliases.js";
import { createConferenceScope } from './conference-scope.js';
import { acceptedTitleParams, validateAcceptedReferences } from './accepted-publications.js';
import { createSnapshotEngine, normalizedTitle, queryTokens, parseParams, readerError } from "./snapshot-engine.js";
import { unpackDescriptor } from './compact-index.js';
import { hasChinese, localizedTitleKey, resolveResearchQuery, researchTokenGroups } from './research-query.js';

export const browseCardFields = ["id", "title", "venue", "year", "publication_date", "created_at", "citation_count", "directions", "venue_confirmed", "doi", "official_url", "oa_url", "first_author", "authors_count", "pdf_status", "pdf_source", "title_zh", "title_zh_machine"];
const legacyBrowseCardFields = browseCardFields.slice(0, -2);
const invalid = () => readerError("轻量索引校验失败，请重新发布快照", 503, "INVALID_SNAPSHOT");

const buildOrder = typeof __SNAPSHOT_PUBLICATION_ORDER__ === 'undefined' ? null : __SNAPSHOT_PUBLICATION_ORDER__;

function checkPublishedPages(pages, catalog, paperCount) {
  const directions = new Set(catalog.directions.filter(d => d.enabled).map(d => d.code));
  const directoryKeys = new Set([JSON.stringify(['', '', ''])]);
  for (const level of ['A', 'B']) for (const type of ['conf', 'journal']) directoryKeys.add(JSON.stringify([level, type, '']));
  for (const code of directions) directoryKeys.add(JSON.stringify(['', '', code]));
  if (!Array.isArray(pages) || pages.length !== directoryKeys.size) throw invalid();
  for (const page of pages) {
    if (!page || typeof page !== 'object') throw invalid();
    const { level = '', type = '', direction = '', total, ids } = page;
    const all = !level && !type && !direction;
    const scope = JSON.stringify([level, type, direction]);
    if (!directoryKeys.delete(scope) || !Number.isSafeInteger(total) || total < 0 || total > paperCount
        || (all && total !== paperCount)
        || !Array.isArray(ids) || ids.length !== Math.min(total, all ? 100 : 50)
        || ids.some(id => !Number.isSafeInteger(id) || id < 1) || new Set(ids).size !== ids.length) throw invalid();
  }
  return pages;
}

export function createLazyReader({ manifest, catalog, download, onProgress = () => {}, publicationOrder = buildOrder }) {
  const descriptor = catalog.reader;
  if (!descriptor || typeof DecompressionStream === "undefined") return null;
  if ([4, 6, 8, 10, 12].includes(descriptor.version)) {
    const entry = descriptor.index;
    if (descriptor.paper_count !== manifest.paper_count || !entry || !/^[0-9a-f]{64}$/.test(entry.sha256) || entry.path !== `reader-${entry.sha256}.json.gz` || entry.count !== manifest.paper_count) throw invalid();
    const loading = createSharedTasks({ maxCached: 1 });
    const loadInner = (context = {}) => loading.run("index", async shared => {
      let { data } = await download(entry.path, entry.sha256, "force-cache", undefined, shared.signal, shared.onProgress);
      if ([10, 12].includes(descriptor.version)) data = unpackDescriptor(data);
      if (data?.version !== descriptor.version - 1 || data.paper_count !== manifest.paper_count) throw invalid();
      return createLazyReader({ manifest, catalog: { ...catalog, reader: data }, download, onProgress, publicationOrder });
    }, context);
    return {
      async call(method, params, context = {}) {
        const reader = await loadInner(context);
        throwIfAborted(context.signal);
        return reader.call(method, params, context);
      },
      async warmSearch(context = {}) {
        const reader = await loadInner(context);
        throwIfAborted(context.signal);
        if (reader.warmSearch) await reader.warmSearch(context);
      },
    };
  }

  const cardFields = descriptor.fields;
  if (![1, 2, 3, 5, 7, 9, 11].includes(descriptor.version) || descriptor.paper_count !== manifest.paper_count
      || ![browseCardFields, browseCardFields.slice(0, -1), legacyBrowseCardFields].some(fields => JSON.stringify(cardFields) === JSON.stringify(fields))
      || !Array.isArray(descriptor.browse) || !Array.isArray(descriptor.details) || descriptor.details.length !== manifest.chunks.length) throw invalid();
  for (const [entries, prefix] of [[descriptor.browse, "browse"], [descriptor.details, "compressed"]]) {
    if (entries.length > 4096 || entries.reduce((sum, entry) => sum + entry.count, 0) !== manifest.paper_count) throw invalid();
    entries.forEach((entry, index) => {
      const sharedDetail = prefix === 'compressed' && entry.path === manifest.chunks[index].path && entry.path.endsWith('.json.gz');
      if (!/^[0-9a-f]{64}$/.test(entry.sha256) || !sharedDetail && entry.path !== `${prefix}-${entry.sha256}.json.gz` || !Number.isSafeInteger(entry.count) || entry.count < 1) throw invalid();
      if (prefix === "compressed" && (entry.sha256 !== manifest.chunks[index].sha256 || entry.count !== manifest.chunks[index].count || !Number.isSafeInteger(entry.min_id) || !Number.isSafeInteger(entry.max_id) || entry.min_id < 1 || entry.max_id < entry.min_id || !Array.isArray(entry.venues) || !Array.isArray(entry.years) || !Array.isArray(entry.directions))) throw invalid();
    });
  }
  if (descriptor.version >= 2) {
    if (descriptor.version >= 5 && descriptor.search?.bucket_chars !== 3) throw invalid();
    const expectedSearchVersion = descriptor.version >= 11 ? 6 : descriptor.version >= 9 ? 5 : descriptor.version >= 7 ? 4 : descriptor.version >= 5 ? 3 : descriptor.version >= 3 ? 2 : 1;
    if (descriptor.search?.version !== expectedSearchVersion || !Number.isFinite(descriptor.search.average_length) || descriptor.search.average_length <= 0) throw invalid();
    for (const [section, prefix] of [["terms", "search"], ["titles", "titles"]]) {
      const buckets = descriptor.search[section];
      if (!buckets || typeof buckets !== "object" || Array.isArray(buckets) || Object.keys(buckets).length > (section === "terms" && descriptor.version >= 5 ? 4096 : 256)) throw invalid();
      for (const [bucket, entries] of Object.entries(buckets)) {
        if (!(section === "terms" && descriptor.version >= 5 ? /^[0-9a-f]{3}$/ : /^[0-9a-f]{2}$/).test(bucket) || !Array.isArray(entries) || entries.length > 4096) throw invalid();
        for (const entry of entries) if (!/^[0-9a-f]{64}$/.test(entry.sha256) || entry.path !== `${prefix}-${entry.sha256}.json.gz` || !Number.isSafeInteger(entry.count) || entry.count < 1) throw invalid();
      }
    }
    if (descriptor.version >= 3) {
      if (!Array.isArray(descriptor.search.vocabulary) || descriptor.search.vocabulary.length > 32) throw invalid();
      for (const entry of descriptor.search.vocabulary) if (!/^[0-9a-f]{64}$/.test(entry.sha256) || entry.path !== `vocabulary-${entry.sha256}.json.gz` || !Number.isSafeInteger(entry.count) || entry.count < 1) throw invalid();
    }
    for (const entry of descriptor.browse) if (!Number.isSafeInteger(entry.min_id) || !Number.isSafeInteger(entry.max_id) || entry.min_id < 1 || entry.min_id > entry.max_id) throw invalid();
  }
  if (descriptor.version >= 9) {
    const direct=descriptor.search.direct;
    if(direct) {
      if(typeof direct!=='object'||Array.isArray(direct)||Object.keys(direct).length>4096)throw invalid();
      for(const [term,value] of Object.entries(direct)) {
        if(!/^[\p{L}\p{N}]+$/u.test(term)||!value)throw invalid();
        if (descriptor.version >= 11) {
          if (!Array.isArray(value) || !value.length || value.length > 4096) throw invalid();
          for (const entry of value) if (!/^[0-9a-f]{64}$/.test(entry.sha256) || entry.path !== `search-${entry.sha256}.json.gz` || !Number.isSafeInteger(entry.count) || entry.count < 1) throw invalid();
          continue;
        }
        if (typeof value !== 'object' || Array.isArray(value)) throw invalid();
        for(const [section,entries] of Object.entries(value)) {
          const prefix={terms:'search',metadata:'matchrank',hints:'cardhint'}[section];
          if(!prefix||!Array.isArray(entries)||entries.length>4096)throw invalid();
          for(const entry of entries)if(!/^[0-9a-f]{64}$/.test(entry.sha256)||entry.path!==`${prefix}-${entry.sha256}.json.gz`||!Number.isSafeInteger(entry.count)||entry.count<1)throw invalid();
        }
      }
    }
    const lookup=descriptor.search.lookup;
    if(lookup) {
      if (lookup.version === 2) {
        const entry = lookup.index;
        if (descriptor.version < 11 || Object.keys(lookup).sort().join() !== 'index,version'
            || !entry || !/^[0-9a-f]{64}$/.test(entry.sha256)
            || entry.path !== `lookup-${entry.sha256}.json.gz` || entry.count !== manifest.paper_count) throw invalid();
      } else {
        if(lookup.version!==1||lookup.bucket_chars!==1||!lookup.parts||typeof lookup.parts!=='object'||Array.isArray(lookup.parts)||Object.keys(lookup.parts).length>16)throw invalid();
        for(const [key,entry] of Object.entries(lookup.parts))if(!/^[0-9a-f]$/.test(key)||!entry||!/^[0-9a-f]{64}$/.test(entry.sha256)||entry.path!==`lookup-${entry.sha256}.json.gz`||entry.count!==manifest.paper_count)throw invalid();
      }
    }
    const metadata = descriptor.search.metadata;
    if (descriptor.version < 11 || metadata !== undefined) {
      if (!metadata || metadata.bucket_chars !== 3 || !metadata.terms || typeof metadata.terms !== 'object'
        || Array.isArray(metadata.terms) || Object.keys(metadata.terms).length > 4096) throw invalid();
      for (const [key, entries] of Object.entries(metadata.terms)) {
        if (!/^[0-9a-f]{3}$/.test(key) || !Array.isArray(entries) || entries.length > 4096) throw invalid();
        for (const entry of entries) if (!/^[0-9a-f]{64}$/.test(entry.sha256)
            || entry.path !== `matchrank-${entry.sha256}.json.gz`
            || !Number.isSafeInteger(entry.count) || entry.count < 1) throw invalid();
      }
    }
    const hints=descriptor.search.hints;
    if(hints) {
      if(hints.bucket_chars!==3||!hints.terms||typeof hints.terms!=='object'||Array.isArray(hints.terms)||Object.keys(hints.terms).length>4096)throw invalid();
      for(const [key,entries] of Object.entries(hints.terms)) {
        if(!/^[0-9a-f]{3}$/.test(key)||!Array.isArray(entries)||entries.length>4096)throw invalid();
        for(const entry of entries)if(!/^[0-9a-f]{64}$/.test(entry.sha256)||entry.path!==`cardhint-${entry.sha256}.json.gz`||!Number.isSafeInteger(entry.count)||entry.count<1)throw invalid();
      }
    }
  }
  if (descriptor.version >= 7) {
    const authors = descriptor.search.authors;
    if (!authors || Object.keys(authors).sort().join() !== 'bucket_chars,index,version'
        || authors.version !== 1 || authors.bucket_chars !== 3 || !authors.index
        || !/^[0-9a-f]{64}$/.test(authors.index.sha256)
        || authors.index.path !== `authors-${authors.index.sha256}.json.gz`
        || authors.index.count !== manifest.paper_count) throw invalid();
  } else if (descriptor.search?.authors !== undefined) throw invalid();
  if (descriptor.browse_chunk_size !== undefined && (!Number.isSafeInteger(descriptor.browse_chunk_size)
      || descriptor.browse_chunk_size < 1 || descriptor.browse_chunk_size > 4096
      || descriptor.browse.some(entry => entry.count > descriptor.browse_chunk_size))) throw invalid();
  const venues = new Map(catalog.venues.map((venue) => [venue.abbr, venue]));
  const conferenceScope = createConferenceScope(catalog);
  validateAcceptedReferences(catalog.accepted_papers || [], catalog.venues);
  const cached = createReaderCache(), inflight = createSharedTasks({ concurrency: 24 });
  const vocabulary = createSharedTasks({ maxCached: 1 });
  const searches = createSharedTasks({ maxCached: 4 });
  const scopedBrowsing = createSharedTasks({ maxCached: 2 });
  const legacySearches = createSharedTasks({ maxCached: 1 });
  const searchLookups = createSharedTasks({ maxCached: 16, concurrency: 16 });
  function lookupDirectoryV2(context) {
    return searchLookups.run('v2', async shared => {
      const entry = descriptor.search.lookup.index;
      const { data } = await download(entry.path, entry.sha256, 'force-cache', undefined, shared.signal, shared.onProgress);
      if (!data || typeof data !== 'object' || Array.isArray(data)
          || Object.keys(data).sort().join() !== 'direct,terms,titles,version' || data.version !== 2) throw invalid();
      const expand = (parts, prefixName) => {
        if (!Array.isArray(parts) || !parts.length || parts.length > 4096) throw invalid();
        return parts.map(part => {
          if (!Array.isArray(part) || part.length !== 2 || typeof part[0] !== 'string'
              || !/^[0-9a-f]{64}$/.test(part[0]) || !Number.isSafeInteger(part[1]) || part[1] < 1) throw invalid();
          return { path: `${prefixName}-${part[0]}.json.gz`, sha256: part[0], count: part[1] };
        });
      };
      const out = { version: 2, terms: {}, titles: {}, direct: {} };
      for (const [kind, prefixName, pattern, limit] of [
        ['terms', 'search', /^[0-9a-f]{3}$/, 4096],
        ['titles', 'titles', /^[0-9a-f]{2}$/, 256],
      ]) {
        const table = data[kind];
        if (!table || typeof table !== 'object' || Array.isArray(table) || Object.keys(table).length > limit) throw invalid();
        for (const [key, parts] of Object.entries(table)) {
          if (!pattern.test(key)) throw invalid();
          out[kind][key] = expand(parts, prefixName);
        }
      }
      const direct = data.direct;
      if (!direct || typeof direct !== 'object' || Array.isArray(direct) || Object.keys(direct).length > 4096) throw invalid();
      for (const [token, parts] of Object.entries(direct)) {
        if (!/^[\p{L}\p{N}]+$/u.test(token)) throw invalid();
        out.direct[token] = expand(parts, 'search');
      }
      return out;
    }, context);
  }
  function lookupDirectory(prefix, context) {
    return searchLookups.run(prefix, async shared => {
      const entry=descriptor.search.lookup.parts[prefix];if(!entry)return {};
      let {data}=await download(entry.path,entry.sha256,'force-cache',undefined,shared.signal,shared.onProgress);
      data=unpackDescriptor(data);
      if(!data||data.version!==1||!['hints,metadata,terms,titles,version','direct,hints,metadata,terms,titles,version'].includes(Object.keys(data).sort().join()))throw invalid();
      for(const [kind,prefixName] of [['terms','search'],['titles','titles'],['metadata','matchrank'],['hints','cardhint']]) {
        const table=data[kind];if(!table||typeof table!=='object'||Array.isArray(table)||Object.keys(table).length>4096)throw invalid();
        for(const [key,parts] of Object.entries(table)) {
          if(!(kind==='titles'?/^[0-9a-f]{2}$/:/^[0-9a-f]{3}$/).test(key)||key[0]!==prefix||!Array.isArray(parts)||!parts.length||parts.length>4096)throw invalid();
          for(const part of parts)if(!/^[0-9a-f]{64}$/.test(part.sha256)||part.path!==`${prefixName}-${part.sha256}.json.gz`||!Number.isSafeInteger(part.count)||part.count<1)throw invalid();
        }
      }
      if(data.direct)for(const [token,sections] of Object.entries(data.direct)) {
        if((await bucket(token,1))!==prefix||!sections||typeof sections!=='object')throw invalid();
        for(const [kind,entries] of Object.entries(sections)) {
          const name={terms:'search',metadata:'matchrank',hints:'cardhint'}[kind];
          if(!name||!Array.isArray(entries)||!entries.length)throw invalid();
          for(const part of entries)if(!/^[0-9a-f]{64}$/.test(part.sha256)||part.path!==`${name}-${part.sha256}.json.gz`||!Number.isSafeInteger(part.count)||part.count<1)throw invalid();
        }
      }
      return data;
    }, context);
  }
  async function lookupEntries(section, tokens, context, directOnly = false) {
    const search = descriptor.search;
    if (search.version >= 6) {
      const directory = search.lookup?.version === 2 ? await lookupDirectoryV2(context) : null;
      const termsTable = directory?.terms ?? search.terms;
      const titlesTable = directory?.titles ?? search.titles;
      const directTable = directory?.direct ?? search.direct ?? {};
      const entries = new Map();
      const addParts = parts => {
        for (const part of parts || []) {
          if (entries.has(part.path) && entries.get(part.path).count !== part.count) throw invalid();
          entries.set(part.path, part);
        }
      };
      if (section === 'titles') {
        const keys = await Promise.all(tokens.map(token => bucket(token, 2)));
        for (const key of new Set(keys)) addParts(titlesTable[key]);
        return [...entries.values()];
      }
      if (section !== 'terms') return [];
      const missed = [];
      for (const token of tokens) {
        const directParts = directTable[token];
        if (directParts?.length) addParts(directParts);
        else if (!directOnly) missed.push(token);
      }
      if (missed.length) {
        const keys = await Promise.all(missed.map(token => bucket(token, 3)));
        for (const key of new Set(keys)) addParts(termsTable[key]);
      }
      return [...entries.values()];
    }
    const keys = await Promise.all(tokens.map(token => bucket(token, section === 'titles' ? 2 : 3)));
    const buckets = new Map(), prefixes = new Set();
    keys.forEach((key, index) => {
      const token = tokens[index];
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(token);
      if (search.lookup && !search.direct?.[token]?.[section]?.length) prefixes.add(key[0]);
    });
    const directories = new Map(await Promise.all([...prefixes].map(async prefix =>
      [prefix, await lookupDirectory(prefix, context)])));
    const table = section === 'terms' || section === 'titles' ? search[section] : search[section]?.terms;
    const entries = new Map();
    for (const [key, terms] of buckets) {
      const directory = directories.get(key[0]);
      const direct = terms.map(term => search.direct?.[term]?.[section] ?? directory?.direct?.[term]?.[section]);
      // When terms collide, one required full bucket already covers its direct neighbors.
      const fallback = (directory?.[section] ?? table)?.[key] || [];
      const parts = direct.every(parts => parts?.length) ? direct.flat() : directOnly ? [] : fallback;
      for (const part of parts) {
        if (entries.has(part.path) && entries.get(part.path).count !== part.count) throw invalid();
        entries.set(part.path, part);
      }
    }
    return [...entries.values()];
  }
  function engine(papers, preparedIndex) {
    return createSnapshotEngine({ manifest: { ...manifest, paper_count: papers.length }, catalog, papers, preparedIndex });
  }
  async function chunk(entry, context = {}, format) {
    throwIfAborted(context.signal);
    if (cached.has(entry.path)) return cached.get(entry.path);
    return inflight.run(entry.path, async shared => {
      const { data, size, storedCount } = await download(entry.path, entry.sha256, "force-cache", undefined, shared.signal, shared.onProgress);
      throwIfAborted(shared.signal);
      if (!Array.isArray(data) || (format === 'ranking'
          ? data.length !== 9 || data.some(column => !Array.isArray(column) || column.length !== entry.count)
          : (storedCount ?? data.length) !== entry.count)) throw invalid();
      cached.set(entry.path, data, size ?? new TextEncoder().encode(JSON.stringify(data)).byteLength);
      return data;
    }, context);
  }
  async function batches(entries, context = {}, concurrency = descriptor.version >= 9 ? 24 : descriptor.version >= 5 ? 6 : 4) {
    throwIfAborted(context.signal);
    let cursor = 0, loaded = 0;
    const result = new Array(entries.length), batch = new AbortController();
    const abort = () => batch.abort();
    context.signal?.addEventListener("abort", abort, { once: true });
    onProgress({ loaded, total: entries.length });
    try {
      await Promise.all(Array.from({ length: Math.min(24, concurrency, entries.length) }, async () => {
        while (cursor < entries.length) {
          throwIfAborted(batch.signal);
          const index = cursor++;
          result[index] = await chunk(entries[index], { ...context, signal: batch.signal });
          const progress = { loaded: ++loaded, total: entries.length };
          onProgress(progress); context.onProgress?.(progress);
        }
      }));
      return result.flat();
    } catch (error) { batch.abort(); throw error; }
    finally { context.signal?.removeEventListener("abort", abort); }
  }
  const cardBatches = (entries, context = {}) => batches(entries, context, descriptor.version >= 11 ? 24 : 16);
  function cards(rows) {
    return rows.map((values) => {
      if (!Array.isArray(values) || values.length !== cardFields.length) throw invalid();
      const card = Object.fromEntries(cardFields.map((field, index) => [field, values[index]]));
      const venue = venues.get(card.venue);
      if (!venue) throw invalid();
      return { ...card, level: venue.level, venue_type: venue.type, venue_name: venue.name, abstract: null, abstract_preview: null, authors_preview: card.first_author ? [card.first_author] : [], authors: [], direction_details: [] };
    });
  }
  async function browse(filters, context) {
    const details = descriptor.version >= 2 ? selectedEntries(filters) : null;
    const entries = details ? descriptor.browse.filter(entry => details.some(part => entry.max_id >= part.min_id && entry.min_id <= part.max_id)) : descriptor.browse;
    const key = entries.map(entry => entry.sha256).join();
    return scopedBrowsing.run(key, async shared => engine(cards(await batches(entries, shared))), context);
  }
  async function bucket(value, width = 2) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
    return [...new Uint8Array(digest).slice(0, 2)].map(byte => byte.toString(16).padStart(2, "0")).join("").slice(0, width);
  }
  async function indexedSearch(params, fuzzy = false, filters = parseParams(params, true), context = {}) {
    if (typeof params.q !== "string" || params.q.length > 2000) queryTokens(params.q);
    const title = localizedTitleKey(params.q);
    const titles = await batches(descriptor.search.titles[await bucket(title)] || [], context);
    if (titles.some((row) => !Array.isArray(row) || row.length !== 2 || typeof row[0] !== "string" || !Number.isSafeInteger(row[1]) || row[1] < 1)) throw invalid();
    const exact = titles.filter((row) => row[0] === title).map((row) => row[1]);
    const research = exact.length ? null : resolveResearchQuery(params.q, params.match || 'auto');
    const knownTitle = exact.length > 0 && (!hasChinese(params.q) || (params.match || 'auto') === 'auto');
    const tokens = params.match === "exact" ? [] : research ? [...new Set(researchTokenGroups(research).flat())] : queryTokens(params.q, knownTitle);
    let tokenGroups = research ? researchTokenGroups(research) : tokens.map(token => [token]);
    if (fuzzy && descriptor.version >= 3 && tokens.length && !hasChinese(params.q)) {
      const terms = await vocabulary.run("terms", async shared => {
        const rows = await batches(descriptor.search.vocabulary, shared);
        if(rows[0]?.[0]!=='$vocab'&&rows.some(row => !Array.isArray(row) || row.length !== 2 || !/^[a-z0-9]+$/.test(row[0]) || !Number.isSafeInteger(row[1]) || row[1] < 1)) throw invalid();
        try{return prepareVocabulary(rows);}catch{throw invalid();}
      }, context);
      tokenGroups = expandTokens(tokens, terms, 4, title.match(/[a-z0-9]+/g) || []);
    }
    const expanded = [...new Set(tokenGroups.flat())];
    const keys = new Set(await Promise.all(expanded.map(value => bucket(value))));
    const rows = await batches([...keys].flatMap((key) => descriptor.search.terms[key] || []), context);
    const postings = new Map(expanded.map((token) => [token, new Map()])), lengths = new Map();
    for (const row of rows) {
      if (!Array.isArray(row) || row.length !== 4 || typeof row[0] !== "string" || !row.slice(1).every(Number.isSafeInteger) || row[1] < 1 || row[2] < 1 || row[3] < 0) throw invalid();
      if (postings.has(row[0])) { postings.get(row[0]).set(row[1], row[2]); lengths.set(row[1], row[3]); }
    }
    const groups = tokenGroups.map(terms => {
      const ids = new Set();
      for (const term of terms) for (const id of postings.get(term)?.keys() || []) ids.add(id);
      return ids;
    }).sort((left, right) => left.size - right.size);
    const ids = new Set(exact);
    for (const id of groups[0]?.keys() || []) if (groups.every((group) => group.has(id))) ids.add(id);
    // Global postings retain document frequencies for identical BM25 scores.
    // Prune only card downloads using conservative metadata ranges; the shared
    // engine still performs the exact venue/year/direction filters.
    const ranges = selectedEntries(filters).map(entry => [entry.min_id, entry.max_id]).sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const range of ranges) {
      const last = merged.at(-1);
      if (last && range[0] <= last[1] + 1) last[1] = Math.max(last[1], range[1]);
      else merged.push([...range]);
    }
    for (const id of ids) {
      let low = 0, high = merged.length;
      while (low < high) { const middle = (low + high) >>> 1; if (merged[middle][1] < id) low = middle + 1; else high = middle; }
      if (low === merged.length || merged[low][0] > id) ids.delete(id);
    }
    const selected = [...ids].sort((left, right) => left - right);
    const entries = descriptor.browse.filter((entry) => {
      let low = 0, high = selected.length;
      while (low < high) { const middle = (low + high) >>> 1; if (selected[middle] < entry.min_id) low = middle + 1; else high = middle; }
      return low < selected.length && selected[low] <= entry.max_id;
    });
    const papers = cards((await batches(entries, context)).filter((row) => ids.has(row[0])));
    if (papers.length !== ids.size) throw invalid();
    return engine(papers, { postings, lengths, averageLength: descriptor.search.average_length, documentCount: manifest.paper_count, tokenGroups });
  }
  function selectedEntries(filters) {
    return descriptor.details.filter((entry) =>
      conferenceScope.shardMatches(entry, filters)
      && (!filters.year || entry.years.includes(Number(filters.year)))
      && (!filters.directions.length || filters.directions.some((code) => entry.directions.includes(code))));
  }
  const downloadAuthorDirectory = (entry, context) => download(entry.path, entry.sha256, 'force-cache', undefined, context.signal, context.onProgress);
  const currentBuild = publicationOrder?.revision === manifest.revision ? publicationOrder : null;
  const publishedPages = Object.hasOwn(descriptor, 'publication_pages')
    ? checkPublishedPages(descriptor.publication_pages, catalog, manifest.paper_count)
    : currentBuild?.pages;
  const publishedCards = new Map(cards((currentBuild?.rows || []).map(row => row.slice(0, cardFields.length))).map(card => [card.id, card]));
  const warmLookup = context => descriptor.search?.lookup?.version === 2 ? lookupDirectoryV2(context) : Promise.resolve();
  const ranked = descriptor.version >= 5 ? createRankedReader({ descriptor, manifest, catalog, batches, cardBatches, cards, chunk, bucket, selectedEntries, downloadAuthorDirectory, lookupEntries, warmLookup, publishedPages, publishedCards }) : null;
  const api = {
    async warmSearch(context = {}) {
      if (ranked?.warmSearch) await ranked.warmSearch(context);
    },
    async call(method, params = {}, context = {}) {
      throwIfAborted(context.signal);
      if (method === 'search') params = acceptedTitleParams(catalog, params);
      const rewritten=method==='search'?keywordQuery(params?.q):undefined;
      if(method==='search'&&(params.match||'auto')==='auto'&&rewritten!==params.q){
        const canonical=await api.call('search',{...params,q:rewritten,match:'keywords'},context);
        if(canonical.total)return {...canonical,query_rewrite:rewritten};
        let original;
        try{original=await api.call('search',{...params,match:'keywords'},context);}
        catch(error){if(error.status!==400||error.code!=='EMPTY_QUERY')throw error;}
        if(original?.total)return original;
        return {...await api.call('search',{...params,q:rewritten,match:'auto'},context),query_rewrite:rewritten};
      }
      if (ranked && ["papers", "search"].includes(method)) return ranked.call(method, params, context);
      if (method === "papers") {
        const filters = parseParams(params);
        return (await browse(filters, context)).papers(params);
      }
      if (method === "paper") {
        const id = Number(params);
        if (!Number.isSafeInteger(id) || id < 1) throw readerError("论文 ID 不正确");
        const entries = descriptor.details.filter((entry) => entry.min_id <= id && id <= entry.max_id);
        return engine(await batches(entries, context)).paper(id);
      }
      const filters = parseParams(params, true);
      if (params.match === 'author') throw readerError('当前快照尚未建立作者索引，请重新导出或发布新版快照', 503, 'AUTHOR_INDEX_UNAVAILABLE');
      const selectedTopic=queryTopic(params.q,params.match||'auto',catalog.directions);
      if(selectedTopic)return (await browse({...filters,directions:[selectedTopic.code]},context)).search(params);
      if (descriptor.version >= 2) {
        const mode = params.match || "auto";
        async function runIndexed(fuzzy) {
          const scope = [filters.venue, filters.year, filters.level, filters.type, [...filters.directions].sort()];
          const key = JSON.stringify([params.q, mode, fuzzy, scope]);
          const prepared = await searches.run(key, shared => indexedSearch(params, fuzzy, filters, shared), context);
          return prepared.search({ ...params, match: mode === "exact" ? "exact" : fuzzy ? "fuzzy" : mode === "auto" ? "auto" : "keywords" });
        }
        if (mode === "fuzzy") return runIndexed(true);
        const result = await runIndexed(false);
        if (mode !== "auto" || result.total || descriptor.version < 3 || hasChinese(params.q)) return result;
        return runIndexed(true);
      }
      const entries = selectedEntries(filters);
      const key = entries.map((entry) => entry.sha256).join();
      const prepared = await legacySearches.run(key, async shared => engine(await batches(entries, shared)), context);
      return prepared.search(params);
    },
  };
  return api;
}
