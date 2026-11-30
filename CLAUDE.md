# CLAUDE.md — EvalFlow

RAG / LLM 评测平台。先读 README.md 和 docs/RETROSPECTIVE.md 再动手。

## 目录

- `backend/`：FastAPI、SQLAlchemy、Celery、指标与 Judge
- `frontend/`：React + Vite + Recharts
- `scripts/`：数据集导入、校准、A/B 等脚本
- `datasets/`：评测集 JSON（含 dataset_hash）
- `docs/superpowers/specs/`、`docs/superpowers/plans/`：设计与任务计划
- `data/`：SQLite（gitignored，不要提交）

## 常用命令

```bash
uv sync
uv run uvicorn backend.main:app --port 8002   # 8000 被 Chroma 占着
uv run celery -A backend.celery_app worker --pool=threads --concurrency=4 --loglevel=info
cd frontend && npm run dev                   # 5173
uv run pytest -q
cd frontend && npm run build
```

## 规则

1. **改指标语义或门禁逻辑前，先改 `docs/superpowers/specs/` 和 `plans/`**，再改代码。
2. 数据集是版本资产：导入前会重算 hash，手改 JSON 必须同步 `dataset_hash`。
3. run 快照必须可复现：知识库/prompt/模型/top_k/被测系统状态都要记录，不要为省事省略。
4. Judge 失败写 NULL，不写 0；覆盖率低于 80% 不做判定。
5. `.env` 改动后必须 `docker compose up -d --force-recreate`，`restart` 不重读。
6. 不要自动 commit，提交由用户明确指示。

## 已知坑

- Chroma 数据目录是 `/data`，不是 `/chroma/chroma`。
- 前端默认端口与后端 8002 分离；`scripts/devguard.mjs` 用于确认对面是谁。
- 评测跑之前，ecom 要先重跑 `seed_eval.py`，签收时间会漂移。
