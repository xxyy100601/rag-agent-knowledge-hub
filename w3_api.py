"""W6 网页版：登录 + 文档上传 + 流式知识库问答（SSE）+ ReAct Agent 助手（含写操作人工确认 HITL）。

启动（在 w1-first-api 目录下）：
    uv run uvicorn w3_api:app --reload
然后浏览器打开：
    http://127.0.0.1:8000/        （前端页面：登录 → 上传文档 → 流式问答 / Agent 助手）
    http://127.0.0.1:8000/docs    （接口文档，右上角 Authorize 可填 Bearer token 试）
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from w3_pg import answer, answer_stream, ingest_text
from w4_auth import AuthError, decode_token, login, register
from w6_react import run_agent, save_note

ROOT = Path(__file__).resolve().parent
INDEX_HTML = ROOT / "static" / "index.html"

app = FastAPI(title="W6 知识库问答与 Agent 助手")


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class AuthIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AgentConfirmIn(BaseModel):
    tool: Literal["save_note"] = "save_note"
    title: str = Field(..., min_length=1, max_length=100)
    content: str = Field(..., min_length=1, max_length=2000)


def current_user(authorization: str | None = Header(default=None)) -> dict:
    """从请求头 Authorization: Bearer <token> 解出当前用户；没有/过期 → 401。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="请先登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    if not payload:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    return {"id": int(payload["sub"]), "username": payload["name"]}


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/register", status_code=201)
def register_api(body: AuthIn) -> dict:
    """注册并直接登录：{"username","password"} → {"token","username","user_id"}。"""
    try:
        return register(body.username, body.password)
    except AuthError as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from None


@app.post("/login")
def login_api(body: AuthIn) -> dict:
    """登录：{"username","password"} → {"token","username","user_id"}；错则 401。"""
    try:
        return login(body.username, body.password)
    except AuthError as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from None


@app.get("/me")
def me(user: dict = Depends(current_user)) -> dict:
    """带 token 访问，返回当前是谁（前端用来判断登录状态）。"""
    return user


@app.post("/ask")
def ask_api(payload: AskIn, user: dict = Depends(current_user)) -> dict:
    """登录后提问：只在自己可见的资料（自己的 + 公共的）里检索。"""
    return answer(payload.question, user_id=user["id"])


@app.post("/ask/stream")
def ask_stream_api(payload: AskIn, user: dict = Depends(current_user)) -> StreamingResponse:
    """登录后流式提问（SSE）：逐段推送 token，结束事件返回 sources 与 metrics。"""

    def event_gen():
        try:
            for event in answer_stream(payload.question, user_id=user["id"]):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as e:
            err = {"type": "error", "message": f"{type(e).__name__}: {e}"}
            yield f"data: {json.dumps(err, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/agent/ask")
def agent_ask_api(payload: AskIn, user: dict = Depends(current_user)) -> dict:
    """登录后调用 ReAct Agent：search_kb 传入当前用户 user_id；save_note 需人工确认（HITL）。"""
    return run_agent(
        payload.question,
        user_id=user["id"],
        verbose=False,
        require_confirm_write=True,
    )


@app.post("/agent/confirm")
def agent_confirm_api(payload: AgentConfirmIn, user: dict = Depends(current_user)) -> dict:
    """人工确认（HITL）后真正执行 save_note 写入本地 w6_notes.json。"""
    msg = save_note(payload.title, payload.content)
    return {
        "ok": True,
        "tool": payload.tool,
        "title": payload.title.strip(),
        "content": payload.content.strip(),
        "message": msg,
        "user": user["username"],
    }


MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB 上限，防止超大文件把服务拖死
ALLOWED_SUFFIX = (".md", ".txt", ".pdf")


def extract_text(filename: str, data: bytes) -> str:
    """把上传的文件变成纯文本：PDF 用 pypdf 按页抽字；.md/.txt 直接按 UTF-8 解码。"""
    if filename.lower().endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    return data.decode("utf-8", errors="ignore")


@app.post("/upload")
async def upload(file: UploadFile = File(...), user: dict = Depends(current_user)) -> dict:
    """上传一份文档：读文字 → 切块 → 向量化 → 写进 Neon，归当前用户私有（同名覆盖自己的旧版）。"""
    name = Path(file.filename or "").name  # 只留文件名，防路径穿越（如 ../../x）
    if not name.lower().endswith(ALLOWED_SUFFIX):
        raise HTTPException(status_code=400, detail="只支持 .md / .txt / .pdf")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件是空的")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="文件太大（上限 5MB）")

    text = extract_text(name, data)
    if len(text.strip()) < 30:
        raise HTTPException(status_code=400, detail="没读到文字（扫描版 PDF 不行）")

    chunks = ingest_text(name, text, user_id=user["id"])
    return {"doc": name, "chunks": chunks, "chars": len(text), "user": user["username"]}


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    if not INDEX_HTML.exists():
        raise HTTPException(status_code=500, detail="未找到前端页面 static/index.html")
    return HTMLResponse(INDEX_HTML.read_text(encoding="utf-8"))


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("w3_api:app", host="0.0.0.0", port=port)
