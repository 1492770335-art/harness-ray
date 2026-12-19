import type { ExchangeSummaryItem } from "../types";

interface TimelineListProps {
  items: ExchangeSummaryItem[];
  issuesOnly: boolean;
  onFilterChange: (value: boolean) => void;
  selectedId: string | null;
  onSelect: (requestId: string) => void;
}

export function needsAttention(item: ExchangeSummaryItem) {
  return item.status_code >= 400 || Boolean(item.error) ||
    item.potential_waste_usd > 0 || (item.prompt_tokens > 0 && item.cache_hit_rate < 50);
}

function formatClock(isoTime: string): string {
  const date = new Date(isoTime);
  if (Number.isNaN(date.getTime())) {
    return isoTime;
  }
  return date.toLocaleTimeString("zh-CN", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function hitLevel(rate: number): "good" | "mid" | "bad" {
  if (rate >= 50) return "good";
  if (rate > 0) return "mid";
  return "bad";
}

function barColor(rate: number): string {
  if (rate >= 50) return "#22c55e";
  if (rate > 0) return "#f59e0b";
  return "#f43f5e";
}

export function TimelineList({
  items,
  issuesOnly,
  onFilterChange,
  selectedId,
  onSelect,
}: TimelineListProps) {
  return (
    <aside className="panel">
      <div className="panel-header">
        <h2 className="panel-title">对话时间轴</h2>
        <span className="panel-hint">共 {items.length} 笔</span>
      </div>

      <div className="timeline-filter">
        <div className="choices" role="group" aria-label="筛选对话">
          <button type="button" aria-pressed={!issuesOnly} onClick={() => onFilterChange(false)}>全部</button>
          <button type="button" aria-pressed={issuesOnly} onClick={() => onFilterChange(true)}>仅看异常与浪费</button>
        </div>
        {issuesOnly && <div className="panel-hint">请求失败、命中低于 50% 或有未命中差价</div>}
      </div>
      {items.length === 0 && issuesOnly ? (
        <div className="empty-state">最近的请求中没有发现异常或未命中差价。</div>
      ) : items.length === 0 ? (
        <div className="empty-state">
          账本里还没有记录。
          <br />
          把任意 AI 助手的 BASE_URL 设为 <code>http://127.0.0.1:8787/v1</code>{" "}
          发两轮对话，这里就会实时亮起来！
        </div>
      ) : (
        <div className="timeline-list">
          {items.map((item) => {
            const level = hitLevel(item.cache_hit_rate);
            const isSelected = item.request_id === selectedId;
            return (
              <button
                key={item.request_id}
                type="button"
                className={`timeline-item ${isSelected ? "selected" : ""}`}
                onClick={() => onSelect(item.request_id)}
              >
                <div className="item-top">
                  <span className="req-id">#{item.request_id}</span>
                  {item.status_code >= 400 || item.error ? (
                    <span className="hit-pill bad">请求失败 · {item.status_code}</span>
                  ) : <span className={`hit-pill ${level}`}>
                    命中 {item.cache_hit_rate.toFixed(1)}%
                  </span>}
                </div>

                <div className="item-meta">
                  <span>
                    {item.model || "未知模型"} · {formatClock(item.created_at)}
                  </span>
                  <span>
                    {(item.latency_ms / 1000).toFixed(2)} 秒 · $
                    {item.actual_cost_usd.toFixed(6)}
                  </span>
                </div>

                <div className="mini-bar-track">
                  <div
                    className="mini-bar-fill"
                    style={{
                      width: `${Math.max(0, Math.min(100, item.cache_hit_rate))}%`,
                      background: barColor(item.cache_hit_rate),
                    }}
                  />
                </div>

                <div className="item-preview">
                  输入 {item.prompt_tokens} (命中 {item.cache_hit_tokens}) ·{" "}
                  {item.response_preview || "（无文本预览）"}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </aside>
  );
}
