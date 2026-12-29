"""W4 第二部分 端到端自检：未登录被拒 → 注册/登录 → A 上传 → A 能问 → B 看不到 → 公共文档仍可问 → 清理。

运行（在 w1-first-api 目录下）：
    uv run python w4_check.py
"""

from __future__ import annotations

import secrets

from fastapi.testclient import TestClient

from w3_api import app
from w3_pg import conn

c = TestClient(app)
tag = secrets.token_hex(3)
ua, ub = f"w4_alice_{tag}", f"w4_bob_{tag}"
doc = f"w4_test_{tag}.md"
secret_phrase = f"星光测试口令 {tag.upper()}"


def h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


try:
    # 1 未登录提问 → 401
    r = c.post("/ask", json={"question": "FastAPI 怎么声明路径参数？"})
    print("1 未登录提问:", r.status_code, r.json().get("detail"))
    assert r.status_code == 401

    # 2 注册 A；重名 409；密码错 401
    ra = c.post("/register", json={"username": ua, "password": "pass1234"})
    print("2 注册 A:", ra.status_code, ra.json().get("username"), "user_id", ra.json().get("user_id"))
    assert ra.status_code == 201 and ra.json()["token"]
    dup = c.post("/register", json={"username": ua, "password": "pass1234"})
    print("  重名注册:", dup.status_code, dup.json().get("detail"))
    assert dup.status_code == 409
    bad = c.post("/login", json={"username": ua, "password": "wrongpass"})
    print("  密码错登录:", bad.status_code, bad.json().get("detail"))
    assert bad.status_code == 401
    ok = c.post("/login", json={"username": ua, "password": "pass1234"})
    print("  正确登录:", ok.status_code, "拿到 token" if ok.json().get("token") else "无 token")
    assert ok.status_code == 200 and ok.json()["token"]

    # 3 B 注册
    rb = c.post("/register", json={"username": ub, "password": "pass1234"})
    tb = rb.json()["token"]

    # 4 A 上传私有文档
    text = f"公司内部测试文档：{secret_phrase}，只给 A 看，B 不允许检索到。\n\n" * 4
    up = c.post("/upload", files={"file": (doc, text.encode("utf-8"), "text/markdown")},
                headers=h(ra.json()["token"]))
    print("3 A 上传:", up.status_code, up.json())
    assert up.status_code == 200

    # 5 A 问自己的文档 → 能答
    da = c.post("/ask", json={"question": "星光测试口令是什么？"}, headers=h(ra.json()["token"])).json()
    top = da["sources"][0]["doc"] if da["sources"] else None
    print("4 A 问自己的文档: refused=", da["refused"], "|", da["answer"][:60].replace("\n", " "), "| top1 来源:", top)
    assert not da["refused"] and top == doc

    # 6 B 问同一句 → 看不到 A 的文档（应拒答）
    db = c.post("/ask", json={"question": "星光测试口令是什么？"}, headers=h(tb)).json()
    print("5 B 问同一句: refused=", db["refused"], "|", db["answer"][:50].replace("\n", " "),
          "| 来源含 A 的文档?", any(s["doc"] == doc for s in db["sources"]))
    assert not any(s["doc"] == doc for s in db["sources"])
    assert db["refused"] or "没有提到" in db["answer"] or "没有找到" in db["answer"]

    # 7 B 问公共文档 → 仍能答
    dc = c.post("/ask", json={"question": "FastAPI 怎么声明路径参数？"}, headers=h(tb)).json()
    print("6 B 问公共文档: refused=", dc["refused"], "| top1 来源:", dc["sources"][0]["doc"] if dc["sources"] else None)
    assert not dc["refused"]

    # 8 /me 与坏 token
    me = c.get("/me", headers=h(tb))
    print("7 /me:", me.status_code, me.json())
    bt = c.post("/ask", json={"question": "x"}, headers=h("bad.token.here"))
    print("8 坏 token:", bt.status_code, bt.json().get("detail"))
    assert bt.status_code == 401

    print("\n[OK] W4 全部通过")
finally:
    with conn() as cx:
        cx.execute("DELETE FROM chunks WHERE doc = %s", (doc,))
        cx.execute("DELETE FROM users WHERE username = ANY(%s)", ([ua, ub],))
    print("已清理测试数据（用户与测试文档）")
