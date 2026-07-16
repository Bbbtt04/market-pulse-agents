# Market Pulse：OpenViking Context Resource 技术方案

## 1. 背景与目标

Market Pulse 当前以 Supabase/Postgres 作为事实知识库：公告、新闻、研报等资料被切分为 chunk，经过向量召回、关键词召回、RRF 融合和 rerank 后用于问答。该方案适合按股票代码、来源、时间等元数据进行精确过滤，但尚缺少以下能力：

- 多轮 Agent 对话中，自动判断是否需要检索、该检索哪一类上下文；
- 共享知识、用户私有经验和可调用 Skills 的统一上下文管理；
- 当 RAG 证据不足时，网页检索的结果可控地沉淀并复用；
- 将无关资料排除在模型上下文之外，并让整个过程可审计。

本方案引入 OpenViking 作为**上下文路由与分层检索层**，而不是替换 Supabase 的财经事实库。目标是减少重复网页搜索、控制上下文 token、提高检索精度，并在不泄露用户数据的前提下积累共享知识。

## 2. 设计原则

1. **Supabase 是事实源**：公开资料原文、结构化元数据、chunk 和权限控制仍以 Supabase 为准。
2. **OpenViking 是 Context Router**：负责意图识别、Memory/Resource/Skill 分类、候选目录定位和上下文按需加载。
3. **共享与私有严格隔离**：可复核的公开事实进入共享 Resource；用户行为、持仓、决策和结果进入私有 Memory。
4. **搜索结果不能直接污染共享库**：网页结果必须经过去重、质量校验、时效标注和审核晋升。
5. **空结果优于弱相关上下文**：低质量候选不进入回答模型；系统明确返回“证据不足”。
6. **全链路可观察**：每次回答必须展示路由、候选、过滤、RAG、网页、Skill、最终上下文与拒绝原因。

## 3. 总体架构

```mermaid
flowchart LR
    U[用户问题] --> P[Query Planner\nTypedQuery 0-5]
    P --> O[OpenViking\nMemory / Resource / Skill 路由]
    O --> C[候选 URI / 文档目录]
    C --> S[Supabase RAG\n元数据过滤 + 混合召回 + Rerank]
    S --> G{证据是否充分}
    G -- 是 --> A[带引用的回答]
    G -- 否 --> W[网页检索 / 可调用 Skill]
    W --> V[去重、质量与时效校验]
    V --> A
    V --> Q[共享 Resource 候选队列]
    Q --> R[审核 / 自动晋升]
    R --> S
    P --> M[用户私有 Memory]
```

### 3.1 组件职责

| 组件 | 职责 | 是否事实源 |
|---|---|---:|
| Supabase/Postgres + pgvector | 文档、chunk、元数据、RLS、混合召回、审计记录 | 是 |
| OpenViking | Query Planner、上下文类型路由、L0/L1/L2 目录摘要、Memory/Skill 发现 | 否，派生索引 |
| Web Search | 公开网页候选补充 | 否，原始候选 |
| Quality Gate | 去重、来源、时效、股票关联、版权与风险校验 | 否 |
| Review Queue | 人工/自动审核与共享发布 | 否 |
| Chat Agent | 编排、回答生成、引用和运行轨迹 | 否 |
| Workflow Orchestrator | 当前使用 Scheduler + LangGraph；负责定时采集、并发、重试、幂等与降级 | 否 |
| Temporal Durable Workflow | 规模阶段替换或承接长任务，提供持久状态、断点恢复、跨 Worker 重试与补偿 | 否 |
| OpenTelemetry | 归属监控与运维层：API、Agent、工具、RAG、LLM、审核的统一 Trace Context、Span、指标与日志关联 | 否 |

## 4. 上下文数据模型

### 4.1 Shared Resource（共享资源）

用于存储可被所有授权用户复用的公开、可验证资料。

典型内容：

- 巨潮公告、交易所披露、公司公开材料；
- 有授权或允许保存摘要的研报、网页、新闻；
- 已审核的行业事实、公司事件时间线；
- 脱敏且经验证的研究方法、复盘规律和公共 Playbook。

Resource 必须保存：`canonical_url`、来源、抓取时间、发布时间、股票代码、主题、内容哈希、版权/访问状态、质量评分、有效期、审核状态和引用片段。

### 4.2 Private Memory（用户私有记忆）

用于存储只对当前用户或团队可见的长期上下文。

典型内容：

- 用户关注列表、研究偏好、风险偏好；
- 用户自己的决策、假设、复盘、持仓相关记录；
- “某判断在什么条件下成立/失效”的个人经验；
- 会话摘要和待办事项。

用户的决策盈亏、持仓和行为数据**不得直接写入共享 Resource**。这类数据存在隐私、合规和样本偏差风险。

### 4.3 Shared Playbook（共享经验资源）

用户 Memory 中的经验可经过以下过程晋升为 Resource：

```text
私有复盘 → 去标识化 → 多样本统计/事实验证 → 研究审核 → 共享 Playbook
```

例如，“某用户买入后亏损”是私有 Memory；“某类业绩预告后 20 个样本中的市场反应分布”可在数据来源、样本和统计方法明确后成为共享研究资源。

### 4.4 Skill（能力目录）

Skill 只保存能力描述、适用条件、输入输出约束和权限要求，不保存未经验证的事实。

现有可注册 Skill：

- `cninfo_announcements`：按 A 股代码检索巨潮公告；
- `eastmoney_stock_news`：按 A 股代码检索东方财富新闻；
- `market_web_search`：公开网页检索；
- `rag_search`：知识库混合检索。

## 5. 检索与上下文准入流程

### 5.1 Query Planner

输入：当前问题、最近会话摘要、用户权限、可用知识库、当前时间。

输出 0–5 条 TypedQuery：

```json
{
  "query": "603629 最新公告及业务影响",
  "context_type": "resource",
  "intent": "official_announcement",
  "priority": 5,
  "filters": {
    "stock_code": "603629",
    "published_after": "2026-07-01",
    "source_types": ["announcement"]
  }
}
```

规则：

- 闲聊、无信息需求的问题输出 0 条，不调用 RAG；
- 需要事实的问答优先生成 Resource query；
- 涉及个人偏好、历史决策时额外生成私有 Memory query；
- 需要实时数据或资料不足时才生成 Skill/Web query；
- 每条 query 必须含预期上下文类型、过滤条件和优先级。

### 5.2 OpenViking 候选定位

1. 将 TypedQuery 的 embedding 与 Resource/Memory/Skill 的 L0 摘要匹配；
2. 按 `context_type`、租户、用户、股票、主题和时间范围限制根路径；
3. 返回候选 Resource URI / 文档 ID，而非直接将正文送入模型；
4. 记录每个候选的目录分数、路径和拒绝原因。

### 5.3 Supabase 精确检索

对于候选 URI 对应的文档，在 Supabase 执行：

```text
股票/来源/时间/RLS 过滤
→ dense top-N + lexical top-N
→ RRF 融合
→ Qwen3 rerank
→ 阈值、分差、时效、token 预算过滤
→ 最终上下文
```

当前实现中的固定“返回前 8 条”应改为动态上下文预算：

- `rerank_score < T_rerank`：拒绝；
- Top-1 分数低且无明显分差：拒绝并标记“证据不足”；
- 过期的新闻/行情：按资料类型 TTL 降权或拒绝；
- 总上下文超出 token budget：优先保留高分、最新、官方来源和去重后的片段；
- 通过的片段数量可为 0～K，不保证填满 K。

阈值 `T_rerank`、目录阈值和 token budget 必须由标注集测试校准，不在代码中硬编码为通用常数。

### 5.4 网页搜索回退

仅满足以下条件时调用网页搜索：

- 没有通过最终阈值的 Resource；
- 用户明确要求最新网页信息；
- Planner 判定当前本地资料的时效不足；
- 需要执行特定网页/公告/新闻 Skill。

网页结果先只作为本轮临时证据。回答中必须标注来源和抓取时间。

## 6. 共享沉淀与审核流程

```mermaid
stateDiagram-v2
    [*] --> temporary: Web/Skill 搜索结果
    temporary --> rejected: 低质量 / 无关 / 重复 / 无法引用
    temporary --> pending_review: 通过自动质量门
    pending_review --> published: 自动或人工审核通过
    pending_review --> rejected: 审核拒绝
    published --> stale: 超过 TTL 或来源失效
    stale --> published: 更新后重新审核
```

### 6.1 自动质量门

发布为共享 Resource 前至少检查：

- URL 与来源域名可追溯；
- 标题、正文、抓取时间和发布时间完整；
- 文本哈希/规范化 URL 去重；
- 与目标股票、主题或问题具有足够关联度；
- 来源可信度达标；
- 不含私有数据、用户提示词或敏感凭据；
- 满足站点条款、版权与存储策略；
- 资料类型对应的 TTL 合理。

### 6.2 审核策略

| 来源类型 | 自动发布 | 审核要求 |
|---|---:|---|
| 交易所/巨潮正式公告 | 可 | 来源与股票代码一致、去重通过 |
| 官方公司页面 | 可 | 域名白名单、解析成功 |
| 主流财经新闻 | 建议审核 | 来源评级、时效、重复检查 |
| 论坛、自媒体、低权威网页 | 否 | 人工审核后才可共享 |
| 用户私有复盘 | 否 | 仅可脱敏聚合后申请晋升 |

## 7. 同步、一致性与权限

### 7.1 数据一致性

Supabase 为主库，OpenViking 为派生索引。写入采用 Outbox 模式：

1. 事务内写入 `rag_documents` 与 `resource_sync_outbox`；
2. 异步 worker 生成 L0/L1 摘要并写入 OpenViking；
3. 保存 `openviking_uri`、版本、内容哈希和同步状态；
4. 内容更新、撤回或权限变化时发送 tombstone/更新事件；
5. 定期比对哈希，修复漏同步和孤儿 URI。

不得以 OpenViking 的索引状态作为发布成功依据；索引失败时 Resource 仍可由 Supabase 原路径检索。

### 7.2 权限模型

- `shared` Resource：仅审核通过且满足共享政策的公开资料；
- `tenant` Resource：团队共享，禁止跨租户；
- `private` Memory：仅所属用户；
- 所有 OpenViking URI 必须携带 `tenant_id`、`owner_id`、`visibility`，并在 Router 与 Supabase RLS 双重校验；
- 回答生成前再次检查每个证据的可见性，禁止由摘要索引绕过 RLS。

## 8. 可观测性、监控与评测

每次 Agent Run 记录：

- TypedQuery、类型、优先级和过滤条件；
- OpenViking 候选路径、目录分数、递归轮次；
- dense / lexical / RRF / rerank 分数；
- 因阈值、时效、权限、去重、token budget 被拒绝的候选；
- Web/Skill 调用、耗时、来源和沉淀状态；
- 最终进入模型的片段与 token 数；
- 回答引用与证据覆盖情况。

标准化可观测性采用 OpenTelemetry：保留当前业务 `trace_id` 作为关联属性，但不强行复用为 OTel Trace ID；从 API 入口传播 Trace Context，并至少生成 `api`、`agent.plan`、`context.route`、`tool.*`、`rag.retrieve`、`rag.rerank`、`llm.generate`、`review.evaluate` 等 Span。每个 Span 记录耗时、状态、模型/工具名、候选数、token、成本和脱敏后的过滤条件；不得向遥测后端导出完整持仓、原始 Prompt 或正文。

在架构分层中，OpenTelemetry 不单独构成业务层，而是监控与运维层的信号采集与关联基础；该层再基于 Trace、Metrics、Logs 提供仪表盘、SLO、质量评测、告警和自动降级。

监控层消费 OTel 的 Trace、Metrics 和 Logs，独立于业务 Agent，至少提供以下四类看板与告警：

- **服务与 Workflow 健康度**：API 错误率、P50/P95 延迟、任务成功率、积压、重试、断点恢复和降级次数；
- **数据与 RAG 质量**：来源覆盖、采集新鲜度、TTL 过期率、解析失败率、Recall、Context Precision、Groundedness；
- **Agent 与模型质量**：引用准确率、拒绝正确率、决策卡证据覆盖、模型/工具错误率、token 与单位任务成本；
- **SLO 与告警动作**：按严重性路由通知；对来源异常、成本异常或质量劣化执行限流、关闭网页回退、降级为仅事实摘要等预设动作。

评测集按公告、个股新闻、行业主题、实时信息、模糊问法和多轮问题分组，持续计算：

- `Recall@1/@3/@8`、MRR、NDCG；
- Context Precision、拒绝正确率；
- 时效命中率、过期证据率；
- Citation Precision、Groundedness；
- P50/P95 延迟、网页搜索复用率、平均上下文 token；
- 共享 Resource 晋升率、审核拒绝率、重复率。

## 9. 分阶段落地

### Phase 0：先优化现有 RAG（1～2 周）

- 增加 rerank 最终准入阈值、Top-1 分差、动态 Top-K 与 token budget；
- 建立标注集和 RAG Eval 报表；
- 完善现有 Playground 轨迹。
- 接入 OpenTelemetry 基础 Trace Context 与 API / RAG / LLM Span，和现有 `RAGTraceStore` 双写关联。

### Phase 1：共享 Resource 候选队列（2～3 周）

- Web/Skill 结果写入临时证据表；
- 增加去重、TTL、来源评级和审核状态；
- 支持“本轮可用、审核后共享”的双路径；
- 保持 Supabase 单一事实源。

### Phase 2：接入 OpenViking Router（3～4 周）

- Resource 和 Skill 先接入 OpenViking；
- 使用 URI 仅定位候选文档，再回到 Supabase chunk 检索；
- A/B 对比“现有混合 RAG”与“OpenViking 路由 + Supabase 精检”；
- 仅在精度、时效和 P95 延迟满足目标后扩大流量。

### Phase 3：私有 Memory 与 Playbook 晋升（持续）

- 用户私有研究/复盘 Memory；
- 脱敏、统计验证和人工审核的经验晋升；
- 建立共享研究 Playbook 的版本、来源与回滚机制。

### Scale Gate：引入 Temporal Durable Workflow（规模达到触发条件后）

- 继续以当前 Scheduler + LangGraph 承担短、无状态或可快速重试的任务，避免过早引入 Temporal 的部署与运维复杂度；
- 当任务跨越多个 Worker、运行时间长、需要断点恢复/补偿、定时任务存在积压，或重试必须跨进程持久化时，引入 Temporal；
- 将采集、PDF 解析、批量入库、审核晋升等拆为幂等 Activity，并以 `workflow_id`、`batch_id`、`trace_id` 串联业务审计与 OpenTelemetry 链路。

## 10. 风险与决策项

| 风险 | 缓解措施 |
|---|---|
| 低质量网页污染共享库 | 临时证据 + 审核队列，不直接自动共享 |
| 用户数据泄漏 | Memory 与 Resource 分库/分路径、RLS 双检、禁止直接晋升 |
| 双索引不一致 | Supabase 主库 + Outbox + 版本/哈希校验 + 可重放同步 |
| 检索链路变慢 | 仅在需要时 Planner；缓存目录候选；设置超时与 Supabase 回退 |
| 阈值误配导致漏召回 | 标注集分场景校准，灰度发布与线上监控 |
| 金融内容误导 | 事实/观点分离、强制引用、时效展示、避免生成交易建议 |

需要在 Phase 0 前确认：共享 Resource 的版权和站点策略、新闻 TTL、审核责任人、用户 Memory 的保留期限，以及共享 Playbook 的统计验证标准。
