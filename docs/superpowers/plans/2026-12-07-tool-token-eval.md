# 实施计划：工具调用正确率 + 被测系统 Token

> 2026-12-07。对应 spec：`specs/2026-12-07-tool-token-eval-design.md`。

## 1. EvalFlow 后端

- [x] `models.py`：`DatasetItem.expected_tools`、`Trace.tool_calls/target_input_tokens/target_output_tokens`。
- [x] 新增 Alembic migration（head 之后）。
- [x] `snapshot.content_hash`：样本含 `expected_tools` 时纳入哈希，保持老文件哈希不变。
- [x] `main.py`：
  - 样本新增/列表返回 `expected_tools`；
  - 新增 `PUT /datasets/{id}/items/{item_id}/tools`。
- [x] `external_babyai.py` / `external_ecom.py`：解析 `tool_calls`、`usage`。
- [x] `run_service.py`：
  - 透传 `expected_tools`；
  - 写 trace 的工具与目标 token；
  - 计算 `tool_selection_accuracy`（仅标注样本）。
- [x] `stats.py`：聚合目标 token（NULL 不按 0 处理）。
- [x] `metrics.py`：注册指标顺序与中文名。
- [x] `scripts/import_dataset.py`：支持 `expected_tools`，哈希兼容。

## 2. baby-ai

- [x] `cost_tracker.py`：请求级 usage 上下文。
- [x] `main.py` `/api/chat`：返回 `usage` + `tool_calls`（从 trace span 提取）。
- [x] `models/chat.py`：`ChatResponse` 增加可选字段。
- [x] 测试：usage 只统计本轮；tool span 提取；无工具时为空。

## 3. ecom-agent

- [x] `core/limits.py`：请求级 usage 上下文。
- [x] `core/llm.py`：记录 usage 时同步更新请求级 collector。
- [x] `api/eval.py`：返回 `tool_calls` + `usage`。
- [x] `graph/data_exit.py`：给直接数据查询补 `tool:` span（query_order / query_logistics / query_stock）。
- [x] 测试：eval 响应字段；usage 不串请求；tool span。

## 4. EvalFlow 前端

- [x] `types.ts`：DatasetItem/TraceRow/RunDetail 新字段。
- [x] 数据集详情：期望工具列 + 编辑弹窗。
- [x] Run 详情：目标 token、工具选择正确率、逐条工具调用列。
- [x] `utils/metrics.ts`：指标标签与解释。

## 5. 验证顺序

1. EvalFlow 后端测试；
2. baby-ai 后端测试（243+）；
3. ecom 后端测试（1216+）；
4. EvalFlow 前端测试 + build；
5. 本地 E2E：E2E mock run 不依赖外部系统也能通过；
6. 部署后跑一条小样本 run，确认目标 token/tool 字段非空。
