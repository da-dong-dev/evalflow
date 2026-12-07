# Run 归因：Supervisor 动态多 Agent 编排

> 2026-12-07。状态：待评审。
> 关系：在 `2026-12-03-run-analysis-multi-agent-design.md` 的固定
> Planner → Investigator → Writer 基础上升级；API、报告格式保持兼容。

---

## 1. 背景

当前 `POST /runs/{id}/analyze` 是固定三段：

```text
Planner（提假设 + 第一工具）
  → Investigator（最多 N 步工具）
  → Writer（写报告）
```

它的问题是**不区分失败形态**：

- 数据集不可比时，仍然先查桶、查 badcase，浪费调用；
- 指标问题在“覆盖率不足”时，继续翻 trace 没有意义；
- 工具选择正确率下降时，应该先定位是哪个 bucket/哪类工具，而不是盲目查低分样本；
- 新增指标后，固定链路不会自动改变排查顺序。

目标是把“下一步该谁查”交给一个**有边界的 Supervisor**：它根据 run 摘要、
证据和可比性动态选择 specialist，而不是固定走同一条链路。

## 2. 目标与非目标

### 目标

1. Supervisor 根据当前证据动态选择下一个 specialist；
2. 每个 specialist 有明确的职责和工具白名单；
3. 总委派次数、工具次数、每日预算都有硬上限；
4. 保留失败降级：任一 Agent 失败返回已有证据，不 500；
5. API 响应和 `report` 四段格式保持兼容；
6. 前端能看到“谁被调用、为什么、调了什么工具”。

### 非目标

- 不做自由协商/无限对话；
- 不做自动修复 run、改数据、重跑评测；
- 不引入新的外部 Agent 框架（LangGraph 等）；仍然用现有 `chat_json` + 纯函数；
- 不在本轮做“多模型/多供应商”路由。

## 3. 角色

| 角色 | 职责 | 可用工具 | 最大动作 |
|---|---|---|---|
| `supervisor` | 看摘要 + 证据，决定下一个 specialist 或 writer | 无 | 每次分析最多 4 次决策 |
| `gate` | 整体指标、门禁、覆盖率、指标是否真的退化 | `get_run_summary`、`get_gate` | 每次委派 1 个工具 |
| `bucket` | 哪个分桶拖后腿、分桶 delta | `get_bucket_deltas` | 每次委派 1 个工具 |
| `traces` | 低分样本、具体 badcase、工具调用错误 | `get_low_score_traces` | 每次委派 1 个工具 |
| `dataset` | 数据集规模、分桶、dataset_hash、可比性 | `get_dataset_info`、`get_gate` | 每次委派 1 个工具 |
| `writer` | 汇总证据写四段报告 | 无 | 1 次 |

> 已确认：`metrics` 拆成 `gate` 与 `bucket`，Supervisor 可以只查整体门禁、
> 不查分桶，或反过来。
>
> `dataset` 先保留 `get_gate` 读取 comparability；后续观察它与 `gate` 的职责
> 重叠情况，再决定是否移除。

## 4. 编排流程

```text
analyze_run()
  ├─ 先取 run 摘要 / baseline / comparability（确定性，不花 LLM）
  ├─ supervisor 第 1 次决策
  │    ├─ next = gate / bucket / traces / dataset
  │    └─ next = writer（证据已够）
  ├─ specialist 选 1 个工具 → 执行 → 证据入 state
  ├─ supervisor 再决策
  │    └─ 重复，直到 writer 或达到 MAX_DELEGATIONS
  └─ writer 生成报告
```

### 4.1 动态路由示例

| 初始信号 | Supervisor 首选 | 理由 |
|---|---|---|
| `comparability.comparable=false` | `dataset` | 先确认题集差异，避免拿不可比分数下结论 |
| gate 失败且 `score_coverage` 低 | `gate` | 先确认是“没评上”还是“真的退化” |
| 整体正常但不知道哪个桶拖后腿 | `bucket` | 只查分桶 delta，不重复查门禁 |
| 某个 bucket delta 明显为负 | `traces` | 直接查该 bucket 的低分样本 |
| `tool_selection_accuracy` 下降 | `bucket` → `traces` | 先定位桶/工具，再看具体调用 |
| 所有指标正常、无基线 | `writer` | 不做无意义调查 |

### 4.2 硬上限

- `RUN_ANALYSIS_MAX_DELEGATIONS=3`（默认 3，范围 1–5）；
- 每个 specialist 每次委派只允许 1 个工具调用；
- Supervisor 最多 `MAX_DELEGATIONS + 1` 次决策（含最后一次 writer）；
- 相同 `(specialist, tool, args)` 不重复执行；
- 每日预算沿用 `analysis_budget`，不因动态编排改变计费口径。

## 5. JSON 契约

### 5.1 Supervisor 输出

```json
{
  "hypotheses": ["B2 桶的 answer_correctness 下降，可能是工具选错"],
  "next": "gate",
  "reason": "先确认是覆盖率问题还是指标真的退化"
}
```

- `next` ∈ `gate | bucket | traces | dataset | writer`；
- `hypotheses` 最多 3 条；
- `reason` 只用于 trace，不进入报告正文；
- 非法/缺字段 → 使用确定性 fallback 路线（见 6）。

### 5.2 Specialist 输出

```json
{
  "tool": "get_low_score_traces",
  "args": {"metric": "tool_selection_accuracy", "limit": 5},
  "reason": "定位工具选择错误的样本"
}
```

- 工具必须在角色白名单内；
- 参数经现有 `execute_tool` 白名单过滤；
- 输出 `{"done": true}` 表示该角色没有更多可查，Supervisor 进入下一轮。

### 5.3 响应兼容

`POST /runs/{id}/analyze` 仍返回：

```json
{
  "run_id": 37,
  "baseline_run_id": 36,
  "status": "ok",
  "report": "## 结论 ...",
  "trace": [...]
}
```

新增可选：

```json
"route": ["supervisor", "gate", "bucket", "traces", "writer"]
```

前端不依赖时忽略即可。

## 6. 降级

1. **Supervisor 首次调用失败**：抛 `AnalysisUnavailable`（与当前 planner 失败一致）。
2. **Supervisor 返回非法 JSON**：走确定性 fallback：
   `gate → bucket → traces → writer`，最多 3 次委派。
3. **Specialist 调用失败/工具失败**：写一条失败 trace，继续让 Supervisor 决策；
   不因单个 specialist 失败中断分析。
4. **Writer 失败**：抛 `AnalysisUnavailable`，API 返回 503（保持现状）。
5. **预算/限流**：保持现有 429 语义，不进入编排。

## 7. Trace 与前端

### 7.1 trace 行

```json
{"agent": "supervisor", "step": 1, "target": "gate", "tool": null,
 "reason": "先确认覆盖率", "ok": true, "duration_ms": 120}
{"agent": "gate", "step": 1, "tool": "get_gate", "ok": true, "duration_ms": 35}
```

新增可选字段：`target`、`reason`。旧字段不变。

### 7.2 UI

- 抽屉标题说明改为“监督者动态选择 specialist”；
- Agent trace 表增加「目标/说明」列；
- 角色标签增加：`supervisor`、`gate`、`bucket`、`traces`、`dataset`；
- 报告上方显示本次路径，例如：`supervisor → gate → bucket → traces → writer`。

## 8. 配置与回滚

新增：

```text
RUN_ANALYSIS_ORCHESTRATOR=fixed     # fixed | dynamic，默认 fixed
RUN_ANALYSIS_MAX_DELEGATIONS=3      # 动态编排最大委派次数
```

- `fixed` 保留现有 Planner → Investigator → Writer，**保持默认**；
- `dynamic` 为可选开关，验证通过后再考虑切默认；
- 仍受 `ENABLE_RUN_ANALYSIS` 总开关控制。

## 9. 验收

1. 非法/不可比数据集：Supervisor 选择 `dataset` 或直接 `writer`，不深挖 trace；
2. bucket 退化：至少一次 `get_bucket_deltas` + 一次 `get_low_score_traces`；
3. `tool_selection_accuracy` 下降：能定位到低分 trace 并引用工具名；
4. 委派数不超过 `MAX_DELEGATIONS`；
5. 任一 specialist 失败仍能产出报告；
6. 现有 API 测试、前端 35 个测试不回归；
7. 新增至少 5 个编排测试（动态路由、上限、降级、可比性、工具白名单）。

## 10. 已确认决策

1. `metrics` 拆成 `gate` 与 `bucket` 两个 specialist；
2. `dataset` 先保留 `get_gate`，后续观察职责重叠再决定是否移除；
3. 默认 `fixed`，支持通过 `RUN_ANALYSIS_ORCHESTRATOR=dynamic` 切换；
4. 前端显示本次路径和每个 specialist 的决策理由。
