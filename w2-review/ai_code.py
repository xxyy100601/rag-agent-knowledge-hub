"""W2 待审代码：AI 给笔记加的『改一条 / 删一条』接口。

背景：W1 已经有 POST /notes（建）和 GET /notes（列）。AI 接着加上了下面两个接口。
这一轮你只读它、找问题、写 w2-review.md —— 先不要改它，也不要问 AI 要答案。
"""

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="notes api · 待审 AI 代码")

_notes: list[dict] = []


class NoteIn(BaseModel):
    title: str
    content: str


class NotePatch(BaseModel):
    title: str | None = None
    content: str | None = None


@app.get("/notes")
def list_notes():
    return _notes


@app.post("/notes")
def create_note(note: NoteIn):
    record = {"id": len(_notes) + 1, "title": note.title, "content": note.content}
    _notes.append(record)
    return record


@app.put("/notes/{note_id}")
def update_note(note_id: int, patch: NotePatch):
    note = _notes[note_id - 1]
    note["title"] = patch.title
    note["content"] = patch.content
    return note


@app.delete("/notes/{note_id}")
def delete_note(note_id: int):
    try:
        _notes.pop(note_id - 1)
        return {"ok": True}
    except Exception:
        return {"ok": True}
