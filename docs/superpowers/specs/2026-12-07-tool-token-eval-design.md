# 工具调用正确率 + 被测系统 Token 统计

> 2026-12-07。状态：已实现（待部署验证）。
> 目标：EvalFlow 不只看最终答案，还能回答「工具选对了吗」和「被测系统自己烧了多少 token」。

---

## 1. 背景

当前 EvalFlow 的 token 统计只覆盖 **EvalFlow 自己调用的 LLM**（生成 + judge，`generations` 表）。
被测系统（baby-ai / ecom-agent）自己调用 LLM 的 token 完全看不到；工具调用也只存在于对方
系统的 trace 里，评测报告没有这一维。

已有基础：

- baby-ai 的 `trace_span` 记录 `tool:plan` 与 `tool:mcp:<name>`；
- ecom-agent 的 `trace_span` 记录 `tool:<name>`（工具注册中心 / ReAct）；
- 两边都能在单轮请求内拿到 trace_id；
- EvalFlow 已有 `dataset_items`、`traces`、`scores`、`runs` 四层数据模型。

## 2. 目标与非目标

### 目标

1. 数据集样本可标注「期望调用的工具」；
2. 被测系统在评测响应里返回本轮实际工具调用与 token 用量；
3. EvalFlow 落库并在 run 详情展示：
   - `tool_selection_accuracy`：工具选择是否正确；
   - 被测系统输入/输出 token；
4. 老 run / 未标注样本保持兼容，不伪造 0 分。

### 非目标（本轮不做）

- 工具参数值的逐字段准确率（当前 trace 只保留参数名，不保留值）；
- 被测系统费用换算（各家价格不同，先记 token，不混算 EvalFlow 的费用）；
- 自动从 trace 反推期望工具（仍由数据集标注提供 ground truth）。

## 3. 指标定义

### 3.1 `tool_selection_accuracy`

- 输入：`expected_tools`（数据集标注）与 `actual_tools`（被测系统本轮实际调用）。
- 归一化：只取工具名，去重、忽略顺序。
- 判定：两个集合完全相等记 `1.0`，否则 `0.0`。
- `expected_tools = []` 是有效标注，表示「这一轮不应调用工具」。
- `expected_tools = null` 表示「未标注」，不写 Score，不计入覆盖率。

> 命名刻意用 `tool_selection_accuracy` 而不是笼统的 `tool_accuracy`：
> 当前只能可靠比较「选了哪个工具」，参数值不参与判定。

### 3.2 被测系统 token

- `target_input_tokens` / `target_output_tokens` 存在 `traces` 上；
- 目标未返回 usage 时写 `NULL`，不写 0；
- run 聚合只对非 NULL 求和，并在响应里标明可用样本数。

## 4. 数据模型

### `dataset_items`

新增：

```text
expected_tools TEXT NULL   -- JSON: ["query_order", "search_kb"]；[] 表示不应调用工具
```

### `traces`

新增：

```text
tool_calls          TEXT NULL  -- JSON: [{"name": "query_order", "code": "ok"}]
target_input_tokens  INTEGER NULL
target_output_tokens INTEGER NULL
```

## 5. 被测系统契约

### 5.1 baby-ai `POST /api/chat`

响应新增：

```json
{
  "answer": "...",
  "references": [],
  "tool_calls": [{"name": "get_weather", "code": "ok"}],
  "usage": {"prompt_tokens": 123, "completion_tokens": 45}
}
```

- `tool_calls` 从本轮 `trace_span` 提取（`tool:mcp:<name>`）；
- `usage` 用请求级上下文累计，不读全局日账单。

### 5.2 ecom-agent `POST /api/eval/chat`

响应新增：

```json
{
  "tool_calls": [{"name": "query_order", "code": "ok"}],
  "usage": {"prompt_tokens": 123, "completion_tokens": 45}
}
```

- `tool_calls` 从本轮 trace 的 `tool:` span 提取；
- `usage` 用请求级上下文累计，不读全局日账单；
- 评测接口默认关闭的开关保持不变。

## 6. 兼容性

- `expected_tools` 为空/缺省：不产生 `tool_selection_accuracy`；
- 老 trace 的 token 字段为 NULL：run 聚合显示「—」而不是 0；
- `content_hash` 仅在样本含 `expected_tools` 时纳入哈希，保证已有数据集文件的
  `dataset_hash` 不变；
- 老 run 不重算、不回填。

## 7. UI

- 数据集详情：新增「期望工具」列，可编辑（逗号分隔）；
- Run 详情：
  - 费用卡增加「被测系统 Token」，并注明「由目标系统返回」；
  - 指标卡在标注了工具的 run 上显示「工具选择正确率」；
  - 逐条明细增加「工具调用」列。
