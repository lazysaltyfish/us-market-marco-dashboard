"""Indicator #5: Fed Net Liquidity — WALCL - TGA (WTREGEN) - ON RRP (RRPONTSYD)."""

from __future__ import annotations

import sqlite3

from tracker import db
from tracker.indicators.alignment import asof
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import change_over, describe

INDICATOR_ID = "5-net-liquidity"


def _classify_regime(
    netliq_latest: float,
    chg_13w: float | None,
    chg_52w: float | None,
) -> dict:
    t_val = netliq_latest / 1000.0
    c13_str = f"{chg_13w:+.1f}B" if chg_13w is not None else "—"
    c52_str = f"{chg_52w:+.1f}B" if chg_52w is not None else "—"
    if chg_13w is not None and chg_13w > 150.0:
        summary = (
            f"美联储净流动性为 ${t_val:.2f}T（${netliq_latest:,.1f}B），"
            f"近 13 周变化 {c13_str}（近 52 周 {c52_str}），处于流动性扩张注水阶段。"
        )
        return make_regime("EXPANDING", "NEUTRAL", "流动性扩张", summary)
    if chg_13w is not None and chg_13w < -150.0:
        summary = (
            f"美联储净流动性为 ${t_val:.2f}T（${netliq_latest:,.1f}B），"
            f"近 13 周变化 {c13_str}（近 52 周 {c52_str}），市场水源明显收缩抽水。"
        )
        return make_regime(
            "CONTRACTING",
            "WATCH_ELEVATED",
            "流动性收缩（抽水）",
            summary,
            prefix_override="保持警惕",
        )
    summary = (
        f"美联储净流动性为 ${t_val:.2f}T（${netliq_latest:,.1f}B），"
        f"近 13 周变化 {c13_str}（近 52 周 {c52_str}），水源整体平稳。"
    )
    return make_regime("STABLE", "NEUTRAL", "平稳", summary)


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    walcl_raw = db.read_series(conn, "FRED.WALCL", end=as_of)
    wtregen_raw = db.read_series(conn, "FRED.WTREGEN", end=as_of)
    rrp_raw = db.read_series(conn, "FRED.RRPONTSYD", end=as_of)

    if not walcl_raw or not wtregen_raw:
        raise ValueError("FRED.WALCL or FRED.WTREGEN has no observations")

    tga_map = {d: float(v) for d, v in wtregen_raw}
    rrp_fn = asof(rrp_raw)

    walcl_b_series: list[tuple[str, float]] = []
    tga_b_series: list[tuple[str, float]] = []
    rrp_b_series: list[tuple[str, float]] = []
    netliq_b_series: list[tuple[str, float]] = []

    for w, walcl_mn in walcl_raw:
        tga_mn = tga_map.get(w)
        if tga_mn is None:
            continue
        walcl_b = float(walcl_mn) / 1000.0
        tga_b = tga_mn / 1000.0
        rrp_val = rrp_fn(w)
        rrp_b = float(rrp_val) if rrp_val is not None else 0.0
        netliq_b = walcl_b - tga_b - rrp_b

        walcl_b_series.append((w, walcl_b))
        tga_b_series.append((w, tga_b))
        rrp_b_series.append((w, rrp_b))
        netliq_b_series.append((w, netliq_b))

    if not netliq_b_series:
        raise ValueError("5-net-liquidity: no overlapping weekly dates for WALCL and WTREGEN")

    latest_w, latest_netliq = netliq_b_series[-1]
    chg_13w = change_over(netliq_b_series, 13)
    chg_52w = change_over(netliq_b_series, 52)
    yoy_pct: float | None = None
    if len(netliq_b_series) > 52 and netliq_b_series[-53][1] != 0.0:
        yoy_pct = (latest_netliq / netliq_b_series[-53][1] - 1.0) * 100.0

    components_delta = {}
    for key, ser in (
        ("walcl_b", walcl_b_series),
        ("tga_b", tga_b_series),
        ("rrp_b", rrp_b_series),
        ("netliq_b", netliq_b_series),
    ):
        components_delta[key] = {
            "latest": ser[-1][1],
            "d4w": change_over(ser, 4),
            "d13w": change_over(ser, 13),
        }

    rrp_peak = None
    if rrp_raw:
        pk_d, pk_v = max(rrp_raw, key=lambda item: (float(item[1]), item[0]))
        rrp_peak = {"date": pk_d, "value": float(pk_v)}

    regime = _classify_regime(latest_netliq, chg_13w, chg_52w)

    stats = {
        "netliq_b": describe(netliq_b_series),
        "walcl_b": describe(walcl_b_series),
        "tga_b": describe(tga_b_series),
        "rrp_b": describe(rrp_b_series),
    }

    thresholds = [
        {"metric": "chg_13w", "type": "line", "value": -150.0, "label_zh": "13周收缩线 (-$150B)", "state": "WATCH_ELEVATED"},
        {"metric": "chg_13w", "type": "line", "value": 150.0, "label_zh": "13周扩张线 (+$150B)", "state": "NEUTRAL"},
    ]

    signals = {
        "chg_13w": chg_13w,
        "chg_52w": chg_52w,
        "yoy_pct": yoy_pct,
        "components_delta": components_delta,
        "as_of": latest_w,
        "rrp_peak": rrp_peak,
    }

    extremes = build_extremes(
        netliq_b_series,
        metric="netliq_b",
        stats_window_vals=[v for _, v in netliq_b_series],
        bench=bench,
        extremes_start=netliq_b_series[0][0],
        k=6,
        sep_days=365,
    )

    series_payload = {
        "w": {
            "freq": "W",
            "dates": [d for d, _ in netliq_b_series],
            "values": {
                "walcl_b": [v for _, v in walcl_b_series],
                "tga_b": [v for _, v in tga_b_series],
                "rrp_b": [v for _, v in rrp_b_series],
                "netliq_b": [v for _, v in netliq_b_series],
            },
            "units": {
                "walcl_b": "USD bn",
                "tga_b": "USD bn",
                "rrp_b": "USD bn",
                "netliq_b": "USD bn",
            },
            "decimals": {
                "walcl_b": 1,
                "tga_b": 1,
                "rrp_b": 1,
                "netliq_b": 1,
            },
        }
    }

    formula = {
        "text_zh": "美联储总资产（WALCL）减去财政部一般账户（TGA/WTREGEN）减去隔夜逆回购余额（ON RRP），统一换算为十亿美元（$B）",
        "expr": "NetLiq($B) = WALCL/1000 - WTREGEN/1000 - RRPONTSYD",
    }

    sources = [
        build_source_info(
            conn,
            "FRED.WALCL",
            name="Federal Reserve Total Assets (FRED WALCL, H.4.1 Wed)",
            url="https://fred.stlouisfed.org/series/WALCL",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.WTREGEN",
            name="Treasury General Account (FRED WTREGEN, H.4.1 Wed)",
            url="https://fred.stlouisfed.org/series/WTREGEN",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.RRPONTSYD",
            name="Overnight Reverse Repurchase Agreements (FRED RRPONTSYD, daily)",
            url="https://fred.stlouisfed.org/series/RRPONTSYD",
            note_zh="按周三 WALCL 日期前向 as-of 对齐；2003-02-07 之前按 0 处理。",
            as_of=as_of,
        ),
    ]

    metrics = {
        "netliq_b": netliq_b_series,
        "walcl_b": walcl_b_series,
        "tga_b": tga_b_series,
        "rrp_b": rrp_b_series,
    }

    return IndicatorResult(
        indicator_id=INDICATOR_ID,
        as_of=latest_w,
        series=series_payload,
        stats=stats,
        thresholds=thresholds,
        regime=regime,
        signals=signals,
        extremes=extremes,
        formula=formula,
        sources=sources,
        metrics=metrics,
    )
