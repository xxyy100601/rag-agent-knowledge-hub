"""不套框架的最小 ReAct Agent（原生 OpenAI Tool Calling 循环）。

特性：
- 3 个真实工具：search_kb(query)、list_notes(limit=5)、save_note(title, content)
- 3 道护栏：MAX_STEPS=5 防死循环、Pydantic 严格校验入参、工具执行全包 try/except
- 支持多用户隔离（user_id 由调用方注入，不暴露给模型）
- 每步打印调用轨迹（工具名、参数、耗时、返回摘要）与最终统计（步数、总耗时、总 token）

用法（在 w1-first-api 目录下）：
    uv run python w6_react.py "1+1等于几？"
    uv run python w6_react.py "查一下我最近存了哪些笔记，一句话总结"
    uv run python w6_react.py "查一下 FastAPI 路径参数怎么声明类型，然后帮我存一条简短笔记"
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from w3_pg import retrieve as kb_retrieve

ROOT = Path(__file__).resolve().parent
NOTES_FILE = ROOT / "w6_notes.json"
MAX_STEPS = 5

load_dotenv(ROOT / ".env")

SYSTEM_PROMPT = """你是一个严谨的 ReAct 助手，可以按需调用工具解决问题。

可用工具：
1. search_kb(query)：检索本地技术文档知识库（包含 FastAPI 等资料）。
2. list_notes(limit=5)：查看用户最近保存的本地笔记（用户未指定具体条数时默认传 5）。
3. save_note(title, content)：保存一条新笔记到本地。

必须严格遵守的规则：
- 简单常识、算术或无需外部信息的问题，直接回答，不要多余调用工具。
- 需要查资料或笔记时，先调用对应工具获取事实，再根据工具返回结果回答。
- 如果用户要求查资料并存笔记，必须先调用 search_kb 获取准确内容，再调用 save_note 保存，最后给出简洁回复。
- 当 search_kb 返回错误或未查到内容时，禁止凭记忆编造答案，也禁止调用 save_note 写入未经查证的内容，必须直接告诉用户检索失败。
- 用简洁清晰的中文作答。"""

DEFAULT_SAMPLE_NOTES: list[dict[str, Any]] = [
    {
        "id": 1,
        "title": "RAG 混合检索复盘",
        "content": "向量检索 top5 搭配关键词并集补齐，可以有效召回字面匹配但语义距离较远的段落。",
        "created_at": "2026-12-25 20:00:00",
    },
    {
        "id": 2,
        "title": "Prompt 迭代原则",
        "content": "每次只改一个变量并用固定评测集对比指标，避免凭感觉调提示词。",
        "created_at": "2026-12-26 16:30:00",
    },
]


# ---------------------------------------------------------------------------
# 笔记存储（首次运行自动建 2 条示例笔记）
# ---------------------------------------------------------------------------


def ensure_notes_file() -> None:
    """首次运行若 w6_notes.json 不存在，自动创建并写入 2 条示例笔记。"""
    if not NOTES_FILE.exists():
        NOTES_FILE.write_text(
            json.dumps(DEFAULT_SAMPLE_NOTES, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _load_notes() -> list[dict[str, Any]]:
    ensure_notes_file()
    raw = NOTES_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("w6_notes.json 格式异常，期望为 JSON 数组")
    return data


def _save_notes(notes: list[dict[str, Any]]) -> None:
    NOTES_FILE.write_text(
        json.dumps(notes, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# 护栏 2：Pydantic 严格校验工具入参模型
# ---------------------------------------------------------------------------


class SearchKBArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(..., min_length=1, max_length=500, description="要在知识库中检索的问题或关键词")


class ListNotesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=5, ge=1, le=50, description="最多返回最近多少条笔记；用户未指定条数时默认传 5")


class SaveNoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=1, max_length=100, description="笔记标题")
    content: str = Field(..., min_length=1, max_length=2000, description="笔记正文内容")


# ---------------------------------------------------------------------------
# 3 个真实工具实现
# ---------------------------------------------------------------------------


def search_kb(query: str, user_id: int | None = None) -> str:
    """复用 w3_pg.retrieve 检索知识库（带 user_id 多用户隔离），返回格式化片段。"""
    hits = kb_retrieve(query, top_k=3, user_id=user_id)
    if not hits:
        return "[检索未命中] 知识库未检索到相关内容。请勿凭记忆编造答案，也不要调用 save_note，直接告知用户未查到相关资料。"
    lines: list[str] = []
    for idx, (doc, seq, content, score) in enumerate(hits, start=1):
        snippet = content.strip()
        if len(snippet) > 400:
            snippet = snippet[:400] + "..."
        lines.append(f"[{idx}] {doc} 第 {seq + 1} 段 (score={score:.3f})\n{snippet}")
    return "\n\n".join(lines)


def list_notes(limit: int = 5) -> str:
    """读取 w6_notes.json，返回最近的 limit 条笔记。"""
    notes = _load_notes()
    if not notes:
        return "当前还没有任何笔记。"
    recent = list(reversed(notes[-limit:]))
    lines = [
        f"- #{n.get('id')} [{n.get('created_at', '')}] {n.get('title', '')}：{n.get('content', '')}"
        for n in recent
    ]
    return f"共 {len(notes)} 条笔记，展示最近 {len(recent)} 条：\n" + "\n".join(lines)


def save_note(title: str, content: str) -> str:
    """向 w6_notes.json 追加一条笔记并返回保存结果。"""
    notes = _load_notes()
    next_id = max((int(n.get("id", 0)) for n in notes), default=0) + 1
    note = {
        "id": next_id,
        "title": title.strip(),
        "content": content.strip(),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    notes.append(note)
    _save_notes(notes)
    return f"已保存笔记 #{next_id}：《{note['title']}》（当前共 {len(notes)} 条笔记）"


# ---------------------------------------------------------------------------
# 工具注册表 & OpenAI Function Calling Schema
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable[..., str]
    needs_user_id: bool = False

    def to_openai_schema(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


TOOL_REGISTRY: dict[str, ToolSpec] = {
    "search_kb": ToolSpec(
        name="search_kb",
        description="检索本地技术知识库（基于 w3_pg.retrieve），查找 FastAPI 等文档资料。",
        args_model=SearchKBArgs,
        func=search_kb,
        needs_user_id=True,
    ),
    "list_notes": ToolSpec(
        name="list_notes",
        description="查看本地 w6_notes.json 中最近保存的笔记列表。",
        args_model=ListNotesArgs,
        func=list_notes,
    ),
    "save_note": ToolSpec(
        name="save_note",
        description="保存一条新的笔记（标题 + 正文）到本地 w6_notes.json。",
        args_model=SaveNoteArgs,
        func=save_note,
    ),
}

OPENAI_TOOLS = [spec.to_openai_schema() for spec in TOOL_REGISTRY.values()]


def _summarize(text: str, max_len: int = 100) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= max_len else one_line[:max_len] + "..."


def execute_tool(
    name: str,
    raw_arguments: str,
    *,
    user_id: int | None = None,
) -> tuple[str, dict[str, Any] | str, int, bool]:
    """护栏 2 + 护栏 3：Pydantic 严格校验入参 + try/except 兜底执行，永不崩溃。

    返回：(工具输出文本, 解析后的参数, 耗时ms, 是否成功)
    """
    t0 = time.perf_counter()
    parsed_for_log: dict[str, Any] | str = raw_arguments
    try:
        spec = TOOL_REGISTRY.get(name)
        if spec is None:
            raise KeyError(f"未知工具: {name}")

        raw_obj = json.loads(raw_arguments) if raw_arguments and raw_arguments.strip() else {}
        if not isinstance(raw_obj, dict):
            raise ValueError("工具参数必须是 JSON 对象")

        validated = spec.args_model.model_validate(raw_obj)
        kwargs = validated.model_dump()
        parsed_for_log = kwargs

        if spec.needs_user_id:
            output = spec.func(**kwargs, user_id=user_id)
        else:
            output = spec.func(**kwargs)
        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        return str(output), parsed_for_log, elapsed_ms, True
    except ValidationError as e:
        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}"
            for err in e.errors()
        )
        err_msg = f"参数校验失败（请按要求修正后重试）: {details}"
        return err_msg, parsed_for_log, elapsed_ms, False
    except Exception as e:
        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        err_msg = f"工具执行异常（{type(e).__name__}）: {e}"
        if name == "search_kb":
            err_msg += "。严格禁止凭记忆编造答案，也禁止调用 save_note，请直接回复用户知识库检索失败。"
        return err_msg, parsed_for_log, elapsed_ms, False


# ---------------------------------------------------------------------------
# 最小 ReAct 主循环（护栏 1：MAX_STEPS=5）
# ---------------------------------------------------------------------------


def run_agent(
    question: str,
    *,
    user_id: int | None = None,
    verbose: bool = True,
    require_confirm_write: bool = False,
) -> dict[str, Any]:
    """执行 ReAct 循环并返回结构化结果（供 CLI 与 FastAPI 接口复用）。

    当 require_confirm_write=True 时，准备执行 save_note 前会暂停写入，
    通过 pending_action 返回待确认内容，由用户点击确认后调用 /agent/confirm 真正落盘。
    """
    ensure_notes_file()

    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    model = os.getenv("LLM_MODEL", "glm-4-flash").strip() or "glm-4-flash"

    if not api_key:
        raise RuntimeError("未读取到 LLM_API_KEY，请检查 .env 配置")

    client = OpenAI(api_key=api_key, base_url=base_url or None)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    total_t0 = time.perf_counter()
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    tool_call_count = 0
    steps_used = 0
    stopped_by_limit = False
    kb_failed = False
    pending_action: dict[str, Any] | None = None
    final_answer = ""
    trace: list[dict[str, Any]] = []

    if verbose:
        print(f"[问题] {question}")
        print(f"[配置] model={model} | max_steps={MAX_STEPS} | user_id={user_id}")
        print("-" * 60)

    for step in range(1, MAX_STEPS + 1):
        steps_used = step
        step_t0 = time.perf_counter()
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=OPENAI_TOOLS,
            tool_choice="auto",
            temperature=0.2,
        )
        llm_ms = round((time.perf_counter() - step_t0) * 1000)

        usage = getattr(resp, "usage", None)
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        t_tok = int(getattr(usage, "total_tokens", p_tok + c_tok) or 0)
        prompt_tokens += p_tok
        completion_tokens += c_tok
        total_tokens += t_tok

        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            final_answer = (msg.content or "").strip()
            if verbose:
                print(f"[Step {step}] LLM 直接作答 | 耗时 {llm_ms}ms | token {p_tok}+{c_tok}={t_tok}")
            break

        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    },
                }
                for tc in tool_calls
            ],
        }
        messages.append(assistant_msg)
        if verbose:
            print(
                f"[Step {step}] LLM 决定调用 {len(tool_calls)} 个工具 | "
                f"思考耗时 {llm_ms}ms | token {p_tok}+{c_tok}={t_tok}"
            )

        for tc in tool_calls:
            tool_call_count += 1
            fn_name = tc.function.name
            raw_args = tc.function.arguments or "{}"

            if kb_failed and fn_name == "save_note":
                result_text = "已拦截 save_note：此前 search_kb 检索失败或未查到内容，禁止写入未经查证的笔记，请直接告知用户检索失败。"
                parsed_args: dict[str, Any] | str = raw_args
                tool_ms = 0
                ok = False
            elif require_confirm_write and fn_name == "save_note":
                # HITL：先用 Pydantic 校验入参；校验通过则暂不落盘，返回 pending_action 等用户确认
                t_val = time.perf_counter()
                try:
                    raw_obj = json.loads(raw_args) if raw_args and raw_args.strip() else {}
                    if not isinstance(raw_obj, dict):
                        raise ValueError("工具参数必须是 JSON 对象")
                    validated = SaveNoteArgs.model_validate(raw_obj)
                    title = validated.title.strip()
                    content = validated.content.strip()
                    parsed_args = {"title": title, "content": content}
                    tool_ms = round((time.perf_counter() - t_val) * 1000)
                    pending_action = {
                        "tool": "save_note",
                        "title": title,
                        "content": content,
                    }
                    trace.append(
                        {
                            "step": step,
                            "tool": fn_name,
                            "args": parsed_args,
                            "ms": tool_ms,
                            "ok": True,
                            "summary": f"待人工确认保存笔记：《{title}》",
                        }
                    )
                    if verbose:
                        print(f"  -> [Tool:PENDING] {fn_name}({json.dumps(parsed_args, ensure_ascii=False)}) | 等待用户确认")
                    final_answer = (
                        f"{content}\n\n"
                        f"已为你整理好笔记《{title}》，请点击下方「确认保存笔记」完成写入。"
                    )
                    break
                except ValidationError as e:
                    tool_ms = round((time.perf_counter() - t_val) * 1000)
                    details = "; ".join(
                        f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}"
                        for err in e.errors()
                    )
                    result_text = f"参数校验失败（请按要求修正后重试）: {details}"
                    parsed_args = raw_args
                    ok = False
                except Exception as e:
                    tool_ms = round((time.perf_counter() - t_val) * 1000)
                    result_text = f"工具执行异常（{type(e).__name__}）: {e}"
                    parsed_args = raw_args
                    ok = False
            else:
                result_text, parsed_args, tool_ms, ok = execute_tool(
                    fn_name,
                    raw_args,
                    user_id=user_id,
                )
                if fn_name == "search_kb":
                    kb_failed = (not ok) or result_text.startswith("[检索未命中]")
            summary = _summarize(result_text)
            trace.append(
                {
                    "step": step,
                    "tool": fn_name,
                    "args": parsed_args,
                    "ms": tool_ms,
                    "ok": ok,
                    "summary": summary,
                }
            )
            if verbose:
                status = "OK" if ok else "ERR"
                args_str = (
                    json.dumps(parsed_args, ensure_ascii=False)
                    if isinstance(parsed_args, dict)
                    else str(parsed_args)
                )
                print(f"  -> [Tool:{status}] {fn_name}({args_str}) | 耗时 {tool_ms}ms | 摘要: {summary}")
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result_text,
                }
            )
        if pending_action is not None:
            break
    else:
        stopped_by_limit = True
        final_answer = f"已达到最大步数限制（MAX_STEPS={MAX_STEPS}），为防止死循环已中止。"
        if verbose:
            print(f"[护栏触发] {final_answer}")

    total_ms = round((time.perf_counter() - total_t0) * 1000)
    if verbose:
        print("-" * 60)
        print(f"[最终回答]\n{final_answer}")
        print("-" * 60)
        print(
            f"[统计] 步数: {steps_used}/{MAX_STEPS} | 工具调用: {tool_call_count} 次 | "
            f"总耗时: {total_ms}ms | 总 token: {prompt_tokens}+{completion_tokens}={total_tokens}"
        )

    return {
        "answer": final_answer,
        "steps": steps_used,
        "total_ms": total_ms,
        "total_tokens": total_tokens,
        "stopped_by_limit": stopped_by_limit,
        "trace": trace,
        "pending_action": pending_action,
    }


def run_react(question: str, *, user_id: int | None = None) -> str:
    """兼容旧入口，返回最终回答文本。"""
    return run_agent(question, user_id=user_id, verbose=True)["answer"]


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        print('用法: uv run python w6_react.py "你的问题"')
        sys.exit(1)
    run_agent(question, verbose=True)
