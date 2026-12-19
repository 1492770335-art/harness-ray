import type { LedgerSummary } from "../types";

interface KpiBarProps {
  summary: LedgerSummary | null;
}

function formatUsd(val: number): string {
  return `$${val.toFixed(6)}`;
}

export function KpiBar({ summary }: KpiBarProps) {
  if (!summary) {
    return (
      <section className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">正在读取本地 SQLite 账本...</div>
          <div className="kpi-value">--</div>
        </div>
      </section>
    );
  }

  return (
    <section className="kpi-grid">
      <div className="kpi-card">
        <div className="kpi-label">累计监测请求</div>
        <div className="kpi-value blue">{summary.total_requests} 笔</div>
        <div className="kpi-sub">
          SQLite {summary.journal_mode.toUpperCase()} 模式 · 账本 v{summary.schema_version}
        </div>
      </div>

      <div className="kpi-card">
        <div className="kpi-label">总体前缀缓存命中率</div>
        <div className="kpi-value green">
          {summary.overall_cache_hit_rate.toFixed(1)}%
        </div>
        <div className="kpi-sub">
          命中 {summary.total_cache_hit_tokens.toLocaleString()} / 总输入{" "}
          {summary.total_prompt_tokens.toLocaleString()} Token
        </div>
      </div>

      <div className="kpi-card">
        <div className="kpi-label">靠前缀缓存已省下</div>
        <div className="kpi-value green">
          {formatUsd(summary.total_saved_by_cache_usd)}
        </div>
        <div className="kpi-sub">
          无缓存原价应花 {formatUsd(summary.total_uncached_cost_usd)}
        </div>
      </div>

      <div className="kpi-card">
        <div className="kpi-label">累计实际账单</div>
        <div className="kpi-value amber">
          {formatUsd(summary.total_actual_cost_usd)}
        </div>
        <div className="kpi-sub">
          未命中输入差价上限 {formatUsd(summary.total_potential_waste_usd)}
        </div>
      </div>
    </section>
  );
}
