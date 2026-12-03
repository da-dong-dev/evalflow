"""多 Agent 归因：Planner / Investigator / Writer 编排与 API。"""
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from backend import run_analysis
from backend.db import SessionLocal, init_db
from backend.models import Dataset, Run


@pytest.fixture(autouse=True)
def _reset_analysis_limits(monkeypatch):
    """分析接口有限流/预算；单测里放行，避免跨用例耗尽。"""
    from backend import main

    main.analysis_limiter._reset()
    main.analysis_budget._reset()
    monkeypatch.setattr(main.analysis_limiter, "allow", lambda ip: True)
    monkeypatch.setattr(main.analysis_budget, "allow", lambda: True)
    monkeypatch.setattr(main.analysis_budget, "charge", lambda: None)


@pytest.fixture
def run_id():
    init_db()
    s = SessionLocal()
    ds = Dataset(name=f"analysis-agent-{uuid.uuid4().hex[:6]}", description="")
    s.add(ds)
    s.flush()
    run = Run(dataset_id=ds.id, status="done", config=json.dumps({"dataset_hash": "h", "item_count": 0}))
    s.add(run)
    s.commit()
    rid = run.id
    s.close()
    return rid


def test_analyze_run_orchestration(run_id, monkeypatch):
    calls = {"plan": 0, "investigate": 0, "writer": 0}

    def fake_chat_json(messages, temperature=0.0):
        text = messages[-1]["content"]
        if "规划者" in text:
            calls["plan"] += 1
            return {"hypotheses": ["疾病桶变差"], "first_tool": None}
        calls["investigate"] += 1
        return {"done": True}

    monkeypatch.setattr(run_analysis, "chat_json", fake_chat_json)
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: (
        calls.__setitem__("writer", calls["writer"] + 1) or "## 结论\n报告"
    ))

    result = run_analysis.analyze_run(run_id)

    assert result["status"] == "ok"
    assert result["report"].startswith("## 结论")
    assert [t["agent"] for t in result["trace"]] == ["planner", "investigator", "writer"]
    assert calls == {"plan": 1, "investigate": 1, "writer": 1}


def test_investigator_stops_at_max_steps(run_id, monkeypatch):
    monkeypatch.setattr(run_analysis.settings, "run_analysis_max_steps", 3)

    step = {"n": 0}

    def fake_chat_json(messages, temperature=0.0):
        if "规划者" in messages[-1]["content"]:
            return {"hypotheses": []}
        step["n"] += 1
        return {"tool": "get_run_summary", "args": {"n": step["n"]}, "reason": "继续查"}

    monkeypatch.setattr(run_analysis, "chat_json", fake_chat_json)
    monkeypatch.setattr(run_analysis, "execute_tool", lambda *a, **k: {"ok": True, "data": {}})
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: "报告")

    result = run_analysis.analyze_run(run_id)
    investigator_steps = [t for t in result["trace"] if t["agent"] == "investigator"]

    assert len(investigator_steps) == 3
    assert all(t["tool"] == "get_run_summary" for t in investigator_steps)


def test_planner_invalid_json_falls_back(run_id, monkeypatch):
    monkeypatch.setattr(run_analysis, "chat_json", lambda messages, temperature=0.0: None)
    monkeypatch.setattr(run_analysis, "chat", lambda messages, temperature=0.0: "报告")

    result = run_analysis.analyze_run(run_id)

    assert result["trace"][0]["agent"] == "planner"
    assert result["report"] == "报告"


def test_writer_failure_raises_unavailable(run_id, monkeypatch):
    monkeypatch.setattr(run_analysis, "chat_json", lambda messages, temperature=0.0: {"hypotheses": []})

    def boom(messages, temperature=0.0):
        raise TimeoutError("timeout")

    monkeypatch.setattr(run_analysis, "chat", boom)

    with pytest.raises(run_analysis.AnalysisUnavailable):
        run_analysis.analyze_run(run_id)


def test_analyze_missing_run_raises_not_found():
    with pytest.raises(run_analysis.AnalysisNotFound):
        run_analysis.analyze_run(999999)


def test_analyze_api_switch_and_errors(run_id, monkeypatch):
    from backend import main

    client = TestClient(main.app)
    monkeypatch.setattr(main.settings, "enable_run_analysis", False)
    assert client.post(f"/runs/{run_id}/analyze", json={}).status_code == 404

    monkeypatch.setattr(main.settings, "enable_run_analysis", True)
    monkeypatch.setattr(main, "analyze_run", lambda run_id, baseline_run_id=None: {
        "run_id": run_id, "baseline_run_id": baseline_run_id, "status": "ok",
        "report": "报告", "trace": [],
    })
    resp = client.post(f"/runs/{run_id}/analyze", json={})
    assert resp.status_code == 200
    assert resp.json()["report"] == "报告"

    def unavailable(run_id, baseline_run_id=None):
        raise run_analysis.AnalysisUnavailable("llm down")

    monkeypatch.setattr(main, "analyze_run", unavailable)
    assert client.post(f"/runs/{run_id}/analyze", json={}).status_code == 503


def test_analyze_api_rate_limited(run_id, monkeypatch):
    from backend import main

    monkeypatch.setattr(main.settings, "enable_run_analysis", True)
    monkeypatch.setattr(main.analysis_limiter, "allow", lambda ip: False)

    client = TestClient(main.app)
    resp = client.post(f"/runs/{run_id}/analyze", json={})

    assert resp.status_code == 429
    assert resp.json()["detail"]["code"] == "rate_limited"


def test_analyze_api_budget_exhausted(run_id, monkeypatch):
    from backend import main

    monkeypatch.setattr(main.settings, "enable_run_analysis", True)
    monkeypatch.setattr(main.analysis_budget, "allow", lambda: False)

    client = TestClient(main.app)
    resp = client.post(f"/runs/{run_id}/analyze", json={})

    assert resp.status_code == 429
    assert resp.json()["detail"]["code"] == "budget_exhausted"
