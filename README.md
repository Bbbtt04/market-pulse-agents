# Market Pulse Agents

盘前个股新闻推送引擎 MVP。当前版本包含 FastAPI 后端、Supabase 用户数据层、React Web 用户端和离线样例源。

## 功能

- Supabase Auth 登录
- 用户自选股添加、搜索、删除
- 按自选股批量生成盘前简报
- 今日简报、运行状态、来源状态看板
- Feishu Webhook 设置表结构与用户端入口
- 离线样例源和公开源 adapter，便于无密钥环境测试

## 本地运行

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
python -m uvicorn market_pulse_agents.main:app --reload
```

## LLM configuration

The production workflow uses an explicitly selected provider. DeepSeek is the default provider in the example configuration:

```bash
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=your-deepseek-api-key
DEEPSEEK_MODEL=deepseek-chat
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

The backend reads the key from the project root `.env`. Do not put it in frontend variables or commit it. OpenAI remains available by setting `LLM_PROVIDER=openai` with `OPENAI_API_KEY` and `OPENAI_MODEL`. A selected provider without its API key produces a configuration error.

## RAG knowledge base

Run `supabase/migrations/202607120001_rag_knowledge_base.sql` first, then `supabase/migrations/202607120002_qwen3_hybrid_rag.sql` in the Supabase SQL Editor. The second migration upgrades the derived vector index to 1024 dimensions, adds trigram lexical retrieval, and preserves all source documents for re-indexing.

Run `supabase/migrations/202607120003_reviewed_collection_batches.sql`, then `supabase/migrations/202607130001_event_curation_metrics.sql`, to enable reviewed crawler ingestion and event-curation metrics. Full-source collection writes every unique raw item into a user-scoped staging batch with status `awaiting_review`; it does not load Qwen or enter RAG until the user approves the whole batch on `#/crawler-debug`. Approval is idempotent, records ingestion counters, and can be retried after a stored failure. The same batch service can later be called by the scheduler with either manual-review or automatic-approval policy.

The default retrieval stack is local `Qwen/Qwen3-Embedding-0.6B` plus `Qwen/Qwen3-Reranker-0.6B`. Install it with `pip install -e .[local-rag]`. Models load lazily on the first ingestion or search, use CUDA automatically when available, and require no LLM API key. Retrieval runs dense pgvector and trigram lexical recall in parallel, combines candidates with reciprocal rank fusion, and reranks the candidate pool before returning the final matches.

On approval, deterministic event curation first merges exact and near-duplicate coverage while preserving source provenance. Quote snapshots, routine title-only announcements, and clearly unrelated market-wide noise remain in the raw staging batch but are not vectorized. Compact news events normally become one vector chunk; material long announcements are split by semantic sections. The RAG knowledge base therefore stores durable, reconstructable event documents and only the chunks needed for retrieval, rather than a vector copy of every crawler row.

When a logged-in user runs the watchlist workflow, each stock query searches the full market event index without a hard stock-code filter, then hybrid dense/lexical retrieval and reranking select relevant context for the LLM. The generated brief stores a `rag_trace_id`. Open `#/knowledge` from the workbench to inspect documents, run retrieval tests, and view trace steps. After changing embedding models, call `POST /api/rag/knowledge-bases/{id}/reindex` to rebuild every derived chunk from the persisted event documents.

The knowledge page calls `/api/debug/rag/status` first. It reports the embedding model, vector dimension, knowledge-base count, and a readable Supabase migration error when the RAG tables are not ready.

For crawler inspection, open `#/crawler-debug` from the workbench. This zero-token page ignores the user watchlist and paginates every market-wide source until the premarket window start or source exhaustion: Eastmoney 7x24, Tonghuashun 7x24, and all-market Cninfo announcements. It shows page counts, completeness, stop reasons, raw counts, headlines, timestamps, summaries, links, metadata, and errors. The result is available at `POST /api/debug/source-collection/all`; the previous watchlist path remains as a compatibility alias, and the original single-stock endpoint remains available at `POST /api/debug/source-collection`.

Each successfully staged collection also writes a full human-review report to `artifacts/collection-reviews/{trading-date}_{trace-id}.md`. The report contains every collected evidence item's full text, URL, timestamps, source status, warning, and raw metadata. It is a local audit artifact only and does not approve or ingest the batch into RAG.

Open `#/playground` for the RAG Playground. It provides an inspectable context tree (knowledge base, document, and chunk), a terminal-style interface for real hybrid searches, and an Agent panel that renders the associated retrieval trace and final context. It uses the existing Supabase RAG data and does not introduce an OpenViking server dependency.

前端开发：

```bash
cd web
npm install
npm run dev
```

构建后由 FastAPI 托管：

```bash
cd web
npm run build
cd ..
python -m uvicorn market_pulse_agents.main:app --reload
```

## Supabase

1. 在 Supabase 项目中启用 Email Auth。邮箱密码和邮箱快捷登录都会走这个 provider。
2. 执行 `supabase/migrations/202607050001_premarket_user_portal.sql`。
3. 配置环境变量：

```bash
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_ANON_KEY=your-supabase-anon-key
VITE_SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_ANON_KEY=your-supabase-anon-key
VITE_API_BASE_URL=http://127.0.0.1:8000
```

后端会转发浏览器传来的 Supabase access token 调用 Data API，表级访问由 RLS 按 `auth.uid()` 隔离。

### 邮箱快捷登录

登录页的 `邮箱快捷登录` 按钮会调用 Supabase `signInWithOtp` 发送 Magic Link。确保 Supabase `Authentication` -> `URL Configuration` 中允许本地回跳地址：`http://127.0.0.1:8001/`。

### GitHub 登录

在 Supabase Dashboard 中打开 `Authentication` -> `Providers` -> `GitHub`：

1. 启用 GitHub provider。
2. 填入 GitHub OAuth App 的 Client ID 和 Client Secret。
3. GitHub OAuth App 的 Authorization callback URL 使用 Supabase 页面给出的 callback URL，通常形如 `https://<project-ref>.supabase.co/auth/v1/callback`。
4. 在 Supabase `Authentication` -> `URL Configuration` 中允许本地回跳地址：`http://127.0.0.1:8001/`。

前端登录页会自动显示 `GitHub 登录` 按钮。

## API

- `GET /health`
- `POST /api/premarket/run`
- `GET /api/market/stocks/search?q=宁德`
- `GET /api/watchlist`
- `POST /api/watchlist`
- `DELETE /api/watchlist/{item_id}`
- `GET /api/premarket/today`
- `POST /api/premarket/run-watchlist`
- `PUT /api/notification-settings`

兼容别名：`/api/crawler/watchlist`、`/api/crawler/today`、`/api/crawler/run`、`/api/crawler/notification-settings`。
