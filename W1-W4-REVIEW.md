# W1–W4 复习 · 从零到最后做了什么（2026-12-25）

> 主线：`ai-fullstack-12-week-plan.md`（v2 重点版）· 所有代码在 `w1-first-api/`
> 一句话：一个叫 `w1-first-api` 的项目，**从 4 个笔记接口 → 长成带登录的知识库问答网页**。

## 1. 四步走过的路

| 周 | 日期 | 干什么 | 你实际做出来的 | 一句话记住 |
|---|---|---|---|---|
| **W1** | 12/18–19 | 写最小后端接口 | `app.py` 4 条路由（`/health` `/ping` `POST /notes` `GET /notes`）+ 6 条 pytest 全过；「改坏它」4 题 | 路由就是「网址 + 动作 → 函数」；Pydantic 检查进来的人，FastAPI 把返回打包成 JSON |
| **W2** | 12/20–21 | 审 AI 写的代码 | 在 60 行 `ai_code.py` 里**找出 8 个问题** + `w2-review.md` 10 条检查清单 | AI 只写「正常路径」；你得想**找不到、出错、删了之后**会怎样 |
| **W3** | 12/22–24 | RAG 第一版 | 20 篇文档 → 382 块 → 1024 维向量 → Neon(pgvector) → 检索 top5 → 带 `[1]` 引用回答 → 没有就拒答；网页可问 | 先把你给它的资料切碎存起来，问的时候只拿最相关的 5 段让模型照着答，并标出处 |
| **W4** | 12/24 | 上传 + 登录 + 隔离 | `POST /upload` 传 `.md/.txt/.pdf`；`/register` `/login` `/me`；每人只搜到「自己的 + 公共的」；`w4_check.py` 8 步自检全过 | 登录 = 发一张 7 天有效的令牌；隔离 = 每条记录带 `user_id`，查询时加一句 `WHERE` |

## 2. 学了哪些知识（说人话）

### W1 接口
- **装饰器** `@app.get("/notes")`：给函数贴标签——「谁用 GET 访问 /notes，就跑它」。删掉装饰器，函数还在但没人能访问（404 或 405）。
- **状态码**：200 成功；201 创建成功；404 路径不存在；405 路径在但方法不对；422 提交的数据不合格（Pydantic 校验没过）。
- **Pydantic**：`class NoteIn(BaseModel)` + `Field(min_length=1, max_length=50)`，不合格自动 422。
- **依赖注入** `Depends(get_store)`：调用函数前，FastAPI 先执行 `get_store()`，把返回值塞进参数；测试里用 `dependency_overrides` 就能换掉它。
- **读报错**：`NameError/SyntaxError` = 代码本身坏了；`assert 200 == 201` 才叫「测试抓到了行为不对」。
- **测试** `TestClient(app)` 在进程内发请求，不占端口、不用启动服务器。

### W2 审代码（8 个真问题）
没校验/缺 201；PUT 部分更新把没传的字段清成 `None`；不存在的 id → 500 或假成功；`except Exception` 吞异常；列表下标当 id（删一条后错位）；`len(_notes)+1` 删后撞号；`note_id=0/负数` 命中最后一条；空 `{}` 把字段全清空。

### W3 RAG（检索增强生成）
- **切块**：500 字左右一块，相邻重叠 80 字（避免一句话被切断）；20 篇 → 382 块。
- **向量 (embedding)**：每块用 `embedding-3` 变成 1024 个数字，语义相近的段落在数字空间里也近。
- **存**：Neon（云 PostgreSQL + `pgvector` 扩展）`chunks` 表：`doc, seq, content, embedding vector(1024), user_id`；`hnsw` 余弦索引。
- **检索**：问题也变 1024 个数字，按余弦相似度找最像的 top 5。
- **生成**：把 5 段资料 + 问题塞进提示词 → `glm-4-flash` 只按资料答，标 `[编号]`。
- **拒答两道闸**：最高分 < 0.30 直接拒；提示词写明「资料里没有就答：资料里没有提到相关内容。」
- **解析/上传**：`.md/.txt` 直接读；`.pdf` 用 `pypdf` 抽字（扫描版 PDF 抽不出字会拒绝，提示 400）；≤5MB。
- **一句话**：**RAG = 先检索（找相关段）→ 再生成（照资料答）→ 标引用 → 没有就说没有**。

### W4 登录 + 隔离
- **密码不存明文**：PBKDF2-HMAC-SHA256 + 随机盐 + 20 万次迭代，校验用恒时比较。
- **JWT 令牌**：登录成功发一个签名令牌（7 天过期），请求时放 `Authorization: Bearer <token>` 里。
- **依赖注入又来一次**：`current_user = Depends(...)` 统一验令牌，没登/过期 → 401。
- **隔离**：`chunks.user_id`——`NULL` = 公共文档（那 20 篇，人人能搜）；有值 = 私有（只有本人能搜）。检索条件 `WHERE user_id IS NULL OR user_id = 当前用户`。
- **实测**：A 上传的文档，A 问得出来（top1 就是它）；B 问同一句，答「资料里没有提到相关内容。」；B 仍能问公共文档。

## 3. 现在仓库里有什么（`w1-first-api/`）

| 文件/目录 | 是什么 |
|---|---|
| `src/w1_first_api/app.py` + `tests/` | W1 的笔记接口和 6 个测试（`uv run pytest` 应 6 passed） |
| `w2-review/` | W2：待审 AI 代码、指南、你写的 8 问题 review |
| `w3_common.py` | 切块 `chunk_text`、调 embedding `embed_texts`、余弦 `cosine` |
| `w3_pg.py` | 核心：建表/入库/检索/回答（`answer(question, user_id)`） |
| `w3_ingest.py`/`w3_ask.py`/`w3_rag.db` | 本地 SQLite 版（离线备份，平时用 `w3_pg.py`） |
| `w3_api.py` | 网页 + 接口：`/` 页面、`/ask`、`/upload`、`/register`、`/login`、`/me` |
| `w4_auth.py` | 注册/登录/密码哈希/JWT/建 `users` 表（`migrate()`） |
| `w4_check.py` | W4 端到端自检（8 步，跑完自动清理测试数据） |
| `data/docs/` | 20 篇 FastAPI 中文文档（公共语料） |
| `w5_eval.py` + `w5-eval/` | **W5 新加**：24 题 golden set + 评测脚本 + 报告输出 |

## 4. 现在能做什么、还不能做什么

**能**：起一个本地网页，注册登录，上传自己的文档，问它并看到带 `[1] 文档·第几段` 的回答，资料里没有会拒答，别人看不到我的文档。
**还不会/还没做**：给回答质量打分（W5，正在开始）；流式逐字输出 + 界面美化（W5/W8）；Agent 模式（W6–W7）；部署到公网链接、成本日志（W8）。

## 5. 常用命令（`w1-first-api` 目录下）

```powershell
uv run uvicorn w3_api:app --reload          # 起网页 → http://127.0.0.1:8000/
uv run pytest -q                            # W1 的 6 个测试
uv run python w4_check.py                   # W4 登录隔离自检（会读写 Neon 后清理）
uv run python w5_eval.py baseline           # W5 基线评测（24 题）
uv run python w5_eval.py baseline --no-judge  # 只算检索命中/拒答（不调裁判）
```
