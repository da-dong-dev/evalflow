export interface Dataset {
  id: number
  name: string
  description: string
  item_count?: number
  updated_at?: string
}

export interface DatasetPage {
  items: Dataset[]
  total: number
}

export interface DatasetItem {
  id: number
  input: string
  expected_output: string
  bucket: string
  gold_scores?: Record<string, number> | null // Ch18 校准:人工金标准 {metric: score}
  // 期望工具:null=未标注,[]=不应调工具
  expected_tools?: string[] | null
}

export interface Run {
  id: number
  dataset_id: number
  status: string
  config?: string // 配置快照 JSON(如 {"top_k": 5}),列表回看用
  progress?: number // 已完成样本数(Ch10 进度)
  created_at?: string
  dataset_name?: string
}

export type BucketStat = { count: number } & Record<string, number | null>

export interface RunDetail {
  id: number
  dataset_id: number
  status: string
  config: string
  progress?: number // 已完成样本数(Ch10 进度)
  item_count: number
  scores: Record<string, number | null> // 指标 key → 均值(动态)
  // Ch31:每个指标的覆盖率(均值基于几条算出来的)
  score_coverage?: Record<string, { scored: number; attempted: number }>
  by_bucket: Record<string, BucketStat>
  // Ch12 费用统计(可选:老 run 无此字段)
  input_tokens?: number
  output_tokens?: number
  cost?: number
  // 被测系统自己报告的 token;target_usage_items=有多少条样本提供了该数据
  target_input_tokens?: number
  target_output_tokens?: number
  target_usage_items?: number
}

export interface TraceRow {
  trace_id: number
  input: string
  output: string
  retrieved_context: string
  retrieval_hits?: { text: string; score: number; rank: number }[]
  tool_calls?: { name: string; code?: string }[]
  target_input_tokens?: number | null
  target_output_tokens?: number | null
  latency_ms: number
  scores: { name: string; value: number | null; comment?: string; variance?: number | null }[]  // comment = Judge reason; variance = 采样方差(Ch20)
}

// 逐条 Diff(Ch18):两条 run 按 dataset_item_id 匹配后的并排对比
export interface RunDiffSide {
  trace_id: number
  output: string
  retrieved_context: string
  retrieval_hits?: { text: string; score: number; rank: number }[]
  scores: Record<string, number | null>
}

export interface RunDiffPair {
  item_id: number
  input: string | null
  a: RunDiffSide | null
  b: RunDiffSide | null
  deltas: Record<string, number>
}

export interface RunDiffResult {
  run_a_id: number
  run_b_id: number
  different_datasets: boolean
  comparability?: Comparability
  pairs: RunDiffPair[]
}

// Judge 校准(Ch18):每 metric 的 judge vs gold 一致性
export interface CalibrationMetric {
  bias: number | null // judge 均值 − gold 均值(系统性偏松/偏严)
  mae: number | null // 平均绝对误差
  corr: number | null // Pearson 相关系数
  n: number // 校准样本数
}

export interface CalibrationResult {
  run_id: number
  metrics: Record<string, CalibrationMetric>
}

// 分桶归因(Ch19):每个 bucket 相对基线的逐指标 delta
export interface BucketAttribution {
  bucket: string
  count: number | null
  deltas: Record<string, number>
}

export interface BucketAttributionResult {
  run_id: number
  baseline_run_id: number
  buckets: BucketAttribution[]
  comparability?: Comparability
}

// 模型性价比对比(Ch19):按模型分组的分数 × 成本
export interface ModelComparison {
  model: string
  run_count: number
  avg_cost: number
  avg_cost_per_item: number
  avg_scores: Record<string, number>
}

// 历史指标趋势(Ch13):单个 run 的 per-metric 均值,用于折线图
export interface RunTrend {
  id: number
  dataset_id: number
  dataset_name?: string
  status: string
  created_at?: string
  scores: Record<string, number | null>
}

// 回归门禁(Ch15):逐指标判定 + 整体结论
export interface GateCheck {
  metric: string
  value: number | null
  threshold: number
  baseline_value: number | null
  delta: number | null
  passed: boolean
  note: string | null
}

// 两次 run 的可比性(Ch29):是不是同一批题。null = 早期 run 没记录,无法判断
export interface Comparability {
  comparable: boolean | null
  reason: string | null
}

export interface GateResult {
  passed: boolean
  checks: GateCheck[]
  run_id: number
  baseline_run_id: number | null
  comparability?: Comparability | null
}

export interface KnowledgeChunk {
  id: string
  text: string
  category: string
  x: number
  y: number
}

export interface KnowledgeQuery {
  input: string
  bucket?: string // 分桶(Ch23):用于看「库外题是否聚在边缘」
  x: number
  y: number
}

export interface KnowledgeMap {
  chunks: KnowledgeChunk[]
  queries: KnowledgeQuery[]
}

// 评测集自检(Ch32):把「评测集写错了」这类静默失败挡在跑之前
export interface DatasetIssue {
  level: 'error' | 'warning' | 'info'
  rule: string
  item_id: number | null
  detail: string
}

export interface DatasetValidation {
  dataset_id: number
  run_id: number | null
  item_count: number
  summary: { errors: number; warnings: number; total: number }
  issues: DatasetIssue[]
}

export interface RunAnalysisTrace {
  agent: string
  step: number
  tool: string | null
  ok: boolean
  duration_ms: number
  // dynamic 编排：supervisor 的目标角色与决策理由
  target?: string | null
  reason?: string | null
}

export interface RunAnalysisResult {
  run_id: number
  baseline_run_id: number | null
  status: string
  report: string
  trace: RunAnalysisTrace[]
  // dynamic 编排路径；fixed 模式也会返回 planner→investigator→writer
  route?: string[]
}
