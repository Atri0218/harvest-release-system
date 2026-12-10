# 架构说明

> 本文说明系统的**分层、依赖方向、两条核心链路（RAG / Agent）与扩展点**。
> 面向需要改代码、加工具、接入新模型或排查越权问题的开发者；业务功能总览见 [README.md](README.md)。

## 一句话概括

`backend/app` 按职责分为 **api / services / agents / rag / models / core** 六组：HTTP 入口只做编排与鉴权，业务规则在 services，文档检索原语在 rag，智能体决策与工具执行在 agents，数据模型在 models，基础设施在 core。所有对业务数据的写操作必须经由 service 层，Agent 对数据的访问必须经由 `ToolGateway`。

> 当前仓库**没有自动分层守卫脚本**，依赖方向靠 code review 与 CI 中的业务/Agent 边界测试约束；新增跨层调用时请保持"上层依赖下层、下层不反向引用上层"。

## 分层与依赖

```mermaid
flowchart TD
    API[api/routers<br/>HTTP 编排 · 鉴权 · 参数校验]
    SVC[services/<br/>业务规则 · 事务 · RAG 检索/入库 · 评估]
    AG[agents/<br/>Agent 运行时 · ReAct/Router · 工具网关]
    RAG[rag/<br/>解析 · 切块 · BM25 · 嵌入 · 向量存储]
    MOD[models/<br/>SQLAlchemy 模型]
    CORE[core/<br/>配置 · 安全 · 日志 · 异常 · 脱敏]

    API --> SVC
    API --> AG
    API --> MOD
    SVC --> MOD
    SVC --> RAG
    SVC --> CORE
    AG --> SVC
    AG --> MOD
    AG --> CORE
    RAG --> CORE
    MOD --> CORE
```

| 包 | 职责 | 不应做的事 |
|---|---|---|
| `app/api/routers/` | 路由、权限声明、Pydantic 出入参、调用 service | 不写业务规则，不直接拼 SQL |
| `app/schemas/` | 请求/响应契约 | 不依赖 ORM 模型以外的运行时组件 |
| `app/services/` | 业务事务、规则编排、RAG 检索与入库、评估、运行配置 | 不解析 HTTP 细节 |
| `app/agents/` | LLM 决策、ReAct/Router 循环、工具定义与网关、外部客户端 | 不绕过网关直接改业务表 |
| `app/rag/` | 文档解析、切块、BM25、Ollama 嵌入、Chroma 访问 | 不做用户鉴权（由 service 做） |
| `app/engine/` | 确定性计算（成熟窗口、安全间隔期等） | 不依赖网络与模型 |
| `app/models/` | 表结构：`business` / `knowledge` / `system` / `agent` | 不引用上层 service / agent |
| `app/core/` | Settings、JWT、日志、请求上下文、脱敏、异常 | 不引用任何业务包 |
| `mcp_server/` | 独立进程暴露只读工具（Streamable HTTP） | 不写入业务数据 |

同层之间可以互相调用（例如 `agents/tools.py` 调用 `agents/mcp_client.py`），但跨层调用要沿上表方向。

## 请求生命周期

一次普通 API 请求：

```
RequestContextMiddleware（链路 ID、脱敏）
  → CORSMiddleware
  → 路由鉴权（JWT / 角色）
  → Pydantic 校验
  → service 层（开事务、调用规则/RAG/外部服务）
  → 提交/回滚
  → register_exception_handlers 统一错误码
```

响应带 `X-Request-ID`；日志、用户行为流水与异常都带同一 ID，便于把"谁在什么时候改了什么"串起来。配置 `TRUST_PROXY_HEADERS=false` 时不信任客户端伪造的 `X-Forwarded-For`，部署在 Nginx 之后才置 true。

## RAG：索引与检索的架构

### 组件

| 组件 | 文件 | 角色 |
|---|---|---|
| 解析器 | `app/rag/parser.py` | TXT / MD / PDF / DOCX → 带页码与章节的 `ParsedSegment`；带 `PARSER_VERSION` |
| 切块器 | `app/rag/chunker.py` | 600 字符窗口、80 字符重叠，优先在 `。；\n` 处断开 |
| 嵌入器 | `app/rag/ollama_embedder.py` | 调 Ollama `/api/embed`，默认 `bge-m3`（1024 维） |
| 向量库 | `app/rag/vector_store.py` | Chroma `PersistentClient`，collection `knowledge_chunks`，cosine 距离；支持按 document/version 删除 |
| 稀疏索引 | `app/rag/bm25.py` | 中文字符二元组 + 英文词元，BM25 打分（k1=1.5, b=0.75） |
| 入库编排 | `app/services/ingest_service.py` | 版本化、写库、嵌入、upsert、旧版本失效 |
| 检索编排 | `app/services/retrieval_service.py` | 权限过滤、三模式检索、RRF 融合 |
| 问答生成 | `app/services/answer_service.py` | 上下文拼装、引用约束、DashScope 兼容接口生成 |

### 索引一致性

MySQL 是元数据与权限的**唯一权威来源**，Chroma 只是检索投影：

- chunk id 形如 `{document_id}:{version_id}:{chunk_no:04d}`，天然带版本；
- 每次成功入库新建版本，旧版本 `is_current=0` 并从 Chroma 删除，避免新文档替换后旧片段仍被召回；
- 入库失败把文档置为 `failed` 并记原因，不会留下"MySQL 说失败、向量库却有一半数据"的状态；
- 检索时先拿向量候选 id，再回 MySQL 过滤 `is_current=1`、`status=ready` 和基地可见性——**向量库里的数据不构成授权**。

### 检索模式与降级

`search_knowledge()` 支持 `vector` / `bm25` / `hybrid`：

- `vector`：cosine 距离转相似度，过滤 `RAG_MIN_SCORE`；
- `bm25`：按最高分归一化，中文二元组对同音错字无能为力（这正是 Agent 侧拼音词表兜底的原因）；
- `hybrid`：两路各取 `RAG_CANDIDATE_N` 候选，用 RRF（`BM25_RRF_K=60`）融合。Ollama 抛 `AppError` 时视为空向量结果，仍返回 BM25 结果。

回答侧 `SYSTEM_PROMPT` 强制"只依据本轮资料 + 关键结论带 `[c1]` 引用 + 不足时明说不足"，前端展示引用对应的原文片段。

## Agent：运行时与执行边界

### 三种架构

| key | 架构 | 入口 | 决策特点 |
|---|---|---|---|
| `harvest` | Rules + ReAct | `app/agents/harvest_agent.py` | 规则算窗口，Agent 查候选、解释、确认后建草稿 |
| `weather` | Weather API + Rules + ReAct | `app/agents/weather_agent.py` | 外部天气事实 + 规则风险标记，Agent 只解释影响 |
| `steward` | Router + Skill | `app/agents/router_agent.py` | 先路由再进入三个工具集互不可见的 Skill |

`catalog.py` 提供前端展示元数据与统一 `run_agent()` 分发；运行配置存在 `t_agent_configuration`，可在页面上调 prompt、工具集、步数与超时，无需改代码。

### 运行上下文

`RunContext`（`app/agents/context.py`）贯穿一次运行：账号、任务、步骤记录、工具调用记录、token 计数、步数/预算、超时标记。`runtime.py` 负责 `start_run` / `finish_run` / `serialize_run`，把运行明细落库；`tracing.py` 在配置 LangSmith 时挂子 Run，未配置时只保留本地步骤记录。

ReAct 引擎（`react_agent.py`）的循环是：模型决策 → 工具调用 → 观察回喂 → 再决策，直到给出最终答复、生成待确认、达到步数/预算上限或超时。意图判定在循环**之前**完成：查询任务不下发写工具，从结构上杜绝"查询被强制写入"。

### 工具网关：唯一的执行口

`ToolGateway.call()` 的处理顺序固定：

```
预算/超时检查 → 工具白名单（Skill 隔离）→ 角色校验
→ 必填参数与类型校验 → 重复调用检测
→ 分派：write（preview→待确认） / mcp（JSON-RPC） / local（隔离线程池）
→ 统一记录步骤与观察 → 提交
```

关键隔离设计：

- **本地只读工具**在模块级线程池执行，工作线程自己 `SessionLocal()` 并按 `user_id` 重载账号；调用方 Session 不跨线程。
- **信号量**限制并发槽位，占满立即 `TOOL_BUSY` 不排队；连续超时/异常触发熔断，业务 `AppError` 不计入熔断。
- **MySQL** 下工作 Session 设置 `max_execution_time` 与 `innodb_lock_wait_timeout`，给被放弃的查询加数据库侧上限。
- **写工具**分两阶段：`_prepare_write` 只生成 `AgentPendingAction`（含 preview / undo 快照，30 分钟有效）；`confirm` 用带前置条件的原子 `UPDATE ... WHERE status='pending'` 抢占，双击/并发只有一次成功；`undo` 依据快照回滚并校验"仍是最新核查 / 未放行"。
- **导出物**在 `t_agent_artifact` 登记归属，下载按"本人或管理员"校验。

### 外部服务边界

| 服务 | 客户端 | 边界 | 不可用时的行为 |
|---|---|---|---|
| MCP 工具服务 | `agents/mcp_client.py` | 4 个只读工具，独立进程，Streamable HTTP | 工具调用返回明确错误，不编造结果 |
| Dify Workflow | `agents/dify_client.py` | 只做文书生成，事实由 Agent 传入 | 本地模型生成并在报告头标注来源 |
| LangSmith | `agents/tracing.py` | 根 Run + 模型/工具子 Run | 仅本地步骤记录 |
| 模型服务 | `agents/llm.py` + `services/model_service.py` | 密钥环境变量名入库，密钥值不入库 | 报错指出缺失的环境变量 |

## 数据模型与迁移

- `models/business.py`：基地、地块、茬口、品种周期、登记证、用药、检测、批次、核查、纠正任务、放行决策、合格证、出库。
- `models/knowledge.py`：文档、版本、chunk、评估用例/运行/结果。
- `models/agent.py`：模型服务、Agent 配置、运行、步骤、待确认操作、导出物归属。
- `models/system.py`：用户、审计日志、操作日志。

模型变更走 Alembic（`backend/alembic/versions/`）；CI 用 `alembic upgrade head` + `alembic check` 防漂移。

## 配置与密钥

`core/settings.py` 用 `pydantic-settings` 从环境变量 / `backend/.env` 读取，路径类配置通过 `resolve_path()` 相对 `backend/` 解析。约定：

- 只提交 `*.env.example`，真实 `.env`、`.pem`、证书、密钥一律忽略；
- 密钥值只从环境变量读取（`DASHSCOPE_API_KEY`、`AMAP_WEATHER_API_KEY`、`DIFY_API_KEY`、`LANGSMITH_API_KEY`），数据库只存**环境变量名**；
- CI 使用明确标注 `ci-only` 的测试口令，与本地/生产凭据不重合。

## 扩展指南

| 想做什么 | 改哪里 | 注意 |
|---|---|---|
| 新增业务 Agent | `agents/catalog.py` 注册 runner + `tool_specs.py` 声明工具集 + 前端菜单 | 优先复用 `run_react()` 与 `ToolGateway` |
| 新增工具 | `tool_specs.py`（schema）+ `tools.py`（实现）+ 必要的 `PREVIEWERS` / undo | 写工具必须走两阶段；handler 内做 `base_id` 范围校验 |
| 新增文档格式 | `rag/parser.py` 加解析分支并提升 `PARSER_VERSION` + `ingest_service.py` 允许扩展名 | 旧版本 chunk 会自动失效，必要时重建索引 |
| 新增检索器 | `retrieval_service.py` 加一路结果并在 RRF 中融合 | 保持统一权限收口 `_scope_rows()` |
| 新增外部模型服务 | `services/model_service.py` + 页面配置；密钥走环境变量 | 不在数据库里存密钥值 |

## 验证与边界

CI（`.github/workflows/ci.yml`）在 push / PR 上跑：Alembic 迁移与 drift 检查、`test_agent_guardrails.py`、全量 `pytest -q`、前端构建。`smoke_agents.py` 与 `smoke.ps1` 需要真实 MCP / 模型 / 前后端，只在本地联调。

测试基线的重点不是覆盖率数字，而是那些"功能没坏、只是没被验证"的高危判据：撤销时是否误删历史核查、并发确认是否只成功一次、超时是否污染调用方 Session、查询任务是否被强制写入、迁移是否与模型一致。改这几处前后务必跑一遍 Agent 守卫测试。

结构上的已知限制：没有自动化分层守卫；Python 线程无法强杀；重新核查的撤销是物理删除而不是反向冲销；前端暂无单元测试。详见 README「已知局限」。
