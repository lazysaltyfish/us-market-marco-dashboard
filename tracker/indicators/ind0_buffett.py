"""Indicator #0: Buffett Indicator — Wilshire 5000 / Nominal GDP (and Fed Z.1 cross-check)."""

from __future__ import annotations

import math
import sqlite3

from tracker import db
from tracker.indicators.alignment import step_quarterly
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import (
    describe,
    eval_loglinear_trend,
    loglinear_trend,
    resample_last,
    trend_dev_sigma,
)

INDICATOR_ID = "0-buffett"
ABS_LINES = [80, 120, 160, 200]


def _classify_regime(ratio_val: float, stats_ratio: dict, dev_sigma: float) -> dict:
    start_year = stats_ratio["window_start"][:4]
    pct = stats_ratio["pct"]
    summary = (
        f"巴菲特指标为 {ratio_val:.1f}%，处于 {start_year} 年以来 {pct:.1f}% 分位，"
        f"较长期对数趋势偏离 {dev_sigma:+.2f}σ。"
    )
    if ratio_val < 75.0:
        return make_regime("UNDERVALUED", "BOTTOM_BUY", "显著低估", summary)
    if ratio_val < 120.0:
        return make_regime("FAIR", "NEUTRAL", "合理区间", summary)
    if ratio_val < 160.0:
        return make_regime("ELEVATED", "NEUTRAL", "偏高", summary)
    if ratio_val < 200.0:
        return make_regime("OVERVALUED", "WATCH_ELEVATED", "高估", summary)
    return make_regime("EXTREME", "TOP_ESCAPE", "极度高估（\"玩火区\"）", summary)


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    w5000 = db.read_series(conn, "YAHOO.W5000", end=as_of)
    gdp = db.read_series(conn, "FRED.GDP", end=as_of)
    ncbe = db.read_series(conn, "FRED.NCBEILQ027S", start="1985-01-01", end=as_of)

    if not w5000:
        raise ValueError("YAHOO.W5000 has no observations")
    if not gdp:
        raise ValueError("FRED.GDP has no observations")

    gdp_fn = step_quarterly(gdp)
    gdp_map = {q: float(v) for q, v in gdp}

    ratio_series: list[tuple[str, float]] = []
    for d, w in w5000:
        g = gdp_fn(d)
        if g is not None and g > 0.0:
            ratio_series.append((d, float(w) / g * 100.0))

    if not ratio_series:
        raise ValueError("0-buffett: empty ratio series after GDP alignment")

    z1_ratio_series: list[tuple[str, float]] = []
    for q, z1_mn in ncbe:
        g = gdp_map.get(q)
        if g is not None and g > 0.0:
            z1_ratio_series.append((q, (float(z1_mn) / 1000.0) / g * 100.0))

    gdp_q_series: list[tuple[str, float]] = [
        (q, float(v)) for q, v in gdp if q >= "1985-01-01"
    ]

    trend = loglinear_trend(ratio_series)
    resid_sd = trend["resid_sd"]
    trend_daily: list[tuple[str, float]] = [
        (d, eval_loglinear_trend(trend, d)) for d, _ in ratio_series
    ]

    latest_d, latest_r = ratio_series[-1]
    dev_sigma = trend_dev_sigma(trend, latest_d, latest_r)

    # Weekly resampled payload group + latest daily point appended if not already the week's last
    weekly = resample_last(ratio_series, "W")
    if weekly[-1][0] != latest_d:
        weekly.append((latest_d, latest_r))

    w_dates: list[str] = []
    w_ratio: list[float] = []
    w_trend: list[float] = []
    w_m2: list[float] = []
    w_m1: list[float] = []
    w_p1: list[float] = []
    w_p2: list[float] = []
    exp_m2 = math.exp(-2.0 * resid_sd)
    exp_m1 = math.exp(-1.0 * resid_sd)
    exp_p1 = math.exp(1.0 * resid_sd)
    exp_p2 = math.exp(2.0 * resid_sd)

    for d, r in weekly:
        tr = eval_loglinear_trend(trend, d)
        w_dates.append(d)
        w_ratio.append(r)
        w_trend.append(tr)
        w_m2.append(tr * exp_m2)
        w_m1.append(tr * exp_m1)
        w_p1.append(tr * exp_p1)
        w_p2.append(tr * exp_p2)

    # Quarterly payload group: union of z1_ratio and gdp_b dates (>= 1985-01-01)
    z1_map = dict(z1_ratio_series)
    gdp_q_map = dict(gdp_q_series)
    q_dates = sorted(set(z1_map) | set(gdp_q_map))
    q_z1 = [z1_map.get(q) for q in q_dates]
    q_gdp = [gdp_q_map.get(q) for q in q_dates]

    # Scissors since first W5000 obs >= 2000-01-01
    base_item = next(((d, float(w)) for d, w in w5000 if d >= "2000-01-01"), w5000[0])
    base_date, base_w5000 = base_item
    base_gdp = gdp_fn(base_date)
    latest_w5000_d, latest_w5000 = w5000[-1]
    latest_gdp = gdp_fn(latest_w5000_d)
    scissors = {
        "base_date": base_date,
        "mktcap_multiple": float(latest_w5000) / base_w5000 if base_w5000 > 0 else None,
        "gdp_multiple": latest_gdp / base_gdp if (latest_gdp and base_gdp and base_gdp > 0) else None,
    }

    stats_ratio = describe(ratio_series)
    stats: dict[str, dict] = {"ratio": stats_ratio}
    if z1_ratio_series:
        stats["z1_ratio"] = describe(z1_ratio_series)

    regime = _classify_regime(latest_r, stats_ratio, dev_sigma)

    thresholds = [
        {"metric": "ratio", "type": "band", "from": None, "to": 75.0, "label_zh": "显著低估", "state": "BOTTOM_BUY"},
        {"metric": "ratio", "type": "band", "from": 75.0, "to": 120.0, "label_zh": "合理区间", "state": "NEUTRAL"},
        {"metric": "ratio", "type": "band", "from": 120.0, "to": 160.0, "label_zh": "偏高", "state": "NEUTRAL"},
        {"metric": "ratio", "type": "band", "from": 160.0, "to": 200.0, "label_zh": "高估", "state": "WATCH_ELEVATED"},
        {"metric": "ratio", "type": "band", "from": 200.0, "to": None, "label_zh": "极度高估（玩火区）", "state": "TOP_ESCAPE"},
    ]

    signals = {
        "trend": trend,
        "trend_dev_sigma": dev_sigma,
        "z1_latest": {"date": z1_ratio_series[-1][0], "value": z1_ratio_series[-1][1]} if z1_ratio_series else None,
        "scissors": scissors,
        "abs_lines": list(ABS_LINES),
    }

    extremes = build_extremes(
        ratio_series,
        metric="ratio",
        stats_window_vals=[v for _, v in ratio_series],
        bench=bench,
        extremes_start="1990-01-01",
        k=6,
        sep_days=365,
    )

    series_payload = {
        "w": {
            "freq": "W",
            "dates": w_dates,
            "values": {
                "ratio": w_ratio,
                "trend": w_trend,
                "band_m2": w_m2,
                "band_m1": w_m1,
                "band_p1": w_p1,
                "band_p2": w_p2,
            },
            "units": {
                "ratio": "%",
                "trend": "%",
                "band_m2": "%",
                "band_m1": "%",
                "band_p1": "%",
                "band_p2": "%",
            },
            "decimals": {
                "ratio": 1,
                "trend": 1,
                "band_m2": 1,
                "band_m1": 1,
                "band_p1": 1,
                "band_p2": 1,
            },
        },
        "q": {
            "freq": "Q",
            "dates": q_dates,
            "values": {
                "z1_ratio": q_z1,
                "gdp_b": q_gdp,
            },
            "units": {
                "z1_ratio": "%",
                "gdp_b": "USD bn",
            },
            "decimals": {
                "z1_ratio": 1,
                "gdp_b": 1,
            },
        },
    }

    formula = {
        "text_zh": "美股总市值代理（FT Wilshire 5000 全市值指数，1 点 ≈ 10 亿美元）除以美国名义 GDP（季度 SAAR，阶梯前向填充）× 100%",
        "expr": "Buffett(%) = W5000 / GDP_q × 100",
    }

    sources = [
        build_source_info(
            conn,
            "YAHOO.W5000",
            name="FT Wilshire 5000 Full Cap Index (^W5000, Yahoo Finance)",
            url="https://finance.yahoo.com/quote/%5EW5000/history",
            note_zh="Wilshire 5000 全市值指数设计口径为 1 点 ≈ 10 亿美元美股总市值；日频收盘价。",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.GDP",
            name="US Nominal GDP (FRED GDP, SAAR)",
            url="https://fred.stlouisfed.org/series/GDP",
            note_zh="季度经季调折年名义 GDP（十亿美元），未发布季度沿用最新已公布季度，不做线性插值。",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.NCBEILQ027S",
            name="Fed Z.1 Nonfinancial Corporate Equities (FRED NCBEILQ027S)",
            url="https://fred.stlouisfed.org/series/NCBEILQ027S",
            note_zh="美联储 Z.1 非金融企业股票市值季度交叉验证口径（存在约 1 季度公布滞后）。",
            as_of=as_of,
        ),
    ]

    metrics = {
        "ratio": ratio_series,
        "z1_ratio": z1_ratio_series,
        "gdp_b": gdp_q_series,
        "trend": trend_daily,
    }

    return IndicatorResult(
        indicator_id=INDICATOR_ID,
        as_of=latest_d,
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
