"""W3 第一步：把 data/docs 的文档切块 → 向量化 → 存入 w3_rag.db（SQLite）。

用法：uv run python w3_ingest.py
"""

from __future__ import annotations

import json

from w3_common import DB_PATH, DOCS_DIR, chunk_text, connect, embed_texts


def main() -> None:
    files = sorted(DOCS_DIR.glob("*.md"))
    if not files:
        raise SystemExit(f"没找到文档：{DOCS_DIR}")

    conn = connect()
    conn.execute("DELETE FROM chunks")  # 每次重新全量入库
    total = 0
    for f in files:
        text = f.read_text(encoding="utf-8")
        chunks = chunk_text(text)
        vectors = embed_texts(chunks)
        conn.executemany(
            "INSERT INTO chunks(doc, seq, content, embedding) VALUES (?, ?, ?, ?)",
            [(f.name, i, c, json.dumps(v)) for i, (c, v) in enumerate(zip(chunks, vectors))],
        )
        conn.commit()
        total += len(chunks)
        print(f"{f.name}: {len(chunks)} 块")
    print(f"\n共 {total} 块，写入 {DB_PATH.name}")


if __name__ == "__main__":
    main()
