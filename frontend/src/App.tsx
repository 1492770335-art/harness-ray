import { useCallback, useEffect, useState } from "react";
import { getExchangeDetail, getExchangeXRay, getLedgerSummary, getRecentExchanges } from "./api";
import { KpiBar } from "./components/KpiBar";
import { needsAttention, TimelineList } from "./components/TimelineList";
import { ValveSwitch } from "./components/ValveSwitch";
import { XRayPanel } from "./components/XRayPanel";
import type {
  ExchangeDetail,
  ExchangeSummaryItem,
  LedgerSummary,
  PrefixDiagnosis,
} from "./types";

export default function App() {
  const [summary, setSummary] = useState<LedgerSummary | null>(null);
  const [items, setItems] = useState<ExchangeSummaryItem[]>([]);
  const [chosenId, setChosenId] = useState<string | null>(null);
  const [issuesOnly, setIssuesOnly] = useState(false);
  const visible = issuesOnly ? items.filter(needsAttention) : items;
  const selectedId = visible.find((item) => item.request_id === chosenId)?.request_id
    ?? visible[0]?.request_id ?? null;
  const [detail, setDetail] = useState<ExchangeDetail | null>(null);
  const [detailFailed, setDetailFailed] = useState(false);
  const [diagnosisError, setDiagnosisError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [retry, setRetry] = useState(0);
  const [compareTo, setCompareTo] = useState<string>("");
  const [diagnosis, setDiagnosis] = useState<PrefixDiagnosis | null>(null);
  const [loadingDiagnosis, setLoadingDiagnosis] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDashboard = useCallback(async () => {
    setRefresh((value) => value + 1);
    try {
      const [sumData, recentData] = await Promise.all([
        getLedgerSummary(),
        getRecentExchanges(50),
      ]);
      setSummary(sumData);
      setItems(recentData.items);
      setError(null);
    } catch {
      setError("无法读取账本，请确认本地服务已在 8787 端口启动。");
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

  // 只在换轮次时取原文，切换对照时复用本轮消息。
  useEffect(() => {
    setDetail(null);
    setDetailFailed(false);
    if (!selectedId) return;
    const controller = new AbortController();
    getExchangeDetail(selectedId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setDetail(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setDetailFailed(true);
      });
    return () => controller.abort();
  }, [selectedId, retry]);

  useEffect(() => {
    setDiagnosis(null);
    setDiagnosisError(false);
    setLoadingDiagnosis(Boolean(selectedId));
    if (!selectedId) return;
    let cancelled = false;

    getExchangeXRay(selectedId, compareTo || null)
      .then((data) => {
        if (!cancelled) {
          setDiagnosis(data);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDiagnosisError(true);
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
  }, [selectedId, compareTo, retry]);

  const handleSelectRequest = (reqId: string) => {
    setChosenId(reqId);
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
              前缀缓存与对话成本诊断
            </div>
          </div>
        </div>

        <div className="topbar-controls">
          <ValveSwitch refresh={refresh} />
          <button
            type="button"
            className={`btn ${autoRefresh ? "active" : ""}`}
            onClick={() => setAutoRefresh((v) => !v)}
          >
            {autoRefresh ? "每 5 秒刷新" : "自动刷新已关"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              void loadDashboard();
              setRetry((value) => value + 1);
            }}
          >
            立即刷新
          </button>
        </div>
      </header>

      {error && <div className="error-banner">⚠️ {error}</div>}
      {diagnosisError && <div className="error-banner">本轮诊断加载失败，请点击“立即刷新”重试。</div>}

      <KpiBar summary={summary} />

      <main className="workspace">
        <TimelineList
          items={visible}
          issuesOnly={issuesOnly}
          onFilterChange={(value) => {
            setIssuesOnly(value);
            setChosenId(selectedId);
            setCompareTo("");
          }}
          selectedId={selectedId}
          onSelect={handleSelectRequest}
        />
        <XRayPanel
          diagnosis={diagnosis?.curr_request_id === selectedId ? diagnosis : null}
          detail={detail?.request_id === selectedId ? detail : null}
          detailFailed={detailFailed}
          loading={loadingDiagnosis}
          allItems={items}
          compareTo={compareTo}
          onCompareToChange={(value) => {
            setChosenId(selectedId);
            setCompareTo(value);
          }}
        />
      </main>
    </div>
  );
}
