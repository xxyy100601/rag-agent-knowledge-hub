# W5 评测总结（2026-12-25）

> 目标：先给 RAG 建一套可打分的考卷，再用数字验证「改检索 / 改提示词」有没有变好。
> 脚本：`w5_eval.py`；题库：`w5-eval/golden_set.jsonl`（基础 24 题）、`w5-eval/golden_set_hard.jsonl`（难题 14 题）
> 运行：`uv run python w5_eval.py <tag> --set base|hard`（可用环境变量 `RETRIEVAL_MODE=vector|hybrid`、`PROMPT_VERSION=v1|v2` 切配置）

## 1. 指标（四个）

| 指标 | 怎么算 |
|---|---|
| hit@5 | 可答题：返回的来源里有没有期望文档 |
| accurate | 可答题：`glm-4-flash` 裁判对照「期望要点」判 1/0 |
| citation_ok | 回答里标了 `[编号]` 且引用资料能支持答案（裁判判） |
| 拒答正确率 | 该拒的 6 题确实拒答 + 该答的没被误拒 |

## 2. 题库

- **基础 24 题**：18 可答（每题给期望文档 + 期望要点，覆盖 20 篇文档里的 18 篇）+ 6 拒答（差旅报销、红烧肉、天气、Nginx HTTPS、pandas 读 Excel、FastAPI 接微信支付）
- **难题 14 题**：11 可答（换说法/考细节，如“子依赖”“pattern 参数”“多请求体参数”）+ 3 拒答（域内未覆盖：CORS、WebSocket、Docker 部署）

## 3. 结果（同一裁判口径；单次运行，裁判 = 答题模型同款，有噪声）

### 难题集（14 题）

| 配置 | hit@5 | accurate | citation_ok | 拒答正确率 | 备注 |
|---|---|---|---|---|---|
| 纯向量 + 提示词 v1 | 100% | 90.9% | 81.8% | 92.9% | **H10 错**：答案段（《依赖项》第 15 段「子依赖」）没被检索到，模型按规则答“没有提到” |
| 混合检索（并集，关键词段排末尾）+ v1 | 100% | 90.9% | 81.8% | 92.9% | 段补进来了但在第 7 位，模型仍漏读 |
| **混合检索（并集，关键词段置前）+ v1** | 100% | **100%** | 81.8% | **100%** | **H10 修好**（未误拒 11/11、拒答 3/3） |

### 基础集（24 题）

| 配置 | hit@5 | accurate | citation_ok | 拒答正确率 | 备注 |
|---|---|---|---|---|---|
| 纯向量 + v1 | 100% | 94.4% | 77.8% | 100% | Q03/Q06/Q08 忘了标 `[编号]`；**Q11 答错** |
| **混合（置前）+ 提示词 v2（严格引用）** | 100% | 94.4% | **94.4%** | 100% | 引用 +16.6pt；Q11 仍错 |

> 早期用旧裁判口径（只看前 3 段、每段 260 字）跑过一次：基础集 accurate 100%、citation 94.4%。后来把 8 段完整给裁判、并收紧引用判定，裁判变严/更易看到被引用段，数字与上表不同；**对照以本节同口径重跑为准**。
>
> **2026-12-26 修订（Q11 不是系统缺陷，是我出题错）**：
> - 旧 Q11“安全与认证工具基于哪些开放标准？”的期望要点 `OpenAPI / OAuth2 / OpenID Connect` 写错了。文档原文是 `02_features_` 的「基于开放标准：OpenAPI 和 JSON Schema」与「安全性及身份验证：OpenAPI 中定义的安全模式（HTTP 基本认证 / OAuth2 / API 密钥）」。模型答「OpenAPI 和 JSON Schema」是对的，被错答案要点判错。
> - 已把 Q11 改为：**「FastAPI 的『安全性及身份验证』特性提到，它支持 OpenAPI 中定义的哪些安全模式？」** 期望要点：HTTP 基本认证 / OAuth2（可用 JWT tokens）/ API 密钥（请求头或查询参数中）；期望文档 `02_features_.md`（旧 results 备份 `*_goldenv1.json`）。
> - 重跑 `base_hybrid_v2`：Q11 模型答出 `apiKey`（查询参数/请求头/cookie）、`http`（Bearer/Basic/Digest）、`oauth2` 等，引用了 `02` 第 5 段；**裁判却仍判 accurate=0（说“未提及 OAuth2”——实际答案里有 `oauth2`）** → 这题实际是对的，94.4% 是裁判误判所致（真实应为 18/18）。仍说明 `glm-4-flash` 做裁判不可靠，下一步需换更强裁判或规则+模型双判。
>
> **2026-12-26 第 2 步：citation_ok 改成「代码正则 + 裁判内容」双判**
> - `w5_eval.py` 新增 `check_citation_format(answer, n_sources)`：至少标一个 `[编号]`，且所有编号都在 `1..n_sources` 内（没标 / 越界如 7 段资料写 `[9]` → 直接 0）；格式通过才看裁判的内容核验。裁判看到的每段证据由 130 字 → 220 字（减少“引用了但裁判没看到”）。
> - 另加 `w3_pg.py` 的 `RETRIEVAL_BACKEND=sqlite` 开关（读本地 `w3_rag.db` 同样 382 段）用于**开着 Clash TUN 时也能跑评测**；默认仍是 Neon，网页/登录隔离不变。
> - 重跑（sqlite 后端 + hybrid + v2）：
>   - `base_hybrid_v2_dual`：hit@5 100% · accurate **100%**（Q11 通过）· citation **94.4%**（仅 Q07 回答没标 `[编号]`）· 拒答 100%
>   - `hard_hybrid_dual`：hit@5 100% · accurate **100%** · citation **90.9%**（H04 回答没标 `[编号]`）· 拒答 92.9%（**HR02 WebSocket 失败**：模型凭通用知识答了实现）
> - 双判的价值：H03（有 `[3]` 但裁判曾误判）在 220 字证据下通过；H04/Q07（裁判说“引用了”但正文确实没标号）被代码规则拦下 → 规则 + 模型双判比单裁判可靠。

## 4. 做了什么改动（已验证、已设默认）

1. **混合检索并集版**（`w3_pg._retrieve_hybrid`）：向量 top5 原样保留 + 关键词重合度最高的 2 段补进来、并**放到前面**；检索范围同样带 `user_id` 隔离。
   - 试过 RRF 融合重排：会把向量第 1 名压下去（29 题里 Q07 掉了），**弃用**。
   - 试过补段排末尾：模型漏读（H10 仍答“没有”），改为置前才生效。
2. **提示词 v2**（`PROMPT_TMPL_V2`）：把“标 `[编号]`”升级为硬要求。
3. `.env` 已写默认值：`RETRIEVAL_MODE=hybrid`、`PROMPT_VERSION=v2`（改完要重启 `uvicorn` 才生效）。
4. 评测鲁棒性：DB 连接重试 3 次、单题异常重试；裁判 `_chat` 3 次重试。

## 5. 留下的坏例子（下一步可继续）

- ~~**Q11（基础）漏答 OAuth2 / OpenID Connect**~~ → **已查明是出题答案错，已修订**（见第 3 节下方 2026-12-26 修订）：不是检索漏段、也不是模型漏看，是我的期望要点写错（旧答案原样留档在 `results_base_hybrid_v2_goldenv1.json`）。
- **裁判是 glm-4-flash**：与答题同款，会误判（例：H03 回答末尾有 `[3]` 且正是 TestClient 文档，裁判仍判 citation_ok=0；新 Q11 答案里有 `oauth2` 却判“未提及 OAuth2”）；双判已把 H03 误判堵住，但仍建议后续换更强模型或按指标拆成规则+模型双判。
- **新的小坏例（dual 跑出来）**：Q07、H04 回答内容对但**没标 `[编号]`**（代码类回答容易漏）→ 可在提示词里加“代码回答末尾也必须补引用编号”；**HR02（WebSocket）拒答不稳定**：文档特性列表里出现过 WebSocket 字样，模型偶尔凭通用知识写实现（跑到这次拒答失败）。
- **rerank、两版 prompt 的单变量严格对照**：本轮只验了「并集混合 + v2」组合；细分实验留给后续。
- **通用改进候选（不是为 Q11 单题硬写的规则）**：召回相邻段 / 父子块（小块命中、送父块给模型）、加 Rerank 重排、换更强裁判。面试可讲“如果给我更多时间我会这么做”，但别为一道题硬凑规则（过拟合题库）。
- 分数为单次运行（temperature 0.2），换一次跑可能 ±1 题；要做严谨结论每题应跑 3 次取均值。

## 6. 复现命令

```powershell
cd "C:\Users\HP\WorkBuddy\2026-12-17-20-12-41\w1-first-api"
uv run python w5_eval.py base_vector       --set base
uv run python w5_eval.py base_hybrid_v2    --set base
uv run python w5_eval.py hard_vector       --set hard
uv run python w5_eval.py hard_hybrid_front --set hard
```
每个 tag 生成 `w5-eval/results_<tag>.json` 与 `report_<tag>.md`。
