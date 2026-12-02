import { readFile } from 'node:fs/promises';
import { gzipSync } from 'node:zlib';
import { createSnapshotStore } from './src/data/snapshot-store.js';
import { browseCardFields } from './src/data/snapshot-reader.js';
import { SCOPES } from './src/lib/presentation.js';

const catalogName = /^catalog-[0-9a-f]{64}\.json$/;
const browseAsset = /^(reader|ranking|browse)-[0-9a-f]{64}\.json\.gz$/;

// Build from the same verified, paginated reader used by the browser. The
// static site may be installed without any snapshot, or with a legacy reader.
export async function buildPublicationOrder(directory) {
  let manifestText;
  try {
    manifestText = await readFile(new URL('manifest.json', directory), 'utf8');
  } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw error;
  }
  const manifest = JSON.parse(manifestText);
  if (!catalogName.test(manifest.catalog?.path)) throw new Error('Invalid snapshot catalog path');
  const catalogBytes = await readFile(new URL(manifest.catalog.path, directory));
  const catalog = JSON.parse(catalogBytes);
  if (!catalog.overview || catalog.reader?.version !== 10) return null;

  let readRanking = false;
  const store = createSnapshotStore({
    baseUrl: 'https://snapshot.invalid/',
    fetcher: async url => {
      const name = new URL(url).pathname.slice(1);
      if (name === 'manifest.json') return new Response(manifestText);
      if (name === manifest.catalog.path) return new Response(catalogBytes);
      if (!browseAsset.test(name)) throw new Error(`Unexpected publication index asset: ${name}`);
      if (name.startsWith('ranking-')) readRanking = true;
      return new Response(await readFile(new URL(name, directory)));
    },
  });
  const first = await store.call('papers', { size: 20, sort: 'publication_desc' });
  const rows = first.items.map(card => browseCardFields.map(field => card[field]));
  const encoded = Buffer.from(JSON.stringify(rows));
  const index = { revision: store.getState().revision };
  if (encoded.length <= 32 * 1024 && gzipSync(encoded).length <= 4 * 1024) index.rows = rows;
  // New exports already contain the directory order. Older v10 snapshots
  // need that order in the build as well to skip the full-library ranking.
  if (!readRanking) return index;
  const directions = await store.call('directions');
  const scopes = [
    ...SCOPES.map(({ level, type }) => ({ level, type })),
    ...directions.items.map(({ code }) => ({ direction: code })),
  ];
  const pages = [];
  for (const scope of scopes) {
    const size = scope.level || scope.direction ? 50 : 100;
    const page = await store.call('papers', { ...scope, size, sort: 'publication_desc' });
    pages.push({ ...scope, total: page.total, ids: page.items.map(paper => paper.id) });
  }
  return { ...index, pages };
}
