import { createSharedTasks, throwIfAborted } from "./shared-tasks.js";
import { stemmer } from "stemmer";
import { expandTokens, prepareVocabulary } from "./fuzzy-terms.js";
import { normalizedTitle, parseParams, queryTokens, readerError } from "./snapshot-engine.js";
import { queryTopic } from "./query-aliases.js";
import { createConferenceScope, includesAssociated } from './conference-scope.js';
import { acceptedTitleParams, attachAcceptedReferences } from './accepted-publications.js';
import { authorTokens, normalizeAuthorName, compareAuthorNames } from './author-search.js';
import { decodeRankingColumns, decodeRankingV3, decodePostingGroups, decodeSparsePostingGroups } from './compact-index.js';
import { hasChinese, localizedTitleKey, resolveResearchQuery, researchTokenGroups, researchMetadata } from './research-query.js';

const invalid = () => readerError("分页索引校验失败，请重新发布快照", 503, "INVALID_SNAPSHOT");

function binarySearchTyped(values, target) {
  let lo = 0, hi = values.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    const value = values[mid];
    if (value === target) return mid;
    if (value < target) lo = mid + 1;
    else hi = mid - 1;
  }
  return -1;
}

function gallopAdvance(values, start, target) {
  const len = values.length;
  if (start >= len || values[start] >= target) return start;
  let step = 1, hi = start + 1;
  while (hi < len && values[hi] < target) {
    start = hi;
    step <<= 1;
    hi = start + step;
  }
  if (hi > len) hi = len;
  let lo = start + 1;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (values[mid] < target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function mergeTwoPostings(a, b) {
  const la = a.ids.length, lb = b.ids.length;
  if (!la) return b;
  if (!lb) return a;
  const maxId = Math.max(a.ids[la - 1], b.ids[lb - 1]);
  const ids = maxId <= 0xffffffff ? new Uint32Array(la + lb) : new Float64Array(la + lb);
  const freqs = new Uint32Array(la + lb);
  let i = 0, j = 0, k = 0;
  while (i < la && j < lb) {
    const ia = a.ids[i], ib = b.ids[j];
    if (ia < ib) { ids[k] = ia; freqs[k] = a.freqs[i]; i++; k++; }
    else if (ib < ia) { ids[k] = ib; freqs[k] = b.freqs[j]; j++; k++; }
    else { ids[k] = ia; freqs[k] = a.freqs[i] > b.freqs[j] ? a.freqs[i] : b.freqs[j]; i++; j++; k++; }
  }
  while (i < la) { ids[k] = a.ids[i]; freqs[k] = a.freqs[i]; i++; k++; }
  while (j < lb) { ids[k] = b.ids[j]; freqs[k] = b.freqs[j]; j++; k++; }
  return { ids: ids.subarray(0, k), freqs: freqs.subarray(0, k) };
}

function mergePostingList(list) {
  const nonEmpty = list.filter(item => item && item.ids.length);
  if (!nonEmpty.length) return { ids: new Uint32Array(0), freqs: new Uint32Array(0) };
  if (nonEmpty.length === 1) return nonEmpty[0];
  const queue = nonEmpty.slice().sort((a, b) => a.ids.length - b.ids.length);
  while (queue.length > 1) {
    const merged = mergeTwoPostings(queue.shift(), queue.shift());
    let pos = 0;
    while (pos < queue.length && queue[pos].ids.length < merged.ids.length) pos++;
    queue.splice(pos, 0, merged);
  }
  return queue[0];
}

function looksLikeFullChineseTitle(q) {
  return typeof q === 'string' && (q.includes('：') || q.includes(':') || q.length > 36);
}

// Search postings supply global DF/TF and title positions. Filtering/sorting
// needs only compact numeric rows, never every candidate's display card.
export function createRankedReader({ descriptor, manifest, catalog, batches, cardBatches = batches, cards, chunk, bucket, selectedEntries, downloadAuthorDirectory, lookupEntries, warmLookup, publishedPages, publishedCards }) {
  const ranking = descriptor.ranking, venues = new Map(catalog.venues.map(v => [v.abbr, v]));
  const conferenceScope = createConferenceScope(catalog);
  if (![1,2,3].includes(ranking?.version) || !Array.isArray(ranking.parts) || ranking.parts.length > 4096
      || ranking.parts.reduce((s, p) => s + p.count, 0) !== manifest.paper_count
      || !Array.isArray(ranking.venues) || ranking.venues.some(v => !venues.has(v))
      || !Array.isArray(ranking.directions) || ranking.directions.some(d => typeof d !== 'string')
      || !Array.isArray(ranking.pdf_statuses)) throw invalid();
  for (const part of ranking.parts) if (!/^[0-9a-f]{64}$/.test(part.sha256)
      || part.path !== 'ranking-' + part.sha256 + '.json.gz'
      || !Number.isSafeInteger(part.count) || part.count < 1
      || !Number.isSafeInteger(part.min_id) || !Number.isSafeInteger(part.max_id)
      || part.min_id < 1 || part.max_id < part.min_id) throw invalid();
  const rankParts = createSharedTasks({ maxCached: 8 }), queries = createSharedTasks({ maxCached: 4 });
  const vocabulary = createSharedTasks({ maxCached: 1 }), ordered = createSharedTasks({ maxCached: 4 });
  const authorQueries = createSharedTasks({ maxCached: 4 });
  const authorDirectory = createSharedTasks({ maxCached: 1 });
  const candidateRanks = createSharedTasks({ maxCached: 4 });
  const cardHints = createSharedTasks({maxCached:4});
  const rankingV3All = createSharedTasks({ maxCached: 1 });
  const isV3Ranking = ranking.version === 3;
  const isV6Search = descriptor.search.version >= 6;

  function loadRankingV3Part(part, context) {
    return rankParts.run(part.path, async shared => {
      const cols = await chunk(part, shared, 'ranking');
      return decodeRankingV3(cols, part.count, {
        venueCount: ranking.venues.length,
        directionCount: ranking.directions.length,
        pdfStatusCount: ranking.pdf_statuses.length,
        minId: part.min_id,
        maxId: part.max_id,
      });
    }, context);
  }

  function loadAllRankingV3(context) {
    return rankingV3All.run('all', async shared => {
      const parts = await Promise.all(ranking.parts.map(part => loadRankingV3Part(part, shared)));
      const sortedParts = parts.slice().sort((a, b) => a.minId - b.minId);
      const disjoint = sortedParts.every((part, i) => !i || part.minId > sortedParts[i - 1].maxId);
      if (!disjoint) {
        const seen = new Set();
        for (const part of sortedParts) {
          for (let i = 0; i < part.count; i++) {
            const id = part.ids[i];
            if (seen.has(id)) throw invalid();
            seen.add(id);
          }
        }
      }
      function locate(id) {
        for (let p = 0; p < sortedParts.length; p++) {
          const part = sortedParts[p];
          if (id < part.minId || id > part.maxId) continue;
          const slot = part.idToSlot ? part.idToSlot[id - part.minId] : binarySearchTyped(part.ids, id);
          if (slot >= 0) return [part, slot];
        }
        return null;
      }
      function docLength(id) {
        const found = locate(id);
        if (!found) throw invalid();
        return found[0].docLen[found[1]];
      }
      return { parts: sortedParts, locate, docLength };
    }, context);
  }

  function compileFilterV3(filters) {
    const year = filters.year ? Number(filters.year) : 0;
    const pdfIdx = filters.pdf_status ? ranking.pdf_statuses.indexOf(filters.pdf_status) : -1;
    if (filters.pdf_status && pdfIdx < 0) return { impossible: true };
    const accessBit = filters.access === 'oa' ? 1 : filters.access ? 0 : -1;
    const useAssociated = Boolean(includesAssociated(filters) && filters.venue);
    const venueAllowed = useAssociated ? null : Uint8Array.from(ranking.venues, abbr => Number(conferenceScope.matches(0, abbr, filters)));
    if (venueAllowed && !venueAllowed.some(Boolean)) return { impossible: true };
    const useBitmask = ranking.directions.length <= 30;
    let dirMaskNeeded = 0, dirSet = null;
    if (filters.directions.length) {
      const indices = filters.directions.map(code => ranking.directions.indexOf(code)).filter(i => i >= 0);
      if (!indices.length) return { impossible: true };
      if (useBitmask) { for (const i of indices) dirMaskNeeded |= (1 << i); }
      else dirSet = new Set(indices);
    }
    let topicIdx = -1, topicBit = 0;
    if (filters.queryTopic) {
      topicIdx = ranking.directions.indexOf(filters.queryTopic);
      if (topicIdx < 0) return { impossible: true };
      if (useBitmask) topicBit = 1 << topicIdx;
    }
    return {
      impossible: false, year, pdfIdx, accessBit, venueAllowed,
      dirMaskNeeded, dirSet, topicIdx, topicBit,
      check(part, slot) {
        if (year && part.years[slot] !== year) return false;
        if (pdfIdx >= 0 && (part.flags[slot] >> 1) !== pdfIdx) return false;
        if (accessBit >= 0 && (part.flags[slot] & 1) !== accessBit) return false;
        if (dirMaskNeeded) {
          if ((part.dirMask[slot] & dirMaskNeeded) === 0) return false;
        } else if (dirSet) {
          if (!part.dirLists[slot].some(d => dirSet.has(d))) return false;
        }
        if (topicIdx >= 0) {
          if (topicBit) { if ((part.dirMask[slot] & topicBit) === 0) return false; }
          else if (!part.dirLists[slot].includes(topicIdx)) return false;
        }
        if (venueAllowed) return venueAllowed[part.venues[slot]] === 1;
        return conferenceScope.matches(part.ids[slot], ranking.venues[part.venues[slot]], filters);
      },
    };
  }

  function filterAndSortV3(store, ids, filters, prepared) {
    const compiled = compileFilterV3(filters);
    if (compiled.impossible) return [];
    const sortMode = filters.sort;
    const isRelevance = sortMode === 'relevance';
    const matchedIds = [], matchedKeys = [], matchedPrio = [];
    const keyField = sortMode === 'publication_desc' ? 'pubs'
      : sortMode === 'created_desc' ? 'created'
      : sortMode === 'year_desc' ? 'years'
      : sortMode === 'citation_desc' ? 'citations' : null;
    if (ids) {
      for (const id of ids) {
        const found = store.locate(id);
        if (!found) throw invalid();
        const [part, slot] = found;
        if (!compiled.check(part, slot)) continue;
        matchedIds.push(id);
        if (isRelevance) {
          matchedPrio.push(prepared.priorities.get(id));
          matchedKeys.push(prepared.scores.get(id));
        } else {
          matchedKeys.push(part[keyField][slot]);
        }
      }
    } else {
      for (const part of store.parts) {
        const keyCol = part[keyField];
        for (let slot = 0; slot < part.count; slot++) {
          if (!compiled.check(part, slot)) continue;
          matchedIds.push(part.ids[slot]);
          matchedKeys.push(keyCol[slot]);
        }
      }
    }
    const count = matchedIds.length;
    if (count <= 1) return matchedIds;
    const order = new Array(count);
    for (let i = 0; i < count; i++) order[i] = i;
    if (isRelevance) {
      order.sort((a, b) => (matchedPrio[a] - matchedPrio[b]) || (matchedKeys[a] - matchedKeys[b]) || (matchedIds[b] - matchedIds[a]));
    } else {
      order.sort((a, b) => (matchedKeys[b] - matchedKeys[a]) || (matchedIds[b] - matchedIds[a]));
    }
    const result = new Array(count);
    for (let i = 0; i < count; i++) result[i] = matchedIds[order[i]];
    return result;
  }
  async function hintedCards(prepared,context) {
    const terms=prepared?.anchorTerms;
    if(!descriptor.search.hints||!terms?.length||!prepared.ids.size)return new Map();
    return cardHints.run(JSON.stringify([...terms].sort()),async shared=>{
      const groups=await batches(await lookupEntries('hints',terms,shared),shared);
      const result=new Map();
      let sharedCards;
      if(groups.some(group=>group?.[0]==='$cards')) {
        sharedCards=new Map();
        for(const group of groups)if(group?.[0]==='$cards')for(const card of cards(group[1])) {
          const previous=sharedCards.get(card.id);
          if(previous&&JSON.stringify(previous)!==JSON.stringify(card))throw invalid();
          sharedCards.set(card.id,card);
        }
      }
      for(const group of groups) {
        if(group[0]==='$cards')continue;
        if(!Array.isArray(group)||group.length!==2||typeof group[0]!=='string'||!Array.isArray(group[1]))throw invalid();
        if(!terms.includes(group[0]))continue;
        // Direct hints carry inline rows, while bucket hints share a card dictionary.
        const selected = sharedCards && !Array.isArray(group[1][0])
          ? group[1].map(id => {
            const card = sharedCards.get(id);
            if (!card) throw invalid();
            return card;
          })
          : cards(group[1]);
        for(const card of selected) {
          const previous=result.get(card.id);
          if(previous&&JSON.stringify(previous)!==JSON.stringify(card))throw invalid();
          result.set(card.id,card);
        }
      }
      return result;
    },context);
  }
  function checkRankingRow(row) {
    if (!Array.isArray(row) || row.length !== 9 || row.some((value,index)=>index!==6&&!Number.isSafeInteger(value))
        || row[0]<1 || row[1]<0 || row[1]>=ranking.venues.length || row[2]<1 || row[2]>9999
        || row[3]<0 || row[4]<0 || row[5]<0 || row[7]<0 || row[7]>=ranking.pdf_statuses.length
        || ![0,1].includes(row[8]) || !Array.isArray(row[6])
        || row[6].some(d=>!Number.isSafeInteger(d)||d<0||d>=ranking.directions.length)) throw invalid();
    return row;
  }
  async function matchingRankRows(prepared,filters,context) {
    if(!prepared.ids.size)return [];
    const terms=prepared.anchorTerms;
    if(!descriptor.search.metadata || !terms?.length)return rankRows(prepared.ids,filters,context);
    const ranks=await candidateRanks.run(JSON.stringify([...terms].sort()),async shared=>{
      const groups=await batches(await lookupEntries('metadata',terms,shared),shared);
      const result=new Map();
      for(const group of groups) {
        if(!Array.isArray(group)||group.length!==2||typeof group[0]!=='string')throw invalid();
        if(!terms.includes(group[0]))continue;
        for(const row of decodeRankingColumns(group[1])) {
          checkRankingRow(row);
          const previous=result.get(row[0]);
          if(previous&&JSON.stringify(previous)!==JSON.stringify(row))throw invalid();
          result.set(row[0],row);
        }
      }
      return result;
    },context);
    const selected=[],missing=new Set();
    for(const id of prepared.ids) {
      const row=ranks.get(id);
      if(!row){
        if(!prepared.exactIds?.has(id))throw invalid();
        missing.add(id);continue;
      }
      if(matches(row,filters))selected.push(row);
    }
    if(missing.size)selected.push(...await rankRows(missing,filters,context));
    return selected;
  }
  async function authorMatches(q, context) {
    const tokens = authorTokens(q);
    if (!descriptor.search.authors) throw readerError('当前快照尚未建立作者索引，请重新导出或发布新版快照', 503, 'AUTHOR_INDEX_UNAVAILABLE');
    return authorQueries.run(JSON.stringify([...tokens].sort()), async shared => {
      const directory = await authorDirectory.run('index', async loading => {
        const entry = descriptor.search.authors.index;
        const {data} = await downloadAuthorDirectory(entry, loading);
        if (!data || Object.keys(data).sort().join() !== 'bucket_chars,terms,version'
            || data.version !== 1 || data.bucket_chars !== 3 || !data.terms
            || typeof data.terms !== 'object' || Array.isArray(data.terms)
            || Object.keys(data.terms).length > 4096) throw invalid();
        for (const [key, entries] of Object.entries(data.terms)) {
          if (!/^[0-9a-f]{3}$/.test(key) || !Array.isArray(entries) || entries.length > 4096) throw invalid();
          for (const part of entries) if (!/^[0-9a-f]{64}$/.test(part.sha256)
              || part.path !== `author-${part.sha256}.json.gz`
              || !Number.isSafeInteger(part.count) || part.count < 1) throw invalid();
        }
        return data;
      }, shared);
      const keys = new Set(await Promise.all(tokens.map(token => bucket(token, 3))));
      const rows = await batches([...keys].flatMap(key => directory.terms[key] || []), shared);
      const grouped = new Map(tokens.map(token => [token, new Map()]));
      for (const row of rows) {
        if (!Array.isArray(row) || row.length !== 3 || typeof row[0] !== 'string'
            || !/^[\p{L}\p{N}]+$/u.test(row[0]) || typeof row[1] !== 'string' || !row[1]
            || !Array.isArray(row[2]) || !row[2].length
            || row[2].some((id, index) => !Number.isSafeInteger(id) || id < 1 || (index && id <= row[2][index - 1]))) throw invalid();
        const names = grouped.get(row[0]);
        if (!names) continue;
        const words = normalizeAuthorName(row[1]).split(' ');
        if (!words.includes(row[0])) throw invalid();
        // Only names containing every term can match; this prevents different
        // coauthors from satisfying separate words of one requested name.
        if (!tokens.every(token => words.includes(token))) continue;
        if (!names.has(row[1])) names.set(row[1], new Set());
        const ids = names.get(row[1]);
        for (const id of row[2]) {
          if (ids.has(id)) throw invalid();
          ids.add(id);
        }
      }
      const groups = [...grouped.values()].sort((a, b) => a.size - b.size), ids = new Set(), namesById = new Map();
      for (const [name, first] of groups[0] || []) {
        if (!groups.every(group => group.has(name))) continue;
        for (const id of first) {
          if (!groups.every(group => group.get(name).has(id))) continue;
          ids.add(id);
          if (!namesById.has(id)) namesById.set(id, []);
          namesById.get(id).push(name);
        }
      }
      for (const names of namesById.values()) names.sort(compareAuthorNames);
      return {ids, namesById, mode: 'author', expansions: []};
    }, context);
  }
  async function rankRows(ids, filters, context) {
    const scoped = filters.venue || filters.year || filters.level || filters.type || filters.directions.length || filters.queryTopic;
    const ranges = scoped ? [] : null;
    if (scoped) for (const range of selectedEntries(filters.queryTopic ? {...filters,directions:[filters.queryTopic]} : filters).map(part=>[part.min_id,part.max_id]).sort((a,b)=>a[0]-b[0])) {
      const previous=ranges.at(-1);
      if(previous&&range[0]<=previous[1]+1)previous[1]=Math.max(previous[1],range[1]);else ranges.push(range);
    }
    function inScope(id) {
      if (!ranges) return true;
      let lo=0,hi=ranges.length;
      while(lo<hi){const mid=(lo+hi)>>>1;if(ranges[mid][1]<id)lo=mid+1;else hi=mid;}
      return lo<ranges.length && ranges[lo][0]<=id;
    }
    if (ids && scoped) ids = new Set([...ids].filter(inScope));
    const sorted = ids ? [...ids].sort((a,b)=>a-b) : null;
    const parts = ranking.parts.filter(p => (!ranges || ranges.some(([low,high])=>low<=p.max_id&&high>=p.min_id)) && (!sorted || overlaps(p, sorted)));
    const groups = await Promise.all(parts.map(part => rankParts.run(part.path, async shared => {
      let source = await chunk(part, shared, ranking.version === 2 ? 'ranking' : undefined);
      if (ranking.version === 2) source = decodeRankingColumns(source, part.count);
      const ids = part.max_id <= 0xffffffff ? new Uint32Array(source.length) : new Float64Array(source.length);
      const records = new Array(source.length);
      let id = 0;
      for (let index = 0; index < source.length; index++) {
        const row = source[index];
        if (!Array.isArray(row) || row.length !== 9) throw invalid();
        for (let column = 0; column < 9; column++) {
          if (column !== 6 && !Number.isSafeInteger(row[column])) throw invalid();
        }
        if (row[0] < 1 || row[1] < 0 || row[1] >= ranking.venues.length || row[2] < 1 || row[2] > 9999
            || row[3] < 0 || row[4] < 0 || row[5] < 0 || row[7] < 0 || row[7] >= ranking.pdf_statuses.length
            || ![0, 1].includes(row[8]) || !Array.isArray(row[6])
            || row[6].some(d => !Number.isSafeInteger(d) || d < 0 || d >= ranking.directions.length)) throw invalid();
        id = ranking.version === 2 ? row[0] : id + row[0];
        if (!Number.isSafeInteger(id)) throw invalid();
        ids[index] = id;
        const record = row.slice(); record[0] = id; records[index] = record;
      }
      if (ids[0] !== part.min_id || id !== part.max_id) throw invalid();
      // Decode once, up front: later navigation must not pay deferred row work.
      // One private copy per row replaces the former filter/slice/spread temporaries.
      return { ids, rows: records };
    }, context)));
    throwIfAborted(context.signal);
    const rangesById = parts.map(p => [p.min_id, p.max_id]).sort((a, b) => a[0] - b[0]);
    const disjoint = rangesById.every((range, i) => !i || range[0] > rangesById[i - 1][1]);
    const seen = disjoint ? null : new Set(), selected = [];
    let covered = 0;
    function select(group, index) {
      const id = group.ids[index];
      if (seen?.has(id)) throw invalid();
      seen?.add(id); covered++;
      const row = group.rows[index];
      if (!matches(row, filters)) return;
      selected.push(row);
    }
    function lowerBound(values, value) {
      let low = 0, high = values.length;
      while (low < high) { const mid = (low + high) >>> 1; if (values[mid] < value) low = mid + 1; else high = mid; }
      return low;
    }
    const sparse = sorted && sorted.length * 16 < groups.reduce((count, group) => count + group.ids.length, 0);
    for (const group of groups) {
      if (sparse) {
        // Exact/rare/scoped queries probe compact IDs instead of scanning the corpus.
        for (let pos = lowerBound(sorted, group.ids[0]); pos < sorted.length && sorted[pos] <= group.ids.at(-1); pos++) {
          const index = lowerBound(group.ids, sorted[pos]);
          if (group.ids[index] === sorted[pos]) select(group, index);
        }
      } else {
        for (let index = 0; index < group.ids.length; index++) {
          if (!ids || ids.has(group.ids[index])) select(group, index);
        }
      }
    }
    if (ids && covered !== ids.size) throw invalid();
    return selected;
  }
  function overlaps(part, sorted) {
    let lo=0,hi=sorted.length;
    while(lo<hi){const mid=(lo+hi)>>>1;if(sorted[mid]<part.min_id)lo=mid+1;else hi=mid;}
    return lo<sorted.length && sorted[lo]<=part.max_id;
  }
  function matches(row, filters) {
    const name=ranking.venues[row[1]];
    return conferenceScope.matches(row[0], name, filters) && (!filters.year || Number(filters.year)===row[2])
      && (!filters.pdf_status || filters.pdf_status===ranking.pdf_statuses[row[7]])
      && (!filters.access || (filters.access==='oa' ? row[8]===1 : row[8]===0))
      && (!filters.directions.length || row[6].some(d=>filters.directions.includes(ranking.directions[d])))
      && (!filters.queryTopic || row[6].some(d=>ranking.directions[d]===filters.queryTopic));
  }
  async function titleMatches(title, context) {
    const rows = await batches(await lookupEntries('titles',[title],context), context);
    if (rows.some(row => !Array.isArray(row) || row.length !== 2 || typeof row[0] !== 'string'
        || !Number.isSafeInteger(row[1]) || row[1] < 1)) throw invalid();
    return new Set(rows.filter(row => row[0] === title).map(row => row[1]));
  }
  async function termRows(tokens, fuzzy, title, context, research) {
    let tokenGroups = research ? researchTokenGroups(research) : tokens.map(t => [t]);
    if (fuzzy && tokens.length && !hasChinese(title)) {
      const terms = await vocabulary.run("terms", async shared => {
        const rows = await batches(descriptor.search.vocabulary, shared);
        if(rows[0]?.[0]!=='$vocab'&&rows.some(row => !Array.isArray(row) || row.length !== 2 || !/^[a-z0-9]+$/.test(row[0])
            || !Number.isSafeInteger(row[1]) || row[1] < 1)) throw invalid();
        try{return prepareVocabulary(rows);}catch{throw invalid();}
      }, context);
      tokenGroups = expandTokens(tokens, terms, 4, title.match(/[a-z0-9]+/g) || []);
    }
    const expanded = [...new Set(tokenGroups.flat())];
    const postings = lookupEntries('terms', expanded, context).then(entries => batches(entries, context));
    // A strict single term is its own ranking anchor. Its direct files contain
    // only this term, so start these two reads without speculating on hash neighbors.
    let rows;
    if (!fuzzy && expanded.length === 1 && descriptor.search.metadata) {
      const companions = ['metadata', 'hints'].filter(section => descriptor.search[section]);
      [rows] = await Promise.all([postings, ...companions.map(async section => {
        const entries = await lookupEntries(section, expanded, context, true);
        await Promise.all(entries.map(entry => chunk(entry, context)));
      })]);
    } else {
      rows = await postings;
    }
    if (descriptor.search.version >= 5) rows = decodePostingGroups(rows, new Set(expanded));
    return { tokenGroups, expanded, rows };
  }
  async function termPostingsV6(tokens, fuzzy, title, context, research) {
    let tokenGroups = research ? researchTokenGroups(research) : tokens.map(t => [t]);
    if (fuzzy && tokens.length && !hasChinese(title)) {
      const terms = await vocabulary.run("terms", async shared => {
        const rows = await batches(descriptor.search.vocabulary, shared);
        if (rows[0]?.[0] !== '$vocab' && rows.some(row => !Array.isArray(row) || row.length !== 2 || !/^[a-z0-9]+$/.test(row[0])
            || !Number.isSafeInteger(row[1]) || row[1] < 1)) throw invalid();
        try { return prepareVocabulary(rows); } catch { throw invalid(); }
      }, context);
      tokenGroups = expandTokens(tokens, terms, 4, title.match(/[a-z0-9]+/g) || []);
    }
    const expanded = [...new Set(tokenGroups.flat())];
    if (!expanded.length) return { tokenGroups, expanded, postings: new Map() };
    const rawGroups = await batches(await lookupEntries('terms', expanded, context), context);
    const postings = decodeSparsePostingGroups(rawGroups, new Set(expanded));
    return { tokenGroups, expanded, postings };
  }
  async function prepareV6(params, fuzzy, context) {
    const title = localizedTitleKey(params.q);
    const mode = params.match || 'auto';
    const chinese = hasChinese(params.q);
    if (mode === 'exact') {
      const [ids] = await Promise.all([titleMatches(title, context), loadAllRankingV3(context)]);
      const scores = new Map([...ids].map(id => [id, 0]));
      return { ids, scores, priorities: scores, expansions: [], mode: 'exact' };
    }
    let research = null, tokens = [], tokenError = null, checkExactFirst = false;
    if (chinese && mode === 'auto') {
      if (looksLikeFullChineseTitle(params.q)) {
        checkExactFirst = true;
      } else {
        try {
          research = resolveResearchQuery(params.q, mode);
          tokens = research ? [...new Set(researchTokenGroups(research).flat())] : queryTokens(params.q);
        } catch {
          checkExactFirst = true;
        }
      }
    }
    if (checkExactFirst) {
      const ids = await titleMatches(title, context);
      if (ids.size) {
        await loadAllRankingV3(context);
        const scores = new Map([...ids].map(id => [id, 0]));
        return { ids, scores, priorities: scores, expansions: [], mode: 'exact' };
      }
      research = resolveResearchQuery(params.q, mode);
      try { tokens = research ? [...new Set(researchTokenGroups(research).flat())] : queryTokens(params.q); }
      catch (error) { tokenError = error; tokens = []; }
      const [{ tokenGroups, postings }, rankingStore] = await Promise.all([
        termPostingsV6(tokens, fuzzy, title, context, research),
        loadAllRankingV3(context),
      ]);
      if (tokenError) tokens = queryTokens(params.q, false);
      return scoreV6({ exact: ids, tokenGroups, postings, rankingStore, tokens, title, fuzzy, research });
    }
    if (!chinese || mode !== 'auto') {
      research = resolveResearchQuery(params.q, mode);
      try { tokens = research ? [...new Set(researchTokenGroups(research).flat())] : queryTokens(params.q); }
      catch (error) { tokenError = error; tokens = []; }
    }
    const [exact, { tokenGroups, postings }, rankingStore] = await Promise.all([
      titleMatches(title, context),
      termPostingsV6(tokens, fuzzy, title, context, research),
      loadAllRankingV3(context),
    ]);
    if (chinese && mode === 'auto' && exact.size) {
      const scores = new Map([...exact].map(id => [id, 0]));
      return { ids: exact, scores, priorities: scores, expansions: [], mode: 'exact' };
    }
    if (tokenError) {
      const allowExactFallback = exact.size > 0 && (!chinese || mode === 'auto');
      tokens = queryTokens(params.q, allowExactFallback);
    }
    return scoreV6({ exact, tokenGroups, postings, rankingStore, tokens, title, fuzzy, research });
  }
  function scoreV6({ exact, tokenGroups, postings, rankingStore, tokens, title, fuzzy, research }) {
    const empty = { ids: new Uint32Array(0), freqs: new Uint32Array(0), titleIds: new Uint32Array(0), titlePos: [] };
    const hasTitle = (token, id) => {
      const p = postings.get(token);
      return Boolean(p && p.titleIds.length && binarySearchTyped(p.titleIds, id) >= 0);
    };
    const hasDoc = (token, id) => {
      const p = postings.get(token);
      return Boolean(p && p.ids.length && binarySearchTyped(p.ids, id) >= 0);
    };
    const titlePositionsOf = (token, id) => {
      const p = postings.get(token);
      if (!p || !p.titleIds.length) return null;
      const idx = binarySearchTyped(p.titleIds, id);
      if (idx < 0) return null;
      const value = p.titlePos[idx];
      return typeof value === 'number' ? [value] : value;
    };
    const hasTitlePosition = (token, id, expectedPos) => {
      const p = postings.get(token);
      if (!p || !p.titleIds.length) return false;
      const idx = binarySearchTyped(p.titleIds, id);
      if (idx < 0) return false;
      const value = p.titlePos[idx];
      return typeof value === 'number' ? value === expectedPos : value.includes(expectedPos);
    };
    const groups = tokenGroups.map(terms => {
      if (terms.length === 1) return postings.get(terms[0]) || empty;
      return mergePostingList(terms.map(t => postings.get(t)));
    }).sort((a, b) => a.ids.length - b.ids.length);
    const idfs = groups.map(group => Math.max(1e-6, Math.log((manifest.paper_count - group.ids.length + 0.5) / (group.ids.length + 0.5))));
    const phrase = (title.match(/[a-z0-9]+/g) || []).map(t => stemmer(t));
    const ids = new Set(exact);
    const scores = new Map(), priorities = new Map();
    if (groups.length && groups[0].ids.length) {
      const base = groups[0];
      const baseIds = base.ids, baseFreqs = base.freqs;
      const gCount = groups.length;
      const cursors = new Uint32Array(gCount);
      const matchedFreqs = new Uint32Array(gCount);
      const avgLen = descriptor.search.average_length;
      for (let i = 0; i < baseIds.length; i++) {
        const id = baseIds[i];
        matchedFreqs[0] = baseFreqs[i];
        let ok = true;
        for (let g = 1; g < gCount; g++) {
          const arr = groups[g].ids;
          const pos = gallopAdvance(arr, cursors[g], id);
          cursors[g] = pos;
          if (pos >= arr.length || arr[pos] !== id) { ok = false; break; }
          matchedFreqs[g] = groups[g].freqs[pos];
        }
        if (!ok) continue;
        const docLen = rankingStore.docLength(id);
        const normalization = 1.2 * (0.25 + 0.75 * docLen / avgLen);
        let score = 0;
        for (let g = 0; g < gCount; g++) {
          const f = matchedFreqs[g];
          score -= idfs[g] * f * 2.2 / (f + normalization);
        }
        ids.add(id);
        if (research) {
          const allGroupsInTitle = tokenGroups.every(terms => terms.some(term => hasTitle(term, id)));
          const anyGroupInTitle = allGroupsInTitle || tokenGroups.some(terms => terms.some(term => hasTitle(term, id)));
          priorities.set(id, exact.has(id) ? 0 : allGroupsInTitle ? 1 : anyGroupInTitle ? 2 : 3);
        } else {
          const positions = titlePositionsOf(phrase[0], id);
          const phraseMatch = positions !== null && (phrase.length === 1
            ? positions.length > 0
            : positions.some(start => phrase.every((token, offset) => hasTitlePosition(token, id, start + offset))));
          priorities.set(id, exact.has(id) ? 0 : phraseMatch ? 1
            : tokens.every(token => hasTitle(token, id)) ? 2
            : tokens.every(token => hasDoc(token, id)) ? 3 : 4);
        }
        scores.set(id, score);
      }
    }
    for (const id of exact) { if (!scores.has(id)) scores.set(id, 0); priorities.set(id, 0); }
    return {
      ids, scores, priorities, exactIds: exact, research,
      mode: research ? 'research' : fuzzy ? 'fuzzy' : 'keywords',
      expansions: fuzzy ? tokenGroups.map((terms, i) => ({ token: tokens[i], alternatives: terms.slice(1) })).filter(r => r.alternatives.length) : [],
    };
  }
  async function prepare(params, fuzzy, context) {
    if (isV6Search && isV3Ranking) return prepareV6(params, fuzzy, context);
    const title = localizedTitleKey(params.q);
    const exactPromise = titleMatches(title, context);
    if (params.match === 'exact' || (hasChinese(params.q) && (params.match || 'auto') === 'auto')) {
      const ids = await exactPromise;
      if (params.match === 'exact' || ids.size) {
        const scores = new Map([...ids].map(id => [id, 0]));
        return { ids, scores, priorities: scores, expansions: [], mode: 'exact' };
      }
    }
    const research = resolveResearchQuery(params.q, params.match || 'auto');
    let tokens, tokenError;
    try { tokens = research ? [...new Set(researchTokenGroups(research).flat())] : queryTokens(params.q); } catch (error) { tokenError = error; tokens = []; }
    // Same request budget and shared cancellation scope: do not serialize
    // independent title and posting downloads behind one another's latency.
    const [exact, { tokenGroups, expanded, rows }] = await Promise.all([
      exactPromise, termRows(tokens, fuzzy, title, context, research),
    ]);
    if (tokenError) {
      const allowExactFallback = exact.size > 0 && (!hasChinese(params.q) || (params.match || 'auto') === 'auto');
      tokens = queryTokens(params.q, allowExactFallback);
    }
    const scores = new Map(), priorities = new Map();
    // Keep one reference to each verified posting. Separate frequency, length,
    // position and single-term merge maps duplicated the same document IDs.
    const postings = new Map(expanded.map(token => [token, new Map()]));
    for (const row of rows) {
      if (!Array.isArray(row) || row.length !== 5 || typeof row[0] !== 'string'
          || !Number.isSafeInteger(row[1]) || !Number.isSafeInteger(row[2]) || !Number.isSafeInteger(row[3])
          || row[1] < 1 || row[2] < 1 || row[3] < 0 || !Array.isArray(row[4])
          || row[4].some((p, i) => !Number.isSafeInteger(p) || p < 0 || (i && p <= row[4][i - 1]))) throw invalid();
      postings.get(row[0])?.set(row[1], row);
    }
    const grouped = tokenGroups.map(terms => {
      if (terms.length === 1) return {terms, rows:postings.get(terms[0])};
      const merged = new Map();
      for (const term of terms) for (const [id, row] of postings.get(term)) {
        if (!merged.has(id) || merged.get(id)[2] < row[2]) merged.set(id, row);
      }
      return {terms, rows:merged};
    }).sort((a, b) => a.rows.size - b.rows.size);
    const groups=grouped.map(group=>group.rows);
    const idfs=groups.map(group=>Math.max(1e-6,Math.log((manifest.paper_count-group.size+0.5)/(group.size+0.5))));
    const phrase=(title.match(/[a-z0-9]+/g)||[]).map(t=>stemmer(t)),ids=new Set(exact);
    for (const [id, first] of groups[0] || []) {
      let score = 0, matches = true;
      const normalization = 1.2 * (0.25 + 0.75 * first[3] / descriptor.search.average_length);
      for (let index = 0; index < groups.length; index++) {
        const row = index === 0 ? first : groups[index].get(id);
        if (!row) { matches = false; break; }
        score -= idfs[index] * row[2] * 2.2 / (row[2] + normalization);
      }
      if (!matches) continue;
      ids.add(id);
      if (research) {
        const allGroupsInTitle = tokenGroups.every(terms => terms.some(term => postings.get(term)?.get(id)?.[4].length));
        const anyGroupInTitle = allGroupsInTitle || tokenGroups.some(terms => terms.some(term => postings.get(term)?.get(id)?.[4].length));
        priorities.set(id, exact.has(id) ? 0 : allGroupsInTitle ? 1 : anyGroupInTitle ? 2 : 3);
      } else {
        const titlePositions = postings.get(phrase[0])?.get(id)?.[4] || [];
        const phraseMatch = phrase.length === 1 ? titlePositions.length > 0
          : titlePositions.some(start => phrase.every((token, i) => postings.get(token)?.get(id)?.[4].includes(start + i)));
        priorities.set(id, exact.has(id) ? 0 : phraseMatch ? 1
          : tokens.every(token => postings.get(token)?.get(id)?.[4].length) ? 2
          : tokens.every(token => postings.get(token)?.has(id)) ? 3 : 4);
      }
      scores.set(id, score);
    }
    for(const id of exact){if(!scores.has(id))scores.set(id,0);priorities.set(id,0);}
    let anchorTerms = grouped[0]?.terms;
    if((fuzzy || research)&&anchorTerms?.length>1) {
      const uncovered = new Set([...ids].filter(id => !exact.has(id)));
      const selected = [];
      const remaining = anchorTerms.filter(term => {
        const table = postings.get(term);
        if (!table?.size) return false;
        for (const id of uncovered) if (table.has(id)) return true;
        return false;
      });
      while (uncovered.size && remaining.length) {
        let bestIndex = 0, bestCount = -1;
        for (let index = 0; index < remaining.length; index++) {
          const table = postings.get(remaining[index]);
          let count = 0;
          for (const id of uncovered) if (table.has(id)) count++;
          if (count > bestCount) { bestCount = count; bestIndex = index; }
        }
        if (bestCount <= 0) break;
        const chosen = remaining.splice(bestIndex, 1)[0];
        selected.push(chosen);
        const table = postings.get(chosen);
        for (const id of [...uncovered]) if (table.has(id)) uncovered.delete(id);
      }
      if (!uncovered.size) anchorTerms = selected;
    }
    return {ids,scores,priorities,anchorTerms,exactIds:exact,research,mode:research?'research':fuzzy?'fuzzy':'keywords',expansions:fuzzy?tokenGroups.map((terms,i)=>({token:tokens[i],alternatives:terms.slice(1)})).filter(r=>r.alternatives.length):[]};
  }
  function query(params, fuzzy, context) {
    if(typeof params.q!=='string'||params.q.length>2000)queryTokens(params.q);
    const key=JSON.stringify([params.q,params.match || 'auto',fuzzy]);
    return queries.run(key, shared => prepare(params, fuzzy, shared), context);
  }
  function publishedPage(params, filters, offset, end) {
    if (!publishedPages || filters.sort !== 'publication_desc' || !Object.entries(params).every(([key, value]) =>
      value === '' || value == null || ['page', 'size', 'sort', 'level', 'type', 'direction'].includes(key)
      || key === 'match' && value === 'auto')) return null;
    const page = publishedPages.find(scope => (scope.level || '') === (filters.level || '')
      && (scope.type || '') === (filters.type || '') && (scope.direction || '') === filters.directions.join(','));
    if (!page || Math.min(end, page.total) > page.ids.length) return null;
    return { total: page.total, ids: page.ids.slice(offset, end) };
  }
  async function pageCards(ids, hints, context) {
    const missing = new Set(ids.filter(id => !hints.has(id)));
    const sorted = [...missing].sort((a, b) => a - b);
    const rows = missing.size ? await cardBatches(descriptor.browse.filter(part => overlaps(part, sorted)), context) : [];
    const loaded = cards(rows.filter(row => missing.has(row[0])));
    const byId = new Map(loaded.map(card => [card.id, card]));
    if (byId.size !== missing.size || loaded.length !== missing.size) throw invalid();
    return ids.map(id => {
      const { abstract, authors, direction_details, ...card } = hints.get(id) || byId.get(id);
      return card;
    });
  }
  return {
    async warmSearch(context = {}) {
      if (!isV3Ranking) return;
      await Promise.all([
        warmLookup ? warmLookup(context) : Promise.resolve(),
        loadAllRankingV3(context),
      ]);
    },
    async call(method, params={}, context={}){
    throwIfAborted(context.signal);
    if (method === 'search') params = acceptedTitleParams(catalog, params);
    const isSearch=method==='search',filters=parseParams(params,isSearch),mode=params.match||'auto';
    const authorSearch = isSearch && mode === 'author';
    const selectedTopic=isSearch?queryTopic(params.q,mode,catalog.directions):null;
    filters.queryTopic=selectedTopic?.code || null;
    if((selectedTopic || authorSearch)&&filters.sort==='relevance')filters.sort='publication_desc';
    const { page: pageNumber, size: pageSize, ...scope } = filters;
    const offset = (pageNumber - 1) * pageSize, end = pageNumber * pageSize;
    const initial = !isSearch && publishedPage(params, filters, offset, end);
    if (initial) {
      const items = await pageCards(initial.ids, publishedCards, context);
      return { total: initial.total, page: pageNumber, size: pageSize, items };
    }
    const key = JSON.stringify([method, mode, scope]);
    if (isV3Ranking) {
      const { ids: orderedIds, prepared } = await ordered.run(key, async shared => {
        let prepared, rankingStore;
        if (authorSearch) [prepared, rankingStore] = await Promise.all([authorMatches(params.q, shared), loadAllRankingV3(shared)]);
        else if (selectedTopic) { prepared = { mode: 'topic', expansions: [] }; rankingStore = await loadAllRankingV3(shared); }
        else if (isSearch) { prepared = await query(params, mode === 'fuzzy', shared); rankingStore = await loadAllRankingV3(shared); }
        else { prepared = null; rankingStore = await loadAllRankingV3(shared); }
        let matched = filterAndSortV3(rankingStore, prepared?.ids, filters, prepared);
        if (isSearch && !selectedTopic && !authorSearch && mode === 'auto' && !prepared.research && !hasChinese(params.q) && !matched.length) {
          prepared = await query(params, true, shared);
          matched = filterAndSortV3(rankingStore, prepared?.ids, filters, prepared);
        }
        return { ids: matched, prepared };
      }, context);
      throwIfAborted(context.signal);
      const pageIds = orderedIds.slice(offset, end);
      const loaded = await pageCards(pageIds, new Map(), context);
      const items = isSearch ? loaded.map(card => ({ ...card, score: selectedTopic || authorSearch ? 0 : Number(prepared.scores.get(card.id).toFixed(4)), ...(authorSearch ? { matched_authors: prepared.namesById.get(card.id) } : {}) })) : loaded;
      const result = { total: orderedIds.length, page: filters.page, size: filters.size, ...(isSearch ? { match_mode: prepared.mode, query_expansions: prepared.expansions, ...researchMetadata(prepared.research) } : {}), ...(authorSearch ? { effective_sort: filters.sort } : {}), ...(selectedTopic ? { query_topic: { code: selectedTopic.code, name: selectedTopic.name }, effective_sort: filters.sort } : {}), items };
      return attachAcceptedReferences(catalog, result, isSearch ? params.q : '', params);
    }
    const { rows, prepared, hints } = await ordered.run(key, async shared => {
      let prepared=authorSearch ? await authorMatches(params.q, shared) : selectedTopic?{mode:'topic',expansions:[]}:isSearch?await query(params,mode==='fuzzy',shared):null;
      let rows,hints;
      if(isSearch&&!selectedTopic&&!authorSearch)[rows,hints]=await Promise.all([matchingRankRows(prepared,filters,shared),hintedCards(prepared,shared)]);
      else {rows=await rankRows(prepared?.ids,filters,shared);hints=new Map();}
      if(isSearch&&!selectedTopic&&mode==='auto'&&!prepared.research&&!hasChinese(params.q)&&!rows.length){prepared=await query(params,true,shared);[rows,hints]=await Promise.all([matchingRankRows(prepared,filters,shared),hintedCards(prepared,shared)]);}
      const column={publication_desc:3,created_desc:4,year_desc:2,citation_desc:5}[filters.sort];
      rows.sort((a,b)=>(column?b[column]-a[column]:prepared.priorities.get(a[0])-prepared.priorities.get(b[0])||prepared.scores.get(a[0])-prepared.scores.get(b[0]))||b[0]-a[0]);
      return { rows, prepared, hints };
    }, context);
    throwIfAborted(context.signal);
    const page=rows.slice(offset,end);
    for(const row of page) {
      const hinted=hints.get(row[0]);
      if(hinted&&(hinted.venue!==ranking.venues[row[1]]||Number(hinted.year)!==row[2]
        ||!Array.isArray(hinted.directions)||JSON.stringify([...hinted.directions].sort())!==JSON.stringify(row[6].map(d=>ranking.directions[d]).sort())
        ||(hinted.citation_count||0)!==row[5]||hinted.pdf_status!==ranking.pdf_statuses[row[7]]
        ||Number(Boolean(hinted.oa_url))!==row[8]||typeof hinted.title!=='string'))throw invalid();
    }
    const loaded = await pageCards(page.map(row => row[0]), hints, context);
    const items = isSearch ? loaded.map(card => ({...card, score: selectedTopic || authorSearch ? 0 : Number(prepared.scores.get(card.id).toFixed(4)), ...(authorSearch ? {matched_authors: prepared.namesById.get(card.id)} : {})})) : loaded;
    const result = {total:rows.length,page:filters.page,size:filters.size,...(isSearch?{match_mode:prepared.mode,query_expansions:prepared.expansions,...researchMetadata(prepared.research)}:{}),...(authorSearch ? {effective_sort: filters.sort} : {}),...(selectedTopic?{query_topic:{code:selectedTopic.code,name:selectedTopic.name},effective_sort:filters.sort}:{}),items};
    return attachAcceptedReferences(catalog, result, isSearch ? params.q : '', params);
  }};
}
