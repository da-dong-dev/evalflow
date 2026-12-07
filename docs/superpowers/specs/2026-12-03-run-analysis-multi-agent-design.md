# Run 失败归因：Planner → Investigator → Writer 多 Agent

> 2026-12-03。状态：已被 `2026-12-07-dynamic-agent-orchestration-design.md` 扩展；
> 本文保留为固定链路的原始设计（`RUN_ANALYSIS_ORCHESTRATOR=fixed` 时仍走这里）。
> 目标：给一次 run 一个「可读的失败归因报告」，并展示一条真实的多 Agent 编排链路。

---

## 1. 背景

EvalFlow 已经有：

- run 聚合指标（`aggregate_run`）
- 分桶归因（`/runs/{id}/bucket-attribution`）
- 门禁（`/runs/{id}/gate`）
- 逐条 diff（`/runs/{a}/diff/{b}`）
- traces（`/runs/{id}/traces`）

但「这次为什么退化」仍然靠人肉翻页面。一个真实痛点是：指标掉了 0.05，用户不知道是

- 某个桶（疾病/库外）整体变差；
- 还是某几条样本的 judge 失败/答案变短；
- 还是两次 run 本身不可比（数据集/知识库/模型变了）。

## 2. 设计原则

1. **只读**：不发起新评测、不修改 run、不写数据集。
2. **有边界的多 Agent**：Planner / Investigator / Writer 三个角色，固定 handoff，
   不是自由协商；Investigator 最多 5 步。
3. **工具白名单**：只暴露只读查询工具，参数校验，结果截断。
4. **可回放**：返回 `trace`，每一步记录 agent、tool、args、ok、耗时。
5. **失败可降级**：任一 Agent 失败，返回已有证据和错误说明，不 500。

## 3. 角色与数据流

```
POST /runs/{run_id}/analyze
  ↓
Planner（chat_json）
  输入：run 摘要、baseline 摘要、门禁/可比性、工具目录
  输出：hypotheses[] + 建议先查什么
  ↓
Investigator（循环，最多 5 步）
  每一步：chat_json 选一个只读工具 + 参数
  执行工具 → 证据追加到 state
  没有可查的 / 达到步数 → done
  ↓
Writer（chat）
  输入：run 摘要 + 所有证据
  输出：Markdown 报告（结论 / 证据 / 可能原因 / 下一步）
```

### 3.1 Planner 输出契约

```json
{
  "hypotheses": [
    "疾病桶的 faithfulness 下降，可能是答案变长/加料",
    "库外题拒答率正常，问题集中在库内题"
  ],
  "first_tool": {"name": "get_bucket_deltas", "args": {}}
}
```

- `hypotheses` 最多 3 条；
- `first_tool` 可空；
- 解析失败 → 使用默认第一步（`get_gate`）+ 空假设。

### 3.2 Investigator 工具

| 工具 | 输入 | 输出 |
|---|---|---|
| `get_gate` | `baseline_run_id?` | 门禁 PASS/FAIL、失败指标、可比性 |
| `get_bucket_deltas` | `baseline_run_id?` | 每个 bucket 的指标 delta、样本数 |
| `get_low_score_traces` | `metric?`, `bucket?`, `limit?` | 分数最低的 N 条 trace（问题/回答/证据/分数） |
| `get_run_summary` | 无 | run 状态、item_count、scores、coverage |
| `get_dataset_info` | 无 | 数据集名、样本数、分桶分布 |

**约束**

- 每步只能调一个工具；
- 参数只允许上表字段；未知字段丢弃；
- `limit` 最大 10；
- 工具只读，不提供 `create_run` / `update_dataset` 等写接口；
- 工具结果超过 4000 字截断。

### 3.3 Writer 输出

固定 Markdown 结构：

```markdown
## 结论
## 证据
## 可能原因
## 下一步建议
```

- 必须引用证据中的具体 bucket / run id / 指标值；
- 不允许编造报告里没有的数字；
- 如果可比性为 false，第一段必须说明「两次 run 不可比」。

## 4. API

```
POST /runs/{run_id}/analyze
body: {"baseline_run_id": 27}   # 可选
```

返回：

```json
{
  "run_id": 29,
  "baseline_run_id": 27,
  "status": "ok",
  "report": "## 结论...",
  "trace": [
    {"agent": "planner", "step": 0, "tool": null, "ok": true, "duration_ms": 1200},
    {"agent": "investigator", "step": 1, "tool": "get_bucket_deltas", "ok": true, "duration_ms": 15},
    {"agent": "writer", "step": 0, "tool": null, "ok": true, "duration_ms": 5000}
  ]
}
```

- run 不存在 → 404；
- baseline 不存在 → 404；
- 功能开关关闭 → 404（`ENABLE_RUN_ANALYSIS=false`，默认关闭）；
- LLM 不可用 → 503 + 一句可读错误；
- 其他内部失败 → 502，不泄露 traceback。

## 5. 配置

| 配置 | 默认 | 说明 |
|---|---|---|
| `ENABLE_RUN_ANALYSIS` | false | 关闭时接口 404；公网只读模式默认关 |
| `RUN_ANALYSIS_MAX_STEPS` | 5 | Investigator 最大工具步数 |
| `RUN_ANALYSIS_TIMEOUT` | 30 | 单次 LLM 调用超时（复用 chat 超时也可） |
| `RUN_ANALYSIS_TRACE_LIMIT` | 10 | 低分 trace 最大条数 |
| `RATE_LIMIT_ANALYSIS_PER_MINUTE` | 1 | 每 IP 每分钟最多分析次数 |
| `ANALYSIS_DAILY_BUDGET_YUAN` | 2.0 | 每日分析预算（按次估算） |
| `ANALYSIS_ESTIMATED_COST_YUAN` | 0.2 | 每次分析的估算成本 |

## 6. 可观测与成本

- 返回 `trace`，不落库（v1）；
- 单次分析最多 1 次 Planner + 4 次 Investigator + 1 次 Writer = 6 次 LLM 调用；
- 成本按 judge 模型价格估算，接口不对外开放时影响可控。

## 7. 验收标准

1. run 29 + baseline 27 能生成报告，报告包含至少一个 bucket 或指标证据；
2. trace 包含 planner / investigator / writer 三类；
3. Investigator 不超过 5 步；
4. 参数越界（未知工具、`limit=999`）被拒绝或夹紧；
5. baseline 不存在返回 404；
6. 功能开关关闭返回 404；
7. LLM 超时返回 503，不 500；
8. 后端测试全绿；
9. 超频返回 429（`rate_limited`），预算耗尽返回 429（`budget_exhausted`）；
10. 抽屉报告排版可读：正文 14px、行高 1.9、列表项间距 12px、模块标题 36px 上留白 + 分隔线（2026-12-04 调整）。
11. 抽屉底部 Agent trace 表格有标题与说明，列名为角色/步骤/工具/结果/耗时（2026-12-04 调整）。

## 8. 非目标

- 不做自动修复/自动调参；
- 不做自由协商的多 Agent 辩论；
- 不写回 run/dataset；
- 不替代人工看 trace，只做第一轮定位。

## 9. 已确认（2026-12-03）

1. baseline 可选：不传则做绝对分析，不比较。
2. `ENABLE_RUN_ANALYSIS` 默认 `false`。
3. 前端本期一起做「AI 归因」按钮 + 抽屉。
4. Investigator 最多 **5 步**；先用 5，后续按测试结果调整。
