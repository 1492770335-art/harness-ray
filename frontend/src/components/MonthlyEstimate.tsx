import type { PrefixDiagnosis } from "../types";

interface MonthlyEstimateProps {
  diagnosis: PrefixDiagnosis;
  daily: number;
  onChange: (daily: number) => void;
}

function monthlyCny(usd: number, daily: number) {
  const amount = usd * daily * 30 * 7.2;
  if (amount > 0 && amount < 0.01) return "不足 ¥0.01";
  return "¥" + amount.toLocaleString("zh-CN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  });
}

export function MonthlyEstimate({ diagnosis, daily, onChange }: MonthlyEstimateProps) {
  return (
    <section className="section-block monthly">
      <div className="section-heading">
        <h3>月度人民币放大镜</h3>
        <div className="choices" role="group" aria-label="日均请求量">
          {[50, 200, 1000].map((count) => (
            <button type="button" key={count} aria-pressed={daily === count}
              onClick={() => onChange(count)}>{count}</button>
          ))}
        </div>
        <span className="panel-hint">轮/天</span>
      </div>
      <div className="monthly-values" aria-live="polite">
        <div>
          预计每月可避免多花
          <strong className={diagnosis.avoidable_waste_usd > 0 ? "loss" : ""}>
            {monthlyCny(diagnosis.avoidable_waste_usd, daily)}
          </strong>
        </div>
        <div>
          预计每月缓存省下
          <strong className="gain">{monthlyCny(diagnosis.saved_by_cache_usd, daily)}</strong>
        </div>
      </div>
      <div className="panel-hint">按本轮费用 × {daily} 轮 × 30 天估算 · 1 美元折合 7.2 元</div>
    </section>
  );
}
