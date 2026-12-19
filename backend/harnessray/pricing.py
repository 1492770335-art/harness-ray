"""真实账单与缓存省钱/冤枉钱计算器。

价格单位统一为：每 100 万个 Token（1M tokens）对应的美元价格（USD）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from harnessray.proxy import TokenUsage


@dataclass(frozen=True)
class ModelPricing:
    """单个模型在标准时段（Peak）下的每百万 Token 美元单价。"""

    canonical_name: str
    cache_hit_per_1m_usd: float
    cache_miss_per_1m_usd: float
    output_per_1m_usd: float
    supports_off_peak_half_price: bool = False


# 参考 DeepSeek 官方公开价目表（含高峰时段标准价；非高峰时段与周末享 5 折）
MODEL_PRICING_CATALOG: dict[str, ModelPricing] = {
    "deepseek-flash": ModelPricing(
        canonical_name="deepseek-flash",
        cache_hit_per_1m_usd=0.006,
        cache_miss_per_1m_usd=0.30,
        output_per_1m_usd=1.20,
        supports_off_peak_half_price=True,
    ),
    "deepseek-chat": ModelPricing(
        canonical_name="deepseek-flash",
        cache_hit_per_1m_usd=0.006,
        cache_miss_per_1m_usd=0.30,
        output_per_1m_usd=1.20,
        supports_off_peak_half_price=True,
    ),
    "deepseek-v4-pro": ModelPricing(
        canonical_name="deepseek-v4-pro",
        cache_hit_per_1m_usd=0.044,
        cache_miss_per_1m_usd=1.32,
        output_per_1m_usd=3.96,
        supports_off_peak_half_price=True,
    ),
    "deepseek-reasoner": ModelPricing(
        canonical_name="deepseek-v4-pro",
        cache_hit_per_1m_usd=0.044,
        cache_miss_per_1m_usd=1.32,
        output_per_1m_usd=3.96,
        supports_off_peak_half_price=True,
    ),
}

DEFAULT_PRICING = MODEL_PRICING_CATALOG["deepseek-flash"]


@dataclass(frozen=True)
class CostBreakdown:
    """单次请求的精细美元账单拆解。"""

    pricing_model: str
    is_off_peak: bool
    actual_cost_usd: float  # 本轮实际花费
    uncached_cost_usd: float  # 如果完全没命中缓存，本来要花多少钱
    saved_by_cache_usd: float  # 靠前缀缓存省下来的钱
    potential_waste_usd: float  # 未命中部分相比“命中价”多掏的差价（缓存击穿时即为冤枉钱上限）


def is_deepseek_off_peak(now_utc: datetime | None = None) -> bool:
    """判断当前 UTC 时间是否处于 DeepSeek 非高峰半价时段。

    高峰时段：周一至周五（weekday 0..4）UTC 01:00-04:00 与 06:00-10:00。
    其余时段（含周末全天）为非高峰 5 折时段。
    """
    dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if dt.weekday() >= 5:
        return True
    hour = dt.hour
    in_peak = (1 <= hour < 4) or (6 <= hour < 10)
    return not in_peak


def resolve_pricing(model_name: str) -> ModelPricing:
    """根据返回或请求的模型名查找最匹配的单价配置。"""
    normalized = (model_name or "").strip().lower()
    if normalized in MODEL_PRICING_CATALOG:
        return MODEL_PRICING_CATALOG[normalized]
    for key, pricing in MODEL_PRICING_CATALOG.items():
        if normalized.startswith(key):
            return pricing
    return DEFAULT_PRICING


def calculate_cost(
    model_name: str,
    usage: TokenUsage,
    *,
    now_utc: datetime | None = None,
) -> CostBreakdown:
    """根据模型名和 Token 读数计算实花金额、缓存省钱额与未命中差价。"""
    pricing = resolve_pricing(model_name)
    off_peak = pricing.supports_off_peak_half_price and is_deepseek_off_peak(now_utc)
    multiplier = 0.5 if off_peak else 1.0

    hit_rate_per_1m = pricing.cache_hit_per_1m_usd * multiplier
    miss_rate_per_1m = pricing.cache_miss_per_1m_usd * multiplier
    out_rate_per_1m = pricing.output_per_1m_usd * multiplier

    hit_tokens = max(usage.cache_hit_tokens, 0)
    miss_tokens = max(usage.cache_miss_tokens, 0)
    out_tokens = max(usage.completion_tokens, 0)
    total_in_tokens = hit_tokens + miss_tokens

    actual_cost = (
        hit_tokens * hit_rate_per_1m
        + miss_tokens * miss_rate_per_1m
        + out_tokens * out_rate_per_1m
    ) / 1_000_000.0

    uncached_cost = (
        total_in_tokens * miss_rate_per_1m + out_tokens * out_rate_per_1m
    ) / 1_000_000.0

    saved_by_cache = max(uncached_cost - actual_cost, 0.0)
    potential_waste = max(
        miss_tokens * (miss_rate_per_1m - hit_rate_per_1m) / 1_000_000.0,
        0.0,
    )

    return CostBreakdown(
        pricing_model=pricing.canonical_name,
        is_off_peak=off_peak,
        actual_cost_usd=round(actual_cost, 8),
        uncached_cost_usd=round(uncached_cost, 8),
        saved_by_cache_usd=round(saved_by_cache, 8),
        potential_waste_usd=round(potential_waste, 8),
    )
