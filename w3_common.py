"""W3 公共小工具：配置、SQLite 连接、切块函数、向量化。

这一版先用本地 SQLite 存向量（等你 Neon 好了，把存/查换成 Postgres+pgvector 即可）。
"""

from __future__ import annotations

import math
import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "w3_rag.db"
DOCS_DIR = ROOT / "data" / "docs"

load_dotenv(ROOT / ".env")


def embed_client() -> OpenAI:
    """智谱 embedding 客户端（和聊天同一个 key，或单独一组配置）。"""
    key = os.getenv("EMBEDDING_API_KEY", "").strip() or os.getenv("LLM_API_KEY", "").strip()
    return OpenAI(api_key=key, base_url=os.getenv("EMBEDDING_BASE_URL", "").strip())


def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量把文本变成向量。智谱 embedding-3 单次最多 64 条，这里每批 32 条，稳妥。"""
    client = embed_client()
    model = os.getenv("EMBEDDING_MODEL", "embedding-3").strip()
    dim = int(os.getenv("EMBEDDING_DIM", "1024"))
    result: list[list[float]] = []
    for start in range(0, len(texts), 32):
        batch = texts[start : start + 32]
        resp = client.embeddings.create(model=model, input=batch, dimensions=dim)
        result.extend(item.embedding for item in resp.data)
    return result


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            doc       TEXT NOT NULL,
            seq       INTEGER NOT NULL,
            content   TEXT NOT NULL,
            embedding TEXT NOT NULL
        )
        """
    )
    return conn


def chunk_text(text: str, target: int = 500, overlap: int = 80) -> list[str]:
    """把一篇文档切成若干段：每段约 target 字，相邻段重叠 overlap 字（防止关键句被切断）。"""
    text = "\n".join(line.rstrip() for line in text.splitlines())
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        if len(p) > target:  # 超长段落硬切
            if cur:
                chunks.append(cur)
                cur = ""
            for i in range(0, len(p), target):
                chunks.append(p[i : i + target])
            continue
        if not cur:
            cur = p
        elif len(cur) + len(p) + 2 <= target + 100:
            cur = cur + "\n\n" + p
        else:
            chunks.append(cur)
            cur = (cur[-overlap:] + "\n\n" + p).strip() if overlap else p
    if cur:
        chunks.append(cur)
    return chunks


def cosine(a: list[float], b: list[float]) -> float:
    dot = math.fsum(x * y for x, y in zip(a, b))
    na = math.sqrt(math.fsum(x * x for x in a))
    nb = math.sqrt(math.fsum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
