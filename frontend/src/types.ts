/**
 * 前后端数据说明书（TypeScript 类型定义）
 * 作用：确保 React 网页从 Python 后端拿到的每一个字段名字和数字类型都严丝合缝，写错名字立刻红线报错。
 */

export interface LedgerSummary {
  total_requests: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_cache_hit_tokens: number;
  total_cache_miss_tokens: number;
  overall_cache_hit_rate: number;
  total_actual_cost_usd: number;
  total_uncached_cost_usd: number;
  total_saved_by_cache_usd: number;
  total_potential_waste_usd: number;
  db_path: string;
  schema_version: number;
  journal_mode: string;
}

export interface ExchangeSummaryItem {
  request_id: string;
  created_at: string;
  method: string;
  path: string;
  model: string;
  pricing_model: string;
  is_stream: boolean;
  is_off_peak: boolean;
  status_code: number;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cache_hit_tokens: number;
  cache_miss_tokens: number;
  cache_hit_rate: number;
  actual_cost_usd: number;
  uncached_cost_usd: number;
  saved_by_cache_usd: number;
  potential_waste_usd: number;
  response_preview: string;
  error: string | null;
}

export interface RecentResponse {
  count: number;
  items: ExchangeSummaryItem[];
}

export interface ExchangeDetail extends ExchangeSummaryItem {
  request_body: {
    messages?: { role: string; content?: unknown; tool_calls?: unknown }[];
    tools?: unknown[];
  } | null;
  response_text: string;
}

export interface ValveConfig {
  enabled: boolean;
  stabilize_tools: boolean;
  offload_large_tool_outputs: boolean;
  offload_char_threshold: number;
}

export interface PrefixSegmentReport {
  label: string;
  role: string;
  chars: number;
  matched_chars: number;
  status: "matched" | "diverged" | "added" | "invalidated_after_diff" | "baseline";
}

export interface FirstDiffInfo {
  segment_index: number;
  segment_label: string;
  prev_segment_label: string | null;
  char_offset_in_segment: number;
  global_char_offset: number;
  matched_prefix_tail: string;
  prev_snippet: string;
  curr_snippet: string;
}

export interface RoleBloatItem {
  role: string;
  count: number;
  chars: number;
  share_pct: number;
}

export interface HeaviestSegmentItem {
  label: string;
  role: string;
  chars: number;
  share_pct: number;
  preview: string;
}

export interface ContextBloatReport {
  total_segments: number;
  total_chars: number;
  by_role: RoleBloatItem[];
  heaviest_segments: HeaviestSegmentItem[];
}

export type DiagnosisVerdict =
  | "healthy_hit"
  | "prefix_busted"
  | "prefix_risk_but_hit"
  | "tail_only_change"
  | "model_changed"
  | "no_baseline";

export interface PrefixDiagnosis {
  curr_request_id: string;
  prev_request_id: string | null;
  curr_model: string;
  prev_model: string | null;
  verdict: DiagnosisVerdict;
  verdict_label: string;
  cause_code: string;
  cause_title: string;
  cause_explanation_zh: string;
  advice_zh: string;
  matched_chars: number;
  curr_total_chars: number;
  lcp_ratio_pct: number;
  actual_cache_hit_tokens: number;
  actual_cache_hit_rate_pct: number;
  actual_cost_usd: number;
  saved_by_cache_usd: number;
  potential_waste_usd: number;
  avoidable_waste_usd: number;
  first_diff: FirstDiffInfo | null;
  segments: PrefixSegmentReport[];
  context_bloat: ContextBloatReport;
}
