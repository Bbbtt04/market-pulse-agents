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

Run the migration `supabase/migrations/202607120001_rag_knowledge_base.sql` in the Supabase SQL Editor. It enables pgvector, creates knowledge bases/documents/chunks/trace tables, and exposes the `match_rag_chunks` RPC with RLS.

The default `local_hash` embedding provider is deterministic and requires no second API key, which keeps local development runnable. For a learned embedding model, set `EMBEDDING_PROVIDER=openai` plus an OpenAI-compatible `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, and matching `EMBEDDING_DIMENSIONS`. The vector dimension must match the migration's `vector(384)` column; changing models requires a new migration and re-indexing.

After a logged-in user runs the watchlist workflow, the app writes collected evidence into the user's RAG knowledge base, creates chunks and vectors, retrieves matching chunks before the LLM node, and stores a `rag_trace_id` on the brief. Open `#/knowledge` from the workbench to inspect documents, run retrieval tests, and view trace steps.

The knowledge page calls `/api/debug/rag/status` first. It reports the embedding model, vector dimension, knowledge-base count, and a readable Supabase migration error when the RAG tables are not ready.

For crawler inspection, open `#/crawler-debug` from the workbench. It runs source collection for one stock without calling the LLM and shows each source's raw count, matched count, filtered count, filter strategy, returned headlines, timestamps, summaries, links, metadata, and errors. The same result is available at `POST /api/debug/source-collection`.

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
