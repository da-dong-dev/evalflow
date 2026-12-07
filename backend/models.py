from datetime import datetime

from sqlalchemy import Column, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, relationship


def _now() -> str:
    """created_at 默认时间戳:列表要按先后显示,不依赖 DB 端函数。"""
    return datetime.now().isoformat(timespec="seconds")


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    __tablename__ = "datasets"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    description = Column(Text, default="")
    created_at = Column(String, default=_now)
    updated_at = Column(String, default=_now)  # 修改时间:加样本时刷新,列表按它倒序
    items = relationship("DatasetItem", back_populates="dataset")


class DatasetItem(Base):
    __tablename__ = "dataset_items"
    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("datasets.id"))
    input = Column(Text)
    expected_output = Column(Text)      # ground truth 要点(召回用)
    bucket = Column(String)             # 分桶标签
    gold_scores = Column(Text, default=None)  # Ch18:人工金标准 JSON,如 {"faithfulness": 0.9}(校准用)
    # 期望工具 JSON:["query_order", ...]；[] 表示「这一轮不应调工具」；NULL 表示未标注
    expected_tools = Column(Text, default=None)
    dataset = relationship("Dataset", back_populates="items")


class Run(Base):
    __tablename__ = "runs"
    id = Column(Integer, primary_key=True)
    dataset_id = Column(Integer, ForeignKey("datasets.id"))
    status = Column(String, default="running")  # running / done / failed
    config = Column(Text, default="{}")         # 配置快照 JSON
    progress = Column(Integer, default=0)       # 已完成样本数(进度,Ch10)
    # 执行期间由 worker 定时刷新。不能用 progress 当心跳:单条样本要跑检索 + 5 个 judge,
    # 可能几分钟没有进度变化,只看 progress 会把活着的 run 误判成残留(2026-10-19)。
    last_heartbeat_at = Column(String, nullable=True)
    # 最近一次「有样本完成」的时间。心跳只能证明进程活着,证明不了没卡死;
    # 两个信号都超时才算残留(2026-10-19)。
    last_progress_at = Column(String, nullable=True)
    created_at = Column(String, default=_now, index=True)  # 列表按时间倒序,加索引(Ch19)


class Trace(Base):
    __tablename__ = "traces"
    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, ForeignKey("runs.id"), index=True)  # 按 run 查 trace 高频,加索引(Ch19)
    dataset_item_id = Column(Integer, ForeignKey("dataset_items.id"))
    input = Column(Text)
    output = Column(Text)
    retrieved_context = Column(Text)   # 检索证据(忠实度要用)
    retrieval_hits = Column(Text, default="[]")  # 检索命中 JSON:[{text, score, rank}]
    # 被测系统本轮实际调用的工具 JSON:[{name, code}]；NULL = 老数据/目标未返回
    tool_calls = Column(Text, default=None)
    # 被测系统自己报告的 token；NULL = 目标未返回，不能当 0
    target_input_tokens = Column(Integer, default=None)
    target_output_tokens = Column(Integer, default=None)
    latency_ms = Column(Integer, default=0)
    created_at = Column(String, default=_now)


class Generation(Base):
    __tablename__ = "generations"
    id = Column(Integer, primary_key=True)
    trace_id = Column(Integer, ForeignKey("traces.id"))
    model = Column(String)
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    cost = Column(Float, default=0.0)


class Score(Base):
    __tablename__ = "scores"
    id = Column(Integer, primary_key=True)
    trace_id = Column(Integer, ForeignKey("traces.id"))
    name = Column(String)                 # faithfulness / recall / ...
    value = Column(Float, nullable=True)  # NULL = 没评上(别记 0)
    variance = Column(Float, nullable=True)  # judge 采样方差(Ch20);机械指标为 None
    comment = Column(Text, default="")
    created_at = Column(String, default=_now)
