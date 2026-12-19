/**
 * 后端请求工具（前后端通信的“外卖小哥”）
 * 所有请求都走 /api/*，由 Vite 开发代理无缝转交给本机 8787 端口的 Python 后端。
 */

import type { ExchangeDetail, LedgerSummary, PrefixDiagnosis, RecentResponse, ValveConfig } from "./types";

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    throw new Error(`接口请求失败（状态码 ${resp.status}）`);
  }
  return (await resp.json()) as T;
}

export function getExchangeDetail(requestId: string, signal?: AbortSignal) {
  return fetchJson<ExchangeDetail>(`/api/exchanges/${encodeURIComponent(requestId)}`, { signal });
}

export function getValveConfig(signal?: AbortSignal) {
  return fetchJson<ValveConfig>("/api/valve/config", { signal });
}

export function setValveEnabled(enabled: boolean) {
  return fetchJson<ValveConfig>("/api/valve/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
}

export function getLedgerSummary(): Promise<LedgerSummary> {
  return fetchJson<LedgerSummary>("/api/summary");
}

export function getRecentExchanges(limit = 50): Promise<RecentResponse> {
  return fetchJson<RecentResponse>(`/api/recent?limit=${limit}`);
}

export function getExchangeXRay(
  requestId: string,
  compareTo?: string | null
): Promise<PrefixDiagnosis> {
  const query = compareTo ? `?compare_to=${encodeURIComponent(compareTo)}` : "";
  return fetchJson<PrefixDiagnosis>(
    `/api/exchanges/${encodeURIComponent(requestId)}/xray${query}`
  );
}
