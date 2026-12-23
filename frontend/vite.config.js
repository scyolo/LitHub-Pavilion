import { defineConfig, loadEnv } from "vite";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { buildPublicationOrder } from "./build-publication-order.js";

// 仅开发服务器代理本地 API；公开静态构建没有 API 代理。
const base = process.env.VITE_BASE_PATH || "/";
if (!base.startsWith("/") || !base.endsWith("/") || base.includes("\\") || base.includes(":")) {
  throw new Error("VITE_BASE_PATH must be a URL path such as /LitHub-Pavilion/, not a filesystem path");
}

function startSnapshotClient(mode) {
  const dataMode = loadEnv(mode, fileURLToPath(new URL('.', import.meta.url)), 'VITE_DATA_MODE').VITE_DATA_MODE;
  if (dataMode && dataMode !== 'snapshot') return false;
  return {
    name: 'start-snapshot-client',
    apply: 'build',
    buildStart() {
      this.emitFile({ type: 'chunk', id: fileURLToPath(new URL('./src/api.js', import.meta.url)), name: 'snapshot-client' });
    },
    transformIndexHtml: {
      order: 'post',
      handler(_, { bundle }) {
        const entry = Object.values(bundle).find(chunk => chunk.type === 'chunk' && chunk.name === 'snapshot-client');
        const worker = Object.values(bundle).find(chunk => chunk.type === 'asset' && /snapshot-worker-.*\.js$/.test(chunk.fileName));
        return [
          { tag: 'script', attrs: { type: 'module', async: true, crossorigin: true, src: base + entry.fileName }, inject: 'head-prepend' },
          ...(worker ? [{ tag: 'link', attrs: { rel: 'modulepreload', crossorigin: true, href: base + worker.fileName }, inject: 'head-prepend' }] : []),
        ];
      },
    },
  };
}

export default defineConfig(async ({ mode }) => ({
  plugins: [react(), startSnapshotClient(mode)],
  base,
  publicDir: "static",
  define: { __SNAPSHOT_PUBLICATION_ORDER__: JSON.stringify(await buildPublicationOrder(new URL("./static/snapshot/", import.meta.url))) },
  server: {
    // 5180：避开本机其他项目占用的 5173（曾导致打开到空壳应用）；strictPort 防止静默换端口；
    // 显式绑 IPv4，避免 Node 默认绑 ::1 造成 IPv4 侧无法访问
    host: "127.0.0.1",
    port: 5180,
    strictPort: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
}));
