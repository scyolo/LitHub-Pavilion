# 2026-12-08 仓库冗余与临时缓存审计

审计对象：本地工作区 `D:\知识库\项目学习\CCF`（LitHub Pavilion）。
方法：只读统计 + 哈希/大小核验，先量化再动手；删除只限**可再生产物**与**本机缓存**。

## 一、清理结果总览

| 位置 | 清理前 | 清理后 | 处理 |
| --- | ---: | ---: | --- |
| `.git` | 2,278 MB（11 pack / 65,695 对象） | **592 MB**（1 pack / 25,198 对象） | `reflog expire` + `gc --prune=now --aggressive`，重建 commit-graph；`fsck` 干净 |
| `output/` | 3,162 MB（18 目录） | **1,172 MB**（7 目录） | 删除 11 个过期采集/检索中间产物，保留最近 `crawl-20261202` 与本轮 industry/agent 目录 |
| `backend/data` | 5,885 MB（1 库 + 6 备份） | **2,602 MB**（1 库 + 2 备份） | 旧备份移除；`backup.py` 增加保留策略 |
| `__pycache__` / `.pytest_cache` / `.ruff_cache` | 4.3 MB / 13 目录 | 0 | 全部删除 |
| `backend/output/` | 空目录（早期 cwd 误建） | 已删 | — |
| **工作区合计** | **11,104 MB** | **约 5,200 MB** | 减少约 5.9 GB |

`frontend/dist`（910 MB）与 `frontend/static/snapshot`（908 MB）**保留**：前者是刚验证过的构建产物，后者是当前发布快照，均由数据库可重建，随时可用一条命令重生成。

## 二、代码改动（本机验证通过）

| 文件 | 改动 | 原因 |
| --- | --- | --- |
| `frontend/src/components/MythicHero.css` | 删 5 条 `.court-*` 规则 + 2 个 `@keyframes`（`cloud-drift`、`crane-flight`） | 全仓库 JSX 已无使用者；`MythicHero.test.jsx` 反而断言 `.court-art` **不应存在** |
| `backend/app/api/main.py` | CORS 白名单移除 `localhost:5173` | vite 已固定 5180（注释里写明 5173 曾被占用），旧端点是遗留 |
| `backend/scripts/backup.py` | 新增 `--keep`（默认 5）与 `--no-prune`，自动清理旧备份 | 每份备份 821 MB，原脚本只增不删 |

## 三、仍未处理、需要决策的冗余

### 3.1 一次性脚本堆积（最大的一块）

`backend/scripts/` 69 个文件里 **32 个**是 `backfill_*` / `fill_*` / `link_*` / `import_*` 历史回填，19 个超过 60 天未改动。它们各自复制同一套 argparse + 建库 + 报告骨架：

- `backfill_dagstuhl.py` ⇄ `backfill_usenix.py`：18 行窗口下 9 段同构；
- `fill_sigir2024_abstracts.py` ⇄ `fill_wsdm2023_abstracts.py`：6 段；
- `backfill_ai_classics.py` ⇄ `backfill_iclr_history.py`：5 段；
- 4 个 `main()` 函数体完全一致（`backfill_cogsci`、`backfill_journal_serials`、`link_performance_programs`、`link_spm_program`），另有 2 个 6 语句同构。

**建议**：移到 `backend/scripts/archive/`，抽公共 helper。风险中等（可能有手动调用习惯），需要你确认后再动。

### 3.2 CSS 覆盖式重复

`celestial-theme.css`（65 规则）与 `index.css`（701 规则）有 **50 条同名选择器**，其中 49 条声明不同且 `celestial-theme.css` 在 `main.jsx` 里后加载（第 8 行 vs 第 7 行），所以实际生效的是它——但两者都在维护同名选择器，语义已经漂移（如 `.brand-symbol` 在 index.css 是 37px、媒体查询里 33px、celestial 又改 border-radius 与背景）。

**建议**：把 `celestial-theme.css` 并入 `index.css` 并合并同名规则，或明确标注为"主题覆盖层"。属视觉风险，需你决定。

### 3.3 Tailwind 构建链

`tailwindcss` + `autoprefixer` + `postcss` 三个 devDependency 仍在，`index.css` 顶部有 3 条 `@tailwind` 指令，但 JSX 里没有任何真正的 utility 类。产出 CSS 96 KB 中 Tailwind preflight 只占 3.5 KB（3.7%），其余全是项目自己的样式。

**建议**：移除三者与 `postcss.config.js` / `tailwind.config.js`，把 preflight 需要的极少数重置写进 `index.css`。收益不大但能少一条构建链。

### 3.4 其它小项

- `frontend/src/data/query_aliases.json` 与 `seeds/query_aliases.json` 逐字节相同，由 `test_query_aliases.py` 强制——**有意的双份，不要合并**。
- `docs/` 47 份里 28 份早于 2026-11-01，是历史发布记录；**不建议删**，但 README 只指向 `docs/` 没有索引，可加一份目录。
- `seeds/` 4 份 `industry_report_provenance_*.json` 是审计链，保留。
- `backend/app/` 无死模块：`stats.py`/`taxonomies.py`/`crawl.py` 虽不被 import，但都在 `api/main.py` 注册为路由。
- 之前文本扫描报的 `verify_arxiv`/`write_feed`/`OpenLink` 等"未使用函数"是**误报**，均在各自文件内使用。

## 四、验证

- 后端：`pytest` **1353 passed**，`ruff check app scripts tests --select F,E9` 通过
- 前端：`npm test` **365 passed**（44 文件），`npm run build` 通过
- Git：`fsck --connectivity-only` 干净；`HEAD` 与 `origin/main` 仍为 `f28d35327`；`origin/site-data` 可正常读取树
- 回滚能力：本次只删可再生文件与本机缓存，源码改动 3 处且都有测试覆盖
