"""Indicator #3: ICE BofA US High Yield OAS — Systemic Crisis Bottom King."""

from __future__ import annotations

import sqlite3
from typing import Sequence

from tracker import db
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import change_over, describe

INDICATOR_ID = "3-hy-oas"
CRISIS_ARM = 8.0
CRISIS_TURN = 1.5
CRISIS_END = 6.0

DIST_BUCKETS: list[tuple[float | None, float | None]] = [
    (None, 3.0),
    (3.0, 4.0),
    (4.0, 6.0),
    (6.0, 8.0),
    (8.0, 12.0),
    (12.0, None),
]


def detect_crisis_episodes(
    oas: Sequence[tuple[str, float]],
    bench: BenchmarkHelper,
    *,
    arm: float = CRISIS_ARM,
    turn_drop: float = CRISIS_TURN,
    end_level: float = CRISIS_END,
) -> tuple[list[dict], dict | None]:
    """Detect HY OAS crisis episodes and peak-to-turn reversals (§2.5.5)."""
    episodes: list[dict] = []
    ep: dict | None = None

    for d, raw_v in oas:
        v = float(raw_v)
        if ep is None and v >= arm:
            ep = {
                "arm_date": d,
                "peak": v,
                "peak_date": d,
                "turn_date": None,
                "turn_value": None,
                "failed_turns": [],
                "end_date": None,
            }
        elif ep is not None:
            if v > ep["peak"]:
                if ep["turn_date"] is not None:
                    ep["failed_turns"].append(ep["turn_date"])
                    ep["turn_date"] = None
                    ep["turn_value"] = None
                ep["peak"] = v
                ep["peak_date"] = d
            elif ep["turn_date"] is None and v <= ep["peak"] - turn_drop:
                ep["turn_date"] = d
                ep["turn_value"] = v
            if v < end_level and ep["turn_date"] is not None:
                ep["end_date"] = d
                ep["spx_fwd_from_turn"] = bench.spx_fwd_map(ep["turn_date"], (3, 6, 12))
                episodes.append(ep)
                ep = None

    open_ep: dict | None = None
    if ep is not None:
        ep["spx_fwd_from_turn"] = bench.spx_fwd_map(ep["turn_date"], (3, 6, 12))
        open_ep = ep
        episodes.append(ep)

    return episodes, open_ep


def _build_distribution(vals: Sequence[float], current_v: float) -> dict:
    n = len(vals)
    counts = [0] * len(DIST_BUCKETS)
    current_bucket = 0
    for v in vals:
        for i, (lo, hi) in enumerate(DIST_BUCKETS):
            if (lo is None or v >= lo) and (hi is None or v < hi):
                counts[i] += 1
                break
    for i, (lo, hi) in enumerate(DIST_BUCKETS):
        if (lo is None or current_v >= lo) and (hi is None or current_v < hi):
            current_bucket = i
            break

    buckets = [
        {
            "from": lo,
            "to": hi,
            "days": counts[i],
            "pct": (100.0 * counts[i] / n) if n else 0.0,
        }
        for i, (lo, hi) in enumerate(DIST_BUCKETS)
    ]
    return {"buckets": buckets, "current_bucket": current_bucket}


def _classify_regime(
    latest_v: float,
    stats_oas: dict,
    open_ep: dict | None,
) -> dict:
    start_year = stats_oas["window_start"][:4]
    pct = stats_oas["pct"]
    if open_ep is not None and open_ep["turn_date"] is not None:
        summary = (
            f"OAS 为 {latest_v:.2f}%，已自危机峰值 {open_ep['peak']:.2f}%（{open_ep['peak_date']}）"
            f"回落超 {CRISIS_TURN:.1f} 个百分点，右侧信用拐头信号确认。"
        )
        return make_regime("CRISIS_TURN", "BOTTOM_BUY", "危机拐头确认", summary)
    if open_ep is not None:
        summary = (
            f"OAS 为 {latest_v:.2f}%（处于 {start_year} 年以来 {pct:.1f}% 分位），"
            "信用利差处于系统性危机高位且尚未确认回落拐头，切忌盲目接飞刀。"
        )
        return make_regime("CRISIS", "TACTICAL_ARMED", "利差急剧走阔·勿接飞刀", summary)
    if latest_v >= 5.5:
        summary = (
            f"OAS 为 {latest_v:.2f}%，处于 {start_year} 年以来 {pct:.1f}% 分位，高收益债信用环境承压紧缩。"
        )
        return make_regime(
            "STRESS",
            "WATCH_ELEVATED",
            "信用紧缩承压",
            summary,
            prefix_override="保持警惕",
        )
    if latest_v < 3.5:
        summary = (
            f"OAS 为 {latest_v:.2f}%，处于 {start_year} 年以来 {pct:.1f}% 分位，信用定价极度自满、安全垫偏薄。"
        )
        return make_regime("COMPLACENT", "WATCH_ELEVATED", "极度自满", summary)

    summary = (
        f"OAS {latest_v:.2f}%，处于 {start_year} 年以来 {pct:.1f}% 分位，信用市场未见系统性压力。"
    )
    return make_regime("NORMAL", "NEUTRAL", "常态温和", summary)


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    oas = db.read_series(conn, "HY_OAS", end=as_of)
    if not oas:
        raise ValueError("HY_OAS has no observations")

    oas_series = [(d, float(v)) for d, v in oas]
    vals = [v for _, v in oas_series]
    latest_d, latest_v = oas_series[-1]

    stats_oas = describe(oas_series)
    line_2sd = stats_oas["mean"] + 2.0 * stats_oas["std"]
    line_1sd = stats_oas["mean"] + stats_oas["std"]

    episodes, open_ep = detect_crisis_episodes(oas_series, bench)
    regime = _classify_regime(latest_v, stats_oas, open_ep)

    chg_20d = change_over(oas_series, 20)
    chg_60d = change_over(oas_series, 60)
    recent_60 = [v for _, v in oas_series[-60:]]
    high_60d = max(recent_60)
    off_high_60d = high_60d - latest_v
    distribution = _build_distribution(vals, latest_v)

    thresholds = [
        {"metric": "oas", "type": "band", "from": None, "to": 3.5, "label_zh": "极度自满", "state": "WATCH_ELEVATED"},
        {"metric": "oas", "type": "band", "from": 5.5, "to": 8.0, "label_zh": "信用紧缩承压", "state": "WATCH_ELEVATED"},
        {"metric": "oas", "type": "band", "from": 8.0, "to": None, "label_zh": "系统性恐慌击球带", "state": "BOTTOM_BUY"},
        {"metric": "oas", "type": "line", "value": stats_oas["mean"], "label_zh": "历史均值", "state": "NEUTRAL", "dynamic": True},
        {"metric": "oas", "type": "line", "value": line_1sd, "label_zh": "均值+1σ", "state": "WATCH_ELEVATED", "dynamic": True},
        {"metric": "oas", "type": "line", "value": line_2sd, "label_zh": "均值+2σ", "state": "BOTTOM_BUY", "dynamic": True},
    ]

    signals = {
        "line_2sd": line_2sd,
        "episodes": episodes,
        "chg_20d": chg_20d,
        "chg_60d": chg_60d,
        "high_60d": high_60d,
        "off_high_60d": off_high_60d,
        "distribution": distribution,
    }

    extremes = build_extremes(
        oas_series,
        metric="oas",
        stats_window_vals=vals,
        bench=bench,
        extremes_start=oas_series[0][0],
        k=6,
        sep_days=365,
    )

    series_payload = {
        "d": {
            "freq": "D",
            "dates": [d for d, _ in oas_series],
            "values": {"oas": vals},
            "units": {"oas": "%"},
            "decimals": {"oas": 2},
        }
    }

    formula = {
        "text_zh": "ICE BofA US High Yield Index 期权调整利差（OAS），单位百分点",
        "expr": "OAS (%)",
    }

    sources = [
        build_source_info(
            conn,
            "HY_OAS",
            name="ICE BofA US High Yield OAS (FRED BAMLH0A0HYM2)",
            url="https://fred.stlouisfed.org/series/BAMLH0A0HYM2",
            note_zh=(
                "FRED 实时接口（https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2）目前仅提供最近 3 年窗口；"
                "1996-12-31 至 2025-11-03 完整历史来自 Internet Archive 对同一 FRED CSV 的存档"
                "（https://web.archive.org/web/20251104204105id_/https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2），"
                "与实时序列重叠 511 个交易日最大差值 0.00。"
            ),
            as_of=as_of,
        )
    ]

    metrics = {"oas": oas_series}

    return IndicatorResult(
        indicator_id=INDICATOR_ID,
        as_of=latest_d,
        series=series_payload,
        stats={"oas": stats_oas},
        thresholds=thresholds,
        regime=regime,
        signals=signals,
        extremes=extremes,
        formula=formula,
        sources=sources,
        metrics=metrics,
    )
