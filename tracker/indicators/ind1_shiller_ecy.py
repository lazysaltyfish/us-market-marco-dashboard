"""Indicator #1: Shiller CAPE & Excess CAPE Yield (ECY)."""

from __future__ import annotations

import json
import sqlite3
import statistics
from collections import defaultdict

from tracker import db
from tracker.indicators.base import (
    IndicatorResult,
    build_extremes,
    build_source_info,
    make_regime,
)
from tracker.indicators.benchmark import BenchmarkHelper
from tracker.indicators.math_stats import describe

INDICATOR_ID = "1-shiller-ecy"
ECY_START = "1881-01-01"

FWD10_BUCKETS: list[tuple[str, float | None, float | None]] = [
    ("<1.5", None, 1.5),
    ("1.5–3", 1.5, 3.0),
    ("3–5", 3.0, 5.0),
    ("≥5", 5.0, None),
]
FWD10_WINDOWS = ("1881-01-01", "1950-01-01")


def _classify_regime(ecy_val: float, cape_val: float, stats_ecy: dict) -> dict:
    pct = stats_ecy["pct"]
    summary = (
        f"席勒超额收益率 ECY 为 {ecy_val:.2f}%（CAPE {cape_val:.2f} 倍），"
        f"处于 1881 年以来 {pct:.1f}% 分位。"
    )
    if ecy_val < 1.5:
        return make_regime("BUBBLE", "TOP_ESCAPE", "泡沫极值·股不如债", summary)
    if ecy_val < 3.0:
        return make_regime("THIN", "WATCH_ELEVATED", "安全垫偏薄", summary)
    if ecy_val < 5.0:
        return make_regime("NORMAL", "NEUTRAL", "常态溢价", summary)
    return make_regime("CHEAP", "BOTTOM_BUY", "世代级买点区", summary)


def _load_provisional_months(conn: sqlite3.Connection, as_of: str | None) -> list[str]:
    if as_of is not None:
        rows = conn.execute(
            """
            SELECT DISTINCT obs_date FROM observations
            WHERE series_id IN ('SHILLER.CAPE', 'SHILLER.ECY')
              AND provisional = 1
              AND obs_date <= ?
            ORDER BY obs_date ASC
            """,
            (as_of,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT DISTINCT obs_date FROM observations
            WHERE series_id IN ('SHILLER.CAPE', 'SHILLER.ECY')
              AND provisional = 1
            ORDER BY obs_date ASC
            """
        ).fetchall()
    return [str(r[0]) for r in rows]


def _load_shiller_notes(conn: sqlite3.Connection) -> list[str]:
    notes: list[str] = []
    # Check series_meta.notes first
    row = conn.execute(
        "SELECT notes FROM series_meta WHERE series_id = 'SHILLER.ECY'"
    ).fetchone()
    if row and row["notes"]:
        raw = str(row["notes"]).strip()
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    notes = [str(x) for x in parsed if str(x).strip()]
            except json.JSONDecodeError:
                pass
        elif "\n" in raw:
            notes = [line.strip() for line in raw.splitlines() if line.strip()]
    # Fallback: check latest fetch_runs summary_json for shiller notes
    if not notes:
        run_row = conn.execute(
            "SELECT summary_json FROM fetch_runs WHERE summary_json IS NOT NULL ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        if run_row and run_row["summary_json"]:
            try:
                summary = json.loads(run_row["summary_json"])
                sh = summary.get("shiller") if isinstance(summary, dict) else None
                if isinstance(sh, dict) and isinstance(sh.get("notes"), list):
                    notes = [str(x) for x in sh["notes"] if str(x).strip()]
            except json.JSONDecodeError:
                pass
    return notes


def _compute_fwd10_by_bucket(
    ecy_series: list[tuple[str, float]],
    ret10_map: dict[str, float],
) -> list[dict]:
    out: list[dict] = []
    for win_start in FWD10_WINDOWS:
        bucket_vals: dict[str, list[float]] = {name: [] for name, _, _ in FWD10_BUCKETS}
        for m, ecy_val in ecy_series:
            if m < win_start:
                continue
            ret_dec = ret10_map.get(m)
            if ret_dec is None:
                continue
            ret_pct = float(ret_dec) * 100.0
            for name, lo, hi in FWD10_BUCKETS:
                if (lo is None or ecy_val >= lo) and (hi is None or ecy_val < hi):
                    bucket_vals[name].append(ret_pct)
                    break
        for name, lo, hi in FWD10_BUCKETS:
            vals = bucket_vals[name]
            out.append(
                {
                    "bucket": name,
                    "from": lo,
                    "to": hi,
                    "window_start": win_start,
                    "n": len(vals),
                    "mean_pct": statistics.fmean(vals) if vals else None,
                    "median_pct": statistics.median(vals) if vals else None,
                }
            )
    return out


def compute(
    conn: sqlite3.Connection,
    bench: BenchmarkHelper,
    *,
    as_of: str | None = None,
) -> IndicatorResult:
    cape_raw = db.read_series(conn, "SHILLER.CAPE", start=ECY_START, end=as_of)
    ecy_raw = db.read_series(conn, "SHILLER.ECY", start=ECY_START, end=as_of)
    gs10_raw = db.read_series(conn, "SHILLER.GS10", end=as_of)
    cpi_raw = db.read_series(conn, "SHILLER.CPI", end=as_of)
    ret10_raw = db.read_series(conn, "SHILLER.RET10", end=as_of)
    dfii10_raw = db.read_series(conn, "FRED.DFII10", start="2003-01-01", end=as_of)

    if not cape_raw or not ecy_raw:
        raise ValueError("SHILLER.CAPE or SHILLER.ECY has no observations")

    cape_series: list[tuple[str, float]] = [(m, float(v)) for m, v in cape_raw]
    ecy_series: list[tuple[str, float]] = [(m, float(v) * 100.0) for m, v in ecy_raw]

    cape_map = dict(cape_series)
    ecy_map = dict(ecy_series)
    gs10_map = {m: float(v) for m, v in gs10_raw}
    cpi_map = {m: float(v) for m, v in cpi_raw}
    ret10_map = {m: float(v) for m, v in ret10_raw}

    # Recompute 10Y real rate from GS10 and 10Y CPI CAGR
    real10_series: list[tuple[str, float]] = []
    for m, _ in ecy_series:
        gs10_v = gs10_map.get(m)
        cpi_cur = cpi_map.get(m)
        m_10y = f"{int(m[:4]) - 10:04d}{m[4:]}"
        cpi_prev = cpi_map.get(m_10y)
        if gs10_v is not None and cpi_cur is not None and cpi_prev is not None and cpi_prev > 0.0:
            infl10_pct = ((cpi_cur / cpi_prev) ** 0.1 - 1.0) * 100.0
            real10_series.append((m, gs10_v - infl10_pct))
    real10_map = dict(real10_series)

    # Monthly mean of FRED.DFII10 for TIPS-based ECY
    dfii_by_month: dict[str, list[float]] = defaultdict(list)
    for d, v in dfii10_raw:
        dfii_by_month[f"{d[:7]}-01"].append(float(v))

    ecy_tips_series: list[tuple[str, float]] = []
    for m in sorted(dfii_by_month):
        if m < "2003-01-01":
            continue
        c = cape_map.get(m)
        if c is not None and c > 0.0:
            tips_mean = statistics.fmean(dfii_by_month[m])
            ecy_tips_series.append((m, 100.0 / c - tips_mean))
    ecy_tips_map = dict(ecy_tips_series)

    # Monthly payload aligned on ecy_series dates (1881-01-01 ->)
    m_dates = [m for m, _ in ecy_series]
    m_ecy = [ecy_map[m] for m in m_dates]
    m_cape = [cape_map.get(m) for m in m_dates]
    m_real10 = [real10_map.get(m) for m in m_dates]
    m_ecy_tips = [ecy_tips_map.get(m) for m in m_dates]

    latest_m, latest_ecy = ecy_series[-1]
    latest_cape = cape_map[latest_m]
    latest_real10 = real10_map.get(latest_m)
    if latest_real10 is None:
        latest_real10 = 100.0 / latest_cape - latest_ecy

    stats_ecy_full = describe(ecy_series)
    stats: dict[str, dict] = {
        "ecy": stats_ecy_full,
        "ecy@1990": describe(ecy_series, start="1990-01-01"),
        "cape": describe(cape_series),
        "cape@1990": describe(cape_series, start="1990-01-01"),
    }
    if real10_series:
        stats["real10"] = describe(real10_series)
        stats["real10@1990"] = describe(real10_series, start="1990-01-01")

    regime = _classify_regime(latest_ecy, latest_cape, stats_ecy_full)

    thresholds = [
        {"metric": "ecy", "type": "band", "from": None, "to": 1.5, "label_zh": "泡沫极值·股不如债", "state": "TOP_ESCAPE"},
        {"metric": "ecy", "type": "band", "from": 1.5, "to": 3.0, "label_zh": "安全垫偏薄", "state": "WATCH_ELEVATED"},
        {"metric": "ecy", "type": "band", "from": 3.0, "to": 5.0, "label_zh": "常态溢价", "state": "NEUTRAL"},
        {"metric": "ecy", "type": "band", "from": 5.0, "to": None, "label_zh": "世代级买点区", "state": "BOTTOM_BUY"},
    ]

    provisional_months = _load_provisional_months(conn, as_of)
    shiller_notes = _load_shiller_notes(conn)
    fwd10_by_bucket = _compute_fwd10_by_bucket(ecy_series, ret10_map)

    signals = {
        "provisional_months": provisional_months,
        "shiller_notes": shiller_notes,
        "real10_latest": latest_real10,
        "ecy_tips_latest": (
            {"date": ecy_tips_series[-1][0], "value": ecy_tips_series[-1][1]}
            if ecy_tips_series
            else None
        ),
        "decomp_latest": {
            "earnings_yield": 100.0 / latest_cape,
            "real10": latest_real10,
            "ecy": latest_ecy,
        },
        "fwd10_by_bucket": fwd10_by_bucket,
    }

    extremes = build_extremes(
        ecy_series,
        metric="ecy",
        stats_window_vals=[v for _, v in ecy_series],
        bench=bench,
        extremes_start="1990-01-01",
        k=6,
        sep_days=365,
    ) + build_extremes(
        cape_series,
        metric="cape",
        stats_window_vals=[v for _, v in cape_series],
        bench=bench,
        extremes_start="1990-01-01",
        k=6,
        sep_days=365,
    )

    series_payload = {
        "m": {
            "freq": "M",
            "dates": m_dates,
            "values": {
                "ecy": m_ecy,
                "cape": m_cape,
                "real10": m_real10,
                "ecy_tips": m_ecy_tips,
            },
            "units": {
                "ecy": "%",
                "cape": "x",
                "real10": "%",
                "ecy_tips": "%",
            },
            "decimals": {
                "ecy": 2,
                "cape": 2,
                "real10": 2,
                "ecy_tips": 2,
            },
        }
    }

    formula = {
        "text_zh": "席勒超额周期调整盈利收益率 = 1/CAPE − 10年期实际利率（10Y名义国债收益率 GS10 减去过去 10 年 CPI 年化通胀率）",
        "expr": "ECY = 1/CAPE - (GS10 - ((CPI_t/CPI_{t-120})^(1/10) - 1))",
    }

    sources = [
        build_source_info(
            conn,
            "SHILLER.ECY",
            name="Robert Shiller Online Data — Excess CAPE Yield (ie_data.xls)",
            url="https://shillerdata.com/",
            note_zh="严格采用 Shiller 原表第 16 列官方 ECY 与第 12 列 CAPE，1881 年起月频；当月未完结数据标注初值（provisional）。",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "SHILLER.CAPE",
            name="Robert Shiller Online Data — CAPE / P/E10 (ie_data.xls)",
            url="https://shillerdata.com/",
            as_of=as_of,
        ),
        build_source_info(
            conn,
            "FRED.DFII10",
            name="10-Year Treasury Inflation-Indexed Security (FRED DFII10)",
            url="https://fred.stlouisfed.org/series/DFII10",
            note_zh="2003 年起日频 10Y TIPS 实际利率，按月取均值计算 ECY_TIPS 可选叠加口径。",
            as_of=as_of,
        ),
    ]

    metrics = {
        "ecy": ecy_series,
        "cape": cape_series,
        "real10": real10_series,
        "ecy_tips": ecy_tips_series,
    }

    return IndicatorResult(
        indicator_id=INDICATOR_ID,
        as_of=latest_m,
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
