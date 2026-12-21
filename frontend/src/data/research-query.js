import contract from './research_concepts.json' with { type: 'json' };
import { stemmer } from 'stemmer';
import { queryKey } from './query-aliases.js';
import aliases from './query_aliases.json' with { type: 'json' };
import { readerError } from './reader-errors.js';

const CJK = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u{20000}-\u{323af}]/u;
const CJK_EDGE = '[\\u3400-\\u4dbf\\u4e00-\\u9fff\\uf900-\\ufaff\\u{20000}-\\u{323af}]';
const chunks = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u{20000}-\u{323af}]+/gu;
export const hasChinese = value => CJK.test(value || '');

export function normalizeResearchText(value) {
  return value.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}_]/gu, ' ');
}

function pattern(value) {
  const key = normalizeResearchText(value).trim();
  const body = key.split(/\s+/).map(part => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+');
  return new RegExp((/^[a-z0-9]/.test(key) ? '(?<![a-z0-9])' : '') + body
    + (/[a-z0-9]$/.test(key) ? '(?![a-z0-9])' : ''), 'giu');
}

const compiled = contract.concepts.flatMap(concept => concept.aliases.map(alias => ({
  expression: pattern(alias), key: normalizeResearchText(alias), concept,
})));
const stops = contract.stop_phrases.map(value => ({ expression: pattern(value), key: normalizeResearchText(value) }))
  .map(row => {
    if ([...row.key].filter(char => /\p{L}/u.test(char)).length !== 1 || !CJK.test(row.key)) return row;
    return { ...row, expression: new RegExp(`(?<!${CJK_EDGE})${row.key}(?!${CJK_EDGE})`, 'gu') };
  })
  .sort((a, b) => b.key.length - a.key.length || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
const overlaps = (start, end, spans) => spans.some(([left, right]) => start < right && left < end);

export function resolveResearchQuery(q, mode = 'auto') {
  if (mode !== 'auto' || typeof q !== 'string' || !q || q.length > 300 || !hasChinese(q) || aliases.topics[queryKey(q)]) return null;
  const text = normalizeResearchText(q), candidates = new Map();
  for (const { expression, concept } of compiled) {
    for (const match of text.matchAll(expression)) {
      const key = `${match.index}:${match.index + match[0].length}`;
      if (!candidates.has(key)) candidates.set(key, { start: match.index, end: match.index + match[0].length, concepts: new Map() });
      candidates.get(key).concepts.set(concept.id, concept);
    }
  }
  const spans = [], concepts = [], groups = [], ids = new Set(), groupKeys = new Set();
  const ordered = [...candidates.values()].sort((a, b) => a.start - b.start || b.end - a.end);
  for (const match of ordered) {
    if (overlaps(match.start, match.end, spans)) continue;
    spans.push([match.start, match.end]);
    for (const concept of [...match.concepts.values()].sort((a, b) => a.id < b.id ? -1 : 1)) {
      if (!ids.has(concept.id)) { ids.add(concept.id); concepts.push({ id: concept.id, label: concept.label }); }
      for (const group of concept.groups) {
        const key = JSON.stringify(group.map(normalizeResearchText));
        if (!groupKeys.has(key)) { groupKeys.add(key); groups.push(group); }
      }
    }
  }
  // Match indices are UTF-16 offsets; mask without changing string length.
  let remaining = text.split('');
  for (const [start, end] of spans) remaining.fill(' ', start, end);
  const masked = remaining.join(''), stopSpans = [];
  // Keep unknown Chinese phrases intact. Filler removal is only useful when
  // separating a query that already contains at least one curated concept.
  for (const { expression } of (concepts.length ? stops : [])) for (const match of masked.matchAll(expression)) {
    const end = match.index + match[0].length;
    if (!overlaps(match.index, end, stopSpans)) stopSpans.push([match.index, end]);
  }
  for (const [start, end] of stopSpans) remaining.fill(' ', start, end);
  remaining = remaining.join('');
  for (const word of remaining.match(/[a-z0-9]+/g) || []) groups.push([word]);
  const unresolved = remaining.match(chunks) || [];
  for (const word of unresolved) groups.push([word]);
  if (!groups.length) return null;
  if (groups.length > contract.max_groups || groups.reduce((sum, group) => sum + group.length, 0) > contract.max_alternatives) {
    throw readerError(`研究方向过多，请缩短查询（最多 ${contract.max_groups} 个检索条件、${contract.max_alternatives} 个同义词）`);
  }
  const renderGroup = group => {
    const english = group.filter(value => !hasChinese(value));
    const display = english.length ? english : group;
    return display.length === 1 ? display[0] : `(${display.join(' OR ')})`;
  };
  return { groups, concepts, rewrite: groups.map(renderGroup).join(' AND '), unresolved };
}

// Adjacent CJK bigrams allow Chinese title fragments without downloading or
// scanning all paper cards. ASCII professional terms keep Porter stemming.
export function localizedTokens(value) {
  const text = String(value || '').normalize('NFKC').toLowerCase();
  const tokens = (text.match(/[a-z0-9]+/g) || []).map(stemmer);
  for (const run of text.match(chunks) || []) {
    const chars = [...run];
    if (chars.length === 1) tokens.push(chars[0]);
    else for (let index = 0; index < chars.length - 1; index++) tokens.push(chars[index] + chars[index + 1]);
  }
  return [...new Set(tokens)];
}

export function researchTokenGroups(plan) {
  const groups = [];
  for (const group of plan.groups) {
    if (group.length === 1 && hasChinese(group[0])) {
      groups.push(...localizedTokens(group[0]).map(token => [token]));
      continue;
    }
    groups.push([...new Set(group.flatMap(term => hasChinese(term)
      ? localizedTokens(term) : [stemmer(term.toLowerCase())]))]);
  }
  const unique = [...new Map(groups.map(group => [JSON.stringify([...group].sort()), group])).values()];
  if (unique.length > contract.max_groups || unique.flat().length > contract.max_alternatives) {
    throw readerError(`研究方向过多，请缩短查询（最多 ${contract.max_groups} 个检索条件、${contract.max_alternatives} 个同义词）`);
  }
  return unique;
}

export function localizedTitleKey(value) {
  if (!hasChinese(value)) return value.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  return 'zh ' + value.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

export function researchMetadata(plan) {
  return plan ? { query_concepts: plan.concepts, query_rewrite: plan.rewrite, query_unresolved: plan.unresolved } : {};
}
