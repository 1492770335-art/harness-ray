"""Day 4 前缀断口诊断引擎（X-Ray）质检员：
覆盖健康命中、时间戳击穿、随机编号击穿、工具洗牌、系统守则改动、模型切换与上下文肥肉统计。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from harnessray.config import Settings
from harnessray.main import create_app
from harnessray.pricing import calculate_cost
from harnessray.proxy import CapturedExchange, TokenUsage
from harnessray.xray import analyze_context_bloat, diagnose_prefix_diff


def _detail(
    request_id: str,
    body: dict,
    *,
    model: str = "deepseek-flash",
    hit_tokens: int = 0,
    hit_rate: float = 0.0,
    potential_waste_usd: float = 0.00025,
) -> dict:
    return {
        "request_id": request_id,
        "model": model,
        "cache_hit_tokens": hit_tokens,
        "cache_hit_rate": hit_rate,
        "actual_cost_usd": 0.0003,
        "saved_by_cache_usd": 0.0002 if hit_tokens > 0 else 0.0,
        "potential_waste_usd": potential_waste_usd,
        "request_body": body,
    }


def test_healthy_hit_when_prefix_stable_and_only_tail_changes() -> None:
    system_text = "固定不变的系统上岗守则" * 30
    prev = _detail(
        "r1",
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": "第 1 个问题"},
            ],
        },
    )
    curr = _detail(
        "r2",
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": "第 2 个问题"},
            ],
        },
        hit_tokens=1408,
        hit_rate=86.7,
    )

    report = diagnose_prefix_diff(curr, prev)
    assert report["verdict"] == "healthy_hit"
    assert report["cause_code"] == "normal_tail_change"
    assert report["avoidable_waste_usd"] == 0.0
    assert report["lcp_ratio_pct"] > 90.0
    assert report["segments"][0]["status"] == "matched"


def test_detects_timestamp_in_system_prefix_bust() -> None:
    system_text = "固定不变的系统上岗守则" * 30
    prev = _detail(
        "r2",
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_text},
                {"role": "user", "content": "第 2 个问题"},
            ],
        },
        hit_tokens=1408,
        hit_rate=86.7,
    )
    curr = _detail(
        "r3",
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": f"[当前系统时间：2026-12-19 17:05:51]\n{system_text}"},
                {"role": "user", "content": "第 3 个问题"},
            ],
        },
        hit_tokens=0,
        hit_rate=0.0,
        potential_waste_usd=0.00024,
    )

    report = diagnose_prefix_diff(curr, prev)
    assert report["verdict"] == "prefix_busted"
    assert report["cause_code"] == "timestamp_in_prefix"
    assert report["first_diff"]["segment_label"] == "messages[0] (system)"
    assert report["first_diff"]["char_offset_in_segment"] == 0
    assert "2026-12-19 17:05:51" in report["first_diff"]["curr_snippet"]
    assert report["avoidable_waste_usd"] == 0.00024


def test_detects_tool_order_shuffled() -> None:
    tool_a = {"type": "function", "function": {"name": "read_file", "description": "读文件"}}
    tool_b = {"type": "function", "function": {"name": "grep_code", "description": "搜代码"}}

    prev = _detail(
        "t1",
        {
            "model": "deepseek-chat",
            "tools": [tool_a, tool_b],
            "messages": [{"role": "user", "content": "帮我查代码"}],
        },
    )
    curr = _detail(
        "t2",
        {
            "model": "deepseek-chat",
            "tools": [tool_b, tool_a],  # 仅顺序洗牌！
            "messages": [{"role": "user", "content": "继续查"}],
        },
    )

    report = diagnose_prefix_diff(curr, prev)
    assert report["verdict"] == "prefix_busted"
    assert report["cause_code"] == "tool_order_shuffled"
    assert report["first_diff"]["segment_index"] == 0

    # 边界保护：如果工具洗牌但云端实际仍兜底命中 96.6%（如 tool_choice="none"），不能误报冤枉钱
    curr_cloud_hit = _detail(
        "t3",
        curr["request_body"],
        hit_tokens=4992,
        hit_rate=96.6,
        potential_waste_usd=0.0005,
    )
    rep_risk = diagnose_prefix_diff(curr_cloud_hit, prev)
    assert rep_risk["verdict"] == "prefix_risk_but_hit"
    assert rep_risk["cause_code"] == "tool_order_shuffled"
    assert rep_risk["avoidable_waste_usd"] == 0.0


def test_detects_dynamic_uuid_and_model_change() -> None:
    prev = _detail(
        "u1",
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": "trace_id=123e4567-e89b-12d3-a456-426614174000 守则"},
                {"role": "user", "content": "hi"},
            ],
        },
    )
    curr_uuid = _detail(
        "u2",
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": "trace_id=999e4567-e89b-12d3-a456-426614174999 守则"},
                {"role": "user", "content": "hi"},
            ],
        },
    )
    rep_uuid = diagnose_prefix_diff(curr_uuid, prev)
    assert rep_uuid["verdict"] == "prefix_busted"
    assert rep_uuid["cause_code"] == "dynamic_id_in_prefix"

    curr_model = _detail("u3", curr_uuid["request_body"], model="deepseek-v4-pro")
    rep_model = diagnose_prefix_diff(curr_model, prev)
    assert rep_model["verdict"] == "model_changed"


def test_context_bloat_identifies_huge_tool_output() -> None:
    body = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "简短守则"},
            {"role": "user", "content": "运行日志检查"},
            {"role": "tool", "tool_call_id": "call_1", "content": "ERROR line\n" * 500},
        ],
    }
    bloat = analyze_context_bloat(body)
    assert bloat["total_segments"] == 3
    assert bloat["by_role"][0]["role"] == "tool"
    assert bloat["by_role"][0]["share_pct"] > 95.0
    assert "messages[2]" in bloat["heaviest_segments"][0]["label"]


def test_xray_api_endpoints_read_from_sqlite_and_diagnose(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        db_path=str(tmp_path / "xray_api.db"),
        allow_env_hot_reload=False,
    )
    app = create_app(settings)
    store = app.state.store

    sys_text = "超长固定守则" * 40
    ex1 = CapturedExchange(
        request_id="round001",
        method="POST",
        path="/v1/chat/completions",
        model="deepseek-flash",
        is_stream=True,
        status_code=200,
        latency_ms=1000.0,
        request_body={
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": "第一问"},
            ],
        },
        response_text="第一答",
        usage=TokenUsage(1600, 30, 1630, 1408, 192),
    )
    ex2 = CapturedExchange(
        request_id="round002",
        method="POST",
        path="/v1/chat/completions",
        model="deepseek-flash",
        is_stream=True,
        status_code=200,
        latency_ms=1100.0,
        request_body={
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": f"[当前系统时间：2026-12-19 17:20:00]\n{sys_text}"},
                {"role": "user", "content": "第二问"},
            ],
        },
        response_text="第二答",
        usage=TokenUsage(1620, 30, 1650, 0, 1620),
    )
    store.save_exchange(ex1, calculate_cost(ex1.model, ex1.usage))
    store.save_exchange(ex2, calculate_cost(ex2.model, ex2.usage))

    with TestClient(app) as client:
        latest = client.get("/api/xray/latest").json()
        assert latest["curr_request_id"] == "round002"
        assert latest["prev_request_id"] == "round001"
        assert latest["verdict"] == "prefix_busted"
        assert latest["cause_code"] == "timestamp_in_prefix"

        by_id = client.get("/api/exchanges/round002/xray").json()
        assert by_id["cause_code"] == "timestamp_in_prefix"
