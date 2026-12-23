import { throwIfAborted, waitFor } from "./shared-tasks.js";
import { createSnapshotEngine, readerError } from "./snapshot-engine.js";
import { createOverview } from "./snapshot-overview.js";
import { createLazyReader } from "./snapshot-reader.js";
import {unpackDescriptor} from './compact-index.js';

const MAX_FILE_BYTES = 8 * 1024 * 1024;
const MAX_TOTAL_BYTES = 800 * 1024 * 1024;
const invalid = () => readerError("静态快照不完整或校验失败，请稍后重新检查更新", 503, "INVALID_SNAPSHOT");
const canonical = (value) => value && typeof value === "object" ? Array.isArray(value) ? value.map(canonical) : Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])])) : value;
const serialize = (value) => JSON.stringify(canonical(value));

async function validateManifest(manifest) {
  if (!manifest || Object.keys(manifest).sort().join() !== ["schema_version", "revision", "generated_at", "paper_count", "catalog", "chunks"].sort().join() || manifest.schema_version !== 1 || !/^[0-9a-f]{64}$/.test(manifest.revision) || !Number.isFinite(Date.parse(manifest.generated_at)) || !Number.isSafeInteger(manifest.paper_count) || manifest.paper_count < 0 || !Array.isArray(manifest.chunks) || manifest.chunks.length > 4096) throw invalid();
  for (const [entry, prefix] of [[manifest.catalog, "catalog"], ...manifest.chunks.map((chunk) => [chunk, "papers"])]) {
    const expectedPath = prefix === "papers" && entry?.path?.endsWith(".json.gz")
      ? `papers-${entry.sha256}.json.gz` : `${prefix}-${entry?.sha256}.json`;
    if (!entry || !/^[0-9a-f]{64}$/.test(entry.sha256) || entry.path !== expectedPath || Object.keys(entry).length !== (prefix === "papers" ? 3 : 2)) throw invalid();
    if (prefix === "papers" && (!Number.isSafeInteger(entry.count) || entry.count < 1)) throw invalid();
  }
  if (manifest.chunks.reduce((sum, chunk) => sum + chunk.count, 0) !== manifest.paper_count) throw invalid();
  const { schema_version, paper_count, catalog, chunks } = manifest;
  await verifyDigest(new TextEncoder().encode(serialize({ schema_version, paper_count, catalog, chunks })), manifest.revision);
}

async function verifyDigest(bytes, expected) {
  if (!globalThis.crypto?.subtle) throw readerError("浏览器需要 HTTPS 或本机安全地址才能校验快照", 503, "SECURE_CONTEXT_REQUIRED");
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const actual = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== expected) throw invalid();
}

async function readLimitedBytes(body, maxBytes, onProgress) {
  const reader = body.getReader();
  const chunks = []; let size = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) { await reader.cancel(); throw invalid(); }
      chunks.push(value);
      if (value.byteLength) onProgress?.({ bytes: size });
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  return bytes;
}

export function createSnapshotStore({ baseUrl, fetcher = globalThis.fetch.bind(globalThis), onState = () => {}, overviewCache = null, preferBootstrap = false }) {
  const base = new URL(baseUrl);
  let active = null, pending = null, wantFull = false, initializing = null;
  // Shared manifest/catalog reads outlive one reader; only their current
  // waiters receive transfer progress and extend their own idle deadlines.
  const waitingReaders = new Set();
  let state = { status: "idle", revision: null, generation: 0, verification: null, generated_at: null, paper_count: null, loaded: 0, total: 0, error: null };
  function update(values) { state = { ...state, ...values }; onState(state); }
  async function preloadedReader(manifest,catalog,text) {
    if(text===undefined)return null;
    if(typeof text!=='string'||![10,12].includes(catalog.reader?.version))throw invalid();
    const pointer=catalog.reader.index;
    if(catalog.reader.paper_count!==manifest.paper_count||!pointer||pointer.count!==manifest.paper_count
      ||!/^[0-9a-f]{64}$/.test(pointer.sha256)||pointer.path!==`reader-${pointer.sha256}.json.gz`)throw invalid();
    const bytes=new TextEncoder().encode(text);if(bytes.byteLength>MAX_FILE_BYTES)throw invalid();
    await verifyDigest(bytes,catalog.reader.index.sha256);
    let descriptor;try{descriptor=unpackDescriptor(JSON.parse(text));}catch{throw invalid();}
    if(descriptor.version!==catalog.reader.version-1||descriptor.paper_count!==manifest.paper_count)throw invalid();
    return createLazyReader({manifest,catalog:{...catalog,reader:descriptor},download,
      onProgress:progress=>{if(active?.manifest.revision===manifest.revision)update(progress);}});
  }
  function waitingProgress(value) {
    for (const reader of waitingReaders) if (!reader.signal?.aborted) reader.onProgress(value);
  }
  async function waitForOperation(operation, signal, onProgress) {
    throwIfAborted(signal);
    const reader = onProgress ? { signal, onProgress } : null;
    const remove = () => waitingReaders.delete(reader);
    if (reader) {
      waitingReaders.add(reader);
      signal?.addEventListener("abort", remove, { once: true });
    }
    try { return await waitFor(operation(), signal); }
    finally {
      remove();
      signal?.removeEventListener("abort", remove);
    }
  }
  async function download(path, digest, cache, maxBytes = MAX_FILE_BYTES, batchSignal, onProgress) {
    const controller = new AbortController();
    const abort = () => controller.abort();
    batchSignal?.addEventListener("abort", abort, { once: true });
    if (batchSignal?.aborted) abort();
    const timeout = setTimeout(abort, 45000);
    try {
      const response = await fetcher(new URL(path, base).href, { cache, mode: "same-origin", credentials: "omit", redirect: "error", signal: controller.signal });
      if (!response.ok) throw Object.assign(readerError(path === "manifest.json" && response.status === 404 ? "尚未发布论文快照。请在本地导出数据并完成首次发布。" : "快照文件暂时不可用，请稍后重试", 503, "SNAPSHOT_UNAVAILABLE"), { httpStatus: response.status });
      let bytes = response.body?.getReader
        ? await readLimitedBytes(response.body, maxBytes, onProgress)
        : new TextEncoder().encode(await response.text());
      // Fetch may already have decoded HTTP Content-Encoding. Inspect the
      // remaining bytes, not the URL/header, to also handle a compressed .gz
      // file inside an extra transport-compression layer. Bound both forms.
      if (path.endsWith(".json.gz") && bytes[0] === 0x1f && bytes[1] === 0x8b) {
        bytes = await readLimitedBytes(new Response(bytes).body.pipeThrough(new DecompressionStream("gzip")), maxBytes);
      }
      if (bytes.byteLength > maxBytes) throw invalid();
      throwIfAborted(controller.signal);
      if (digest) await verifyDigest(bytes, digest);
      onProgress?.({ bytes: bytes.byteLength });
      const text = new TextDecoder().decode(bytes);
      let data;
      try { data = JSON.parse(text); } catch { throw invalid(); }
      return { data, size: bytes.byteLength, text };
    } catch (error) {
      if (controller.signal.aborted && !batchSignal?.aborted) throw readerError("单个快照文件读取超时，请重试", 504, "SNAPSHOT_TIMEOUT");
      throw error;
    } finally {
      clearTimeout(timeout);
      batchSignal?.removeEventListener("abort", abort);
    }
  }
  async function complete(candidate) {
    if (candidate.engine) return candidate;
    const { manifest, catalog } = candidate;
    update({ status: active ? "updating" : "loading", total: manifest.chunks.length + 1, loaded: 1 });
    let totalBytes = candidate.bytes, cursor = 0, loaded = 1, failure;
    const groups = new Array(manifest.chunks.length);
    const batch = new AbortController();
    await Promise.all(Array.from({ length: Math.min(4, manifest.chunks.length) }, async () => {
      try {
        while (!batch.signal.aborted && cursor < manifest.chunks.length) {
          const index = cursor++, entry = manifest.chunks[index];
          const result = await download(entry.path, entry.sha256, "default", MAX_FILE_BYTES, batch.signal);
          totalBytes += result.size;
          if (totalBytes > MAX_TOTAL_BYTES || !Array.isArray(result.data) || result.data.length !== entry.count) throw invalid();
          groups[index] = result.data;
          if (!batch.signal.aborted) update({ loaded: ++loaded });
        }
      } catch (error) { failure ||= error; batch.abort(); }
    }));
    if (failure) throw failure;
    const engine = createSnapshotEngine({ manifest, catalog, papers: groups.flat() });
    if (candidate.overview) {
      for (const scope of catalog.overview.scopes) {
        const { generated_at, last_crawl, ...dashboard } = engine.dashboard({ level: scope.level, type: scope.type });
        const { generated_at: time, last_crawl: crawl, ...expected } = candidate.overview.dashboard({ level: scope.level, type: scope.type });
        const latest = engine.latest({ level: scope.level, type: scope.type }).items;
        // Overview versions 1–3 were published before title_zh existed. Keep
        // those catalogs verifiable while v4+ compares localized titles too.
        const comparable = catalog.overview.version >= 4 ? latest : latest.map(({ title_zh, ...card }) => card);
        if (serialize(dashboard) !== serialize(expected) || serialize(comparable) !== serialize(scope.latest)) throw invalid();
      }
    }
    return { ...candidate, engine };
  }
  function commit(candidate, fromCache = false) {
    const generation = state.generation + Number(Boolean(active && active.manifest.revision !== candidate.manifest.revision));
    active = candidate;
    update({ status: "ready", revision: candidate.manifest.revision, generation, verification: candidate.engine ? "full" : "catalog", from_cache: fromCache, generated_at: candidate.manifest.generated_at, paper_count: candidate.manifest.paper_count, error: null });
  }
  function run(operation) {
    if (!pending) pending = operation().catch((error) => {
      update({ status: active ? "ready" : "error", error: error.name === "AbortError" ? "下载快照超时，请重试。" : error.message || "无法读取快照" });
      throw error;
    }).finally(() => { pending = null; });
    return pending;
  }
  function refresh() {
    return run(async () => {
      update({ status: active ? "updating" : "loading", error: null, loaded: 0, total: 1 });
      let manifest, cachedCatalog,readerText;
      if (preferBootstrap && !active) {
        try {
          const {data} = await download('bootstrap.json.gz', null, 'no-cache', MAX_FILE_BYTES, undefined, waitingProgress);
          if (!data || !['catalog_text,manifest','catalog_text,manifest,reader_text'].includes(Object.keys(data).sort().join()) || typeof data.catalog_text !== 'string') throw invalid();
          manifest = data.manifest;
          const bytes = new TextEncoder().encode(data.catalog_text);
          if (bytes.byteLength > MAX_FILE_BYTES) throw invalid();
          await validateManifest(manifest);
          await verifyDigest(bytes, manifest.catalog.sha256);
          cachedCatalog = {data: JSON.parse(data.catalog_text), size: bytes.byteLength, text: data.catalog_text};
          readerText=data.reader_text;
        } catch (error) {
          if (error.httpStatus !== 404) throw error;
        }
      }
      if (!manifest) ({data: manifest} = await download("manifest.json", null, "no-cache", 1024 * 1024, undefined, waitingProgress));
      await validateManifest(manifest);
      if (active?.manifest.revision === manifest.revision) { update({ status: "ready", from_cache: false }); return false; }
      const { data: catalog, size, text: catalogText } = cachedCatalog || await download(manifest.catalog.path, manifest.catalog.sha256, "default", undefined, undefined, waitingProgress);
      let candidate = { manifest, catalog, bytes: size, overview: createOverview({ manifest, catalog }), engine: null };
      candidate.reader = await preloadedReader(manifest,catalog,readerText) || createLazyReader({ manifest, catalog, download, onProgress: (progress) => { if (active?.manifest.revision === manifest.revision) update(progress); } });
      if (!candidate.overview || wantFull || active?.engine) candidate = await complete(candidate);
      commit(candidate);
      if (candidate.overview) Promise.resolve(overviewCache?.write?.({ manifest, catalog_text: catalogText,...(readerText===undefined?{}:{reader_text:readerText}) })).catch(() => {});
      return true;
    });
  }
  async function ensureActive() {
    if (active) return;
    if (!initializing) initializing = (async () => {
      if (overviewCache) {
        try {
          const saved = await overviewCache.read();
          if (saved) {
            await validateManifest(saved.manifest);
            // Preserve the producer's bytes. JSON.stringify reorders integer-like
            // search bucket keys and changes some numeric literals, breaking hashes.
            if (typeof saved.catalog_text !== "string") throw invalid();
            const bytes = new TextEncoder().encode(saved.catalog_text);
            if (bytes.byteLength > MAX_FILE_BYTES) throw invalid();
            await verifyDigest(bytes, saved.manifest.catalog.sha256);
            const restored = { manifest: saved.manifest, catalog: JSON.parse(saved.catalog_text) };
            const candidate = { ...restored, bytes: bytes.byteLength, overview: createOverview(restored), engine: null };
            if (!candidate.overview) throw invalid();
            candidate.reader = await preloadedReader(saved.manifest,restored.catalog,saved.reader_text) || createLazyReader({ ...restored, download, onProgress: progress => {
              if (active?.manifest.revision === saved.manifest.revision) update(progress);
            } });
            if (!active) commit(candidate, true);
            // A repeat visit does not wait for network revalidation.
            refresh().catch(() => {});
            return;
          }
        } catch {
          Promise.resolve(overviewCache.clear?.()).catch(() => {});
        }
      }
      if (!active) await refresh();
    })().finally(() => { initializing = null; });
    await initializing;
  }
  async function load() {
    wantFull = true;
    if (!active) await ensureActive();
    if (!active.engine) {
      if (pending) await pending;
      if (!active.engine) await run(async () => { commit(await complete(active)); });
    }
    return active.manifest;
  }
  async function call(method, params, signal, onProgress) {
    if (signal?.aborted) throw new DOMException("Request aborted", "AbortError");
    const lightweight = ["dashboard", "latest", "directions", "venues", "venueTopics", "stats", "crawlLogs", "crawlStatus"].includes(method);
    if (!active) await waitForOperation(ensureActive, signal, onProgress);
    throwIfAborted(signal);
    if (method === "warmSearch") {
      if (active.reader?.warmSearch) await active.reader.warmSearch({ signal, onProgress });
      return true;
    }
    if (active.reader && ["papers", "paper", "search"].includes(method)) {
      const candidate = active;
      try {
        const result = await candidate.reader.call(method, params, { signal, onProgress });
        throwIfAborted(signal);
        return result;
      } catch (error) {
        throwIfAborted(signal);
        // A returning tab may hold a verified catalog whose immutable shards
        // were removed by a deployment. Recheck once, never treat 404 as no hits.
        if (error.httpStatus !== 404) throw error;
        await waitForOperation(refresh, signal, onProgress);
        if (active.manifest.revision === candidate.manifest.revision || !active.reader) throw error;
        return active.reader.call(method, params, { signal, onProgress });
      }
    }
    if (method === "venueTopics" && !active.overview?.supports(method, params)) return { items: {} };
    if (!lightweight) wantFull = true;
    if (!(active.overview?.supports(method, params)) && !active.engine) await load();
    if (signal?.aborted) throw new DOMException("Request aborted", "AbortError");
    const engine = active.overview?.supports(method, params) ? active.overview : active.engine;
    if (typeof engine?.[method] !== "function") throw readerError("不支持的只读操作", 405);
    return engine[method](params);
  }
  return { load, refresh, call, getState: () => state };
}
