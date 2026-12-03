"""Run 失败归因：Planner → Investigator → Writer。

不是自由协商的多 Agent：三个角色有固定 handoff，Investigator 最多 5 步，
工具只读、白名单、参数过滤。任一环节失败返回可读错误，不写库。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from backend.analysis_tools import ToolNotFound, execute_tool, tool_catalog
from backend.config import settings
from backend.db import SessionLocal
from backend.llm import chat, chat_json
from backend.models import Run
from backend.stats import dataset_comparability

MAX_HYPOTHESES = 3
MAX_EVIDENCE_ITEMS = 6
MAX_EVIDENCE_CHARS = 4000


class AnalysisNotFound(Exception):
    """run 或 baseline 不存在。"""


class AnalysisUnavailable(Exception):
    """LLM 不可用/超时。"""


@dataclass
class AnalysisState:
    run_id: int
    baseline_run_id: int | None
    summary: dict[str, Any]
    hypotheses: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)


def _tool_catalog_text() -> str:
    return json.dumps(tool_catalog(), ensure_ascii=False)


def _evidence_text(evidence: list[dict[str, Any]]) -> str:
    chunks = []
    for item in evidence[-MAX_EVIDENCE_ITEMS:]:
        text = json.dumps(item, ensure_ascii=False)
        if len(text) > MAX_EVIDENCE_CHARS:
            text = text[:MAX_EVIDENCE_CHARS] + "…"
        chunks.append(text)
    return "\n".join(chunks) if chunks else "（暂无证据）"


def _run_exists(run_id: int) -> bool:
    s = SessionLocal()
    try:
        return s.get(Run, run_id) is not None
    finally:
        s.close()


def _require_runs(run_id: int, baseline_run_id: int | None) -> None:
    if not _run_exists(run_id):
        raise AnalysisNotFound(f"run {run_id} 不存在")
    if baseline_run_id is not None and not _run_exists(baseline_run_id):
        raise AnalysisNotFound(f"baseline run {baseline_run_id} 不存在")


def _record(
    state: AnalysisState,
    agent: str,
    step: int,
    started: float,
    *,
    tool: str | None = None,
    ok: bool = True,
) -> None:
    state.trace.append(
        {
            "agent": agent,
            "step": step,
            "tool": tool,
            "ok": ok,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
    )


def _planner(state: AnalysisState) -> None:
    started = time.monotonic()
    prompt = f"""你是评测失败归因的规划者。

run 摘要：
{json.dumps(state.summary, ensure_ascii=False)}

可用只读工具：
{_tool_catalog_text()}

请提出最多 {MAX_HYPOTHESES} 条可验证的失败假设，并给出第一步查什么。
只输出 JSON：
{{"hypotheses": ["..."], "first_tool": {{"name": "get_gate", "args": {{}}}}}}
first_tool 可以为 null。"""
    try:
        data = chat_json([{"role": "user", "content": prompt}])
    except Exception as exc:
        raise AnalysisUnavailable(f"planner 调用失败: {type(exc).__name__}") from exc

    if not isinstance(data, dict):
        state.hypotheses = []
        state.trace.append({"agent": "planner", "step": 0, "tool": None, "ok": False,
                            "duration_ms": round((time.monotonic() - started) * 1000)})
        return

    hypotheses = data.get("hypotheses")
    if isinstance(hypotheses, list):
        state.hypotheses = [str(item)[:200] for item in hypotheses[:MAX_HYPOTHESES]]

    first = data.get("first_tool")
    if isinstance(first, dict) and isinstance(first.get("name"), str):
        state.evidence.append(
            {
                "kind": "planned_first_tool",
                "tool": first["name"],
                "args": first.get("args") if isinstance(first.get("args"), dict) else {},
            }
        )
    _record(state, "planner", 0, started)


def _investigator(state: AnalysisState) -> None:
    max_steps = max(1, min(settings.run_analysis_max_steps, 10))
    planned = state.evidence.pop() if state.evidence and state.evidence[-1].get("kind") == "planned_first_tool" else None
    seen_actions: set[str] = set()

    for step in range(1, max_steps + 1):
        step_started = time.monotonic()
        if planned is not None:
            action = {"tool": planned["tool"], "args": planned.get("args") or {}, "reason": "planner 建议"}
            planned = None
        else:
            prompt = f"""你是评测失败归因的调查者。每一步只选一个只读工具，拿证据验证假设。

run 摘要：
{json.dumps(state.summary, ensure_ascii=False)}

假设：
{json.dumps(state.hypotheses, ensure_ascii=False)}

已有证据：
{_evidence_text(state.evidence)}

可用工具：
{_tool_catalog_text()}

如果证据已经足够，输出 {{"done": true}}；否则输出：
{{"tool": "工具名", "args": {{}}, "reason": "为什么查这个"}}
只输出 JSON。"""
            try:
                action = chat_json([{"role": "user", "content": prompt}])
            except Exception as exc:
                raise AnalysisUnavailable(f"investigator 调用失败: {type(exc).__name__}") from exc
            if not isinstance(action, dict) or action.get("done") is True:
                _record(state, "investigator", step, step_started)
                return

        tool = action.get("tool")
        args = action.get("args") if isinstance(action.get("args"), dict) else {}
        if not isinstance(tool, str) or not tool:
            return

        action_key = json.dumps([tool, args], ensure_ascii=False, sort_keys=True)
        if action_key in seen_actions:
            # 同一工具 + 同一参数重复调用只会烧钱，不会带来新证据
            state.evidence.append(
                {"kind": "tool_result", "tool": tool, "reason": "重复调用，已停止", "result": {"ok": False, "code": "duplicate"}}
            )
            _record(state, "investigator", step, step_started, tool=tool, ok=False)
            return
        seen_actions.add(action_key)

        result = execute_tool(
            tool,
            args,
            run_id=state.run_id,
            baseline_run_id=state.baseline_run_id,
        )
        _record(state, "investigator", step, step_started, tool=tool, ok=bool(result.get("ok")))
        state.evidence.append(
            {
                "kind": "tool_result",
                "tool": tool,
                "reason": action.get("reason"),
                "result": result,
            }
        )


def _fallback_report(state: AnalysisState) -> str:
    lines = ["## 结论", "本次分析未能生成完整报告，以下为已收集的数据。", "", "## 证据"]
    if state.hypotheses:
        lines.append("假设：")
        lines.extend(f"- {item}" for item in state.hypotheses)
    for item in state.evidence:
        if item.get("kind") == "tool_result":
            lines.append(f"- {item.get('tool')}: {json.dumps(item.get('result'), ensure_ascii=False)[:400]}")
    return "\n".join(lines)


def _writer(state: AnalysisState) -> str:
    started = time.monotonic()
    prompt = f"""你是评测报告撰写者。根据下面的 run 摘要和证据写一份中文 Markdown 报告。

run 摘要：
{json.dumps(state.summary, ensure_ascii=False)}

假设：
{json.dumps(state.hypotheses, ensure_ascii=False)}

证据：
{_evidence_text(state.evidence)}

要求：
1. 固定四段：## 结论 / ## 证据 / ## 可能原因 / ## 下一步建议；
2. 只引用证据里出现的数字、bucket、run id，不要编造；
3. 如果 comparability.comparable 为 false 或 null，第一段必须说明两次 run 不可直接比较；
4. 不要提出自动修改数据的建议。"""
    try:
        report = chat([{"role": "user", "content": prompt}])
    except Exception as exc:
        raise AnalysisUnavailable(f"writer 调用失败: {type(exc).__name__}") from exc
    _record(state, "writer", 0, started)
    return (report or "").strip() or _fallback_report(state)


def analyze_run(run_id: int, baseline_run_id: int | None = None) -> dict[str, Any]:
    """执行一次只读分析；不存在抛 NotFound，LLM 不可用抛 Unavailable。"""
    _require_runs(run_id, baseline_run_id)
    summary = {"run": execute_tool("get_run_summary", {}, run_id=run_id)["data"]}
    if baseline_run_id is not None:
        summary["baseline"] = execute_tool(
            "get_run_summary", {}, run_id=baseline_run_id
        )["data"]
        summary["comparability"] = dataset_comparability(run_id, baseline_run_id)
        summary["gate"] = execute_tool(
            "get_gate", {}, run_id=run_id, baseline_run_id=baseline_run_id
        )["data"]
    state = AnalysisState(run_id=run_id, baseline_run_id=baseline_run_id, summary=summary)
    try:
        _planner(state)
        _investigator(state)
        report = _writer(state)
    except ToolNotFound as exc:
        raise AnalysisNotFound(str(exc)) from exc
    return {
        "run_id": run_id,
        "baseline_run_id": baseline_run_id,
        "status": "ok",
        "report": report,
        "trace": state.trace,
    }
