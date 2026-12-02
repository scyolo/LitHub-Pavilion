import { expect, it, vi } from 'vitest';
import { createHash } from 'node:crypto';
import { boundedBrowseRows } from '../../build-publication-order.js';
import { browseCardFields, createLazyReader } from './snapshot-reader.js';
import { snapshotFixture } from '../test/snapshot-fixture.js';
import { DecompressionStream } from 'node:stream/web';

it.each([100, 50, 40, 20, 0])('keeps the largest prefix within the card byte budget (%i)', size => {
  const items = Array.from({ length: 100 }, (_, index) => ({ id: index + 1, title: index === size ? 'x'.repeat(32768) : `Paper ${index}` }));
  const rows = boundedBrowseRows(items);
  expect(rows?.map(row => row[0]) || []).toEqual(items.slice(0, size).map(item => item.id));
});

it('uses the compressed budget even when the raw card rows fit', () => {
  const items = Array.from({ length: 100 }, (_, id) => ({ id: id + 1, title: Array.from({ length: 5 }, (_, n) =>
    createHash('sha256').update(`${id},${n}`).digest('base64')).join('') }));
  expect(boundedBrowseRows(items)).toHaveLength(40);
});

it('serves all twenty papers on the second page even when card shard requests would fail', async () => {
  const { manifest, catalog, papers } = snapshotFixture();
  const items = Array.from({ length: 100 }, (_, i) => ({ ...papers[0], id: 100 - i, title: `Paper ${100 - i}` }));
  const allIds = items.map(item => item.id);
  const hash = 'a'.repeat(64);
  const part = (name, count) => ({ path: `${name}-${hash}.json.gz`, sha256: hash, count });
  const range = { min_id: 1, max_id: 100 };
  const details = { ...part('compressed', 100), ...range, venues: ['AC'], directions: ['llm'], years: [2025] };
  const descriptor = { version: 5, paper_count: 100, fields: browseCardFields, details: [details], browse: [{ ...part('browse', 100), ...range }],
    search: { version: 3, bucket_chars: 3, terms: {}, titles: {}, vocabulary: [], average_length: 1 },
    ranking: { version: 1, parts: [{ ...part('ranking', 100), ...range }], venues: ['AC'], directions: ['llm'], pdf_statuses: ['closed'] } };
  const download = vi.fn(() => { throw Error('unavailable card shard'); });
  vi.stubGlobal('DecompressionStream', DecompressionStream);
  try {
    const reader = createLazyReader({ manifest: { ...manifest, paper_count: 100, chunks: [details] }, catalog: { ...catalog, reader: descriptor },
      download, publicationOrder: { revision: manifest.revision, pages: [{ total: 100, ids: allIds }], rows: boundedBrowseRows(items) } });
    const page = await reader.call('papers', { page: 2, size: 20 });
    expect(page).toMatchObject({ page: 2, size: 20, total: 100 });
    expect(page.items.map(p => [p.id, p.title])).toEqual(items.slice(20, 40).map(p => [p.id, p.title]));
    expect(download).not.toHaveBeenCalled();
  } finally { vi.unstubAllGlobals(); }
});
