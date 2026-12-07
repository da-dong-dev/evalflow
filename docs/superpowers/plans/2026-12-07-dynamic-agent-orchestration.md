# 实施计划：Supervisor 动态多 Agent 编排

> 2026-12-07。对应 spec：`specs/2026-12-07-dynamic-agent-orchestration-design.md`。
> 预估：1–2 天，不改数据库结构。

## 1. 后端

### 1.1 配置

- [ ] `backend/config.py` 增加：
  - `run_analysis_orchestrator: str = "fixed"`（`fixed|dynamic`，默认 fixed）
  - `run_analysis_max_delegations: int = 3`
- [ ] `.env.example` 同步两项。
- [ ] `/api/meta` 或 run 快照不强制记录；如要实现 A/B，可在分析请求日志里记录。

### 1.2 状态与 trace

- [ ] `AnalysisState` 增加：
  - `route: list[str]`
  - `delegations: int`
  - `visited: set[str]`
  - `seen_actions: set[str]`
- [ ] `_record()` 支持可选 `target` / `reason`。

### 1.3 角色实现

- [ ] `supervisor(state) -> decision`
  - 输入：summary、hypotheses、evidence 摘要、可用 specialist、已委派次数。
  - 输出：`{hypotheses, next, reason}`。
  - 非法 JSON → 返回 fallback 决策。
- [ ] `gate(state, decision)`
  - 允许工具：`get_run_summary`、`get_gate`。
- [ ] `bucket(state, decision)`
  - 允许工具：`get_bucket_deltas`。
- [ ] `traces(state, decision)`
  - 允许工具：`get_low_score_traces`。
- [ ] `dataset(state, decision)`
  - 允许工具：`get_dataset_info`、`get_gate`。
- [ ] `writer(state)`：沿用现有 prompt，证据里加 supervisor 的 reason/route。
- [ ] `analyze_run()`：
  - `fixed` 走旧 `_planner/_investigator/_writer`；
  - `dynamic` 走 `_supervise_loop`。

### 1.4 降级

- [ ] Supervisor 首次失败 → `AnalysisUnavailable`。
- [ ] Supervisor 非法 JSON → 确定性路线 `gate → bucket → traces`。
- [ ] Specialist 失败 → trace 记 `ok=false`，继续下一轮。
- [ ] Writer 失败 → `AnalysisUnavailable`。
- [ ] 重复 `(agent, tool, args)` 不再执行。

## 2. 后端测试

- [ ] 动态路由：mock supervisor 依次选 `dataset` → `writer`，断言不调用 traces。
- [ ] 不可比数据集：断言 route 包含 `dataset`，报告含“不可比”。
- [ ] gate 只查整体：断言 `gate` 可单独选 `get_gate`，不强制走 bucket。
- [ ] bucket 退化：`bucket` + `traces` 各至少一次。
- [ ] 工具正确率下降：`get_low_score_traces(metric="tool_selection_accuracy")` 被调用。
- [ ] 委派上限：supervisor 一直返回 specialist，最终不超过 3 次。
- [ ] specialist 失败：仍产出 report。
- [ ] 非法 supervisor JSON：走 fallback。
- [ ] 旧 `fixed` 模式测试保持通过。

## 3. 前端

- [ ] `RunDetailView` 角色标签增加 `supervisor` / `gate` / `bucket` / `traces` / `dataset`。
- [ ] Agent trace 表增加「目标/说明」列。
- [ ] 抽屉说明改为“监督者动态选择 specialist”。
- [ ] 报告上方展示本次 `route`。
- [ ] 前端测试补充角色标签、说明列与 route。

## 4. 文档

- [ ] 更新 `2026-12-03-run-analysis-multi-agent-design.md` 顶部指向新 spec。
- [ ] 运行手册/README 增加 `RUN_ANALYSIS_ORCHESTRATOR` 配置说明。
- [ ] 面试口径：固定 handoff vs 动态 Supervisor 的差异、边界与降级。

## 5. 验证

```bash
uv run pytest -q
cd frontend && npm run build && npm test
```

端到端：

1. 选一个可比 run + baseline，跑 analyze，确认 route；
2. 选两个不同 dataset 的 run，确认 Supervisor 先走 `dataset` 或直接 writer；
3. 人为让一个 specialist 工具失败，确认仍返回报告；
4. 检查 trace 表出现 `supervisor` 行和 `target/reason`。

## 6. 风险

| 风险 | 处理 |
|---|---|
| 动态编排多一次 LLM，成本上升 | 委派上限 3；复用每日预算；不新增工具 |
| Supervisor 选错角色 | 允许后续轮次纠正；非法 JSON 走确定性 fallback |
| 专家职责重叠 | `gate` 与 `dataset` 都可用 `get_gate`，先保留观察，后续再收敛 |
| 旧报告格式变化 | `report` 四段不变，trace 只加可选字段 |
| 前端旧 bundle | 只加字段，不依赖旧字段 |
