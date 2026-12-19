import type { ExchangeSummaryItem } from "../types";

interface TimelineListProps {
  items: ExchangeSummaryItem[];
  selectedId: string | null;
  onSelect: (requestId: string) => void;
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
  selectedId,
  onSelect,
}: TimelineListProps) {
  return (
    <aside className="panel">
      <div className="panel-header">
        <h2 className="panel-title">对话时间轴（最新在顶）</h2>
        <span className="panel-hint">共 {items.length} 笔</span>
      </div>

      {items.length === 0 ? (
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
                  <span className={`hit-pill ${level}`}>
                    命中 {item.cache_hit_rate.toFixed(1)}%
                  </span>
                </div>

                <div className="item-meta">
                  <span>
                    {item.model || "unknown"} · {formatClock(item.created_at)}
                  </span>
                  <span>
                    {(item.latency_ms / 1000).toFixed(2)}s · $
                    {item.actual_cost_usd.toFixed(6)}
                  </span>
                </div>

                <div className="mini-bar-track">
                  <div
                    className="mini-bar-fill"
                    style={{
                      width: `${Math.max(4, Math.min(100, item.cache_hit_rate))}%`,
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
