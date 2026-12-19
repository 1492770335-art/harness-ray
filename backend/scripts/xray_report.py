r"""Day 4 终端版 X-Ray 体检报告打印器：
直接读取本地 D:\harness-ray\data\harnessray.db 里的真实记录，逐轮做“大家来找茬”断口诊断！

运行方式（在 D:\harness-ray\backend 目录下）：
  .\.venv\Scripts\python.exe scripts\xray_report.py
"""

from __future__ import annotations

from harnessray.config import settings
from harnessray.storage import SQLiteStore, resolve_db_path
from harnessray.xray import diagnose_prefix_diff


def main() -> None:
    store = SQLiteStore(resolve_db_path(settings.db_path))
    recent = store.list_exchanges(limit=10)
    if not recent:
        print("账本里还没有记录，请先跑一遍 demo_deepseek_cache.py！")
        return

    # 按时间从旧到新逐轮诊断
    ordered = list(reversed(recent))
    print(f"🔬 HarnessRay X-Ray 体检报告（共读取最近 {len(ordered)} 笔真实记录）")
    print("=" * 70)

    for idx, item in enumerate(ordered, start=1):
        req_id = item["request_id"]
        curr = store.get_exchange_detail(req_id)
        prev = store.get_previous_exchange_detail(req_id)
        assert curr is not None
        diag = diagnose_prefix_diff(curr, prev)

        print(f"\n第 {idx} 笔 | 编号 #{req_id} | 对照上一笔 #{diag['prev_request_id'] or '无'}")
        print(f"  体检判定：{diag['verdict_label']}")
        print(f"  破案结论：{diag['cause_title']} ({diag['cause_code']})")
        print(f"  大白话解释：{diag['cause_explanation_zh']}")
        print(
            f"  数字指标：云端缓存命中 {diag['actual_cache_hit_rate_pct']:.1f}% | "
            f"前缀字符一致率 {diag['lcp_ratio_pct']:.1f}% | "
            f"实花 ${diag['actual_cost_usd']:.6f} | "
            f"已省 ${diag['saved_by_cache_usd']:.6f} | "
            f"可避免冤枉钱 ${diag['avoidable_waste_usd']:.6f}"
        )

        diff = diag.get("first_diff")
        if diff:
            print(
                f"  🔍 犯罪现场：位于 {diff['segment_label']} 第 {diff['char_offset_in_segment']} 个字符处开始分叉"
            )
            print(f"     上一轮片段：{diff['prev_snippet'][:70]!r}")
            print(f"     本轮片段  ：{diff['curr_snippet'][:70]!r}")
        print(f"  💡 修复建议：{diag['advice_zh']}")


if __name__ == "__main__":
    main()
