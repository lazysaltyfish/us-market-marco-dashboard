"""Indicator #2: US Treasury Yield Curve Spreads (10Y-2Y & 10Y-3M) + Un-inversion Engine."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Sequence

from tracker import db
from tracker.indicators.alignment import add_months
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import describe

INDICATOR_ID = "2-yield-curve"
CONFIRM_DAYS = 20
MIN_NEG_DAYS = 60
UNINVERT_WATCH_DAYS = 540
EPISODE_REPORT_START = "1985-01-01"
STATS_START = "1990-01-01"
PAYLOAD_START = "1990-01-02"


def detect_episodes(
    series: Sequence[tuple[str, float]],
    usrec: Sequence[tuple[str, float]],
    bench: BenchmarkHelper,
    *,
    confirm: int = CONFIRM_DAYS,
    min_neg: int = MIN_NEG_DAYS,
    report_start: str = EPISODE_REPORT_START,
) -> list[dict]:
    """Detect sustained inversion episodes and confirmed un-inversions (§2.5.5)."""
    recession_months = [m for m, v in usrec if float(v) >= 0.5]

    raw_episodes: list[dict] = []
    episode: dict | None = None
    pos_run = 0
    pos_start: str | None = None

    for idx, (d, raw_v) in enumerate(series):
        v = float(raw_v)
        if v < 0.0:
            if episode is None:
                episode = {
                    "start": d,
                    "min": v,
                    "min_date": d,
                    "min_idx": idx,
                    "neg_days": 0,
                    "uninvert": None,
                    "confirm": None,
                    "confirm_idx": None,
                    "ongoing": True,
                }
            episode["neg_days"] += 1
            if v < episode["min"]:
                episode["min"] = v
                episode["min_date"] = d
                episode["min_idx"] = idx
            pos_run = 0
            pos_start = None
        elif episode is not None:
            if v > 0.0:
                if pos_run == 0:
                    pos_start = d
                pos_run += 1
                if pos_run == confirm:
                    episode["uninvert"] = pos_start
                    episode["confirm"] = d
                    episode["confirm_idx"] = idx
                    episode["ongoing"] = False
                    if episode["neg_days"] >= min_neg:
                        raw_episodes.append(episode)
                    episode = None
                    pos_run = 0
                    pos_start = None
            else:
                # v == 0.0 breaks the consecutive positive run
                pos_run = 0
                pos_start = None

    if episode is not None and series:
        currently_neg = float(series[-1][1]) < 0.0
        if episode["neg_days"] >= min_neg or currently_neg:
            raw_episodes.append(episode)

    reported: list[dict] = []
    for ep in raw_episodes:
        if ep["start"] < report_start:
            continue
        # first_cross = first date > min_date (and <= confirm if closed) with v > 0
        end_idx = ep["confirm_idx"] if ep["confirm_idx"] is not None else len(series) - 1
        first_cross: str | None = None
        for j in range(ep["min_idx"] + 1, end_idx + 1):
            if float(series[j][1]) > 0.0:
                first_cross = series[j][0]
                break

        uninvert = ep["uninvert"]
        recession_start: str | None = None
        if uninvert is not None:
            win_start = f"{uninvert[:7]}-01"
            win_end = add_months(uninvert, 24)
            for rm in recession_months:
                if win_start <= rm <= win_end:
                    recession_start = rm
                    break

        reported.append(
            {
                "start": ep["start"],
                "min": ep["min"],
                "min_date": ep["min_date"],
                "neg_days": ep["neg_days"],
                "first_cross": first_cross,
                "uninvert": uninvert,
                "confirm": ep["confirm"],
                "recession_start": recession_start,
                "spx_fwd": bench.spx_fwd_map(uninvert, (6, 12, 24)),
                "ongoing": ep["ongoing"],
            }
        )
    return reported


def _spread_state(
    series: Sequence[tuple[str, float]],
    episodes: Sequence[dict],
) -> dict:
    latest_d, latest_v = series[-1]
    latest_dt = date.fromisoformat(latest_d)

    closed = [ep for ep in episodes if ep["uninvert"] is not None]
    days_since_uninvert: int | None = None
    if closed:
        last_uninv = date.fromisoformat(closed[-1]["uninvert"])
        days_since_uninvert = (latest_dt - last_uninv).days

    if float(latest_v) < 0.0:
        return {"code": "INVERTED", "days_since_uninvert": None}
    if days_since_uninvert is not None and 0 <= days_since_uninvert <= UNINVERT_WATCH_DAYS:
        return {"code": "UNINVERTED_WATCH", "days_since_uninvert": days_since_uninvert}
    if float(latest_v) < 0.5:
        return {"code": "FLAT", "days_since_uninvert": days_since_uninvert}
    return {"code": "STEEP", "days_since_uninvert": days_since_uninvert}


def _classify_regime(
    s2_latest: float,
    s3_latest: float,
    state_2y: dict,
    state_3m: dict,
) -> dict:
    if s2_latest < 0.0 or s3_latest < 0.0:
        summary = (
            f"10Y-2Y 为 {s2_latest:+.2f}%、10Y-3M 为 {s3_latest:+.2f}%，"
            "收益率曲线处于倒挂潜伏期，需警惕后续解除倒挂回正时的周期风险。"
        )
        return make_regime(
            "INVERTED",
            "WATCH_ELEVATED",
            "深度倒挂潜伏期",
            summary,
            extra={"stage": 3},
        )

    uninv_candidates = [
        (name, st["days_since_uninvert"])
        for name, st in (("10Y-2Y", state_2y), ("10Y-3M", state_3m))
        if st["days_since_uninvert"] is not None and 0 <= st["days_since_uninvert"] <= UNINVERT_WATCH_DAYS
    ]
    if uninv_candidates:
        newest_name, newest_days = min(uninv_candidates, key=lambda item: item[1])
        summary = (
            f"10Y-2Y 为 {s2_latest:+.2f}%、10Y-3M 为 {s3_latest:+.2f}%；"
            f"{newest_name} 于 {newest_days} 个自然日前解除倒挂回正，仍处于 540 天历史衰退高发观察窗口内。"
        )
        return make_regime(
            "UNINVERTED_WATCH",
            "TOP_ESCAPE",
            "倒挂解除回正窗口（历史衰退高发）",
            summary,
            extra={"stage": 4},
        )

    if s2_latest < 0.5:
        summary = (
            f"10Y-2Y 为 {s2_latest:+.2f}%、10Y-3M 为 {s3_latest:+.2f}%，"
            "曲线趋平但未倒挂，处于加息中后段或平坦过渡期。"
        )
        return make_regime(
            "FLAT",
            "NEUTRAL",
            "曲线趋平",
            summary,
            extra={"stage": 2},
        )

    summary = (
        f"10Y-2Y 为 {s2_latest:+.2f}%、10Y-3M 为 {s3_latest:+.2f}%，"
        "收益率曲线维持正常陡峭形态。"
    )
    return make_regime(
        "STEEP",
        "NEUTRAL",
        "正常陡峭",
        summary,
        extra={"stage": 1},
    )


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    s10y2y = db.read_series(conn, "FRED.T10Y2Y", end=as_of)
    s10y3m = db.read_series(conn, "FRED.T10Y3M", end=as_of)
    dgs10 = db.read_series(conn, "FRED.DGS10", end=as_of)
    dgs2 = db.read_series(conn, "FRED.DGS2", end=as_of)
    dgs3mo = db.read_series(conn, "FRED.DGS3MO", end=as_of)
    usrec = db.read_series(conn, "FRED.USREC", end=as_of)

    if not s10y2y or not s10y3m:
        raise ValueError("FRED.T10Y2Y or FRED.T10Y3M has no observations")

    ep_2y = detect_episodes(s10y2y, usrec, bench)
    ep_3m = detect_episodes(s10y3m, usrec, bench)

    state_2y = _spread_state(s10y2y, ep_2y)
    state_3m = _spread_state(s10y3m, ep_3m)

    latest_d = max(s10y2y[-1][0], s10y3m[-1][0])
    regime = _classify_regime(float(s10y2y[-1][1]), float(s10y3m[-1][1]), state_2y, state_3m)

    stats_2y = describe(s10y2y, start=STATS_START)
    stats_3m = describe(s10y3m, start=STATS_START)
    stats = {
        "s10y2y": stats_2y,
        "s10y3m": stats_3m,
    }

    # Payload daily series from 1990-01-02
    m_2y = {d: float(v) for d, v in s10y2y if d >= PAYLOAD_START}
    m_3m = {d: float(v) for d, v in s10y3m if d >= PAYLOAD_START}
    m_d10 = {d: float(v) for d, v in dgs10 if d >= PAYLOAD_START}
    m_d2 = {d: float(v) for d, v in dgs2 if d >= PAYLOAD_START}
    m_d3m = {d: float(v) for d, v in dgs3mo if d >= PAYLOAD_START}

    d_dates = sorted(set(m_2y) | set(m_3m))
    series_payload = {
        "d": {
            "freq": "D",
            "dates": d_dates,
            "values": {
                "s10y2y": [m_2y.get(d) for d in d_dates],
                "s10y3m": [m_3m.get(d) for d in d_dates],
                "dgs10": [m_d10.get(d) for d in d_dates],
                "dgs2": [m_d2.get(d) for d in d_dates],
                "dgs3mo": [m_d3m.get(d) for d in d_dates],
            },
            "units": {
                "s10y2y": "%",
                "s10y3m": "%",
                "dgs10": "%",
                "dgs2": "%",
                "dgs3mo": "%",
            },
            "decimals": {
                "s10y2y": 2,
                "s10y3m": 2,
                "dgs10": 2,
                "dgs2": 2,
                "dgs3mo": 2,
            },
        }
    }

    thresholds = [
        {"metric": "s10y2y", "type": "band", "from": None, "to": 0.0, "label_zh": "倒挂潜伏区 (<0%)", "state": "WATCH_ELEVATED"},
        {"metric": "s10y2y", "type": "line", "value": 0.0, "label_zh": "0.00% 倒挂分界线", "state": "WATCH_ELEVATED"},
    ]

    signals = {
        "episodes": {
            "s10y2y": ep_2y,
            "s10y3m": ep_3m,
        },
        "state": {
            "s10y2y": state_2y,
            "s10y3m": state_3m,
        },
    }

    s2_window_vals = [float(v) for d, v in s10y2y if d >= STATS_START]
    extremes = build_extremes(
        s10y2y,
        metric="s10y2y",
        stats_window_vals=s2_window_vals,
        bench=bench,
        extremes_start=STATS_START,
        k=6,
        sep_days=365,
    )

    formula = {
        "text_zh": "10年期与2年期美债收益率利差（T10Y2Y）及10年期与3个月期利差（T10Y3M），单位百分点；倒挂累计 ≥60 交易日后连续 20 交易日 >0 确认为有效回正",
        "expr": "10Y-2Y = T10Y2Y; 10Y-3M = T10Y3M (%)",
    }

    sources = [
        build_source_info(
            conn,
            "FRED.T10Y2Y",
            name="10-Year Treasury Minus 2-Year Treasury (FRED T10Y2Y)",
            url="https://fred.stlouisfed.org/series/T10Y2Y",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.T10Y3M",
            name="10-Year Treasury Minus 3-Month Treasury (FRED T10Y3M)",
            url="https://fred.stlouisfed.org/series/T10Y3M",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.DGS10",
            name="10-Year Treasury Constant Maturity (FRED DGS10)",
            url="https://fred.stlouisfed.org/series/DGS10",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.DGS2",
            name="2-Year Treasury Constant Maturity (FRED DGS2)",
            url="https://fred.stlouisfed.org/series/DGS2",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.DGS3MO",
            name="3-Month Treasury Constant Maturity (FRED DGS3MO)",
            url="https://fred.stlouisfed.org/series/DGS3MO",
            as_of=as_of,
        ),
    ]

    metrics = {
        "s10y2y": [(d, float(v)) for d, v in s10y2y],
        "s10y3m": [(d, float(v)) for d, v in s10y3m],
        "dgs10": [(d, float(v)) for d, v in dgs10],
        "dgs2": [(d, float(v)) for d, v in dgs2],
        "dgs3mo": [(d, float(v)) for d, v in dgs3mo],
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
