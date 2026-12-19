import { useCallback, useEffect, useState } from "react";
import { getExchangeXRay, getLedgerSummary, getRecentExchanges } from "./api";
import { KpiBar } from "./components/KpiBar";
import { TimelineList } from "./components/TimelineList";
import { XRayPanel } from "./components/XRayPanel";
import type {
  ExchangeSummaryItem,
  LedgerSummary,
  PrefixDiagnosis,
} from "./types";

export default function App() {
  const [summary, setSummary] = useState<LedgerSummary | null>(null);
  const [items, setItems] = useState<ExchangeSummaryItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [compareTo, setCompareTo] = useState<string>("");
  const [diagnosis, setDiagnosis] = useState<PrefixDiagnosis | null>(null);
  const [loadingDiagnosis, setLoadingDiagnosis] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    try {
      const [sumData, recentData] = await Promise.all([
        getLedgerSummary(),
        getRecentExchanges(50),
      ]);
      setSummary(sumData);
      setItems(recentData.items);
      setError(null);
      setSelectedId((prev) => {
        if (prev && recentData.items.some((it) => it.request_id === prev)) {
          return prev;
        }
        return recentData.items.length > 0 ? recentData.items[0].request_id : null;
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "无法连接本地 HarnessRay 后端，请确认 8787 端口已启动。"
      );
    }
  }, []);

  // 初次进入页面立即加载，并在开启“自动刷新”时每 5 秒同步一次最新流水
  useEffect(() => {
    void loadDashboard();
    if (!autoRefresh) return;
    const timer = window.setInterval(() => {
      void loadDashboard();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, loadDashboard]);

  // 选中某笔对话或切换对照基准时，拉取 X-Ray 前缀断口诊断
  useEffect(() => {
    if (!selectedId) {
      setDiagnosis(null);
      return;
    }
    let cancelled = false;
    setLoadingDiagnosis(true);

    getExchangeXRay(selectedId, compareTo || null)
      .then((data) => {
        if (!cancelled) {
          setDiagnosis(data);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "加载 X-Ray 诊断失败");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingDiagnosis(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [selectedId, compareTo]);

  const handleSelectRequest = (reqId: string) => {
    setSelectedId(reqId);
    setCompareTo(""); // 切到新记录时恢复“自动对照上一轮”
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-group">
          <div className="brand-logo">HR</div>
          <div>
            <h1 className="brand-title">HarnessRay</h1>
            <div className="brand-subtitle">
              Agent Harness X-Ray · 智能体检仪与前缀缓存透视台
            </div>
          </div>
        </div>

        <div className="topbar-controls">
          <span className="pill-badge">
            <span className="pulse-dot" />
            只看不改 · 智能水表模式 (BASE_URL: http://127.0.0.1:8787/v1)
          </span>
          <button
            type="button"
            className={`btn ${autoRefresh ? "active" : ""}`}
            onClick={() => setAutoRefresh((v) => !v)}
          >
            {autoRefresh ? "自动刷新：开 (5s)" : "自动刷新：关"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => void loadDashboard()}
          >
            立即刷新
          </button>
        </div>
      </header>

      {error && <div className="error-banner">⚠️ {error}</div>}

      <KpiBar summary={summary} />

      <main className="workspace">
        <TimelineList
          items={items}
          selectedId={selectedId}
          onSelect={handleSelectRequest}
        />
        <XRayPanel
          diagnosis={diagnosis}
          loading={loadingDiagnosis}
          allItems={items}
          compareTo={compareTo}
          onCompareToChange={setCompareTo}
        />
      </main>
    </div>
  );
}
