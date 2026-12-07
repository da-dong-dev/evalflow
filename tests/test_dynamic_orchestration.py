"""Supervisor 动态编排：路由、上限、降级。"""
import json
import uuid

import pytest

from backend import run_analysis
from backend.db import SessionLocal, init_db
from backend.models import Dataset, Run


@pytest.fixture
def run_id():
    init_db()
    s = SessionLocal()
    ds = Dataset(name=f"dynamic-{uuid.uuid4().hex[:6]}", description="")
    s.add(ds)
    s.flush()
    run = Run(dataset_id=ds.id, status="done", config=json.dumps({"dataset_hash": "h", "item_count": 0}))
    s.add(run)
    s.commit()
    rid = run.id
    s.close()
    return rid


def _dynamic(monkeypatch, **kwargs):
    monkeypatch.setattr(run_analysis.settings, "run_analysis_orchestrator", "dynamic")
    for key, value in kwargs.items():
        monkeypatch.setattr(run_analysis.settings, key, value)


def test_supervisor_can_skip_to_dataset_then_writer(run_id, monkeypatch):
    _dynamic(monkeypatch)
    supervisor_calls = {"n": 0}

    def fake_chat_json(messages, temperature=0.0):
        text = messages[-1]["content"]
        if "Supervisor" in text:
            supervisor_calls["n"] += 1
            if supervisor_calls["n"] == 1:
                return {"hypotheses": ["数据集不可比"], "next": "dataset", "reason": "先看题集"}
            return {"next": "writer", "reason": "证据够了"}
        if "dataset specialist" in text:
            return {"done": True}
        raise AssertionError(f"不应调用: {text[:80]}")

    monkeypatch.setattr(run_analysis, "chat_json", fake_chat_json)
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: "## 结论\n报告")

    result = run_analysis.analyze_run(run_id)

    assert result["route"] == ["supervisor", "dataset", "writer"]
    assert [t["agent"] for t in result["trace"]].count("dataset") == 1
    assert all(t["agent"] != "traces" for t in result["trace"])


def test_max_delegations_is_hard_limit(run_id, monkeypatch):
    _dynamic(monkeypatch, run_analysis_max_delegations=2)
    specialist_calls = {"n": 0}

    def fake_chat_json(messages, temperature=0.0):
        text = messages[-1]["content"]
        if "Supervisor" in text:
            return {"next": "gate", "reason": "继续查"}
        specialist_calls["n"] += 1
        return {"tool": "get_run_summary", "args": {}, "reason": "查摘要"}

    monkeypatch.setattr(run_analysis, "chat_json", fake_chat_json)
    monkeypatch.setattr(
        run_analysis, "execute_tool", lambda *a, **k: {"ok": True, "code": "ok", "data": {}}
    )
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: "报告")

    result = run_analysis.analyze_run(run_id)

    assert specialist_calls["n"] == 2
    assert result["route"].count("gate") == 2
    assert result["route"][-1] == "writer"


def test_specialist_failure_does_not_abort(run_id, monkeypatch):
    _dynamic(monkeypatch, run_analysis_max_delegations=1)
    supervisor_calls = {"n": 0}

    def fake_chat_json(messages, temperature=0.0):
        text = messages[-1]["content"]
        if "Supervisor" in text:
            supervisor_calls["n"] += 1
            return {"next": "gate", "reason": "查门禁"}
        if "gate specialist" in text:
            raise RuntimeError("llm down")
        raise AssertionError(f"不应调用: {text[:80]}")

    monkeypatch.setattr(run_analysis, "chat_json", fake_chat_json)
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: "## 结论\n降级报告")

    result = run_analysis.analyze_run(run_id)

    assert result["report"].startswith("## 结论")
    assert result["route"] == ["supervisor", "gate", "writer"]
    assert any(t["agent"] == "gate" and t["ok"] is False for t in result["trace"])


def test_invalid_supervisor_json_uses_fallback(run_id, monkeypatch):
    _dynamic(monkeypatch, run_analysis_max_delegations=2)

    def fake_chat_json(messages, temperature=0.0):
        text = messages[-1]["content"]
        if "Supervisor" in text:
            return None  # 非法 JSON
        return {"done": True}

    monkeypatch.setattr(run_analysis, "chat_json", fake_chat_json)
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: "报告")

    result = run_analysis.analyze_run(run_id)

    # 第一次 fallback 选 gate，第二次选 bucket；随后 writer
    assert result["route"] == ["supervisor", "gate", "bucket", "writer"]
    assert result["trace"][0]["agent"] == "supervisor"
    assert result["trace"][0]["ok"] is False


def test_first_supervisor_failure_raises_unavailable(run_id, monkeypatch):
    _dynamic(monkeypatch)

    def boom(messages, temperature=0.0):
        raise TimeoutError("timeout")

    monkeypatch.setattr(run_analysis, "chat_json", boom)

    with pytest.raises(run_analysis.AnalysisUnavailable):
        run_analysis.analyze_run(run_id)
