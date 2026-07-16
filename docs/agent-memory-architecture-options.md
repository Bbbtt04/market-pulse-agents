# 盘前资讯 Agent 记忆架构技术方案与选型

日期：2026-07-14  
状态：待技术选型，不改变现有生产实现

## 1. 背景与目标

当前项目已经具备全渠道采集、人工审核、事件清洗、Supabase RAG、Qwen3 向量与重排、LangGraph 盘前工作流。下一阶段不应继续把所有信息都称为“知识库”，而应把不同生命周期的信息拆为：

1. 短期市场工作记忆：某一交易日的原始新闻、审核批次、当天盘前摘要和来源状态。
2. 长期市场事件记忆：经审核与清洗后，未来仍有理解价值的公告、订单、监管、业绩、风险和事件后续。
3. 用户个性化记忆：用户偏好、展示格式、通知方式、显式保存的关注主题。
4. 用户与 Agent 会话记忆：当前对话、当前任务状态、已检索证据、会话压缩摘要。
5. Agent 经验与规则记忆：来源质量、分类/去重策略、工具降级经验、合规规则。

目标是让 Agent 在盘前任务中优先理解近期市场变化，同时能按需追溯长期事件，不把历史快讯、行情快照和单次对话无限写入向量库。

## 2. 设计原则

- Supabase 继续作为用户、权限、业务记录、审核批次和审计的事实来源。
- 每日目录是短期工作记忆的浏览与隔离方式，不是每天创建一个独立长期知识库。
- 长期记忆只写入可复用、可追溯、带证据的事实；原始新闻不等于长期记忆。
- 检索先按任务和时效路由，再做语义召回与重排；不只用“日期新”覆盖相关性。
- 用户个性化记忆必须可见、可编辑、可删除；默认不自动记忆敏感信息或临时表述。
- 每次长期记忆写入、合并、过期和删除都应有审计记录与来源链接。

## 3. 目标逻辑架构

```text
公开来源 / 用户对话 / 系统运行记录
        |
        v
采集与会话层
  - 日内采集批次
  - Session 消息与任务状态
  - 原始证据、来源状态、Trace
        |
        +--> 短期工作记忆（按交易日、TTL）
        |
        +--> 审核/清洗/事件合并
                     |
                     v
长期市场事件记忆 <----> 用户个性化记忆 <----> Agent 经验/规则记忆
                     |
                     v
任务路由 -> 近期上下文 -> 长期相关事件 -> 重排 -> LLM 盘前简报
```

### 3.1 建议命名空间

```text
market/
  working/2026-07-14/       # 当日短期市场工作集
  working/2026-07-13/
  events/company/           # 长期公司事件
  events/sector/            # 长期板块事件
  events/regulation/        # 监管与政策

user/{user_id}/
  profile/                  # 时区、语言、通知渠道
  preferences/              # 摘要偏好、关注信息类型
  sessions/{session_id}/    # 消息、会话摘要、已用上下文

agent/premarket/
  rules/                    # 合规、输出、来源规则
  experience/               # 来源质量、失败模式、处理经验
```

### 3.2 L0 / L1 / L2 内容分层

| 层级 | 内容 | 用途 |
|---|---|---|
| L0 | 事件标题、日期、实体、类型、重要性、100 字摘要 | 快速筛选、目录展示、低成本召回 |
| L1 | 结构化事件概览、影响链路、关键数值、证据列表 | 重排和盘前简报上下文 |
| L2 | 公告全文、PDF 解析、原始新闻、原始对话 | 用户点击查看或 Agent 按需深读 |

## 4. 记忆写入与保留策略

| 类别 | 写入方式 | 默认保留 | 是否向量化 |
|---|---|---:|---:|
| 原始全量新闻/社媒 | 自动暂存 | 7-30 天 | 否 |
| 每日审核事件 | 审核后写入工作记忆 | 30 天 | 可选，仅近期检索 |
| 行情快照、重复转载 | 临时记录 | 1-7 天 | 否 |
| 重大公司/板块/监管事件 | 规则 + 人工确认 | 1-3 年或事件失效 | 是 |
| 用户偏好 | 用户明确保存或建议确认 | 直到用户删除 | 小体量直接加载，不需要向量 |
| 会话消息 | 自动记录 | 7-30 天 | 否 |
| 会话摘要 | 自动压缩，用户可查看 | 30-90 天 | 可选 |
| Agent 经验 | 离线评估后写入 | 持续，带版本 | 可选 |

长期事件应至少包含：`event_type`、`event_date`、`valid_from`、`valid_to/expires_at`、`importance`、`entities`、`source_evidence_ids`、`status`（active/superseded/expired）和审计字段。

## 5. 检索路由

盘前简报默认不是“搜索全部历史资料”，而是：

1. 读取当前交易日和上一交易日的短期工作记忆。
2. 对用户自选股、相关板块和当日事件做实体关联。
3. 只有需要历史背景时，再检索长期事件记忆。
4. 对候选结果按相关性、重要性、时效性、事件有效期和来源可信度重排。
5. 只把 L0/L1 放入 LLM 上下文；需要核验时按需读取 L2 原文。

建议的时效规则：近期工作记忆优先级最高；长期记忆中的新鲜度只作为温和加权，不能压过高度相关的历史重大公告。用户明确问“历史”“年报”“前次减持”“合同进展”时，路由器应扩大长期检索窗口。

## 6. 技术选型对比

### 方案 A：Supabase 原生双层记忆

保留现有 Supabase Postgres、pgvector、Qwen3 嵌入/重排，在现有表旁新增 Session、用户记忆、长期事件和保留策略表。

优点：

- 与当前项目最一致，迁移成本和运维成本最低。
- RLS、Auth、审核、审计和前端都在同一体系内。
- 可继续使用现有 RAG、LangGraph 和 Playground。
- 数据不需要同步到第二套上下文系统。

缺点：

- 分层上下文、会话压缩、记忆抽取、目录递归检索都需要自行实现。
- Agent 经验记忆与用户会话记忆的抽象需要自建规范。
- 随功能增加，应用层会逐渐承担较多 Context DB 职责。

适用：希望快速落地，团队愿意在当前代码库持续建设记忆能力。

### 方案 B：OpenViking 作为 Context DB，Supabase 保留业务真相

Supabase 继续保存用户、权限、原始批次、审核与审计；OpenViking 保存和检索 Session、Resource、Memory、Skill。审核通过的事件通过同步器写入 OpenViking。

优点：

- 原生具备 Resource/Memory/Skill/Session 模型、分层 L0/L1/L2、会话压缩、记忆抽取和检索可观测性。
- 文件系统式命名空间和目录递归检索，天然适合“按日工作集 + 长期事件”的浏览体验。
- 可以把 Agent 经验、用户记忆、市场资源分开，边界清晰。

缺点：

- 新增一个服务、存储、鉴权、备份、监控和升级面。
- 需要设计 Supabase 到 OpenViking 的单向/双向同步和失败重试，避免两个系统的内容漂移。
- 当前 pgvector RAG 与 OpenViking 检索不能长期双写双查；迁移期复杂度较高。

适用：产品明确要发展为多 Agent、会话记忆、技能记忆和复杂上下文管理平台，且接受额外基础设施。

### 方案 C：渐进式混合方案（推荐）

先按 OpenViking 的概念模型在 Supabase 实现短期/长期/用户/会话/Agent 五类记忆和检索路由；抽象 `MemoryStore`、`SessionStore`、`ContextRetriever` 接口。后续以 OpenViking 适配器替换长期上下文与 Session 检索层。

优点：

- 立即解决当前架构混乱和数据保留问题。
- 不需要在产品方向尚未稳定时引入新的核心服务。
- 将来接 OpenViking 时是替换适配器，而不是推倒数据模型。

缺点：

- 前期仍需自己实现一部分记忆规范和检索路由。
- 过渡期要严格避免对同一类长期事件重复建索引。

适用：当前项目，推荐先采用。

### 方案 D：LangGraph Checkpointer/Store 为主

使用 LangGraph 的 Checkpointer 持久化线程短期状态，并用其 Store 保存按命名空间的长期记忆；RAG 资源仍由当前 Supabase 管理。

优点：

- 与现有 LangGraph 工作流自然集成，适合线程状态、会话恢复和任务中断恢复。
- 概念上明确区分 thread-scoped 短期记忆与跨线程长期记忆。

缺点：

- 它不是完整 Context DB，不提供 OpenViking 式资源目录、L0/L1/L2 或记忆浏览体验。
- 仍需单独建设市场事件、用户偏好和审计模型。

适用：作为方案 A/C 的 Session 层补充，不建议单独承担全部记忆体系。

### 方案 E：Letta 为状态型记忆运行时

使用 Letta memory blocks 保存始终加载的用户/Agent 小型状态，并使用其 Agent 运行时管理可写记忆。

优点：

- 对“永远在上下文里”的少量结构化状态很友好。
- Memory block 可以共享和动态挂载，适合多 Agent 协同。

缺点：

- 不适合作为大量新闻、公告 PDF 和证据链的主资料库。
- 需要引入另一套 Agent runtime，与现有 LangGraph 职责重叠。

适用：未来多 Agent 协作很重时，可作为补充；当前不推荐优先引入。

## 7. 组件级选型

| 能力 | Supabase/Postgres | Redis | LangGraph | OpenViking |
|---|---|---|---|---|
| 用户/审核/审计事实数据 | 推荐主存储 | 不适合 | 不负责 | 不应主存储 |
| 短期 Session 状态 | 可用，持久且可审计 | 低延迟 TTL，适合作缓存 | Checkpointer 抽象 | 原生 Session |
| 长期市场事件 RAG | 现有方案可用 | 不适合 | 不负责 | 原生 Resource/Memory |
| 用户偏好 | 推荐主存储 | 缓存 | Store 可补充 | 可作为 Memory |
| Agent 经验/技能 | 自建表与版本 | 不适合 | Store 可补充 | 原生 Memory/Skill |
| 目录化上下文/L0-L2 | 自建 | 不适合 | 不提供 | 原生支持 |

建议：Supabase/Postgres 始终保留为事实与审计主库；Redis 仅用于缓存/队列；LangGraph 负责工作流和可恢复任务状态；OpenViking 若采用，负责派生上下文和检索，不接管业务事实数据。

## 8. 推荐实施路径

### 阶段 1：先厘清模型

1. 新增 `market_sessions`、`market_events`、`event_evidence_links`、`user_memories`、`conversation_sessions`、`agent_memories` 的逻辑模型。
2. 为每条事件补齐日期、重要性、有效期、状态和证据链。
3. 工作记忆按交易日分组展示，保留策略先以定时任务执行。

### 阶段 2：检索路由

1. LangGraph 新增 `route_memory` 节点：决定读近期工作集、长期事件、用户偏好或 Agent 规则。
2. 新增 L0 事件摘要与 L1 结构化概览，原文保持 L2。
3. Playground 显示检索路由、各记忆命名空间、保留时间和证据链。

### 阶段 3：决定是否接 OpenViking

以两周真实盘前任务为评估周期，测量检索命中、上下文 token、人工审核耗时、数据过期率和运维成本。若多 Agent/会话/技能记忆确有需求，再启用 OpenViking 适配器和迁移作业。

## 9. 需要决策的事项

1. 记忆平台：A Supabase 原生、B OpenViking、C 渐进式混合、D LangGraph 为主、E Letta 补充。
2. 用户记忆写入：仅用户显式保存；Agent 提议、用户确认；或允许自动写入非敏感偏好。
3. 原始采集保留期：建议 14 天或 30 天。
4. 普通快讯长期保留期：建议 30 天、90 天或不进入长期记忆。
5. 重大事件的审核策略：人工全审、规则自动入库后抽检、或按重要性分级。
6. 是否在阶段 1 同时引入 Redis 作为 Session/任务缓存。

## 10. 参考资料

- [Claude Code memory](https://code.claude.com/docs/en/memory)：固定项目规则与自动记忆索引/按需主题文件。
- [OpenViking Architecture](https://docs.openviking.ai/en/concepts/01-architecture)：Resource、Memory、Skill、Session 与内容/索引双层存储。
- [OpenViking Retrieval](https://docs.openviking.ai/en/concepts/07-retrieval)：意图分析、目录递归检索与重排。
- [OpenViking Session Management](https://docs.openviking.ai/en/concepts/08-session)：会话归档、压缩、记忆提取与审计差异。
- [LangGraph Memory](https://docs.langchain.com/oss/python/concepts/memory)：线程级短期记忆与命名空间长期记忆。
- [Letta Memory Blocks](https://docs.letta.com/guides/core-concepts/memory/memory-blocks)：始终加载的小型结构化状态。
