# 基地采收放行系统

[![CI](https://github.com/Atri0218/harvest-release-system/actions/workflows/ci.yml/badge.svg)](https://github.com/Atri0218/harvest-release-system/actions/workflows/ci.yml)

面向蔬菜基地质量安全部的采收放行系统：把**种植茬口 → 用药证据 → 检测报告 → 批次核查 → 问题处置 → 人工放行 → 合格证签发**串成可追溯的证据链，并用 **RAG 知识检索**和**多 Agent 辅助办理**降低一线录入与复核成本。

> 架构分层、依赖方向与关键链路的展开说明见 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 特性

- **业务闭环**：基地/地块/作物茬口主数据、品种成熟周期、用药登记证、残留检测、批次核查、阻断预警、纠正任务、人工放行决策、合格证与公开验真。
- **确定性规则优先**：成熟窗口与安全间隔期由代码规则计算；Agent 负责查询、解释和生成草稿，不替代 QC 放行。
- **RAG 知识库**：TXT/Markdown/PDF/DOCX 解析、版本化切块、Ollama 本地嵌入、Chroma 向量检索 + 中文 BM25 + RRF 混合排序，回答强制带资料引用。
- **多 Agent 平台**：Rules + ReAct、Weather API + Rules + ReAct、Router + Skill 三种架构并存；工具网关统一做白名单、角色/数据范围、预算、超时、两阶段写入确认与撤销。
- **可审计**：请求链路 ID、技术日志、用户行为流水、登录审计、Agent 运行步骤与工具调用记录，支持按批次/用户/时间检索与导出。
- **降级友好**：Ollama 不可用时混合检索退化为 BM25；MCP/Dify/LangSmith 未配置时业务链路仍可用。

## 技术栈

| 层 | 技术 | 说明 |
|---|---|---|
| 前端 | Vue 3 + TypeScript + Vite + Element Plus + ECharts + Pinia | 管理端，含 Agent 运行/待确认/追溯材料页面 |
| 后端 | FastAPI + SQLAlchemy 2.0 + Alembic + Pydantic Settings | REST API、业务服务、模型与迁移 |
| 数据库 | MySQL 8.0（PyMySQL） | 业务库、知识库元数据、Agent 运行记录 |
| RAG | Ollama `bge-m3` + Chroma + 本地 BM25 + DashScope Qwen | 嵌入、向量/稀疏检索、RRF 融合、带引用生成 |
| Agent | ReAct、Router + Skill、Function Calling | 三种架构、工具网关、两阶段写入 |
| 工具服务 | MCP（Streamable HTTP） | 4 个只读工具独立进程暴露 |
| 低代码/追踪 | Dify Workflow、LangSmith（可选） | 文书生成最后一公里、运行 Trace |
| 部署 | Docker Compose + Nginx | 生产部署说明见 `deploy/DEPLOYMENT.md` |
| CI | GitHub Actions | 后端迁移检查、测试、Agent 守卫、前端构建 |

## 架构

```mermaid
flowchart LR
    FE[Vue 3 管理端] --> API[FastAPI /api/v1]
    API --> SVC[业务服务层]
    SVC --> DB[(MySQL 8.0)]
    SVC --> RAG[RAG 检索/入库]
    RAG --> EMB[Ollama bge-m3]
    RAG --> VEC[(Chroma)]
    API --> AG[Agent 运行时]
    AG --> GW[工具网关]
    GW --> SVC
    GW --> MCP[MCP 工具服务]
    AG --> LLM[模型服务 / Dify / LangSmith]
```

分层与依赖规则、数据模型、扩展点见 [ARCHITECTURE.md](ARCHITECTURE.md)。

### RAG：从文档到带引用的回答

RAG（Retrieval-Augmented Generation，检索增强生成）在这里解决的是"制度依据不能靠模型编"的问题：回答只允许使用本轮检索到的真实片段，并用 `[c1]` 这类引用标记回指来源。

**1. 入库链路**（`backend/app/services/ingest_service.py`）

```
上传文件（TXT/MD/PDF/DOCX，单文件 ≤ 10 MB）
  → parse_document 解析为带页码/章节的段落
  → chunk_segments 切块（600 字符窗口 / 80 字符重叠，优先在句号、分号、换行处断开）
  → 新建 KnowledgeDocumentVersion（SHA-256 文件摘要 + 解析器版本）
  → Ollama bge-m3 批量嵌入 → Chroma collection `knowledge_chunks` upsert
  → 旧版本 chunk 标记 is_current=0，并删除对应向量
  → 文档状态置为 ready；失败时 status=failed 并记录原因
```

**2. 检索链路**（`backend/app/services/retrieval_service.py`）

```
query
  ├─ vector：Ollama 嵌入 → Chroma cosine top-N → 阈值 rag_min_score → 按 chunk id 回表
  ├─ bm25  ：中文字符二元组 + 英文词元 → BM25 打分 → 归一化
  └─ hybrid：两路并行 → RRF 融合（k=60）→ top-K
```

三种模式由 `RAG_DEFAULT_MODE` 或请求参数控制。所有路径都经过**同一权限收口**：只取 `is_current=1`、`status=ready` 的块，非 admin 用户只能看 `visibility=global` 或本基地文档；向量命中后再按 MySQL 中的可见性二次过滤，避免"向量库里有、但用户无权看"的越权。Ollama 不可用时，hybrid 自动退化为 BM25 结果，不会让问答接口整体失败。

**3. 问答与评估**

`POST /knowledge/ask` 把检索片段按 `RAG_MAX_CONTEXT_CHARS` 截断后拼入提示词，系统提示明确要求：只能依据本轮资料、关键结论必须带 `[c1]` 引用、资料不足时直接说不足。`backend/app/services/evaluation_service.py` 提供默认评估用例、双运行对比与人工复核，前端 `/knowledge/evaluation` 可查看效果变化。

### Agent：三个能办事的智能体与统一执行边界

Agent 在这里不是聊天壳，而是**带工具、有边界、可确认、可撤销**的执行体。平台目录见 `backend/app/agents/catalog.py`，前端入口在"智能体平台 → 业务智能体"。

| Agent | 架构 | 做什么 | 交付物 |
|---|---|---|---|
| 采收批次预测与上报 | Rules + ReAct | 定植日 + 品种成熟周期 + 安全间隔期 → 预测窗口，解释证据缺口 | 用户确认后创建 `planned` 批次草稿 |
| 天气风险研判 | Weather API + Rules + ReAct | 逐日天气 → 规则识别降雨/大风/高低温 → 区分大棚/露地农事影响 | 风险说明；不改业务计划 |
| 基地内勤助手 | Router + Skill | 先判意图，路由到现场代录与标签合规 / 阻断清单 / 客户索证三个 Skill | 用药草稿、阻断 CSV、客户追溯案卷 |

三种架构的取舍：成熟窗口和安全间隔期是确定性计算，交给规则；天气事实来自外部 API，Agent 只解释影响；日常问句混杂，Router 先分类再交给工具集互不可见的 Skill，比一个"万能 Agent"更可控。

**运行链路**

```
运行配置（AgentConfiguration：model / prompt / enabled_tools / max_steps / timeout）
  → RunContext + Trace（本地步骤记录 + 可选 LangSmith）
  → LLM 决策（Function Calling）
  → ToolGateway 校验并执行工具
  → 观察文本回喂模型 → 下一轮决策
  → 写操作先生成待确认记录 → 用户确认 → 执行 → 可撤销
```

**工具网关（`backend/app/agents/gateway.py`）是唯一能碰到数据的入口**，逐层拦截：

| 机制 | 行为 |
|---|---|
| 白名单 / Skill 隔离 | 不在当前 Agent/Skill 工具集内的调用直接 `TOOL_NOT_ALLOWED` |
| 参数与类型校验 | 缺参返回 `TOOL_BAD_PARAMS`，并把缺失字段回给模型 |
| 角色与数据范围 | 角色不符 `TOOL_FORBIDDEN_ROLE`；handler 内按 `base_id` 二次过滤，越权一律"不存在" |
| 预算 / 重复调用 | 默认最多 5 次；同名同参第二次 `TOOL_DUPLICATE_CALL`；达到上限强制停止 |
| 超时 / 熔断 | 单次默认 8s；工作线程独立 Session，MySQL `max_execution_time` 兜底；槽位占满立即 `TOOL_BUSY`，连续失败熔断 30s |
| 两阶段写入 | `prepare` 只生成 `t_agent_pending_action` 预览；用户点确认才 `confirm` 落库；之后可 `undo` |
| 异常兜底 | 任何未捕获异常转为 `TOOL_ERROR` 如实回报，不伪装成功 |

工具共 19 个：15 个本地工具（`app/agents/tools.py`，含 RAG 检索）与 4 个 MCP 工具（`backend/mcp_server/server.py`，Streamable HTTP，默认 `127.0.0.1:8021/mcp`）。Dify Workflow 只负责"把事实写成文书"的最后一公里，事实由 Agent 自己查出来后传入；LangSmith 未配置时自动降级，两者都不影响业务链路。

针对口语/语音录入的同音错字（如"比虫林"→"吡虫啉"），系统用拼音词表归一化 + 工具召回回退 + 两阶段人工核对三层兜底；`raw_text` 始终保留用户原话。语音录入走浏览器 Web Speech API，失败有中文提示与文字输入降级。

## 快速开始

### 环境要求

- Python 3.12 + [uv](https://docs.astral.sh/uv/)
- Node.js 22 + npm
- MySQL 8.0
- Ollama（本地运行 `ollama pull bge-m3`）
- DashScope API Key（问答生成用，通过环境变量 `DASHSCOPE_API_KEY` 注入）

### 本地启动

```bash
# 1. 配置后端：MySQL 建库 harvest_release，然后复制示例并填写真实值
cp backend/.env.example backend/.env
#    DATABASE_URL / JWT_SECRET / SEED_ADMIN_PASSWORD / SEED_DEMO_PASSWORD 必须修改

# 2. 后端依赖与迁移
cd backend
uv sync --dev
uv run alembic upgrade head
uv run python -m app.seed        # 初始化管理员、模型服务、默认 Agent 配置
uv run python run_dev.py         # 默认 http://127.0.0.1:8011

# 3. 前端
cd ../frontend
npm ci
npm run dev                      # 默认 http://127.0.0.1:5181
```

后端 OpenAPI 文档：`http://127.0.0.1:8011/docs`；健康检查：`/health`（会报告数据库与 Ollama 状态）。

如需让 Agent 使用 MCP 工具，另开一个终端：

```bash
cd backend
uv run python -m mcp_server.server   # 默认 127.0.0.1:8021/mcp
```

### 演示账号

首次 `seed` 会创建 `admin`、`qc`、`operator`、`data_steward` 四个账号。**口令不写在本仓库里**，由 `backend/.env` 的 `SEED_ADMIN_PASSWORD`（管理员）和 `SEED_DEMO_PASSWORD`（其余角色）决定；登录页只提供用户名快捷填入。业务演示数据（示范基地、茬口、登记证等）仅在 `SEED_DEMO_DATA=true` 时写入，正式部署务必关闭并修改全部初始口令。

Docker Compose 部署见 [`deploy/DEPLOYMENT.md`](deploy/DEPLOYMENT.md)。

## 验证

```bash
# 后端（不需要 Ollama / MCP / 模型 Key；CI 用 MySQL service）
cd backend
uv sync --dev
uv run pytest -q
uv run pytest tests/test_agent_guardrails.py -q   # Agent 边界专项：撤销语义、并发抢占、超时隔离、意图兜底
uv run alembic check                              # 模型与迁移是否漂移
uvx ruff check app tests                          # 可选：静态检查（line-length=100）

# 前端
cd ../frontend
npm run build                                     # vue-tsc --noEmit && vite build
```

数据一致性体检（只读，查不出问题才是好消息）：

```bash
cd backend
uv run python scripts/audit_data.py
# 修复已发现的问题（幂等）：uv run python scripts/repair_data.py
```

需要真实外部服务的联调脚本（**不进 CI**）：

```powershell
# 端到端冒烟：先启动前后端，设置 SMOKE_USERNAME / SMOKE_PASSWORD
.\scripts\smoke.ps1
# MCP / Dify / LangSmith 冒烟：需配置相应环境变量
cd backend && uv run python scripts/smoke_agents.py
```

GitHub Actions 在每次 push / PR 上运行：后端迁移检查 + Alembic drift + Agent 守卫 + 全量 pytest，以及前端 `npm ci && npm run build`。CI 不需要 GPU、不需要 Ollama/模型 Key。

## API

统一前缀 `/api/v1`，完整交互式文档见 `/docs`（OpenAPI）与 `/redoc`。

| 模块 | 路径前缀 | 关键端点 |
|---|---|---|
| 认证 | `/auth` | `POST /login`、`POST /logout`、`GET /me` |
| 知识库 | `/knowledge` | `GET/POST /documents`、`POST /documents/{id}/reindex`、`POST /search`、`POST /ask`、`GET /stats` |
| 评估 | `/evaluations` | `GET/POST /cases`、`POST /runs`、`GET /runs/{id}`、`PATCH /results/{id}/review` |
| 采收批次 | `/lots` | `GET /harvest-window`、`POST /from-forecast`、`GET /{id}/workbench`、`POST /{id}/checks`、`POST /{id}/certificate/issue` |
| 用药/登记证 | `/master-data`、`/sprays` | `GET/POST /registrations`、`GET/POST /sprays`、`PATCH /{id}` |
| 检测与处置 | `/operations` | `GET /tests`、`GET /test-reports`、`GET /corrective-tasks`、`GET /alerts` |
| Agent 平台 | `/agent-platform` | `GET /catalog`、`GET /health`、`POST /run`、`GET /runs`、`POST /pending/{token}/confirm`、`POST /pending/{token}/undo`、`GET /downloads/{filename}` |
| Agent 配置 | 无前缀 | `GET/POST/PUT/DELETE /model-services`、`GET/PUT /agent-config`、`GET/PUT /agent-configurations/{key}`、`GET/POST /assistant/runs` |
| 出库与验真 | `/shipments`、`/public` | `POST /shipments`、`GET /certificates/{verify_code}` |
| 系统 | `/system`、`/users` | `GET /logs`、`GET /operation-logs`、`GET /operation-logs/export` |
| 问答/工作台 | `/chat`、`/dashboard` | `POST /messages`、`GET /conversations`、`GET /summary` |
| 健康检查 | 根路径 | `GET /health` |

## 项目结构

```text
.
├── backend/
│   ├── app/
│   │   ├── api/routers/       # FastAPI 路由（按业务模块拆分）
│   │   ├── agents/            # Agent 运行时、ReAct/Router、工具网关、MCP/Dify/Trace 客户端
│   │   ├── core/              # 配置、安全、日志、脱敏、请求上下文、异常
│   │   ├── engine/            # 确定性业务规则（成熟窗口、安全间隔期等）
│   │   ├── models/            # SQLAlchemy 模型：business / knowledge / system / agent
│   │   ├── rag/               # 解析器、切块、BM25、Ollama 嵌入、Chroma 封装
│   │   ├── schemas/           # Pydantic 输入输出
│   │   ├── services/          # 业务服务、RAG 检索/入库、评估、Agent 运行服务
│   │   ├── main.py            # 应用装配、中间件、路由、健康检查
│   │   └── seed.py            # 初始化管理员/模型服务/默认配置
│   ├── alembic/               # 数据库迁移版本
│   ├── data/sop/              # 随仓库分发的 SOP 制度示例文档（可入 RAG）
│   ├── mcp_server/            # 独立 MCP 工具服务
│   ├── scripts/               # 体检、修复、冒烟等运维脚本
│   └── tests/                 # 后端回归测试（含 Agent 边界守卫）
├── frontend/
│   └── src/
│       ├── api/               # HTTP 客户端与接口封装
│       ├── views/             # 业务、知识库、Agent、系统页面
│       ├── components/        # 通用组件
│       ├── stores/            # Pinia 状态
│       └── composables/       # 语音录入等复用逻辑
├── docs/                      # 业务与阶段设计说明（含 Agent 详细设计）
├── deploy/                    # Nginx 配置、备份/恢复脚本、部署文档
├── scripts/                   # 端到端冒烟脚本
├── compose.yaml               # Docker Compose 生产编排
├── ARCHITECTURE.md            # 架构与依赖说明
└── .github/workflows/ci.yml   # CI
```

## 已知局限

- 演示基地、登记证与制度文档仅用于联调演示，不能作为真实农事合规依据；`SEED_DEMO_DATA` 默认关闭。
- RAG 回答质量受文档切分和资料覆盖度影响；引用编号只在本轮上下文中有效，跨会话不可复用。
- Python 线程无法强杀：工具 8s 超时保证的是"调用方不再等 + 如实回报"，放弃的只读查询仍会自行结束；已用独立 Session、数据库侧超时和熔断隔离，写操作只在确认后同步执行。
- 重新核查的撤销当前是删除本次新建的核查记录；严格合规系统通常用反向冲销，这里为演示简化，并限制在"本次新建 + 仍是最新 + 批次未放行"三条内。
- 语音录入依赖浏览器云识别且要求 HTTPS/localhost；专有名词误识别依赖词表归一化兜底，文字输入始终可用。
- MCP、Dify、LangSmith 是可选增强；未配置时不影响主流程，但对应能力（外部工具/文书生成/云端 Trace）不可用。
- 前端目前没有单元测试，CI 只做类型检查与构建；后端测试覆盖核心业务与 Agent 边界。
- 单机开发端口（8011/5181）与生产 Compose 端口（80/443）不同，生产部署需按部署文档配置域名、证书与密钥。

## License

[MIT](LICENSE) © 2026 Atri0218。示例制度文档与演示数据仅用于项目演示。
