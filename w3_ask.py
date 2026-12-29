"""W3 第二步：提问 → 检索最相似的几段 → 让模型带引用回答；资料里没有就拒答。

用法：
    uv run python w3_ask.py "FastAPI 怎么声明路径参数？"
"""

from __future__ import annotations

import json
import os
import sys

from openai import OpenAI

from w3_common import connect, cosine, embed_texts

TOP_K = 5
MIN_SCORE = 0.30  # 最相似的一段低于这个分数 → 当成"资料里没有"


def retrieve(question: str, top_k: int = TOP_K) -> list[tuple[float, str, int, str]]:
    """返回 [(相似度, 文档名, 段号, 正文), ...]，按相似度从高到低。"""
    qvec = embed_texts([question])[0]
    rows = connect().execute("SELECT doc, seq, content, embedding FROM chunks").fetchall()
    scored = [(cosine(qvec, json.loads(emb)), doc, seq, content) for doc, seq, content, emb in rows]
    scored.sort(reverse=True, key=lambda t: t[0])
    return scored[:top_k]


def ask(question: str) -> None:
    hits = retrieve(question)
    print("[检索] top 分数:", ", ".join(f"{s:.3f}" for s, *_ in hits))

    if not hits or hits[0][0] < MIN_SCORE:
        print("[拒答] 资料里没有找到足够相关的依据。")
        return

    context = "\n\n".join(
        f"[{i + 1}] {doc} 第 {seq + 1} 段\n{content}" for i, (_, doc, seq, content) in enumerate(hits)
    )
    prompt = f"""你是知识库问答助手。只根据下面【资料】回答用户问题，不要使用资料以外的知识。

规则：
1. 回答中用 [编号] 标注依据，例如 [1]。
2. 资料里没有答案时，只回复「资料里没有提到相关内容。」不要猜。
3. 用简洁中文回答。

【资料】
{context}

【问题】{question}"""

    client = OpenAI(api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL"))
    resp = client.chat.completions.create(
        model=os.getenv("LLM_MODEL", "glm-4-flash").strip(),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
    )
    print("\n[回答]\n" + resp.choices[0].message.content.strip())
    print("\n[来源]")
    for i, (score, doc, seq, _content) in enumerate(hits):
        print(f"[{i + 1}] {doc} 第 {seq + 1} 段  (score {score:.3f})")


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]).strip() or input("问题: ").strip()
    if q:
        ask(q)
