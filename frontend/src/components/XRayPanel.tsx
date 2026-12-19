import { useState } from "react";
import { ConversationView, roleLabels } from "./ConversationView";
import { MonthlyEstimate } from "./MonthlyEstimate";
import type {
  ExchangeDetail,
  ExchangeSummaryItem,
  PrefixDiagnosis,
  PrefixSegmentReport,
} from "../types";

interface XRayPanelProps {
  diagnosis: PrefixDiagnosis | null;
  detail: ExchangeDetail | null;
  detailFailed: boolean;
  loading: boolean;
  allItems: ExchangeSummaryItem[];
  compareTo: string;
  onCompareToChange: (value: string) => void;
}

const ROLE_COLORS: Record<string, string> = {
  tool: "#f43f5e",
  tool_schema: "#f59e0b",
  system: "#a78bfa",
  user: "#38bdf8",
  assistant: "#22c55e",
};

function segmentStatusText(seg: PrefixSegmentReport): string {
  switch (seg.status) {
    case "matched":
      return `🟢 逐字一致 (${seg.chars} 字)`;
    case "diverged":
      return `🔴 此处分叉 (前 ${seg.matched_chars}/${seg.chars} 字一致)`;
    case "invalidated_after_diff":
      return `🟥 受前排牵连作废 (${seg.chars} 字重算)`;
    case "added":
      return `🔵 队尾健康新增 (${seg.chars} 字)`;
    case "baseline":
      return `⚪ 基准首轮 (${seg.chars} 字)`;
  }
}

export function XRayPanel({
  diagnosis,
  detail,
  detailFailed,
  loading,
  allItems,
  compareTo,
  onCompareToChange,
}: XRayPanelProps) {
  const [daily, setDaily] = useState(200);
  const otherCandidates = diagnosis
    ? allItems.filter((item) => item.request_id !== diagnosis.curr_request_id)
    : [];

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">
            本轮诊断
            {diagnosis ? ` · #${diagnosis.curr_request_id}` : ""}
          </h2>
        </div>

        {diagnosis && (
          <div className="compare-bar">
            <label htmlFor="compare-select">对照基准：</label>
            <select
              id="compare-select"
              className="compare-select"
              value={compareTo}
              onChange={(e) => onCompareToChange(e.target.value)}
            >
              <option value="">
                自动对照上一轮
                {!compareTo && diagnosis.prev_request_id ? ` (#${diagnosis.prev_request_id})` : ""}
              </option>
              {otherCandidates.map((item) => (
                <option key={item.request_id} value={item.request_id}>
                  #{item.request_id} · 命中 {item.cache_hit_rate.toFixed(1)}%
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {loading && !diagnosis ? (
        <div className="empty-state">正在执行逐字前缀比对与肥肉体检...</div>
      ) : !diagnosis ? (
        <div className="empty-state">
          选择时间轴中的一笔请求，查看对话和费用估算。
        </div>
      ) : (
        <div className="xray-body">
          <div className="diagnosis-overview">
            <div className={`verdict-banner ${diagnosis.verdict}`}>
              <div className="verdict-top">
                <span className="verdict-tag">{diagnosis.verdict_label}</span>
                {diagnosis.avoidable_waste_usd > 0 && (
                  <span className="waste-badge">
                    本轮可避免 ${diagnosis.avoidable_waste_usd.toFixed(6)}
                  </span>
                )}
              </div>
              <h2 className="verdict-title">{diagnosis.cause_title}</h2>
              <details>
                <summary>查看原因与修复建议</summary>
                <p className="verdict-desc">{diagnosis.cause_explanation_zh}</p>
                <div className="advice-box">{diagnosis.advice_zh}</div>
              </details>
            </div>
            <MonthlyEstimate diagnosis={diagnosis} daily={daily} onChange={setDaily} />
          </div>

          <ConversationView key={diagnosis.curr_request_id}
            diagnosis={diagnosis} detail={detail} failed={detailFailed} />

          <div className="metrics-strip">
            <div className="metric-chip">
              <div className="metric-chip-label">云端缓存命中率</div>
              <div className="metric-chip-val">
                {diagnosis.actual_cache_hit_rate_pct.toFixed(1)}% (
                {diagnosis.actual_cache_hit_tokens} Token)
              </div>
            </div>
            <div className="metric-chip">
              <div className="metric-chip-label">文本前缀一致率 (LCP)</div>
              <div className="metric-chip-val">
                {diagnosis.lcp_ratio_pct.toFixed(1)}% ({diagnosis.matched_chars}/
                {diagnosis.curr_total_chars} 字)
              </div>
            </div>
            <div className="metric-chip">
              <div className="metric-chip-label">本轮实际花销</div>
              <div className="metric-chip-val">
                ${diagnosis.actual_cost_usd.toFixed(6)}
              </div>
            </div>
            <div className="metric-chip">
              <div className="metric-chip-label">本轮靠缓存省下</div>
              <div className="metric-chip-val" style={{ color: "#4ade80" }}>
                ${diagnosis.saved_by_cache_usd.toFixed(6)}
              </div>
            </div>
          </div>

          {/* 按阅读顺序显示工具和对话的匹配状态 */}
          <div className="section-block">
            <div className="section-heading">
              <h3>前缀逐段比对</h3>
              <div className="legend">
                <span className="legend-item">
                  <span className="legend-swatch" style={{ background: "#22c55e" }} />
                  逐字一致
                </span>
                <span className="legend-item">
                  <span className="legend-swatch" style={{ background: "#f43f5e" }} />
                  断口分叉
                </span>
                <span className="legend-item">
                  <span className="legend-swatch" style={{ background: "#38bdf8" }} />
                  队尾新增
                </span>
              </div>
            </div>

            <div className="segments-grid">
              {diagnosis.segments.map((seg, idx) => (
                <div key={`${seg.label}-${idx}`} className={`segment-row ${seg.status}`}>
                  <span className="seg-label">{seg.label}</span>
                  <span className="seg-status">{segmentStatusText(seg)}</span>
                </div>
              ))}
            </div>
          </div>

          {/* 对照轮和本轮的首处差异 */}
          {diagnosis.first_diff && (
            <div className="section-block">
              <div className="section-heading">
                <h3>首处差异对照</h3>
                <span className="diff-coord">
                  坐标：{diagnosis.first_diff.segment_label} · 第{" "}
                  {diagnosis.first_diff.char_offset_in_segment + 1} 个字符
                </span>
              </div>

              <div className="diff-boxes">
                <div className="diff-box">
                  <div className="diff-box-title">
                    对照基准 (#{diagnosis.prev_request_id || "无"})
                  </div>
                  <pre className="diff-code">
                    {diagnosis.first_diff.matched_prefix_tail && (
                      <span className="hl-green">
                        {diagnosis.first_diff.matched_prefix_tail}
                      </span>
                    )}
                    <span className="hl-old">
                      {diagnosis.first_diff.prev_snippet || "（上一轮此处已结束）"}
                    </span>
                  </pre>
                </div>

                <div className="diff-box">
                  <div className="diff-box-title">
                    本轮请求 (#{diagnosis.curr_request_id}) · 红色为分叉起点
                  </div>
                  <pre className="diff-code">
                    {diagnosis.first_diff.matched_prefix_tail && (
                      <span className="hl-green">
                        {diagnosis.first_diff.matched_prefix_tail}
                      </span>
                    )}
                    <span className="hl-red">
                      {diagnosis.first_diff.curr_snippet || "（本轮此处已结束）"}
                    </span>
                  </pre>
                </div>
              </div>
            </div>
          )}

          {/* 每个角色的字符占比 */}
          <div className="section-block">
            <div className="section-heading">
              <h3>📦 上下文桌面空间占比（肥肉体检）</h3>
              <span className="panel-hint">
                共 {diagnosis.context_bloat.total_segments} 段 ·{" "}
                {diagnosis.context_bloat.total_chars.toLocaleString()} 字符
              </span>
            </div>

            <div className="bloat-bar">
              {diagnosis.context_bloat.by_role.map((roleItem) => (
                <div
                  key={roleItem.role}
                  title={`${roleItem.role}: ${roleItem.share_pct}%`}
                  style={{
                    width: `${roleItem.share_pct}%`,
                    background: ROLE_COLORS[roleItem.role] || "#64748b",
                  }}
                />
              ))}
            </div>

            <div className="bloat-roles">
              {diagnosis.context_bloat.by_role.map((roleItem) => (
                <span key={roleItem.role} className="role-chip">
                  <span
                    className="legend-swatch"
                    style={{
                      background: ROLE_COLORS[roleItem.role] || "#64748b",
                    }}
                  />
                  {roleLabels[roleItem.role] || roleItem.role}：
                  {roleItem.share_pct.toFixed(1)}% ({roleItem.chars} 字)
                </span>
              ))}
            </div>

            <div className="heaviest-list">
              {diagnosis.context_bloat.heaviest_segments.map((seg, idx) => (
                <div key={`${seg.label}-${idx}`} className="heaviest-row">
                  <span className="seg-label">{seg.label}</span>
                  <span className="heaviest-preview">{seg.preview}</span>
                  <span className="seg-status">
                    {seg.chars} 字 ({seg.share_pct.toFixed(1)}%)
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
