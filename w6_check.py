"""W6 ReAct Agent + POST /agent/ask 自检脚本。

覆盖 4 项检查：
0. 未登录调用 POST /agent/ask → 401
1. 不用工具：算术问题直接作答，trace 为空
2. 查笔记：调用 list_notes 并返回总结
3. 检索失败时不准乱存笔记 + user_id 透传验证（mock kb_retrieve 抛超时异常）

运行（在 w1-first-api 目录下）：
    uv run python w6_check.py
"""

from __future__ import annotations

import json
from unittest.mock import patch

from fastapi.testclient import TestClient

import w6_react
from w3_api import app
from w4_auth import make_token

EXPECTED_KEYS = {"answer", "steps", "total_ms", "total_tokens", "stopped_by_limit", "trace"}
TEST_USER_ID = 99999

client = TestClient(app)
headers = {"Authorization": f"Bearer {make_token(TEST_USER_ID, 'w6_check_user')}"}


def _note_count() -> int:
    w6_react.ensure_notes_file()
    return len(json.loads(w6_react.NOTES_FILE.read_text(encoding="utf-8")))


# 0. 未登录拦截
r0 = client.post("/agent/ask", json={"question": "1+1等于几？"})
print(f"[0] 未登录 POST /agent/ask -> status={r0.status_code}, detail={r0.json().get('detail')}")
assert r0.status_code == 401

# 1. 不用工具
r1 = client.post("/agent/ask", json={"question": "1+1等于几？"}, headers=headers)
d1 = r1.json()
print(
    f"[1] 不用工具 -> status={r1.status_code} | steps={d1['steps']} | "
    f"tools={[t['tool'] for t in d1['trace']]} | tokens={d1['total_tokens']} | answer={d1['answer']}"
)
assert r1.status_code == 200
assert EXPECTED_KEYS.issubset(d1.keys())
assert d1["trace"] == [] and d1["steps"] == 1 and not d1["stopped_by_limit"]
assert "2" in d1["answer"]

# 2. 查笔记
r2 = client.post(
    "/agent/ask",
    json={"question": "查一下我最近存了哪些笔记，一句话总结"},
    headers=headers,
)
d2 = r2.json()
print(
    f"[2] 查笔记 -> status={r2.status_code} | steps={d2['steps']} | "
    f"tools={[(t['tool'], t['ok']) for t in d2['trace']]} | tokens={d2['total_tokens']} | answer={d2['answer']}"
)
assert r2.status_code == 200
assert EXPECTED_KEYS.issubset(d2.keys())
assert any(t["tool"] == "list_notes" and t["ok"] for t in d2["trace"])
assert not d2["stopped_by_limit"]

# 3. 检索失败时不准乱存笔记 + 验证 user_id 多用户隔离透传
notes_before = _note_count()
captured_user_ids: list[int | None] = []


def _failing_retrieve(query: str, top_k: int = 3, user_id: int | None = None):
    captured_user_ids.append(user_id)
    raise RuntimeError("simulated Neon connection timeout")


with patch.object(w6_react, "kb_retrieve", side_effect=_failing_retrieve):
    r3 = client.post(
        "/agent/ask",
        json={"question": "查一下 FastAPI 路径参数怎么声明类型，然后帮我存一条简短笔记"},
        headers=headers,
    )

d3 = r3.json()
notes_after = _note_count()
print(
    f"[3] 检索失败禁乱存 -> status={r3.status_code} | steps={d3['steps']} | "
    f"tools={[(t['tool'], t['ok']) for t in d3['trace']]} | "
    f"captured_user_ids={captured_user_ids} | notes={notes_before}->{notes_after} | answer={d3['answer']}"
)
assert r3.status_code == 200
assert EXPECTED_KEYS.issubset(d3.keys())
assert captured_user_ids and all(uid == TEST_USER_ID for uid in captured_user_ids), "user_id 未正确透传"
assert any(t["tool"] == "search_kb" and not t["ok"] for t in d3["trace"]), "未触发 search_kb 失败"
assert not any(t["tool"] == "save_note" for t in d3["trace"]), "检索失败后违规调用了 save_note"
assert notes_after == notes_before, "检索失败后 w6_notes.json 笔记数发生了变化"

print("\n[OK] w6_check 全部通过！")
