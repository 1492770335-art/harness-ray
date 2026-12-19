import { useEffect, useState } from "react";
import { getValveConfig, setValveEnabled } from "../api";
import type { ValveConfig } from "../types";

export function ValveSwitch({ refresh }: { refresh: number }) {
  const [config, setConfig] = useState<ValveConfig | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [switchFailed, setSwitchFailed] = useState(false);

  // 切换期间取消旧查询，防止刷新结果覆盖刚刚写入的配置。
  useEffect(() => {
    if (saving) return;
    const controller = new AbortController();
    getValveConfig(controller.signal)
      .then((current) => {
        if (controller.signal.aborted) return;
        setConfig(current);
        setError("");
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setConfig(null);
          setError("无法读取策略，请刷新重试");
        }
      });
    return () => controller.abort();
  }, [refresh, saving]);

  async function toggle() {
    if (!config || saving) return;
    setSwitchFailed(false);
    setSaving(true);
    try {
      setConfig(await setValveEnabled(!config.enabled));
    } catch {
      setConfig(null);
      setSwitchFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="valve">
      <button
        type="button"
        role="switch"
        aria-label="主动瘦身阀"
        aria-checked={config?.enabled ?? false}
        disabled={!config || saving}
        onClick={toggle}
      >
        <span className="switch-track" />
        {saving ? "正在切换…" : !config ? "瘦身阀状态待确认" :
          config.enabled ? "主动瘦身阀已开启" : "只看不改 · 点击开启瘦身阀"}
      </button>
      <span aria-live="polite">
        {error || (config && <>
          {config.enabled ? "生效中" : "开启后"} · {config.stabilize_tools ? "工具按名称排序" : "工具排序已关闭"}
          {" · "}{config.offload_large_tool_outputs
            ? `旧工具日志超过 ${config.offload_char_threshold} 字存本机`
            : "日志卸载已关闭"}
        </>)}
      </span>
      {switchFailed && <span className="loss" role="alert">未能确认切换成功，请核对开关状态。</span>}
    </div>
  );
}
