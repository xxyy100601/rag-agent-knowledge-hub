"""Neon (PostgreSQL + pgvector) 版 RAG：建表 → 入库 → 提问（含耗时/token/成本日志）。

用法（在 w1-first-api 目录下）：
    uv run python w3_pg.py setup            # 建 chunks 表 + 向量索引
    uv run python w3_pg.py ingest           # 20 篇文档切块 → embedding → 写入 Neon
    uv run python w3_pg.py ask "问题"       # 检索 top5 → 带引用回答；资料没有就拒答
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from openai import OpenAI

from w3_common import DOCS_DIR, chunk_text, embed_texts

ROOT = Path(__file__).resolve().parent
LOGS_DIR = ROOT / "logs"
RAG_LOG_FILE = LOGS_DIR / "rag_requests.jsonl"
load_dotenv(ROOT / ".env")

DSN = os.getenv("DATABASE_URL", "")
DIM = int(os.getenv("EMBEDDING_DIM", "1024"))
TOP_K = 5
MIN_SCORE = 0.30  # 最相似一块低于它 → 拒答

REFUSAL_HINTS = (
    "资料里没有提到",
    "资料里没有找到",
    "资料里没有",
    "没有提到相关内容",
    "没有找到足够相关的依据",
    "未在资料中找到",
    "无法从资料中回答",
)


def _has_valid_citation(text: str, max_idx: int) -> bool:
    """判断回答中是否包含有效的 [编号] 引用（1..max_idx）。"""
    if max_idx <= 0:
        return False
    nums = [int(x) for x in re.findall(r"\[(\d+)\]", text or "")]
    return any(1 <= n <= max_idx for n in nums)


def _is_llm_refusal(text: str, max_idx: int) -> bool:
    """判定模型最终回答是否为明确拒答：命中拒答话术且不含有效引用，避免误伤正常带引用回答。"""
    t = (text or "").strip()
    if not t:
        return False
    if _has_valid_citation(t, max_idx):
        return False
    return any(h in t for h in REFUSAL_HINTS)

# 常见模型单价（元 / 百万 token，(输入, 输出)）；可通过环境变量覆盖
MODEL_PRICE_PER_1M_CNY: dict[str, tuple[float, float]] = {
    "glm-4-flash": (0.0, 0.0),
    "glm-4-air": (1.0, 1.0),
    "glm-4-plus": (50.0, 50.0),
}

PROMPT_TMPL = """你是知识库问答助手。只根据下面【资料】回答用户问题，不要使用资料以外的知识。

规则：
1. 回答中用 [编号] 标注依据，例如 [1]。
2. 资料里没有答案时，只回复「资料里没有提到相关内容。」不要猜。
3. 用简洁中文回答。

【资料】
{context}

【问题】{question}"""

# v2：把「标引用」从建议升级成硬要求（W5 实验：修漏标引用）
PROMPT_TMPL_V2 = """你是知识库问答助手。只根据下面【资料】回答用户问题，不要使用资料以外的知识。

规则：
1. 回答中每一句结论后面都必须用 [编号] 标注依据，例如 [1] 或 [1][3]；没有标 [编号] 的回答视为不合格。
2. 资料里没有答案时，只回复「资料里没有提到相关内容。」不要猜。
3. 用简洁中文回答，不要编造资料之外的内容。

【资料】
{context}

【问题】{question}"""


def _active_prompt() -> str:
    """PROMPT_VERSION=v2 时用更严的引用版提示词；默认 v1。"""
    return PROMPT_TMPL_V2 if os.getenv("PROMPT_VERSION", "v1").strip().lower() == "v2" else PROMPT_TMPL


def _estimate_cost_cny(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """按百万 token 单价估算本次调用成本（人民币元）。"""
    in_price, out_price = MODEL_PRICE_PER_1M_CNY.get(model, (0.0, 0.0))
    if os.getenv("LLM_INPUT_PRICE_PER_1M"):
        in_price = float(os.getenv("LLM_INPUT_PRICE_PER_1M", "0"))
    if os.getenv("LLM_OUTPUT_PRICE_PER_1M"):
        out_price = float(os.getenv("LLM_OUTPUT_PRICE_PER_1M", "0"))
    cost = (prompt_tokens * in_price + completion_tokens * out_price) / 1_000_000
    return round(cost, 6)


def _log_rag_request(record: dict) -> None:
    """把每次问答的耗时/token/成本追加写入 logs/rag_requests.jsonl（失败不影响主流程）。"""
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with RAG_LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def conn() -> psycopg.Connection:
    """连接 Neon；偶发网络抖动/远程唤醒慢时重试 3 次。"""
    last: Exception | None = None
    for i in range(3):
        try:
            return psycopg.connect(DSN, connect_timeout=15)
        except psycopg.OperationalError as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last  # type: ignore[misc]


def setup() -> None:
    """建 vector 扩展、chunks 表、余弦相似度索引。"""
    with conn() as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        c.execute("DROP TABLE IF EXISTS chunks")
        c.execute(
            f"""
            CREATE TABLE chunks (
                id        bigserial PRIMARY KEY,
                doc       text NOT NULL,
                seq       int  NOT NULL,
                content   text NOT NULL,
                embedding vector({DIM}) NOT NULL,
                user_id   bigint                -- NULL = 公共文档；有值 = 该用户私有
            )
            """
        )
        try:
            c.execute(
                "CREATE INDEX chunks_emb_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)"
            )
            print(f"[OK] 表 + hnsw 索引建好（vector({DIM})）")
        except Exception as e:  # 数据少时没有索引也能跑
            print("[WARN] hnsw 索引没建上（数据少也能跑）:", str(e).splitlines()[0])


def ingest_text(doc: str, text: str, user_id: int | None = None) -> int:
    """把一篇文档的文本切块 → 向量化 → 写入 chunks（同名同主的旧块先删，重复上传等于更新）。返回块数。

    user_id=None → 公共文档（人人可搜）；传用户 id → 私有文档（只有本人能搜到）。
    """
    chunks = chunk_text(text)
    if not chunks:
        return 0
    vecs = embed_texts(chunks)
    rows = [(doc, i, c, json.dumps(v), user_id) for i, (c, v) in enumerate(zip(chunks, vecs))]
    with conn() as c:
        # IS NOT DISTINCT FROM：把 NULL 也当作可比较的值（不会误删别人的私有文档）
        c.execute(
            "DELETE FROM chunks WHERE doc = %s AND user_id IS NOT DISTINCT FROM %s",
            (doc, user_id),
        )
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc, seq, content, embedding, user_id) VALUES (%s, %s, %s, %s, %s)",
                rows,
            )
    return len(rows)


def ingest() -> None:
    total = 0
    for f in sorted(DOCS_DIR.glob("*.md")):
        n = ingest_text(f.name, f.read_text(encoding="utf-8"))
        total += n
        print(f"{f.name}: {n} 块")
    print(f"[OK] 共 {total} 块写入 Neon")


def _retrieve_vector(
    question: str, top_k: int = TOP_K, user_id: int | None = None
) -> list[tuple[str, int, str, float]]:
    """把问题向量化，按余弦相似度取最相似的 top_k 段：[(doc, seq, content, score), ...]。

    用户隔离在这一句 SQL 里：user_id=None 只搜公共文档；传了 id 就搜「自己的 + 公共的」。
    """
    qv = json.dumps(embed_texts([question])[0])
    if user_id is None:
        where, params = "WHERE user_id IS NULL", (qv, qv, top_k)
    else:
        where, params = "WHERE (user_id IS NULL OR user_id = %s)", (qv, user_id, qv, top_k)
    with conn() as c:
        return c.execute(
            f"""
            SELECT doc, seq, content, 1 - (embedding <=> %s::vector) AS score
            FROM chunks
            {where}
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            params,
        ).fetchall()


def _tokens(text: str) -> set[str]:
    """粗粒度「小词」：英文/数字词 + 中文连续段的二字切分（bigram）。"""
    t = text.lower()
    words = {w for w in re.findall(r"[a-z0-9_]+", t) if len(w) >= 2}
    runs = re.findall(r"[\u4e00-\u9fff]+", t)
    bigrams = {r[i : i + 2] for r in runs for i in range(len(r) - 1)}
    return words | bigrams


def _retrieve_hybrid(
    question: str, top_k: int = TOP_K, user_id: int | None = None, extra_lex: int = 2
) -> list[tuple[str, int, str, float]]:
    """混合检索（并集版）：向量 top_k 保持不动，再用关键词重合补 extra_lex 段没被找到的块。

    为什么不用 RRF 融合重排：实测 RRF 会把纯向量命中的第 1 名压下去（29 题里掉 1 题）；
    并集策略不挤掉向量结果，又能补回「意思不像、但词对得上」的段（如 H10 的「子依赖」）。
    返回的 score：向量命中的是余弦分；纯关键词补进来的记 0.0。
    """
    vec_hits = _retrieve_vector(question, top_k=top_k, user_id=user_id)
    chosen: list[tuple[str, int]] = [(doc, seq) for doc, seq, _c, _s in vec_hits]
    content_map: dict[tuple[str, int], str] = {(doc, seq): content for doc, seq, content, _s in vec_hits}
    score_map: dict[tuple[str, int], float] = {(doc, seq): score for doc, seq, _c, score in vec_hits}
    need = extra_lex
    if need <= 0:
        return vec_hits

    # 关键词一路：只读可见范围内的块（与向量路同一套 user_id 隔离）
    with conn() as c:
        if user_id is None:
            rows = c.execute("SELECT doc, seq, content FROM chunks WHERE user_id IS NULL").fetchall()
        else:
            rows = c.execute(
                "SELECT doc, seq, content FROM chunks WHERE user_id IS NULL OR user_id = %s",
                (user_id,),
            ).fetchall()

    qt = _tokens(question)
    scored: list[tuple[int, str, int]] = []
    for doc, seq, content in rows:
        overlap = len(qt & _tokens(content))
        if overlap:
            scored.append((overlap, doc, seq))
            content_map.setdefault((doc, seq), content)
    scored.sort(key=lambda x: (-x[0], x[1], x[2]))
    extras: list[tuple[str, int]] = []
    for _o, doc, seq in scored:
        if need <= 0:
            break
        if (doc, seq) not in chosen and (doc, seq) not in extras:
            extras.append((doc, seq))
            need -= 1

    # 补充段放最前面：实测放末尾（第 7 段）时模型容易漏读，说「资料里没有」；
    # 向量 top5 顺序原样排在后面，不丢掉原来的召回。
    ordered = extras + chosen
    return [(doc, seq, content_map[(doc, seq)], score_map.get((doc, seq), 0.0)) for doc, seq in ordered]


def retrieve(
    question: str, top_k: int = TOP_K, user_id: int | None = None
) -> list[tuple[str, int, str, float]]:
    """检索统一入口：RETRIEVAL_MODE=hybrid 用混合检索，默认 vector（纯向量）。"""
    if os.getenv("RETRIEVAL_MODE", "vector").strip().lower() == "hybrid":
        return _retrieve_hybrid(question, top_k=top_k, user_id=user_id)
    return _retrieve_vector(question, top_k=top_k, user_id=user_id)


def answer(question: str, user_id: int | None = None, hits: list | None = None) -> dict:
    """核心：检索 → 评判是否该拒答 → 让模型带资料回答 → 记录耗时/token/成本日志。

    hits 可传已检索好的结果（评测脚本用，避免重复检索一次）。
    """
    t0 = time.perf_counter()
    retrieve_ms = 0
    if hits is None:
        t_ret = time.perf_counter()
        hits = retrieve(question, user_id=user_id)
        retrieve_ms = round((time.perf_counter() - t_ret) * 1000)

    sources = [
        {"i": i + 1, "doc": doc, "seq": seq + 1, "score": round(score, 3)}
        for i, (doc, seq, _content, score) in enumerate(hits)
    ]

    model = os.getenv("LLM_MODEL", "glm-4-flash").strip()
    retrieval_mode = os.getenv("RETRIEVAL_MODE", "vector").strip().lower()
    prompt_version = os.getenv("PROMPT_VERSION", "v1").strip().lower()

    # 阈值看「最像的一块」的余弦分（混合检索时排序可能由关键词抬升，不能拿 hits[0] 的余弦判断）
    if not hits or max(h[3] for h in hits) < MIN_SCORE:
        total_ms = round((time.perf_counter() - t0) * 1000)
        metrics = {
            "retrieve_ms": retrieve_ms,
            "llm_ms": 0,
            "total_ms": total_ms,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost_cny": 0.0,
        }
        _log_rag_request(
            {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "user_id": user_id,
                "model": model,
                "retrieval_mode": retrieval_mode,
                "prompt_version": prompt_version,
                "refused": True,
                "question_len": len(question),
                **metrics,
            }
        )
        return {
            "refused": True,
            "answer": "资料里没有找到足够相关的依据。",
            "sources": [],
            "metrics": metrics,
        }

    context = "\n\n".join(
        f"[{i + 1}] {doc} 第 {seq + 1} 段\n{content}" for i, (doc, seq, content, _s) in enumerate(hits)
    )
    client = OpenAI(api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL"))
    t_llm = time.perf_counter()
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": _active_prompt().format(context=context, question=question)}],
        temperature=0.2,
    )
    llm_ms = round((time.perf_counter() - t_llm) * 1000)
    total_ms = round((time.perf_counter() - t0) * 1000)

    usage = getattr(resp, "usage", None)
    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    total_tokens = int(getattr(usage, "total_tokens", prompt_tokens + completion_tokens) or 0)
    cost_cny = _estimate_cost_cny(model, prompt_tokens, completion_tokens)

    metrics = {
        "retrieve_ms": retrieve_ms,
        "llm_ms": llm_ms,
        "total_ms": total_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cost_cny": cost_cny,
    }

    text = (resp.choices[0].message.content or "").strip()
    refused = _is_llm_refusal(text, len(sources))
    out_sources = [] if refused else sources
    _log_rag_request(
        {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "user_id": user_id,
            "model": model,
            "retrieval_mode": retrieval_mode,
            "prompt_version": prompt_version,
            "refused": refused,
            "question_len": len(question),
            **metrics,
        }
    )

    return {"refused": refused, "answer": text, "sources": out_sources, "metrics": metrics}


def answer_stream(question: str, user_id: int | None = None):
    """流式版 RAG：先检索，再通过 SSE 事件逐段 yield token，最后返回 sources 与 metrics。"""
    t0 = time.perf_counter()
    t_ret = time.perf_counter()
    hits = retrieve(question, user_id=user_id)
    retrieve_ms = round((time.perf_counter() - t_ret) * 1000)

    sources = [
        {
            "i": i + 1,
            "doc": doc,
            "seq": seq + 1,
            "score": round(score, 3),
            "content": content.strip(),
        }
        for i, (doc, seq, content, score) in enumerate(hits)
    ]

    model = os.getenv("LLM_MODEL", "glm-4-flash").strip()
    retrieval_mode = os.getenv("RETRIEVAL_MODE", "vector").strip().lower()
    prompt_version = os.getenv("PROMPT_VERSION", "v1").strip().lower()

    if not hits or max(h[3] for h in hits) < MIN_SCORE:
        total_ms = round((time.perf_counter() - t0) * 1000)
        metrics = {
            "retrieve_ms": retrieve_ms,
            "llm_ms": 0,
            "total_ms": total_ms,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cost_cny": 0.0,
        }
        _log_rag_request(
            {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "user_id": user_id,
                "model": model,
                "retrieval_mode": retrieval_mode,
                "prompt_version": prompt_version,
                "refused": True,
                "question_len": len(question),
                **metrics,
            }
        )
        yield {"type": "token", "text": "资料里没有找到足够相关的依据。"}
        yield {"type": "done", "refused": True, "sources": [], "metrics": metrics}
        return

    context = "\n\n".join(
        f"[{i + 1}] {doc} 第 {seq + 1} 段\n{content}" for i, (doc, seq, content, _s) in enumerate(hits)
    )
    client = OpenAI(api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL"))
    prompt_text = _active_prompt().format(context=context, question=question)

    t_llm = time.perf_counter()
    try:
        stream = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt_text}],
            temperature=0.2,
            stream=True,
            stream_options={"include_usage": True},
        )
    except Exception:
        stream = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt_text}],
            temperature=0.2,
            stream=True,
        )

    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    answer_pieces: list[str] = []

    for chunk in stream:
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            total_tokens = int(getattr(usage, "total_tokens", prompt_tokens + completion_tokens) or 0)
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0], "delta", None)
        text_piece = getattr(delta, "content", None) if delta is not None else None
        if text_piece:
            answer_pieces.append(text_piece)
            yield {"type": "token", "text": text_piece}

    llm_ms = round((time.perf_counter() - t_llm) * 1000)
    total_ms = round((time.perf_counter() - t0) * 1000)
    cost_cny = _estimate_cost_cny(model, prompt_tokens, completion_tokens)

    metrics = {
        "retrieve_ms": retrieve_ms,
        "llm_ms": llm_ms,
        "total_ms": total_ms,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cost_cny": cost_cny,
    }
    full_text = "".join(answer_pieces).strip()
    refused = _is_llm_refusal(full_text, len(sources))
    out_sources = [] if refused else sources
    _log_rag_request(
        {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "user_id": user_id,
            "model": model,
            "retrieval_mode": retrieval_mode,
            "prompt_version": prompt_version,
            "refused": refused,
            "question_len": len(question),
            **metrics,
        }
    )
    yield {"type": "done", "refused": refused, "sources": out_sources, "metrics": metrics}


def ask(question: str) -> None:
    """命令行展示版（只检索一次，同时打印耗时/token/成本）。"""
    result = answer(question)
    m = result["metrics"]
    scores = ", ".join(f"{s['score']:.3f}" for s in result["sources"])
    print("[检索] top 分数:", scores)
    if result["refused"]:
        print("[拒答]", result["answer"])
    else:
        print("\n[回答]\n" + result["answer"])
        print("\n[来源]")
        for s in result["sources"]:
            print(f"[{s['i']}] {s['doc']} 第 {s['seq']} 段  (score {s['score']:.3f})")
    print(
        f"\n[指标] 检索 {m['retrieve_ms']}ms | 模型 {m['llm_ms']}ms | 共 {m['total_ms']}ms "
        f"| token {m['prompt_tokens']}+{m['completion_tokens']}={m['total_tokens']} | 成本 ¥{m['cost_cny']:.6f}"
    )


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "setup":
        setup()
    elif cmd == "ingest":
        ingest()
    elif cmd == "ask":
        q = " ".join(sys.argv[2:]).strip() or input("问题: ").strip()
        if q:
            ask(q)
    else:
        print(__doc__)