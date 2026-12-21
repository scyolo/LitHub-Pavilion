import { expect, it } from 'vitest';
import { hasChinese, localizedTokens, resolveResearchQuery, researchTokenGroups } from './research-query.js';

it('decomposes a mixed Chinese and English LLM inference query into bounded concepts', () => {
  const result = resolveResearchQuery('LLM推理方向上的KV Cache的内存优化');
  expect(result.concepts.map(item => item.id)).toEqual(expect.arrayContaining([
    'large_language_models', 'inference', 'kv_cache', 'memory_optimization',
  ]));
  expect(result.unresolved).toEqual([]);
  expect(result.rewrite).toContain('cache');
  expect(result.rewrite).toContain('memory');
});

it('finds Chinese KV offloading as KV Cache plus an offload method', () => {
  const result = resolveResearchQuery('KV卸载');
  for (const q of ['KV 卸载', 'KV 缓存卸载', 'KV Cache 卸载', 'KV缓存 卸载']) {
    expect(resolveResearchQuery(q)).toEqual(result);
  }
  expect(result.concepts.map(item => item.id)).toContain('kv_cache_offload');
  expect(result.groups.flat()).toEqual(expect.arrayContaining(['offload', 'cache', 'kv']));
});

it('combines edge-device and distributed cooperative management concepts', () => {
  const result = resolveResearchQuery('边缘设备分布式协同管理');
  expect(researchTokenGroups(result)).toHaveLength(4);
  expect(resolveResearchQuery('边缘设备协同推理').concepts.map(item => item.id)).toContain('inference');
  expect(resolveResearchQuery('协同调度').concepts.map(item => item.id)).toContain('management_scheduling');
  expect(result.concepts.map(item => item.id)).toEqual(expect.arrayContaining([
    'edge_devices', 'distributed_systems', 'collaboration', 'management_scheduling',
  ]));
});

it('bounds unresolved bigrams before downloading their postings', () => {
  expect(() => researchTokenGroups(resolveResearchQuery('甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳'))).toThrow(/检索条件/);
});

it('does not translate technical terms or treat unknown Chinese as an empty query', () => {
  const result = resolveResearchQuery('量子云缓存协同');
  expect(result.unresolved).toContain('量子云缓存');
  expect(researchTokenGroups(result).flat()).toEqual(expect.arrayContaining(['量子', '子云', '云缓', '缓存']));
  expect(hasChinese('KV 缓存')).toBe(true);
  expect(localizedTokens('KV Cache')).toEqual(['kv', 'cach']);
});

it('leaves English searches and explicit non-auto modes on the existing matching path', () => {
  expect(resolveResearchQuery('speculative decoding')).toBeNull();
  expect(resolveResearchQuery('KV缓存', 'exact')).toBeNull();
  expect(resolveResearchQuery('投机解码')).toBeNull();
});
