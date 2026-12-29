"""W3 开跑前体检：读 .env，依次测数据库、embedding、聊天模型三样是否通。

用法（在 w1-first-api 目录下）：
    uv run python w3_check.py

三行都出现 [OK] = 可以开始建表入库；哪行报红就把那几行贴给我。
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

load_dotenv()


def need(name: str) -> str:
    """取必填环境变量；还是占位符 / 空着就直接退出。"""
    value = os.getenv(name, "").strip()
    if not value or value.startswith("<"):
        print(f"[FAIL] .env 里的 {name} 还没填好")
        sys.exit(1)
    return value


def check_db() -> None:
    import psycopg

    url = need("DATABASE_URL")
    with psycopg.connect(url, connect_timeout=15) as conn:
        version = conn.execute("SELECT version()").fetchone()[0]
        print("[OK] 数据库连通:", version.split(",")[0])
        has_vector = conn.execute(
            "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"
        ).fetchone()
        if has_vector:
            print("[OK] pgvector 可用")
        else:
            print("[WARN] 没看到 vector 扩展——建表时如果报错把这句话告诉我")


def check_embedding() -> None:
    from openai import OpenAI

    key = os.getenv("EMBEDDING_API_KEY", "").strip() or need("LLM_API_KEY")
    client = OpenAI(api_key=key, base_url=need("EMBEDDING_BASE_URL"))
    model = os.getenv("EMBEDDING_MODEL", "embedding-3").strip()
    dim = int(os.getenv("EMBEDDING_DIM", "1024"))

    resp = client.embeddings.create(model=model, input="测试一下向量化", dimensions=dim)
    vec = resp.data[0].embedding
    print(f"[OK] embedding 正常: model={model}, 维度={len(vec)}（期望 {dim}）")
    print("     前 3 个值:", [round(x, 4) for x in vec[:3]])
    if len(vec) != dim:
        print(f"[WARN] 实际维度 {len(vec)} != EMBEDDING_DIM {dim}，告诉我改成哪个")


def check_chat() -> None:
    from openai import OpenAI

    client = OpenAI(api_key=need("LLM_API_KEY"), base_url=need("LLM_BASE_URL"))
    model = os.getenv("LLM_MODEL", "glm-4.7-flash").strip()

    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "只回复两个字：收到"}],
        max_tokens=20,
    )
    print(f"[OK] 聊天模型正常: model={model}, 回复={resp.choices[0].message.content!r}")


if __name__ == "__main__":
    print("== 1/3 数据库 ==")
    check_db()
    print("== 2/3 embedding ==")
    check_embedding()
    print("== 3/3 聊天模型 ==")
    check_chat()
    print("\n全部通过 → 回我一声，下一步：建表 + 把 20 篇文档入库。")
