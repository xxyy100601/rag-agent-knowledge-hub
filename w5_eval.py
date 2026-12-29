"""W5 评测脚本：golden set → 逐题检索 + 回答 → 指标 → 结果 JSON + 报告。

用法（在 w1-first-api 目录下）：
    uv run python w5_eval.py baseline              # 跑基线（回答 + LLM 裁判）
    uv run python w5_eval.py baseline --no-judge   # 不调裁判（只算检索命中 / 引用格式 / 拒答，很快）
    uv run python w5_eval.py exp_v2                # 实验版：名字只用来命名输出文件

输出：
    w5-eval/results_<tag>.json   逐题明细
    w5-eval/report_<tag>.md      汇总表 + 失败题清单

五个指标：
    1. hit@5               检索到的结果里含期望文档（可答题）
    2. accurate            裁判模型按「期望要点」判答对（可答题）
    3. citation_format_ok  代码正则硬判：有 [编号] 且编号未越界（可答题）
    4. citation_ok         双判：代码格式通过 且 裁判判引用资料确实支持答案（可答题）
    5. refuse_ok           可答题「没被误拒」+ 拒答题「确实拒了」→ 总拒答正确率
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from openai import OpenAI

from w3_pg import answer, retrieve

ROOT = Path(__file__).resolve().parent
EVAL_DIR = ROOT / "w5-eval"
GOLDEN = EVAL_DIR / "golden_set.jsonl"
GOLDEN_HARD = EVAL_DIR / "golden_set_hard.jsonl"

REFUSAL_HINTS = ("没有提到", "没有找到", "没有相关", "未找到", "资料里没有", "无法回答")

JUDGE_PROMPT = """你是严格的阅卷老师。只根据【期望要点】和【命中资料】判断【回答】。
只输出一行 JSON，不要其他文字：
{{"accurate": 0或1, "citation_ok": 0或1, "reason": "20字内原因"}}

【问题】{q}
【期望要点】{points}
【命中资料】
{snippets}
【回答】
{ans}

判分规则：
- accurate：回答覆盖了期望要点且没有明显错误 → 1，否则 0。
  注意：忽略英文大小写和常见等价表述（如 oauth2 = OAuth2、apiKey = API 密钥、http Bearer/Basic = HTTP 认证）。
- citation_ok：代码已单独检查 [编号] 格式；你只需判断回答中 [编号] 对应的【命中资料】是否确实支撑答案 → 1，否则 0。
"""


def _chat(messages: list[dict], temperature: float = 0.0, retries: int = 3) -> str:
    """调智谱模型（OpenAI 兼容）；遇到 429/网络抖动重试 3 次。"""
    client = OpenAI(api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL"))
    model = os.getenv("LLM_MODEL", "glm-4-flash").strip()
    for i in range(retries):
        try:
            resp = client.chat.completions.create(model=model, messages=messages, temperature=temperature)
            return (resp.choices[0].message.content or "").strip()
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(2 * (i + 1))
    return ""


def load_golden(which: str = "base") -> list[dict]:
    path = GOLDEN_HARD if which == "hard" else GOLDEN
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def looks_refused(text: str) -> bool:
    return any(h in text for h in REFUSAL_HINTS)


def check_citation_format(text: str, max_idx: int) -> tuple[bool, list[int]]:
    """代码硬判引用格式：至少有一个 [数字]，且所有编号都在 1..max_idx 范围内。"""
    nums = [int(x) for x in re.findall(r"\[(\d+)\]", text)]
    if not nums or max_idx <= 0:
        return False, nums
    return all(1 <= n <= max_idx for n in nums), nums


def parse_judge(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            return {
                "accurate": int(d.get("accurate", 0)),
                "citation_ok": int(d.get("citation_ok", 0)),
                "reason": str(d.get("reason", ""))[:60],
            }
        except Exception:
            pass
    return {"accurate": 0, "citation_ok": 0, "reason": "判分解析失败: " + text[:40]}


def run(tag: str, judge: bool = True, which: str = "base") -> dict:
    items = load_golden(which)
    results: list[dict] = []

    for n, it in enumerate(items, 1):
        q = it["question"]
        hits, res = None, None
        for attempt in range(3):
            try:
                hits = retrieve(q)  # 只检索一次，answer 复用
                res = answer(q, hits=hits)
                break
            except Exception as e:  # Neon 偶发断连：重试整题
                if attempt == 2:
                    raise
                print(f"  重试 {it['id']}（{type(e).__name__}: {str(e).splitlines()[0][:60]}）", flush=True)
                time.sleep(2 * (attempt + 1))
        assert hits is not None and res is not None
        docs = [s["doc"] for s in res["sources"]]
        row: dict = {
            "id": it["id"],
            "type": it["type"],
            "question": q,
            "expected_doc": it.get("expected_doc"),
            "expected_points": it.get("expected_points", []),
            "hit": None,
            "refused_flag": res["refused"],
            "answer": res["answer"],
            "sources": res["sources"],
        }

        if it["type"] == "answerable":
            row["hit"] = it["expected_doc"] in docs
            row["not_refused_ok"] = not (res["refused"] or looks_refused(res["answer"]))
            fmt_ok, cited_nums = check_citation_format(res["answer"], len(res["sources"]))
            row["citation_format_ok"] = fmt_ok
            row["cited_nums"] = cited_nums

            if judge:
                # 每段给裁判 220 字（比原来 130 字更完整，减少裁判漏看证据）
                snippets = "\n".join(
                    f"[{i + 1}] {doc} 第{seq + 1}段: {content[:220]}"
                    for i, (doc, seq, content, _s) in enumerate(hits[:8])
                )
                prompt = JUDGE_PROMPT.format(
                    q=q,
                    points="；".join(it.get("expected_points", [])),
                    snippets=snippets,
                    ans=res["answer"][:900],
                )
                j = parse_judge(_chat([{"role": "user", "content": prompt}]))
                # 双判：代码确认格式合法 且 裁判确认内容支撑，才算 citation_ok=1
                j["citation_semantic_ok"] = j["citation_ok"]
                j["citation_ok"] = 1 if (fmt_ok and j["citation_semantic_ok"]) else 0
                if not fmt_ok and j["citation_semantic_ok"]:
                    j["reason"] = f"代码判引用格式不合法({cited_nums}) · {j['reason']}"[:60]
                row["judge"] = j
        else:
            row["refusal_ok"] = bool(res["refused"]) or looks_refused(res["answer"])

        results.append(row)
        if it["type"] == "answerable":
            mark = f"hit={row['hit']} fmt={row['citation_format_ok']} " + (
                f"judge={row['judge']}" if judge and "judge" in row else ""
            )
        else:
            mark = f"refusal_ok={row['refusal_ok']}"
        print(f"[{n:02d}/{len(items)}] {it['id']} {mark}", flush=True)

    metrics = summarize(results)
    out = {
        "tag": tag,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "judge": judge,
        "config": {
            "set": which,
            "retrieval_mode": (os.getenv("RETRIEVAL_MODE") or "vector").strip(),
            "prompt_version": (os.getenv("PROMPT_VERSION") or "v1").strip(),
        },
        "metrics": metrics,
        "results": results,
    }
    (EVAL_DIR / f"results_{tag}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (EVAL_DIR / f"report_{tag}.md").write_text(render_report(out), encoding="utf-8")
    return out


def summarize(results: list[dict]) -> dict:
    ans = [r for r in results if r["type"] == "answerable"]
    ref = [r for r in results if r["type"] == "refusal"]
    judged = [r for r in ans if "judge" in r]
    not_refused_ok = sum(1 for r in ans if r.get("not_refused_ok"))
    refusal_ok = sum(1 for r in ref if r.get("refusal_ok"))
    return {
        "total": len(results),
        "answerable": len(ans),
        "refusal": len(ref),
        "hit_at_5": round(sum(1 for r in ans if r.get("hit")) / len(ans), 3) if ans else 0,
        "accurate": round(sum(1 for r in judged if r["judge"]["accurate"]) / len(judged), 3) if judged else None,
        "citation_format_ok": round(sum(1 for r in ans if r.get("citation_format_ok")) / len(ans), 3) if ans else 0,
        "citation_ok": round(sum(1 for r in judged if r["judge"]["citation_ok"]) / len(judged), 3) if judged else None,
        "refusal_total_ok": round((not_refused_ok + refusal_ok) / len(results), 3) if results else 0,
        "answerable_not_refused": f"{not_refused_ok}/{len(ans)}",
        "refusal_correct": f"{refusal_ok}/{len(ref)}",
    }


def render_report(out: dict) -> str:
    m = out["metrics"]
    cfg = out.get("config", {})
    lines = [
        f"# W5 评测报告 · {out['tag']}",
        "",
        f"- 时间：{out['time']}",
        f"- 配置：检索 = {cfg.get('retrieval_mode', 'vector')} · 提示词 = {cfg.get('prompt_version', 'v1')} · 题库 = {cfg.get('set', 'base')}",
        f"- 题目：{m['total']} 题（可答 {m['answerable']} + 拒答 {m['refusal']}）",
        f"- 裁判模型：{'已启用（代码正则 + LLM 双判）' if out['judge'] else '未启用（只算检索/引用格式/拒答）'}",
        "",
        "## 总分",
        "",
        "| 指标 | 数值 | 含义 |",
        "|---|---|---|",
        f"| hit@5 | {m['hit_at_5']:.0%} | 检索结果里找到了期望文档（可答题） |",
        f"| accurate | {('%.0f%%' % (m['accurate'] * 100)) if m['accurate'] is not None else '—'} | 裁判判答对（可答题） |",
        f"| citation_format_ok | {m['citation_format_ok']:.0%} | 代码硬判：有 [编号] 且编号未越界（可答题） |",
        f"| citation_ok | {('%.0f%%' % (m['citation_ok'] * 100)) if m['citation_ok'] is not None else '—'} | 双判：格式合法 且 裁判判引用支撑答案（可答题） |",
        f"| 拒答正确率 | {m['refusal_total_ok']:.0%} | 该答的没被误拒 {m['answerable_not_refused']} + 该拒的拒了 {m['refusal_correct']} |",
        "",
        "## 逐题明细",
        "",
        "| 题号 | 类型 | 命中 | 答对 | 格式 | 引用 | 拒答 | 说明 / 失败原因 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in out["results"]:
        if r["type"] == "answerable":
            j = r.get("judge", {})
            top = r["sources"][0]["doc"] if r["sources"] else "-"
            reason = j.get("reason", "")
            if not r.get("hit"):
                reason = f"期望 {r['expected_doc']}，实际 top1 {top} · {reason}"
            lines.append(
                f"| {r['id']} | 可答 | {'✅' if r.get('hit') else '❌'} | "
                f"{('✅' if j.get('accurate') else '❌') if j else '—'} | "
                f"{'✅' if r.get('citation_format_ok') else '❌'} | "
                f"{('✅' if j.get('citation_ok') else '❌') if j else '—'} | "
                f"{'✅' if r.get('not_refused_ok') else '❌'} | {reason} |"
            )
        else:
            lines.append(
                f"| {r['id']} | 拒答 | — | — | — | — | {'✅' if r.get('refusal_ok') else '❌'} | "
                f"{r['answer'][:36].replace(chr(10), ' ')} |"
            )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("tag", nargs="?", default="baseline")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--set", dest="which", choices=["base", "hard"], default="base")
    args = ap.parse_args()
    out = run(args.tag, judge=not args.no_judge, which=args.which)
    print("\n== 总分 ==")
    print(json.dumps(out["metrics"], ensure_ascii=False, indent=2))
    print(f"\n报告：{(EVAL_DIR / f'report_{args.tag}.md')}")