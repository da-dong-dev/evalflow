"""失败归因只读工具：结构、排序、白名单、baseline 校验。"""
import json
import uuid

import pytest

from backend.analysis_tools import execute_tool, get_low_score_traces
from backend.db import SessionLocal, init_db
from backend.models import Dataset, DatasetItem, Run, Score, Trace


@pytest.fixture
def run_pair():
    init_db()
    s = SessionLocal()
    tag = uuid.uuid4().hex[:6]
    ds = Dataset(name=f"analysis-{tag}", description="")
    s.add(ds)
    s.flush()
    items = [
        DatasetItem(dataset_id=ds.id, input="q1", expected_output="a1", bucket="疾病"),
        DatasetItem(dataset_id=ds.id, input="q2", expected_output="a2", bucket="库外"),
        DatasetItem(dataset_id=ds.id, input="q3", expected_output="a3", bucket="疾病"),
    ]
    s.add_all(items)
    s.flush()

    base = Run(dataset_id=ds.id, status="done", config=json.dumps({"dataset_hash": "h1", "item_count": 3}))
    cur = Run(dataset_id=ds.id, status="done", config=json.dumps({"dataset_hash": "h1", "item_count": 3}))
    s.add_all([base, cur])
    s.flush()

    for run, scores in [
        (base, [0.9, 1.0, 0.8]),
        (cur, [0.4, 1.0, 0.6]),
    ]:
        for item, score in zip(items, scores):
            tr = Trace(run_id=run.id, dataset_item_id=item.id, input=item.input,
                       output=f"out-{score}", retrieved_context="ctx")
            s.add(tr)
            s.flush()
            s.add(Score(trace_id=tr.id, name="answer_correctness", value=score))
            s.add(Score(trace_id=tr.id, name="faithfulness", value=score))
    s.commit()
    ids = {"base": base.id, "cur": cur.id, "ds": ds.id}
    s.close()
    return ids


def test_run_summary(run_pair):
    result = execute_tool("get_run_summary", {}, run_id=run_pair["cur"])
    assert result["ok"] is True
    assert result["data"]["item_count"] == 3
    assert result["data"]["scores"]["answer_correctness"] == pytest.approx(0.6667)


def test_gate_and_bucket_deltas(run_pair):
    gate = execute_tool(
        "get_gate", {}, run_id=run_pair["cur"], baseline_run_id=run_pair["base"]
    )
    assert gate["ok"] is True
    assert gate["data"]["comparability"]["comparable"] is True

    buckets = execute_tool(
        "get_bucket_deltas", {}, run_id=run_pair["cur"], baseline_run_id=run_pair["base"]
    )
    by_name = {b["bucket"]: b for b in buckets["data"]["buckets"]}
    assert by_name["疾病"]["count"] == 2
    assert by_name["疾病"]["deltas"]["answer_correctness"] < 0


def test_low_score_traces_sorted_and_limited(run_pair):
    data = get_low_score_traces(run_pair["cur"], metric="answer_correctness", limit=999)
    scores = [row["score"] for row in data["traces"]]
    assert scores == sorted(scores)
    assert len(scores) <= 10


def test_unknown_tool_and_baseline_missing(run_pair):
    assert execute_tool("drop_table", {}, run_id=run_pair["cur"])["code"] == "unknown_tool"
    result = execute_tool(
        "get_gate", {}, run_id=run_pair["cur"], baseline_run_id=999999
    )
    assert result["ok"] is False
    assert result["code"] == "not_found"


def test_dataset_info(run_pair):
    result = execute_tool("get_dataset_info", {}, run_id=run_pair["cur"])
    assert result["data"]["dataset_id"] == run_pair["ds"]
    assert result["data"]["buckets"]["疾病"] == 2
