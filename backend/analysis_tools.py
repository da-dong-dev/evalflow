"""Run 失败归因的只读工具。

这些工具只读 run / trace / score / dataset，不发起评测、不改数据。
Agent 通过 `execute_tool` 调用，参数经过白名单过滤，结果由调用方截断。
"""
from __future__ import annotations

import json
from typing import Any, Callable

from backend.db import SessionLocal
from backend.gate import evaluate_gate
from backend.models import Dataset, DatasetItem, Run, Score, Trace
from backend.stats import aggregate_run, dataset_comparability

MAX_TRACES = 10
MAX_TEXT = 500


class ToolNotFound(Exception):
    """run 或 baseline 不存在。"""


def _require_run(run_id: int) -> None:
    s = SessionLocal()
    try:
        if s.get(Run, run_id) is None:
            raise ToolNotFound(f"run {run_id} 不存在")
    finally:
        s.close()


def _require_baseline(run_id: int, baseline_run_id: int | None) -> None:
    if baseline_run_id is None:
        return
    s = SessionLocal()
    try:
        if s.get(Run, baseline_run_id) is None:
            raise ToolNotFound(f"baseline run {baseline_run_id} 不存在")
    finally:
        s.close()


def _truncate(text: str | None, limit: int = MAX_TEXT) -> str:
    value = text or ""
    return value if len(value) <= limit else value[:limit] + "…"


def get_run_summary(run_id: int) -> dict[str, Any]:
    _require_run(run_id)
    agg = aggregate_run(run_id)
    return {
        "run_id": run_id,
        "status": agg.get("status"),
        "item_count": agg.get("item_count"),
        "scores": agg.get("scores"),
        "score_coverage": agg.get("score_coverage"),
    }


def get_gate(run_id: int, baseline_run_id: int | None = None) -> dict[str, Any]:
    _require_run(run_id)
    _require_baseline(run_id, baseline_run_id)
    agg = aggregate_run(run_id)
    baseline = aggregate_run(baseline_run_id) if baseline_run_id else None
    result = evaluate_gate(
        agg.get("scores", {}),
        baseline.get("scores") if baseline else None,
        agg.get("score_coverage"),
    )
    return {
        "run_id": run_id,
        "baseline_run_id": baseline_run_id,
        **result,
        "comparability": (
            dataset_comparability(run_id, baseline_run_id) if baseline_run_id else None
        ),
    }


def get_bucket_deltas(run_id: int, baseline_run_id: int | None = None) -> dict[str, Any]:
    _require_run(run_id)
    _require_baseline(run_id, baseline_run_id)
    agg = aggregate_run(run_id)
    baseline = aggregate_run(baseline_run_id) if baseline_run_id else {}
    metrics = list(agg.get("scores", {}).keys())
    a = agg.get("by_bucket", {})
    b = baseline.get("by_bucket", {}) if baseline else {}

    buckets = []
    for bucket in sorted(set(a) | set(b)):
        deltas: dict[str, float] = {}
        for metric in metrics:
            av = a.get(bucket, {}).get(metric)
            bv = b.get(bucket, {}).get(metric)
            if av is not None and bv is not None:
                deltas[metric] = round(av - bv, 4)
        buckets.append(
            {
                "bucket": bucket,
                "count": a.get(bucket, {}).get("count"),
                "scores": {
                    m: a.get(bucket, {}).get(m)
                    for m in metrics
                    if a.get(bucket, {}).get(m) is not None
                },
                "deltas": deltas,
            }
        )
    return {
        "run_id": run_id,
        "baseline_run_id": baseline_run_id,
        "buckets": buckets,
        "comparability": (
            dataset_comparability(run_id, baseline_run_id) if baseline_run_id else None
        ),
    }


def get_low_score_traces(
    run_id: int,
    metric: str | None = None,
    bucket: str | None = None,
    limit: int = MAX_TRACES,
) -> dict[str, Any]:
    _require_run(run_id)
    limit = max(1, min(int(limit or MAX_TRACES), MAX_TRACES))
    metric = metric or "answer_correctness"

    s = SessionLocal()
    try:
        traces = s.query(Trace).filter(Trace.run_id == run_id).all()
        tids = [t.id for t in traces]
        scores: dict[int, dict[str, float | None]] = {}
        if tids:
            for sc in s.query(Score).filter(Score.trace_id.in_(tids)):
                scores.setdefault(sc.trace_id, {})[sc.name] = sc.value
        item_ids = [t.dataset_item_id for t in traces]
        buckets = dict(
            s.query(DatasetItem.id, DatasetItem.bucket).filter(DatasetItem.id.in_(item_ids))
        ) if item_ids else {}
    finally:
        s.close()

    rows = []
    for trace in traces:
        item_scores = scores.get(trace.id, {})
        if metric not in item_scores or item_scores[metric] is None:
            continue
        item_bucket = buckets.get(trace.dataset_item_id, "未分桶")
        if bucket and item_bucket != bucket:
            continue
        rows.append(
            {
                "trace_id": trace.id,
                "bucket": item_bucket,
                "score": item_scores[metric],
                "input": _truncate(trace.input),
                "output": _truncate(trace.output),
                "context": _truncate(trace.retrieved_context),
                "scores": item_scores,
            }
        )

    rows.sort(key=lambda row: row["score"])
    return {
        "run_id": run_id,
        "metric": metric,
        "bucket": bucket,
        "returned": len(rows[:limit]),
        "traces": rows[:limit],
    }


def get_dataset_info(run_id: int) -> dict[str, Any]:
    _require_run(run_id)
    s = SessionLocal()
    try:
        run = s.get(Run, run_id)
        dataset = s.get(Dataset, run.dataset_id) if run and run.dataset_id else None
        items = (
            s.query(DatasetItem).filter(DatasetItem.dataset_id == run.dataset_id).all()
            if dataset
            else []
        )
        bucket_counts: dict[str, int] = {}
        for item in items:
            bucket_counts[item.bucket or "未分桶"] = bucket_counts.get(item.bucket or "未分桶", 0) + 1
        return {
            "run_id": run_id,
            "dataset_id": run.dataset_id if run else None,
            "dataset_name": dataset.name if dataset else None,
            "item_count": len(items),
            "buckets": bucket_counts,
        }
    finally:
        s.close()


_TOOL_FUNCS: dict[str, Callable[..., dict[str, Any]]] = {
    "get_run_summary": get_run_summary,
    "get_gate": get_gate,
    "get_bucket_deltas": get_bucket_deltas,
    "get_low_score_traces": get_low_score_traces,
    "get_dataset_info": get_dataset_info,
}

TOOL_SPECS: dict[str, dict[str, Any]] = {
    "get_run_summary": {
        "description": "查看 run 的状态、整体指标与指标覆盖率。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    "get_gate": {
        "description": "查看门禁结果；传 baseline_run_id 可做相对回归判定。",
        "parameters": {
            "type": "object",
            "properties": {
                "baseline_run_id": {"type": "integer", "description": "可选，对比基线 run id"}
            },
            "required": [],
        },
    },
    "get_bucket_deltas": {
        "description": "按分桶对比指标 delta；不传基线时只返回各桶分数。",
        "parameters": {
            "type": "object",
            "properties": {
                "baseline_run_id": {"type": "integer", "description": "可选，对比基线 run id"}
            },
            "required": [],
        },
    },
    "get_low_score_traces": {
        "description": "取某指标分数最低的样本（问题/回答/证据），用于定位 badcase。",
        "parameters": {
            "type": "object",
            "properties": {
                "metric": {"type": "string"},
                "bucket": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_TRACES},
            },
            "required": [],
        },
    },
    "get_dataset_info": {
        "description": "查看 run 所属数据集名称、样本数和分桶分布。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

_ALLOWED_ARGS: dict[str, set[str]] = {
    name: set(spec["parameters"]["properties"]) for name, spec in TOOL_SPECS.items()
}


def execute_tool(
    name: str,
    args: dict[str, Any] | None,
    *,
    run_id: int,
    baseline_run_id: int | None = None,
) -> dict[str, Any]:
    """白名单执行；never-raises，返回 {ok, code, data|message}。"""
    if name not in _TOOL_FUNCS:
        return {"ok": False, "code": "unknown_tool", "message": f"未知工具 {name}"}

    cleaned = {
        key: value
        for key, value in (args or {}).items()
        if key in _ALLOWED_ARGS[name]
    }
    # baseline 由调用方注入：模型传的同名字段一律丢弃，避免它自己挑一个对比对象
    if "baseline_run_id" in _ALLOWED_ARGS[name]:
        cleaned.pop("baseline_run_id", None)
        if baseline_run_id is not None:
            cleaned["baseline_run_id"] = baseline_run_id

    try:
        data = _TOOL_FUNCS[name](run_id, **cleaned)
    except ToolNotFound as exc:
        return {"ok": False, "code": "not_found", "message": str(exc)}
    except Exception as exc:  # 工具失败不阻断分析
        return {"ok": False, "code": "internal", "message": f"{type(exc).__name__}: {exc}"}

    text = json.dumps(data, ensure_ascii=False)
    if len(text) > 4000:
        data = {"truncated": True, "preview": text[:4000] + "…"}
    return {"ok": True, "code": "ok", "data": data}


def tool_catalog() -> list[dict[str, Any]]:
    """给 Planner/Investigator 的工具目录（不含 handler）。"""
    return [
        {"name": name, **spec}
        for name, spec in TOOL_SPECS.items()
    ]
