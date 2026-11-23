"""Indicator #4: VIX & Term Structure (VIX / VIX3M) — Right-Side Washout Sniper."""

from __future__ import annotations

import sqlite3
import statistics
from typing import Sequence

from tracker import db
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import describe

INDICATOR_ID = "4-vix-term"
WASHOUT_ARM = 1.05
WASHOUT_RELEASE = 1.00
WASHOUT_RECENT_DAYS = 10
PAYLOAD_START = "1990-01-02"


def detect_washouts(
    ratio: Sequence[tuple[str, float]],
    bench: BenchmarkHelper,
    *,
    arm: float = WASHOUT_ARM,
    release: float = WASHOUT_RELEASE,
) -> tuple[list[dict], dict | None]:
    """Detect VIX/VIX3M >= 1.05 -> < 1.00 washout buy signals (§2.5.5)."""
    washouts: list[dict] = []
    armed: dict | None = None

    for d, raw_r in ratio:
        r = float(raw_r)
        if armed is None and r >= arm:
            armed = {"arm_date": d, "peak": r, "peak_date": d}
        elif armed is not None:
            if r > armed["peak"]:
                armed["peak"] = r
                armed["peak_date"] = d
            if r < release:
                washouts.append(
                    {
                        "arm_date": armed["arm_date"],
                        "peak": armed["peak"],
                        "peak_date": armed["peak_date"],
                        "signal_date": d,
                        "signal_ratio": r,
                        "spx_close": bench.spx_close_asof(d),
                        "spx_fwd": bench.spx_fwd_map(d, (1, 3, 6, 12)),
                    }
                )
                armed = None

    return washouts, armed


def compute_hit_stats(washouts: Sequence[dict]) -> dict[str, dict]:
    """Compute win rate (% > 0) and median forward SPX return over washout signals."""
    hit_stats: dict[str, dict] = {}
    for h in ("1m", "3m", "6m", "12m"):
        vals = [w["spx_fwd"][h] for w in washouts if w["spx_fwd"].get(h) is not None]
        if vals:
            win_rate = 100.0 * sum(1 for x in vals if x > 0.0) / len(vals)
            med = float(statistics.median(vals))
        else:
            win_rate = None
            med = None
        hit_stats[h] = {"n": len(vals), "win_rate": win_rate, "median": med}
    return hit_stats


def _classify_regime(
    ratio_series: Sequence[tuple[str, float]],
    vix_latest: float,
    vix3m_latest: float,
    washouts: Sequence[dict],
    pending: dict | None,
) -> dict:
    ratio_latest = float(ratio_series[-1][1])

    if pending is not None:
        summary = (
            f"VIX {vix_latest:.2f}、VIX3M {vix3m_latest:.2f}，比值 {ratio_latest:.3f} 处于倒挂蓄能期"
            f"（自 {pending['arm_date']} 起，峰值 {pending['peak']:.3f}），等待回落跌破 1.00 确认右侧洗盘买点。"
        )
        return make_regime("INVERTED_PANIC", "TACTICAL_ARMED", "倒挂蓄能·等待破 1", summary)

    if washouts:
        last_sig_date = washouts[-1]["signal_date"]
        dates = [d for d, _ in ratio_series]
        # Count trading days since the latest washout signal
        idx_sig = dates.index(last_sig_date)
        trading_days_since = (len(dates) - 1) - idx_sig
        if trading_days_since <= WASHOUT_RECENT_DAYS:
            summary = (
                f"VIX {vix_latest:.2f}、比值 {ratio_latest:.3f}；已于 {last_sig_date}"
                f"（{trading_days_since} 个交易日前）从恐慌倒挂回落破 1.00，触发右侧洗盘买点。"
            )
            return make_regime("WASHOUT_BUY", "BOTTOM_BUY", "破 1 击球·右侧洗盘买点", summary)

    if vix_latest >= 30.0:
        summary = f"VIX 升至 {vix_latest:.2f}（VIX/VIX3M {ratio_latest:.3f}），市场处于高恐慌波动环境。"
        return make_regime(
            "FEAR",
            "WATCH_ELEVATED",
            "高恐慌",
            summary,
            prefix_override="保持警惕",
        )
    if ratio_latest >= 1.0:
        summary = f"VIX {vix_latest:.2f}、VIX3M {vix3m_latest:.2f}，比值 {ratio_latest:.3f} 走平略倒挂，短期紧张升温。"
        return make_regime("FLAT_TERM", "WATCH_ELEVATED", "期限走平", summary)
    if vix_latest < 13.0:
        summary = f"VIX 降至 {vix_latest:.2f}（VIX/VIX3M {ratio_latest:.3f}），市场波动极度平静、隐含保护偏廉价。"
        return make_regime("COMPLACENT", "WATCH_ELEVATED", "极度平静", summary)

    summary = f"VIX {vix_latest:.2f}、VIX3M {vix3m_latest:.2f}，比值 {ratio_latest:.3f} 处于常态升水结构。"
    return make_regime("NORMAL", "NEUTRAL", "常态升水", summary)


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    vix_raw = db.read_series(conn, "CBOE.VIX", end=as_of)
    if not vix_raw:
        vix_raw = db.read_series(conn, "FRED.VIXCLS", end=as_of)
    vix3m_raw = db.read_series(conn, "VIX3M", end=as_of)

    if not vix_raw or not vix3m_raw:
        raise ValueError("CBOE.VIX or VIX3M has no observations")

    vix_series = [(d, float(v)) for d, v in vix_raw]
    vix3m_series = [(d, float(v)) for d, v in vix3m_raw]

    vix_map = dict(vix_series)
    vix3m_map = dict(vix3m_series)

    common_dates = sorted(set(vix_map) & set(vix3m_map))
    ratio_series: list[tuple[str, float]] = [
        (d, vix_map[d] / vix3m_map[d])
        for d in common_dates
        if vix3m_map[d] > 0.0
    ]
    if not ratio_series:
        raise ValueError("4-vix-term: no overlapping dates between VIX and VIX3M")
    ratio_map = dict(ratio_series)

    washouts, pending = detect_washouts(ratio_series, bench)
    hit_stats = compute_hit_stats(washouts)

    latest_d = ratio_series[-1][0]
    vix_latest = vix_map[latest_d]
    vix3m_latest = vix3m_map[latest_d]

    regime = _classify_regime(ratio_series, vix_latest, vix3m_latest, washouts, pending)

    stats = {
        "ratio": describe(ratio_series),
        "vix": describe(vix_series),
        "vix3m": describe(vix3m_series),
    }

    thresholds = [
        {"metric": "ratio", "type": "line", "value": 1.0, "label_zh": "升贴水分界线 (1.00)", "state": "NEUTRAL"},
        {"metric": "ratio", "type": "band", "from": 1.05, "to": None, "label_zh": "倒挂恐慌蓄能区 (≥1.05)", "state": "TACTICAL_ARMED"},
        {"metric": "vix", "type": "line", "value": 20.0, "label_zh": "VIX 20", "state": "NEUTRAL"},
        {"metric": "vix", "type": "line", "value": 30.0, "label_zh": "VIX 30 高恐慌", "state": "WATCH_ELEVATED"},
        {"metric": "vix", "type": "line", "value": 40.0, "label_zh": "VIX 40 极端恐慌", "state": "TACTICAL_ARMED"},
    ]

    signals = {
        "washouts": washouts,
        "pending": pending,
        "hit_stats": hit_stats,
    }

    extremes = build_extremes(
        ratio_series,
        metric="ratio",
        stats_window_vals=[v for _, v in ratio_series],
        bench=bench,
        extremes_start=ratio_series[0][0],
        k=6,
        sep_days=365,
    )

    d_dates = sorted(d for d in (set(vix_map) | set(vix3m_map)) if d >= PAYLOAD_START)
    series_payload = {
        "d": {
            "freq": "D",
            "dates": d_dates,
            "values": {
                "vix": [vix_map.get(d) for d in d_dates],
                "vix3m": [vix3m_map.get(d) for d in d_dates],
                "ratio": [ratio_map.get(d) for d in d_dates],
            },
            "units": {
                "vix": "index",
                "vix3m": "index",
                "ratio": "x",
            },
            "decimals": {
                "vix": 2,
                "vix3m": 2,
                "ratio": 3,
            },
        }
    }

    formula = {
        "text_zh": "CBOE VIX（30日隐含波动率）除以 VIX3M（3个月隐含波动率）；比值 ≥1.05 进入倒挂蓄能后回落跌破 1.00 触发右侧洗盘买点",
        "expr": "Ratio = VIX / VIX3M",
    }

    sources = [
        build_source_info(
            conn,
            "CBOE.VIX",
            name="CBOE Volatility Index (VIX, daily close)",
            url="https://www.cboe.com/tradable_products/vix/vix_historical_data/",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "VIX3M",
            name="CBOE 3-Month Volatility Index (VIX3M, stitched with FRED VXVCLS)",
            url="https://www.cboe.com/tradable_products/vix/vix_historical_data/",
            note_zh="2007-12-04 至 2009-09-17 采用 FRED VXVCLS，2009-09-18 起采用 CBOE VIX3M_History.csv（重叠期最大差值 0.00）。",
            as_of=as_of,
        ),
    ]

    metrics = {
        "ratio": ratio_series,
        "vix": vix_series,
        "vix3m": vix3m_series,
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
