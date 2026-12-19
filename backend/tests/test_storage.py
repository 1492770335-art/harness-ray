"""Day 3 数据库与账单质检员：
专门验证 SQLite WAL 模式、冷热分表、重启持久化、SQL 特殊字符安全、以及精确账单计算。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from harnessray.pricing import calculate_cost
from harnessray.proxy import CapturedExchange, TokenUsage
from harnessray.storage import SQLiteStore


def test_deepseek_peak_and_off_peak_cost_calculation() -> None:
    usage = TokenUsage(
        prompt_tokens=1_000_000,
        completion_tokens=100_000,
        total_tokens=1_100_000,
        cache_hit_tokens=800_000,
        cache_miss_tokens=200_000,
    )

    # 周三 UTC 02:00 属于高峰时段（标准价）
    peak_time = datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)
    peak = calculate_cost("deepseek-flash", usage, now_utc=peak_time)
    assert peak.is_off_peak is False
    # 0.8 * 0.006 + 0.2 * 0.30 + 0.1 * 1.20 = 0.0048 + 0.06 + 0.12 = 0.1848
    assert peak.actual_cost_usd == 0.1848
    # 全未命中本来要花：1.0 * 0.30 + 0.1 * 1.20 = 0.42
    assert peak.uncached_cost_usd == 0.42
    # 靠缓存省了：0.42 - 0.1848 = 0.2352
    assert peak.saved_by_cache_usd == 0.2352

    # 周六 UTC 08:00 属于非高峰时段（半价）
    weekend_time = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)
    off_peak = calculate_cost("deepseek-flash", usage, now_utc=weekend_time)
    assert off_peak.is_off_peak is True
    assert off_peak.actual_cost_usd == round(peak.actual_cost_usd * 0.5, 8)
    assert off_peak.saved_by_cache_usd == round(peak.saved_by_cache_usd * 0.5, 8)


def test_sqlite_wal_persistence_and_two_table_detail(tmp_path: Path) -> None:
    db_file = tmp_path / "ledger.db"
    store1 = SQLiteStore(db_file)
    assert store1.get_journal_mode() == "wal"
    assert store1.get_schema_version() == 1

    # 故意在正文里放 SQL 注入样式的危险符号，验证参数化查询完全安全
    tricky_text = "测试安全'; DROP TABLE exchanges; --"
    ex = CapturedExchange(
        request_id="req12345",
        method="POST",
        path="/v1/chat/completions",
        model="deepseek-flash",
        is_stream=True,
        status_code=200,
        latency_ms=1234.5,
        request_body={"model": "deepseek-chat", "messages": [{"role": "user", "content": tricky_text}]},
        response_text=tricky_text,
        usage=TokenUsage(
            prompt_tokens=1624,
            completion_tokens=50,
            total_tokens=1674,
            cache_hit_tokens=1408,
            cache_miss_tokens=216,
        ),
    )
    cost = calculate_cost(ex.model, ex.usage)
    store1.save_exchange(ex, cost)

    # 模拟“关机重启”：重新创建一个全新的 SQLiteStore 指向同一个文件，数据必须完好无损！
    store2 = SQLiteStore(db_file)
    items = store2.list_exchanges(limit=10)
    assert len(items) == 1
    assert items[0]["request_id"] == "req12345"
    assert items[0]["cache_hit_rate"] == 86.7
    assert "request_body" not in items[0]  # 轻流水列表不含大体积原文

    detail = store2.get_exchange_detail("req12345")
    assert detail is not None
    assert detail["request_body"]["messages"][0]["content"] == tricky_text
    assert detail["response_text"] == tricky_text

    summary = store2.get_summary_stats()
    assert summary["total_requests"] == 1
    assert summary["total_cache_hit_tokens"] == 1408
    assert summary["total_saved_by_cache_usd"] > 0
