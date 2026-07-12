# 盘前简报 Agent 项目架构

本文档梳理当前 `market-pulse-agents` 项目的实现架构。项目定位是：为用户自选股在开盘前生成事实型盘前消息简报，整理公开信息，不提供投资建议。

## 1. 系统目标

当前系统围绕一个核心工作流运行：

1. 用户通过 Web 端登录。
2. 用户维护自选股列表。
3. 系统在指定交易日窗口内采集公开信息。
4. LangGraph 工作流对证据进行整理、摘要和合规检查。
5. 结果写入 Supabase，前端展示简报。

简报内容只做公开信息整理，必须保留来源和证据，不输出买入、卖出、目标价、仓位或其他投资建议。

## 2. 总体架构

```mermaid
flowchart LR
  User["用户浏览器"] --> Web["React Web App"]
  Web --> Auth["Supabase Auth"]
  Web --> API["FastAPI API"]
  API --> Portal["UserPortalService"]
  Portal --> Repo["SupabaseUserRepository"]
  Repo --> DB["Supabase Postgres + RLS"]
  Portal --> Workflow["LangGraphPremarketWorkflow"]
  Workflow --> Tools["公开数据源工具"]
  Workflow --> RAG["Supabase pgvector RAG"]
  RAG --> LLM["DeepSeek/OpenAI LLM"]
  Tools --> Tencent["腾讯行情"]
  Tools --> Cninfo["巨潮公告"]
  Tools --> Eastmoney["东方财富新闻/快讯"]
  Tools --> Ths["同花顺 7x24"]
  Tools --> Sina["新浪股票搜索"]
```

主要边界：

- `web/`：React + Vite 用户端。
- `market_pulse_agents/main.py`：FastAPI 应用入口，同时挂载 `web/dist` 静态文件。
- `market_pulse_agents/api/routes.py`：HTTP API 路由层。
- `market_pulse_agents/services/user_portal.py`：用户端业务服务，连接自选股、运行记录和盘前工作流。
- `market_pulse_agents/workflows/langgraph_premarket.py`：LangGraph 盘前简报主工作流。
- `market_pulse_agents/repositories/supabase.py`：Supabase REST 仓库。
- `market_pulse_agents/tools/`：行情、公告、新闻、搜索等外部数据工具。

## 3. 运行入口

### FastAPI 入口

文件：`market_pulse_agents/main.py`

`create_app()` 做三件事：

1. 从 `.env` 或系统环境变量读取配置。
2. 调用 `create_default_workflow(use_live_sources=...)` 创建盘前工作流。
3. 注册 API 路由并挂载前端构建产物。

当前 CORS 允许本地开发端口：

```text
http://localhost:<port>
http://127.0.0.1:<port>
```

### 默认工作流工厂

文件：`market_pulse_agents/workflows/premarket_workflow.py`

`create_default_workflow()` 当前返回的是 `LangGraphPremarketWorkflow`。文件中仍保留旧的 `PremarketWorkflow` 类，但默认运行路径已经切到 LangGraph。

实时数据源由 `USE_LIVE_SOURCES` 控制：

- `false`：使用 `SampleStableNewsTool`，适合测试和离线 smoke test。
- `true`：使用腾讯行情、东方财富、巨潮公告等真实公开数据源。

LLM 由 `LLM_PROVIDER` 和对应 API key 控制：

- `LLM_PROVIDER=deepseek`：使用 DeepSeek OpenAI-compatible API。
- `LLM_PROVIDER=openai`：使用 OpenAI 或其他兼容接口。
- provider 或 API key 缺失时直接报配置错误，不会使用规则分析。

## 4. LangGraph 盘前简报工作流

文件：`market_pulse_agents/workflows/langgraph_premarket.py`

当前图结构：

```mermaid
flowchart TD
  START([START]) --> A["prepare_context"]
  A --> B["collect_sources"]
  B --> C["persist_documents"]
  C --> D["retrieve_context"]
  D --> E["summarize_with_llm"]
  E --> F["compliance_check"]
  F --> G["write_brief"]
  G --> END([END])
```

### 节点职责

| 节点 | 职责 |
| --- | --- |
| `prepare_context` | 计算盘前窗口，构建 `StockContext` 和 `ToolRunContext`。 |
| `collect_sources` | 调用公开数据源工具，收集 `EvidenceDraft`，写入内存证据仓库并去重。宽源新闻会先根据股票代码、名称、别名、行业和概念标签做相关性打分，命中后才进入证据池。 |
| `persist_documents` | 将 Evidence 去重后写入用户 RAG 知识库，切块并生成向量；记录入库状态。 |
| `retrieve_context` | 根据股票上下文调用 `match_rag_chunks` RPC 检索相似分块，把结果合并回 LLM 证据上下文。 |
| `summarize_with_llm` | 调用配置好的 DeepSeek/OpenAI LLM 生成事实摘要和结构化 `NewsAnalysis`。 |
| `compliance_check` | 清理投资建议相关表述，例如“建议买入”“目标价”等。 |
| `write_brief` | 组装最终 `PushMessage`，包含 Markdown、来源列表、窗口时间和 `rag_trace_id`。 |

### 状态对象

LangGraph 状态为 `PremarketGraphState`，核心字段包括：

- `stock_code`
- `trading_date`
- `stock_context`
- `window`
- `tool_ctx`
- `evidence`
- `warnings`
- `llm_output`
- `sanitized_markdown`
- `brief`

### LLM 输出

`PremarketLLMOutput` 包含：

- `title`
- `analysis: NewsAnalysis`
- `factual_markdown`

OpenAI 适配器使用 `ChatOpenAI(...).with_structured_output(PremarketLLMOutput)`，要求模型返回结构化结果。

## 5. 数据采集工具

所有采集工具实现 `SourceTool` 协议：

```python
async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]
```

当前工具：

| 工具 | 文件 | 用途 |
| --- | --- | --- |
| `TencentQuoteTool` | `tools/finance_news/tencent.py` | 腾讯行情快照，提供价格、涨跌幅、PE/PB、市值等。 |
| `CninfoAnnouncementTool` | `tools/finance_news/cninfo.py` | 巨潮公告检索；从 `adjunctUrl` 生成 PDF 下载地址，并按重要性限量抓取公告全文。 |
| `EastmoneyStockNewsTool` | `tools/finance_news/eastmoney.py` | 东方财富个股新闻搜索。 |
| `EastmoneyGlobalNewsTool` | `tools/finance_news/eastmoney.py` | 东方财富 7x24 快讯，按股票标识、行业和概念标签过滤。 |
| `ThsRealtimeNewsTool` | `tools/finance_news/ths.py` | 同花顺 7x24 全市场快讯，按股票标识、行业和概念标签过滤。 |
| `context_relevance_score` | `tools/finance_news/relevance.py` | 宽源新闻相关性打分：代码/名称直接命中分数最高，行业/概念命中作为候选。 |
| `SinaStockSuggestionProvider` | `tools/market_data/sina.py` | 股票名称/代码搜索，用于前端添加自选股。 |
| `SampleStableNewsTool` | `tools/finance_news/sample.py` | 离线样例源，用于测试。 |

采集结果会转换为 `EvidenceDraft`，再由 `InMemoryEvidenceRepository` 去重并生成稳定的 `Evidence.id`。

巨潮公告全文解析当前由 `CninfoAnnouncementTool` 内部完成：先拉取公告列表，再根据标题相关性挑选前几条带 PDF 的公告下载正文。PDF 文本会写入对应 `EvidenceDraft.text` 和 `raw_meta.full_text`，供后续 LLM 或规则兜底摘要使用。单只股票默认最多解析 5 份公告、每份前 3 页、最多 2400 字，避免盘前批量任务被 PDF 下载拖慢。

## 6. 后端 API

文件：`market_pulse_agents/api/routes.py`

主要接口：

| 方法 | 路径 | 说明 | 鉴权 |
| --- | --- | --- | --- |
| `GET` | `/health`, `/api/health` | 健康检查 | 否 |
| `POST` | `/api/premarket/run` | 手动运行单只股票盘前简报 | 否 |
| `GET` | `/api/market/stocks/search` | 股票搜索 | 否 |
| `GET` | `/api/watchlist` | 获取自选股 | Bearer JWT |
| `POST` | `/api/watchlist` | 添加自选股 | Bearer JWT |
| `DELETE` | `/api/watchlist/{item_id}` | 删除自选股 | Bearer JWT |
| `GET` | `/api/premarket/today` | 获取某日运行结果和简报 | Bearer JWT |
| `POST` | `/api/premarket/run-watchlist` | 对当前用户自选股运行盘前任务 | Bearer JWT |
| `PUT` | `/api/notification-settings` | 保存通知设置 | Bearer JWT |

`/api/crawler/*` 路径是兼容别名，映射到相同业务能力。

## 7. 用户端服务层

文件：`market_pulse_agents/services/user_portal.py`

`SupabaseUserPortalService` 是用户端核心业务服务：

- 读取和维护自选股。
- 根据自选股构造 `StockContext`，把股票名称、别名、题材带入工作流。
- 创建 `premarket_runs` 运行记录。
- 对每只自选股调用 LangGraph 工作流。
- 写入 `premarket_briefs`。
- 记录各来源抓取状态到 `premarket_source_statuses`。
- 保存通知配置。

当前 `send_notifications` 字段已存在于请求模型，但实际飞书/邮件推送发送器尚未接线。

## 8. Supabase 数据层

迁移文件：

- `supabase/migrations/202607050001_premarket_user_portal.sql`
- `supabase/migrations/202607120001_rag_knowledge_base.sql`

当前表：

| 表 | 用途 |
| --- | --- |
| `premarket_watchlist` | 用户自选股。 |
| `premarket_runs` | 每次盘前任务运行记录。 |
| `premarket_briefs` | 每只股票生成的简报。 |
| `premarket_source_statuses` | 每个数据源的抓取数量和状态。 |
| `premarket_notification_settings` | 用户通知配置，例如飞书 webhook。 |
| `rag_knowledge_bases` | 用户拥有的 RAG 知识库定义和向量模型信息。 |
| `rag_documents` | 公告、新闻、行情等原始文档及 checksum。 |
| `rag_chunks` | 文档切片、metadata 和 `vector(384)` embedding。 |
| `rag_ingestion_runs` | 文档入库、切块和向量化的运行轨迹。 |
| `rag_retrieval_runs` | 每次相似度检索的 query、命中数量和 chunk ID。 |

所有表均启用 RLS，并通过 `auth.uid() = user_id` 限制用户只能访问自己的数据。RAG 检索通过 `match_rag_chunks` RPC 执行，函数内部继续使用当前用户身份过滤。

`premarket_watchlist` 有部分唯一索引：

```sql
create unique index premarket_watchlist_user_symbol_enabled_idx
on public.premarket_watchlist (user_id, symbol)
where enabled;
```

后端对重复添加自选股做了兼容：如果 Supabase 返回该唯一索引冲突，则返回已有启用记录。

## 9. 前端架构

目录：`web/`

技术栈：

- React
- Vite
- Supabase JS
- lucide-react

关键文件：

| 文件 | 职责 |
| --- | --- |
| `web/src/main.jsx` | 登录、自选股、运行任务、简报详情、通知设置和 RAG 知识库调试页面。 |
| `web/src/api.js` | FastAPI 请求封装，统一错误处理和 Bearer Token。 |
| `web/src/supabaseClient.js` | Supabase 前端客户端初始化。 |
| `web/src/styles.css` | 页面样式。 |

前端认证走 Supabase Auth：

- 邮箱密码登录。
- 邮箱 magic link。
- GitHub OAuth 按 Supabase provider 配置状态启用。

前端添加自选股时只需要一个搜索框。搜索接口支持股票名称、代码、别名和远程新浪建议。

## 10. 配置项

后端配置由 `Settings.from_env()` 读取，优先读取系统环境变量，其次读取项目根目录 `.env`。

关键配置：

| 配置 | 说明 |
| --- | --- |
| `APP_NAME` | FastAPI 应用名称。 |
| `TIMEZONE` | 默认 `Asia/Shanghai`。 |
| `USE_LIVE_SOURCES` | 是否启用真实公开数据源。 |
| `SUPABASE_URL` | Supabase 项目 URL。 |
| `SUPABASE_ANON_KEY` / `SUPABASE_PUBLISHABLE_KEY` | 后端访问 Supabase REST 使用的公开 key。 |
| `LLM_PROVIDER` | `deepseek` 或 `openai`，用于选择 LLM provider。 |
| `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` | 对应 LLM provider 的后端 key，缺失时直接报配置错误。 |
| `DEEPSEEK_MODEL` / `OPENAI_MODEL` | 对应 provider 的模型名称。 |
| `EMBEDDING_PROVIDER` | 默认 `local_hash`；也支持 OpenAI-compatible embedding provider。 |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | 向量模型和维度，必须与 RAG migration 的 `vector(384)` 一致。 |
| `RAG_TOP_K` / `RAG_SIMILARITY_THRESHOLD` | RAG 检索数量和相似度阈值。 |
| `OPENAI_MODEL` | 默认 `gpt-4.1-mini`。 |
| `EM_MIN_INTERVAL` | 东方财富请求限流间隔。 |
| `CNINFO_FULLTEXT_LIMIT` | 单只股票最多解析多少份巨潮公告 PDF，默认 `5`；设为 `0` 可关闭全文抓取。 |
| `CNINFO_PDF_MAX_PAGES` | 每份巨潮公告最多解析 PDF 前多少页，默认 `3`。 |
| `CNINFO_PDF_TEXT_LIMIT` | 每份巨潮公告最多保留多少字符正文，默认 `2400`。 |
| `THS_REALTIME_PAGES` | 同花顺 7x24 每次抓取页数，默认 `3`，约 60 条全市场快讯。 |
| `VITE_SUPABASE_URL` | 前端 Supabase URL。 |
| `VITE_SUPABASE_ANON_KEY` / `VITE_SUPABASE_PUBLISHABLE_KEY` | 前端 Supabase key。 |
| `VITE_API_BASE_URL` | 前端请求 FastAPI 的 base URL。 |

## 11. 盘前窗口

文件：`market_pulse_agents/jobs/calendar.py`

盘前窗口由 `calculate_premarket_window()` 计算。工作流会把窗口传给工具上下文和最终简报。当前简报目标是覆盖上一交易日收盘后到当日开盘前的公开消息。

注意：项目已引入 `apscheduler` 依赖，但当前还没有实际的生产定时任务入口。现在主要通过 Web 按钮或 HTTP API 手动触发。

## 12. 已实现能力与待补齐能力

### 已实现

- Supabase Auth 登录。
- 自选股增删查。
- 股票名称/代码搜索。
- LangGraph 盘前简报工作流。
- OpenAI LLM 结构化摘要适配。
- DeepSeek/OpenAI 兼容 LLM Provider，缺少 key 时直接报配置错误。
- 腾讯行情、巨潮公告、东方财富新闻/快讯采集。
- 证据去重和来源保留。
- 投资建议表述清理。
- 简报写入 Supabase 并在 Web 端展示。
- 通知配置保存。
- RAG 文档入库、文本切块、确定性向量化和 Supabase pgvector 检索。
- RAG 检索结果合并进 LangGraph LLM 输入，并保存 `rag_trace_id`。
- RAG 知识库、文档、向量分块、入库运行和检索运行调试 API。
- Web 端 RAG 知识库浏览、向量检索和 trace 步骤页面。

### 待补齐

- 交易日定时任务入口，例如每天 08:45 自动运行。
- 实际推送发送器，例如飞书、邮件、企业微信。
- Supabase RAG migration 在目标项目执行后的线上检索验证。
- learned embedding 模型替换当前本地 char-ngram 向量并重新索引。
- 更完整的股票上下文补全，例如行业、概念、同业。
- 更严格的 LLM 输出审计，例如每条摘要必须能追溯到 evidence id。
- 前端中文文案和部分 Python 文件存在编码显示问题，建议统一整理为 UTF-8。

## 13. 扩展建议

后续功能建议沿 LangGraph 节点扩展，而不是在单个函数里堆逻辑：

```mermaid
flowchart TD
  A["prepare_context"] --> B["collect_sources"]
  B --> C["persist_documents"]
  C --> D["retrieve_context"]
  D --> E["summarize_with_llm"]
  E --> F["compliance_check"]
  F --> G["write_brief"]
  G --> H["send_notification"]
```

优先级建议：

1. 增加 `send_notification` 节点，真正发送飞书/邮件。
2. 增加 `citation_audit` 节点，保证 LLM 每条摘要都引用真实 evidence id。
3. 增加 Scheduler 入口，按交易日和时间自动运行。
4. 增加 source-level retry 和 timeout 配置。
5. 增加 agent 运行轨迹展示，让前端能看到每个节点的耗时、状态和降级原因。

## 14. 本地运行方式

安装依赖：

```powershell
python -m pip install -e .
```

启动后端：

```powershell
python -m uvicorn market_pulse_agents.main:app --host 127.0.0.1 --port 8001
```

运行测试：

```powershell
python -m pytest -q
```

如果 `web/dist` 存在，FastAPI 会直接挂载前端构建产物，可以访问：

```text
http://127.0.0.1:8001/
```
