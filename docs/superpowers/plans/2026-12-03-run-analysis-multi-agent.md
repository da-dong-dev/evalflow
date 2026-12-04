# Run 失败归因多 Agent 实施计划

## 背景（对应 spec）

`docs/superpowers/specs/2026-12-03-run-analysis-multi-agent-design.md`

目标：`POST /runs/{run_id}/analyze`，Planner → Investigator → Writer，
只读工具，最多 5 步，返回报告 + trace。

## 任务清单

### Task 1：只读分析工具

**文件**：新增 `backend/analysis_tools.py`

- [ ] `get_run_summary(run_id)`：`aggregate_run` 的 scores / coverage / item_count / status。
- [ ] `get_gate(run_id, baseline_run_id?)`：复用 `evaluate_gate` + `dataset_comparability`。
- [ ] `get_bucket_deltas(run_id, baseline_run_id?)`：复用分桶聚合逻辑，返回 bucket/deltas/count。
- [ ] `get_low_score_traces(run_id, metric?, bucket?, limit?)`：
  - 从 `Trace` + `Score` 取低分样本；
  - 返回 input / output / retrieved_context 截断 / scores；
  - `limit` 夹到 `[1,10]`。
- [ ] `get_dataset_info(run_id)`：数据集名、样本数、分桶分布。
- [ ] `TOOL_SPECS`：工具名、参数 schema、handler；`execute_tool(name,args,run_id,baseline)`：
  - 白名单；
  - 丢弃未知参数；
  - 结果 JSON 序列化，超过 4000 字截断；
  - 任何异常返回 `{ok:false, code, message}`，不抛。

**测试**：`tests/test_analysis_tools.py`

- 正常返回结构；
- baseline 不存在返回 `not_found`；
- `limit=999` 被夹到 10；
- 未知工具拒绝；
- 低分 trace 按分数升序、结果截断。

---

### Task 2：三个 Agent 与编排

**文件**：新增 `backend/run_analysis.py`

- [ ] `Planner`：
  - 输入：run 摘要、baseline 摘要（可选）、门禁、可比性、工具目录；
  - 调 `chat_json`，输出 `{hypotheses[], first_tool?}`；
  - 解析失败：空假设 + 默认 `get_gate`。
- [ ] `Investigator`：
  - 循环最多 `RUN_ANALYSIS_MAX_STEPS`（默认 5）；
  - 每步 `chat_json` 输出 `{done:true}` 或 `{tool,args,reason}`；
  - 调 `analysis_tools.execute_tool`，证据追加到 state；
  - 工具失败：把失败原因作为证据，允许下一步换工具；
  - 达到步数直接结束。
- [ ] `Writer`：
  - 输入 run 摘要 + 全部证据；
  - 调 `chat`，输出固定四段 Markdown；
  - 可比性 false 时强制第一段说明不可比。
- [ ] `analyze_run(run_id, baseline_run_id=None)`：
  - 返回 `{status, report, trace}`；
  - trace 记录 agent/step/tool/ok/duration_ms；
  - run/baseline 不存在抛 `AnalysisNotFound`；
  - LLM 不可用抛 `AnalysisUnavailable`。
- [ ] 常量/限制：`MAX_EVIDENCE_CHARS=4000`、`MAX_HYPOTHESES=3`。

**测试**：`tests/test_run_analysis.py`

- Planner 输出合法 JSON → 假设和 first_tool；
- Planner 解析失败 → 默认计划；
- Investigator 选择工具、最多 5 步后停止；
- 工具失败不中断；
- Writer 收到证据；可比性 false 时报告含“不可比”；
- LLM 超时 → `AnalysisUnavailable`；
- trace 顺序正确。

---

### Task 3：API、开关与公网保护

**文件**：`backend/main.py`、`backend/config.py`

- [ ] 配置：
  - `ENABLE_RUN_ANALYSIS=false`
  - `RUN_ANALYSIS_MAX_STEPS=5`
  - `RUN_ANALYSIS_TRACE_LIMIT=10`
- [ ] `POST /runs/{run_id}/analyze`：
  - body `{baseline_run_id?: int}`；
  - 开关关闭 → 404；
  - run/baseline 不存在 → 404；
  - LLM 不可用 → 503；
  - 其他异常 → 502，detail 不泄露 traceback。
- [ ] 响应：`{run_id, baseline_run_id, status, report, trace}`。
- [ ] 每 IP 限流 1 次/分（`RATE_LIMIT_ANALYSIS_PER_MINUTE`）；
- [ ] 每日估算预算（`ANALYSIS_DAILY_BUDGET_YUAN`，每次按 `ANALYSIS_ESTIMATED_COST_YUAN` 扣）；
- [ ] 超频/预算耗尽 → 429，detail 带 `rate_limited` / `budget_exhausted`。

**测试**：`tests/test_api.py` 或新增 `tests/test_analysis_api.py`

- 关闭 → 404；
- run 不存在 → 404；
- baseline 不存在 → 404；
- 正常 → 200 且含 report/trace；
- LLM 不可用 → 503。

---

### Task 4：前端（本期做）

**文件**：`frontend/src/views/RunDetailView.tsx`、`frontend/src/api/client.ts`、类型

- [ ] Run 详情加按钮「AI 归因」；
- [ ] 可选 baseline 下拉（默认上一个 done run）；
- [ ] 抽屉展示 Markdown 报告 + Agent trace 表格；
- [ ] 关闭/失败显示可读错误，不弹原始异常。
- [x] 2026-12-04 报告排版：正文 14px、行高 1.9、列表项间距 12px、模块标题上留白 36px
      并加细分隔线，解决长段落与模块之间过密（`ReportMarkdown` 内联样式）。
- [x] 2026-12-04 底部 Agent trace 表格加标题「排查过程（Agent trace）」与一句说明，
      列名改为角色/步骤/工具/结果/耗时，结果用成功/失败标签。

**测试**：前端现有 vitest；组件测试或至少 `npm run build`。

---

### Task 5：端到端验证

- [ ] 用 run 29（对照） + baseline 27 调接口，报告能指出 bucket/指标；
- [ ] trace 含 planner / investigator / writer；
- [ ] Investigator 不超过 5 步；
- [ ] baseline 不存在、开关关闭返回 404；
- [ ] LLM 超时（可 monkeypatch）返回 503；
- [ ] `pytest -q` 全绿；
- [ ] 前端 build（如做 UI）。

---

### Task 6：文档同步

- [ ] spec / plan 落盘；
- [ ] README 或 `docs/RETROSPECTIVE.md` 补一句「Run 失败归因多 Agent」；
- [ ] 若做 UI，补截图/使用说明。

## 工期

| Task | 工期 |
|---|---|
| 1 工具层 | 0.5 天 |
| 2 三个 Agent + 编排 | 0.75 天 |
| 3 API/开关 | 0.25 天 |
| 4 前端 | 0.5 天 |
| 5 E2E/回归 | 0.25 天 |
| **合计** | **约 2 天**（含 UI） |

## 回滚

- `ENABLE_RUN_ANALYSIS=false` 即完全关闭；
- 不写库、不改 run/dataset，回滚无数据影响；
- 前端按钮隐藏即可。

## 已确认

1. baseline 可选。
2. `ENABLE_RUN_ANALYSIS` 默认 `false`。
3. 前端本期做。
4. Investigator 最多 **5 步**，后续按测试结果调整。
