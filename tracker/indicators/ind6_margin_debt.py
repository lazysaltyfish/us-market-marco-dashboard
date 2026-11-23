"""Indicator #6: FINRA Margin Debt / GDP & YoY% — Leverage Twin of Buffett."""

from __future__ import annotations

import sqlite3
from typing import Sequence

from tracker import db
from tracker.indicators.alignment import step_quarterly
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import describe, yoy

INDICATOR_ID = "6-margin-debt"
EUPHORIA_ARM = 40.0
EUPHORIA_RELEASE = 30.0
ROLLOVER_WATCH_MONTHS = 12


def _months_between(later_iso: str, earlier_iso: str) -> int:
    return (int(later_iso[:4]) - int(earlier_iso[:4])) * 12 + (
        int(later_iso[5:7]) - int(earlier_iso[5:7])
    )


def detect_euphoria_episodes(
    yoy_series: Sequence[tuple[str, float]],
    bench: BenchmarkHelper,
    *,
    arm: float = EUPHORIA_ARM,
    release: float = EUPHORIA_RELEASE,
) -> tuple[list[dict], dict | None]:
    """Detect Margin Debt YoY >= 40% euphoria episodes and < 30% rollovers (§2.5.5)."""
    episodes: list[dict] = []
    ep: dict | None = None

    for m, raw_y in yoy_series:
        y = float(raw_y)
        if ep is None and y >= arm:
            ep = {
                "arm": m,
                "peak": y,
                "peak_date": m,
                "rollover": None,
                "rollover_value": None,
            }
        elif ep is not None:
            if y > ep["peak"]:
                ep["peak"] = y
                ep["peak_date"] = m
            if y < release:
                ep["rollover"] = m
                ep["rollover_value"] = y
                ep["spx_fwd_from_rollover"] = bench.spx_fwd_map(m, (6, 12, 24))
                episodes.append(ep)
                ep = None

    return episodes, ep


def _compute_prior_tops_margin_gdp(
    episodes: Sequence[dict],
    margin_gdp: Sequence[tuple[str, float]],
    latest_m: str,
) -> list[dict]:
    """Compute Margin/GDP local peak during each prior major euphoria episode (peak >= 50%)."""
    tops: list[dict] = []
    for ep in episodes:
        roll = ep.get("rollover")
        if roll is None:
            continue
        if ep["peak"] < 50.0:
            continue
        if _months_between(latest_m, roll) <= ROLLOVER_WATCH_MONTHS:
            continue
        window = [(m, v) for m, v in margin_gdp if ep["arm"] <= m <= roll]
        if window:
            pk_m, pk_v = max(window, key=lambda item: (item[1], item[0]))
            tops.append({"date": pk_m, "value": pk_v})
    return tops


def _classify_regime(
    latest_m: str,
    yoy_latest: float,
    margin_gdp_stats: dict,
    episodes: Sequence[dict],
    pending: dict | None,
) -> dict:
    mg_val = margin_gdp_stats["current"]
    mg_pct = margin_gdp_stats["pct"]

    if episodes:
        last_ep = episodes[-1]
        roll = last_ep["rollover"]
        if roll is not None and 0 <= _months_between(latest_m, roll) <= ROLLOVER_WATCH_MONTHS:
            summary = (
                f"融资余额同比由 {last_ep['peak_date'][:7]} 峰值 {last_ep['peak']:+.1f}% 回落至 {yoy_latest:+.1f}%"
                f"（{roll[:7]} 确认跌破 +30% 拐头），融资/GDP 达 {mg_val:.2f}%（{mg_pct:.1f}% 分位）。"
            )
            return make_regime("ROLLOVER", "TOP_ESCAPE", "冲高拐头（逃顶信号）", summary)

    if pending is not None:
        summary = (
            f"融资余额同比达 {yoy_latest:+.1f}%（自 {pending['arm'][:7]} 突破 +40%，阶段峰值 {pending['peak']:+.1f}%），"
            f"融资/GDP {mg_val:.2f}%，处于杠杆狂热阶段，警惕跌破 +30% 拐头信号。"
        )
        return make_regime("EUPHORIA", "WATCH_ELEVATED", "杠杆狂热", summary)

    if yoy_latest <= -25.0:
        summary = (
            f"融资余额同比降至 {yoy_latest:+.1f}%（≤ -25%），融资/GDP {mg_val:.2f}%，场内杠杆深度出清。"
        )
        return make_regime("DELEVERAGING", "BOTTOM_BUY", "去杠杆出清", summary)

    if mg_pct >= 90.0:
        summary = (
            f"融资/GDP 达 {mg_val:.2f}%（处于 {mg_pct:.1f}% 历史高位），融资余额同比 {yoy_latest:+.1f}%，结构性杠杆偏高。"
        )
        return make_regime("HIGH_LEVERAGE", "WATCH_ELEVATED", "杠杆高位", summary)

    summary = (
        f"融资余额同比 {yoy_latest:+.1f}%，融资/GDP {mg_val:.2f}%（{mg_pct:.1f}% 分位），杠杆扩张温和。"
    )
    return make_regime("NORMAL", "NEUTRAL", "常态杠杆", summary)


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    debit_raw = db.read_series(conn, "FINRA.DEBIT", end=as_of)
    free_cash_raw = db.read_series(conn, "FINRA.FREE_CASH", end=as_of)
    free_margin_raw = db.read_series(conn, "FINRA.FREE_MARGIN", end=as_of)
    gdp_raw = db.read_series(conn, "FRED.GDP", end=as_of)

    if not debit_raw or not gdp_raw:
        raise ValueError("FINRA.DEBIT or FRED.GDP has no observations")

    gdp_fn = step_quarterly(gdp_raw)

    debit_b_series: list[tuple[str, float]] = [(m, float(v) / 1000.0) for m, v in debit_raw]
    margin_gdp_series: list[tuple[str, float]] = []
    for m, d_b in debit_b_series:
        g = gdp_fn(m)
        if g is not None and g > 0.0:
            margin_gdp_series.append((m, d_b / g * 100.0))

    yoy_series = yoy(debit_raw)
    if not yoy_series or not margin_gdp_series:
        raise ValueError("6-margin-debt: insufficient history for YoY or Margin/GDP")

    episodes, pending = detect_euphoria_episodes(yoy_series, bench)

    latest_m, latest_yoy = yoy_series[-1]
    stats_yoy = describe(yoy_series)
    stats_mg = describe(margin_gdp_series)
    stats_debit = describe(debit_b_series)

    regime = _classify_regime(latest_m, latest_yoy, stats_mg, episodes, pending)

    recent_12 = yoy_series[-12:]
    pk12_m, pk12_v = max(recent_12, key=lambda item: (item[1], item[0]))
    peak_12m = {"date": pk12_m, "value": pk12_v}

    prior_tops = _compute_prior_tops_margin_gdp(episodes, margin_gdp_series, latest_m)

    free_credit_latest = {
        "cash_b": float(free_cash_raw[-1][1]) / 1000.0 if free_cash_raw else None,
        "margin_b": float(free_margin_raw[-1][1]) / 1000.0 if free_margin_raw else None,
        "date": free_cash_raw[-1][0] if free_cash_raw else None,
    }

    thresholds = [
        {"metric": "yoy", "type": "band", "from": None, "to": -25.0, "label_zh": "去杠杆出清区 (≤-25%)", "state": "BOTTOM_BUY"},
        {"metric": "yoy", "type": "line", "value": -25.0, "label_zh": "-25% 去杠杆出清线", "state": "BOTTOM_BUY"},
        {"metric": "yoy", "type": "line", "value": 0.0, "label_zh": "0% 零轴", "state": "NEUTRAL"},
        {"metric": "yoy", "type": "line", "value": 40.0, "label_zh": "+40% 投机狂热警戒线", "state": "TOP_ESCAPE"},
        {"metric": "yoy", "type": "band", "from": 40.0, "to": None, "label_zh": "投机狂热区 (≥+40%)", "state": "TOP_ESCAPE"},
    ]

    signals = {
        "episodes": episodes,
        "pending": pending,
        "peak_12m": peak_12m,
        "prior_tops_margin_gdp": prior_tops,
        "free_credit_latest": free_credit_latest,
    }

    extremes = build_extremes(
        yoy_series,
        metric="yoy",
        stats_window_vals=[v for _, v in yoy_series],
        bench=bench,
        extremes_start=yoy_series[0][0],
        k=6,
        sep_days=365,
    )

    mg_map = dict(margin_gdp_series)
    yoy_map = dict(yoy_series)
    m_dates = [m for m, _ in debit_b_series]

    series_payload = {
        "m": {
            "freq": "M",
            "dates": m_dates,
            "values": {
                "debit_b": [v for _, v in debit_b_series],
                "margin_gdp": [mg_map.get(m) for m in m_dates],
                "yoy": [yoy_map.get(m) for m in m_dates],
            },
            "units": {
                "debit_b": "USD bn",
                "margin_gdp": "%",
                "yoy": "%",
            },
            "decimals": {
                "debit_b": 1,
                "margin_gdp": 3,
                "yoy": 1,
            },
        }
    }

    formula = {
        "text_zh": "FINRA 客户保证金账户借方余额（融资余额）除以名义 GDP 占比，及其 12 个月同比增速（YoY%）；YoY 冲破 +40% 后跌破 +30% 触发逃顶拐头信号",
        "expr": "Margin/GDP = (DEBIT/1000)/GDP_q × 100%; YoY = DEBIT(m)/DEBIT(m-12) - 1",
    }

    sources = [
        build_source_info(
            conn,
            "FINRA.DEBIT",
            name="FINRA Margin Statistics — Debit Balances in Customers' Securities Margin Accounts",
            url="https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics",
            note_zh="月频数据自 1997-01 起（2010-01 前由 NYSE 统计口径衔接），原始单位百万美元。",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.GDP",
            name="US Nominal GDP (FRED GDP, SAAR)",
            url="https://fred.stlouisfed.org/series/GDP",
            as_of=as_of,
        ),
    ]

    metrics = {
        "yoy": yoy_series,
        "margin_gdp": margin_gdp_series,
        "debit_b": debit_b_series,
    }

    return IndicatorResult(
        indicator_id=INDICATOR_ID,
        as_of=latest_m,
        series=series_payload,
        stats={
            "yoy": stats_yoy,
            "margin_gdp": stats_mg,
            "debit_b": stats_debit,
        },
        thresholds=thresholds,
        regime=regime,
        signals=signals,
        extremes=extremes,
        formula=formula,
        sources=sources,
        metrics=metrics,
    )
