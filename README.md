# Knowledge Hub — 多用户 RAG 知识库与零框架 ReAct Agent

基于 **FastAPI + PostgreSQL (Neon pgvector) + 原生 OpenAI Tool Calling** 构建的端到端 AI 应用：支持多用户鉴权与文档隔离、混合检索与 SSE 流式引用问答、不依赖 Agent 框架的可控 ReAct 工具调用（含写操作人工确认 HITL），并配套完整的自动化评测闭环（W5）。

---

## 核心功能

- **多用户鉴权与文档隔离**：PBKDF2-HMAC-SHA256 密码哈希 + HS256 JWT 登录态；支持上传 `.md / .txt / .pdf` 私有文档，SQL 层通过 `user_id IS NULL OR user_id = %s` 严格隔离，私有文档仅本人可检索。
- **混合检索 + SSE 流式问答**：`POST /ask/stream` 使用 FastAPI `StreamingResponse` 逐字推送回答；采用「向量 Top-K + 关键词并集置前」混合检索与严格引用提示词（v2），前端将 `[1]` 渲染为可点击蓝色标签，点击即可展开高亮对应原文片段，并展示检索/模型耗时与 Token 消耗。
- **零框架 ReAct Agent + HITL**：`w6_react.py` 直接基于原生 OpenAI Function Calling 实现多步推理循环，接入 `search_kb`、`list_notes`、`save_note` 三个真实工具；前端提供可折叠「执行轨迹」卡片，写操作（`save_note`）暂停写入并返回 `pending_action`，需用户点击「确认保存笔记」调用 `POST /agent/confirm` 后才落盘。
- **数据驱动的离线评测（W5）**：内置基础 24 题与难题 14 题 Golden Set，覆盖 `hit@5`、`accurate`、`citation_ok`（代码正则 + LLM 双判）与拒答正确率四个维度。

---

## 界面与效果预览

### 1. 知识库问答（SSE 流式输出 + 可点击原文引用 + 指标统计）
![知识库问答 SSE 流式引用](docs/screenshots/01_rag_streaming_citation.png)

### 2. Agent 助手（可折叠执行轨迹卡片）
![Agent 助手执行轨迹](docs/screenshots/02_agent_trace.png)

### 3. Agent 多步推理与写操作人工确认（HITL）
![Agent 写操作人工确认 HITL](docs/screenshots/03_agent_hitl_confirm.png)

---

## 系统架构

```mermaid
flowchart LR
    U["浏览器前端<br/>static/index.html (Tailwind CDN)"] -->|JWT Bearer| API["FastAPI 服务<br/>w3_api.py"]

    subgraph Auth["鉴权与文档入库"]
        API -->|/register /login /me| AUTH["w4_auth.py<br/>PBKDF2 + JWT"]
        API -->|/upload| ING["切块 + Embedding<br/>w3_common.py"]
    end

    subgraph RAG["流式 RAG 问答"]
        API -->|/ask /ask/stream| PG["w3_pg.py<br/>混合检索 + SSE 流式生成"]
    end

    subgraph Agent["零框架 ReAct Agent"]
        API -->|/agent/ask /agent/confirm| REACT["w6_react.py<br/>ReAct 循环 + 护栏 + HITL"]
        REACT -->|search_kb + user_id| PG
        REACT -->|list_notes / save_note| NOTES[("w6_notes.json")]
    end

    AUTH --> DB[("Neon PostgreSQL<br/>users + pgvector chunks")]
    ING --> DB
    PG --> DB
    PG --> LLM["OpenAI 兼容 LLM<br/>glm-4-flash"]
    REACT --> LLM
```

---

## W5 评测前后对比（真实实验数据）

> 数据来源：`w5-eval/W5-SUMMARY.md`，评测脚本 `w5_eval.py`，模型 `glm-4-flash`（`temperature=0.2`）。

### 1. 难题集（`golden_set_hard.jsonl`，14 题：11 可答 + 3 域内未覆盖拒答）

| 配置 | hit@5 | accurate | citation_ok | 拒答正确率 | 关键结论 |
|---|---:|---:|---:|---:|---|
| 纯向量 + 提示词 v1（基线） | 100% | 90.9% | 81.8% | 92.9% | H10「子依赖」段落未召回导致误拒 |
| 混合检索（并集，关键词段排末尾）+ v1 | 100% | 90.9% | 81.8% | 92.9% | 段落已补回但排第 7 位，模型漏读 |
| **混合检索（并集，关键词段置前）+ v1** | 100% | **100%** | 81.8% | **100%** | H10 修复，未误拒 11/11、拒答 3/3 |
| 混合（置前）+ v2（规则+模型双判） | 100% | **100%** | **90.9%** | 92.9% | 双判拦截 H04 漏标；HR02 拒答偶发波动 |

### 2. 基础集（`golden_set.jsonl`，24 题：18 可答 + 6 拒答）

| 配置 | hit@5 | accurate | citation_ok | 拒答正确率 | 关键结论 |
|---|---:|---:|---:|---:|---|
| 纯向量 + 提示词 v1（基线） | 100% | 94.4% | 77.8% | 100% | Q03/Q06/Q08 漏标 `[编号]`；旧版 Q11 题库要点有误 |
| 混合（置前）+ 提示词 v2（严格引用） | 100% | 94.4% | **94.4%** | 100% | 引用合规率 **+16.6pt** |
| **混合（置前）+ v2（修订 Q11 + 双判）** | 100% | **100%** | **94.4%** | **100%** | 18/18 答对、6/6 正确拒答，仅 Q07 漏标号 |

> **工程复盘**：实验淘汰了 RRF 重排（会压低向量第 1 名导致回归）与补段排末尾策略；同时发现用同款小模型做单裁判存在误判，因此引入 `check_citation_format`（代码正则校验标号存在且未越界）+ LLM 内容核验双判机制。

---

## Agent 安全护栏说明

1. **最大步数上限（`MAX_STEPS = 5`）**：主循环强制限制最多 5 轮推理/工具调用，超限立即中止并返回 `stopped_by_limit: true`，防止模型陷入工具调用死循环。
2. **Pydantic 严格入参校验**：每个工具均绑定 `ConfigDict(extra="forbid")` 的 Pydantic 模型，校验字段类型、长度与范围；失败时将可读错误回传模型自修正，不直接执行工具。
3. **工具执行全包 `try/except`**：数据库超时、网络波动、JSON 解析错误等异常统一被捕获并转为错误观测值返回模型，保障 API 进程不崩溃。
4. **防幻觉写入双保险（Prompt + 代码硬拦截）**：当 `search_kb` 返回异常或未命中时，既在 System Prompt 与工具返回值中禁止凭记忆编造，又在 `run_agent` 代码层拦截后续 `save_note` 调用，避免脏数据写入笔记。
5. **写操作人工确认（HITL）**：Web 端调用 `POST /agent/ask` 开启 `require_confirm_write=True`，`save_note` 仅返回 `pending_action` 供前端弹窗预览，用户点击确认调用 `POST /agent/confirm` 后才真正落盘。
6. **服务端注入 `user_id`**：`user_id` 由 JWT 鉴权依赖解析后在服务端直接注入 `search_kb`，不暴露在工具参数 Schema 中，防止 Prompt 注入越权跨用户检索。

---

## 本地启动与 Docker 启动

### 1. 本地开发启动（推荐 `uv`）

```bash
# 1. 复制环境变量模板并填写真实配置
cp .env.example .env

# 2. 安装依赖
uv sync

# 3. 初始化数据库表与公共知识库（首次部署需要）
uv run python w3_pg.py setup
uv run python w4_auth.py
uv run python w3_pg.py ingest

# 4. 启动服务（支持 PORT 环境变量，默认 8000）
uv run uvicorn w3_api:app --host 127.0.0.1 --port 8000 --reload
```

访问：`http://127.0.0.1:8000/`（前端工作台）或 `http://127.0.0.1:8000/docs`（Swagger 文档）。

### 2. Docker 构建与运行

```bash
# 构建镜像
docker build -t knowledge-hub:latest .

# 运行容器（传入本地 .env，支持通过 -e PORT=8080 自定义端口）
docker run --rm -p 8000:8000 --env-file .env knowledge-hub:latest
```

---

## 环境变量说明

| 变量名 | 必填 | 默认值 | 说明 |
|---|:-:|---|---|
| `DATABASE_URL` | 是 | - | PostgreSQL + pgvector 连接串（如 Neon 连接串） |
| `LLM_API_KEY` | 是 | - | OpenAI 兼容聊天模型 API Key |
| `LLM_BASE_URL` | 是 | - | 聊天模型 Base URL（如智谱 / DeepSeek 接口地址） |
| `LLM_MODEL` | 否 | `glm-4-flash` | 问答与 Agent 使用的模型名 |
| `EMBEDDING_API_KEY` | 否 | 回退 `LLM_API_KEY` | 向量化服务 API Key |
| `EMBEDDING_BASE_URL` | 是 | - | 向量化服务 Base URL |
| `EMBEDDING_MODEL` | 否 | `embedding-3` | Embedding 模型名 |
| `EMBEDDING_DIM` | 否 | `1024` | 向量维度，需与数据库 `vector(dim)` 一致 |
| `SECRET_KEY` | 是 | - | JWT 签名密钥（生产环境务必使用高熵随机串） |
| `RETRIEVAL_MODE` | 否 | `vector` | 检索策略：`vector` 或 `hybrid`（推荐 `hybrid`） |
| `PROMPT_VERSION` | 否 | `v1` | 提示词版本：`v1` 或 `v2`（推荐 `v2` 严格引用） |
| `PORT` | 否 | `8000` | 服务监听端口（云平台部署自动注入） |
| `LLM_INPUT_PRICE_PER_1M` | 否 | `0` | 可选，输入 Token 单价（元 / 百万），用于成本日志 |
| `LLM_OUTPUT_PRICE_PER_1M` | 否 | `0` | 可选，输出 Token 单价（元 / 百万），用于成本日志 |
