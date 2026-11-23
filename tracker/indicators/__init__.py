"""Indicator registry and compute_all() orchestration (§2.5.4, §2.6)."""

from __future__ import annotations

import sqlite3
from types import ModuleType

from tracker.indicators import (
    benchmark,
    ind0_buffett,
    ind1_shiller_ecy,
    ind2_yield_curve,
    ind3_hy_oas,
    ind4_vix_term,
    ind5_net_liquidity,
    ind6_margin_debt,
)
from tracker.indicators.base import persist_indicator

INDICATORS: list[dict] = [
    {
        "id": "0-buffett",
        "index": 0,
        "slug": "buffett",
        "title_zh": "巴菲特指标",
        "short_zh": "巴菲特指标",
        "tag_zh": "#0 核心总锚",
        "tagline_zh": "核心总锚",
        "title_en": "Buffett Indicator",
        "primary_metric": "ratio",
        "freq": "D",
        "module": "tracker.indicators.ind0_buffett",
    },
    {
        "id": "1-shiller-ecy",
        "index": 1,
        "slug": "shiller-ecy",
        "title_zh": "席勒超额收益率",
        "short_zh": "席勒 ECY",
        "tag_zh": "#1 估值引力",
        "tagline_zh": "估值引力",
        "title_en": "Shiller CAPE & ECY",
        "primary_metric": "ecy",
        "freq": "M",
        "module": "tracker.indicators.ind1_shiller_ecy",
    },
    {
        "id": "2-yield-curve",
        "index": 2,
        "slug": "yield-curve",
        "title_zh": "美债收益率曲线利差",
        "short_zh": "美债利差",
        "tag_zh": "#2 衰退计时",
        "tagline_zh": "衰退计时",
        "title_en": "Treasury Yield Spreads",
        "primary_metric": "s10y2y",
        "freq": "D",
        "module": "tracker.indicators.ind2_yield_curve",
    },
    {
        "id": "3-hy-oas",
        "index": 3,
        "slug": "hy-oas",
        "title_zh": "高收益债信用利差",
        "short_zh": "高收益债 OAS",
        "tag_zh": "#3 大底之王",
        "tagline_zh": "大底之王",
        "title_en": "High-Yield OAS",
        "primary_metric": "oas",
        "freq": "D",
        "module": "tracker.indicators.ind3_hy_oas",
    },
    {
        "id": "4-vix-term",
        "index": 4,
        "slug": "vix-term",
        "title_zh": "VIX 恐慌指数 & 期限结构",
        "short_zh": "VIX 期限结构",
        "tag_zh": "#4 右侧恐慌坑",
        "tagline_zh": "右侧恐慌坑",
        "title_en": "VIX & VIX/VIX3M",
        "primary_metric": "ratio",
        "freq": "D",
        "module": "tracker.indicators.ind4_vix_term",
    },
    {
        "id": "5-net-liquidity",
        "index": 5,
        "slug": "net-liquidity",
        "title_zh": "美联储净流动性",
        "short_zh": "美联储净流动性",
        "tag_zh": "#5 中期水源",
        "tagline_zh": "中期水源",
        "title_en": "Fed Net Liquidity",
        "primary_metric": "netliq_b",
        "freq": "W",
        "module": "tracker.indicators.ind5_net_liquidity",
    },
    {
        "id": "6-margin-debt",
        "index": 6,
        "slug": "margin-debt",
        "title_zh": "融资融券杠杆率",
        "short_zh": "FINRA 融资率",
        "tag_zh": "#6 杠杆双生子",
        "tagline_zh": "杠杆双生子",
        "title_en": "FINRA Margin Debt",
        "primary_metric": "yoy",
        "freq": "M",
        "module": "tracker.indicators.ind6_margin_debt",
    },
]

_INDICATOR_MODULES: dict[str, ModuleType] = {
    "0-buffett": ind0_buffett,
    "1-shiller-ecy": ind1_shiller_ecy,
    "2-yield-curve": ind2_yield_curve,
    "3-hy-oas": ind3_hy_oas,
    "4-vix-term": ind4_vix_term,
    "5-net-liquidity": ind5_net_liquidity,
    "6-margin-debt": ind6_margin_debt,
}


def compute_all(
    conn: sqlite3.Connection,
    *,
    as_of: str | None = None,
) -> dict[str, dict]:
    """Compute S&P 500 benchmark and indicators 0..6, persisting each to SQLite (§2.5.4, §2.6).

    Each step is isolated so one failure does not block persisting the others; if any step fails,
    a RuntimeError summarizing all failures is raised at the end.
    """
    errors: list[tuple[str, Exception]] = []
    bench_helper: benchmark.BenchmarkHelper

    try:
        _, bench_helper = benchmark.compute_benchmark(conn, as_of=as_of)
    except Exception as exc:
        errors.append(("benchmark", exc))
        bench_helper = benchmark.BenchmarkHelper([])

    results: dict[str, dict] = {}
    for meta in INDICATORS:
        ind_id = meta["id"]
        mod = _INDICATOR_MODULES[ind_id]
        try:
            ind_res = mod.compute(conn, bench_helper, as_of=as_of)
            results[ind_id] = persist_indicator(conn, ind_res)
        except Exception as exc:
            errors.append((ind_id, exc))

    if errors:
        msg = "; ".join(f"{name}: {exc}" for name, exc in errors)
        raise RuntimeError(f"compute_all failed for {len(errors)} component(s): {msg}")

    return results
