"""Assemble static JSON payloads (manifest, benchmark, 7 indicators) from SQLite + content/."""

from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
import math
import sqlite3
from pathlib import Path
from typing import Any

from tracker import __version__ as APP_VERSION
from tracker import db
from tracker.builder.commentary_loader import (
    load_commentary,
    load_events,
    match_nearest_event,
    render_reviews,
)
from tracker.indicators.benchmark import recession_bands

STALE_DAYS_BY_FREQ: dict[str, int] = {
    "D": 7,
    "W": 14,
    "M": 75,
    "Q": 200,
}

STATE_SUMMARY_ORDER: list[tuple[str, str]] = [
    ("TOP_ESCAPE", "逃顶警戒"),
    ("TACTICAL_ARMED", "右侧盯盘"),
    ("WATCH_ELEVATED", "偏热潜伏"),
    ("BOTTOM_BUY", "抄底击球"),
    ("NEUTRAL", "中性"),
]

# Frozen registry matching docs/implementation-spec.md §2.6
INDICATOR_META: list[dict[str, Any]] = [
    {
        "index": 0,
        "id": "0-buffett",
        "slug": "buffett",
        "title_zh": "巴菲特指标",
        "short_zh": "巴菲特指标",
        "tag_zh": "#0 核心总锚",
        "tagline_zh": "核心总锚",
        "title_en": "Buffett Indicator",
        "primary_metric": "ratio",
        "freq": "D",
        "card_label_zh": "总市值/GDP",
        "components": ["YAHOO.W5000", "FRED.GDP", "FRED.NCBEILQ027S"],
        "spark_thresholds": [
            {"value": 200, "state": "TOP_ESCAPE"},
            {"value": 75, "state": "BOTTOM_BUY"},
        ],
    },
    {
        "index": 1,
        "id": "1-shiller-ecy",
        "slug": "shiller-ecy",
        "title_zh": "席勒超额收益率",
        "short_zh": "席勒 ECY",
        "tag_zh": "#1 估值引力",
        "tagline_zh": "估值引力",
        "title_en": "Shiller CAPE & ECY",
        "primary_metric": "ecy",
        "freq": "M",
        "card_label_zh": "席勒超额收益率",
        "components": ["SHILLER.ECY", "SHILLER.CAPE", "FRED.DFII10"],
        "spark_thresholds": [
            {"value": 1.5, "state": "TOP_ESCAPE"},
            {"value": 5.0, "state": "BOTTOM_BUY"},
        ],
    },
    {
        "index": 2,
        "id": "2-yield-curve",
        "slug": "yield-curve",
        "title_zh": "美债收益率曲线利差",
        "short_zh": "美债利差",
        "tag_zh": "#2 衰退计时",
        "tagline_zh": "衰退计时",
        "title_en": "Treasury Yield Spreads",
        "primary_metric": "s10y2y",
        "freq": "D",
        "card_label_zh": "10Y-2Y 利差",
        "components": ["FRED.T10Y2Y", "FRED.T10Y3M", "FRED.DGS10"],
        "spark_thresholds": [
            {"value": 0, "state": "WATCH_ELEVATED"},
        ],
    },
    {
        "index": 3,
        "id": "3-hy-oas",
        "slug": "hy-oas",
        "title_zh": "高收益债信用利差",
        "short_zh": "高收益债 OAS",
        "tag_zh": "#3 大底之王",
        "tagline_zh": "大底之王",
        "title_en": "High-Yield OAS",
        "primary_metric": "oas",
        "freq": "D",
        "card_label_zh": "高收益债 OAS",
        "components": ["HY_OAS", "FRED.BAMLH0A0HYM2", "ARCHIVE.BAMLH0A0HYM2"],
        "spark_thresholds": [
            {"value": 8.0, "state": "BOTTOM_BUY"},
            {"value": 3.5, "state": "WATCH_ELEVATED"},
        ],
    },
    {
        "index": 4,
        "id": "4-vix-term",
        "slug": "vix-term",
        "title_zh": "VIX 恐慌指数 & 期限结构",
        "short_zh": "VIX 期限结构",
        "tag_zh": "#4 右侧恐慌坑",
        "tagline_zh": "右侧恐慌坑",
        "title_en": "VIX & VIX/VIX3M",
        "primary_metric": "ratio",
        "freq": "D",
        "card_label_zh": "VIX / VIX3M",
        "components": ["CBOE.VIX", "VIX3M", "CBOE.VIX3M"],
        "spark_thresholds": [
            {"value": 1.05, "state": "TACTICAL_ARMED"},
            {"value": 1.0, "state": "BOTTOM_BUY"},
        ],
    },
    {
        "index": 5,
        "id": "5-net-liquidity",
        "slug": "net-liquidity",
        "title_zh": "美联储净流动性",
        "short_zh": "美联储净流动性",
        "tag_zh": "#5 中期水源",
        "tagline_zh": "中期水源",
        "title_en": "Fed Net Liquidity",
        "primary_metric": "netliq_b",
        "freq": "W",
        "card_label_zh": "美联储净流动性",
        "components": ["FRED.WALCL", "FRED.WTREGEN", "FRED.RRPONTSYD"],
        "spark_thresholds": [],
    },
    {
        "index": 6,
        "id": "6-margin-debt",
        "slug": "margin-debt",
        "title_zh": "融资融券杠杆率",
        "short_zh": "FINRA 融资率",
        "tag_zh": "#6 杠杆双生子",
        "tagline_zh": "杠杆双生子",
        "title_en": "FINRA Margin Debt",
        "primary_metric": "yoy",
        "freq": "M",
        "card_label_zh": "融资余额同比",
        "components": ["FINRA.DEBIT", "FRED.GDP"],
        "spark_thresholds": [
            {"value": 40, "state": "TOP_ESCAPE"},
            {"value": -25, "state": "BOTTOM_BUY"},
        ],
    },
]


def dumps_json(obj: Any) -> str:
    """Serialize payload per §3.1: UTF-8, minified, no ASCII escaping, forbid NaN/Inf."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def make_js_twin(key: str, json_text: str) -> str:
    """Generate exact file:// twin per §3.1."""
    return f"window.__USMT_LOAD__({json.dumps(key, ensure_ascii=False)}, {json_text});\n"


def _round_num(value: Any, ndigits: int) -> float:
    f = float(value)
    if not math.isfinite(f):
        raise ValueError(f"Non-finite numeric value encountered: {value!r}")
    r = round(f, ndigits)
    return 0.0 if r == 0 else r


def _round_opt(value: Any, ndigits: int) -> float | None:
    if value is None:
        return None
    return _round_num(value, ndigits)


def _check_finite_tree(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float) and not math.isfinite(obj):
        raise ValueError(f"Non-finite float at {path}: {obj!r}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_finite_tree(v, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_finite_tree(v, f"{path}.{k}")


def _asof_value(series: list[tuple[str, float]], target_date: str) -> float | None:
    if not series:
        return None
    dates = [d for d, _ in series]
    idx = bisect.bisect_right(dates, target_date) - 1
    if idx < 0:
        return None
    return series[idx][1]


def _quarter_note(iso_date: str) -> str:
    d = dt.date.fromisoformat(iso_date)
    q = (d.month - 1) // 3 + 1
    return f"{d.year}Q{q}"


def _read_series_meta(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT series_id, source_id, title, units, freq, source_url, notes FROM series_meta"
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        out[r[0]] = {
            "series_id": r[0],
            "source_id": r[1],
            "title": r[2],
            "units": r[3],
            "freq": r[4],
            "source_url": r[5],
            "notes": r[6],
        }
    return out


def _read_source_status(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT source_id, last_attempt_at, last_success_at, last_error, last_url FROM source_status"
    ).fetchall()
    return {
        r[0]: {
            "last_attempt_at": r[1],
            "last_success_at": r[2],
            "last_error": r[3],
            "last_url": r[4],
        }
        for r in rows
    }


def _read_obs_spans(conn: sqlite3.Connection) -> dict[str, tuple[str, str, int, str]]:
    rows = conn.execute(
        "SELECT series_id, MIN(obs_date), MAX(obs_date), COUNT(*), MAX(updated_at) "
        "FROM observations GROUP BY series_id"
    ).fetchall()
    return {r[0]: (r[1], r[2], int(r[3]), r[4]) for r in rows}


def _read_indicator_series_map(conn: sqlite3.Connection, indicator_id: str) -> dict[str, list[tuple[str, float]]]:
    rows = conn.execute(
        "SELECT metric, obs_date, value FROM indicator_series "
        "WHERE indicator_id = ? ORDER BY metric ASC, obs_date ASC",
        (indicator_id,),
    ).fetchall()
    out: dict[str, list[tuple[str, float]]] = {}
    for metric, obs_date, val in rows:
        out.setdefault(metric, []).append((obs_date, float(val)))
    return out


def _compute_recessions_from_db(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute(
        "SELECT obs_date, value FROM observations "
        "WHERE series_id = 'FRED.USREC' AND obs_date >= '1985-01-01' ORDER BY obs_date ASC"
    ).fetchall()
    return recession_bands([(str(r[0]), float(r[1])) for r in rows])


def _extract_validation_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        "SELECT run_id, at, ok, report_json FROM validation_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return {"ok": False, "at": None, "warnings": []}
    ok = bool(row[2])
    at = row[1]
    warnings: list[str] = []
    try:
        report = json.loads(row[3])
    except Exception:
        report = {}
    if isinstance(report, dict):
        if isinstance(report.get("warnings"), list):
            for w in report["warnings"]:
                w_str = str(w).strip()
                if w_str and w_str not in warnings:
                    warnings.append(w_str)
        for gate in report.get("gates") or []:
            if not isinstance(gate, dict):
                continue
            if gate.get("severity") == "warn":
                gate_name = str(gate.get("gate") or "WARN").strip()
                for detail in gate.get("details") or []:
                    d_str = str(detail).strip()
                    if not d_str:
                        continue
                    msg = d_str if d_str.startswith(f"{gate_name}:") else f"{gate_name}: {d_str}"
                    if msg not in warnings:
                        warnings.append(msg)
    return {"ok": ok, "at": at, "warnings": warnings}


def _round_series_groups(raw_series: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], dict[str, int]]:
    out: dict[str, Any] = {}
    units_map: dict[str, str] = {}
    decimals_map: dict[str, int] = {}

    for group_key, grp in raw_series.items():
        dates = list(grp["dates"])
        units = dict(grp.get("units") or {})
        decimals = {k: int(v) for k, v in (grp.get("decimals") or {}).items()}
        rounded_values: dict[str, list[float | None]] = {}
        for mname, arr in (grp.get("values") or {}).items():
            dec = decimals.get(mname, 2)
            decimals[mname] = dec
            decimals_map[mname] = dec
            if mname in units:
                units_map[mname] = units[mname]
            rounded_values[mname] = [None if v is None else _round_num(v, dec) for v in arr]
        out[group_key] = {
            "freq": grp["freq"],
            "dates": dates,
            "values": rounded_values,
            "units": units,
            "decimals": decimals,
        }
    return out, units_map, decimals_map


def _round_stats(
    raw_stats: dict[str, Any],
    units_map: dict[str, str],
    decimals_map: dict[str, int],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for stat_key, st in raw_stats.items():
        base_metric = stat_key.split("@", 1)[0]
        is_pct = units_map.get(base_metric) == "%"
        metric_dec = decimals_map.get(base_metric, 2 if is_pct else 3)
        stat_dp = metric_dec
        mean_std_dp = 3
        out[stat_key] = {
            "current": _round_num(st["current"], stat_dp),
            "current_date": st["current_date"],
            "window_start": st["window_start"],
            "n": int(st["n"]),
            "mean": _round_num(st["mean"], mean_std_dp),
            "std": _round_num(st["std"], mean_std_dp),
            "z": _round_num(st["z"], 2),
            "pct": _round_num(st["pct"], 1),
            "p10": _round_num(st["p10"], stat_dp),
            "p50": _round_num(st["p50"], stat_dp),
            "p90": _round_num(st["p90"], stat_dp),
            "min": {
                "date": st["min"]["date"],
                "value": _round_num(st["min"]["value"], stat_dp),
            },
            "max": {
                "date": st["max"]["date"],
                "value": _round_num(st["max"]["value"], stat_dp),
            },
        }
    return out


def _round_thresholds(raw_thresholds: list[dict[str, Any]], decimals_map: dict[str, int]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in raw_thresholds:
        item = dict(t)
        dec = max(2, decimals_map.get(item.get("metric", ""), 2))
        for k in ("from", "to", "value"):
            if k in item and item[k] is not None:
                val = float(item[k])
                if not math.isfinite(val):
                    raise ValueError(f"Non-finite threshold {k}: {val!r}")
                # Keep clean integers as int/clean rounded float
                r = round(val, dec)
                item[k] = 0 if r == 0 else (int(r) if isinstance(item[k], int) and r == int(r) else r)
        out.append(item)
    return out


def _enrich_extremes(
    raw_extremes: list[dict[str, Any]],
    decimals_map: dict[str, int],
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ext in raw_extremes:
        mname = ext["metric"]
        dec = decimals_map.get(mname, 2)
        event_id, event_label = match_nearest_event(ext["date"], events, max_days=120)
        raw_fwd = ext.get("spx_fwd") or {}
        spx_fwd = {
            horizon: _round_opt(raw_fwd.get(horizon), 1)
            for horizon in ("3m", "6m", "12m", "24m")
        }
        out.append(
            {
                "metric": mname,
                "kind": ext["kind"],
                "rank": int(ext["rank"]),
                "date": ext["date"],
                "value": _round_num(ext["value"], dec),
                "z": _round_num(ext["z"], 2),
                "pct": _round_num(ext["pct"], 1),
                "spx_close": _round_opt(ext.get("spx_close"), 2),
                "spx_fwd": spx_fwd,
                "event_id": event_id,
                "event_label_zh": event_label,
            }
        )
    return out


def _enrich_sources(
    raw_sources: list[dict[str, Any]] | None,
    meta_entry: dict[str, Any],
    series_meta: dict[str, dict[str, Any]],
    obs_spans: dict[str, tuple[str, str, int, str]],
    source_status: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    items = list(raw_sources or [])
    if not items:
        for sid in meta_entry["components"]:
            if sid in obs_spans:
                items.append({"series_id": sid})

    enriched: list[dict[str, Any]] = []
    for src in items:
        sid = src.get("series_id", "")
        sm = series_meta.get(sid, {})
        span = obs_spans.get(sid)
        st = source_status.get(sm.get("source_id", ""), {})
        fetched_at = src.get("fetched_at") or st.get("last_success_at") or (span[3] if span else None)
        entry: dict[str, Any] = {
            "series_id": sid,
            "name": src.get("name") or sm.get("title") or sid,
            "url": src.get("url") or sm.get("source_url") or "",
            "units": src.get("units") or sm.get("units") or "",
            "freq": src.get("freq") or sm.get("freq") or meta_entry["freq"],
            "first": src.get("first") or (span[0] if span else ""),
            "last": src.get("last") or (span[1] if span else ""),
            "fetched_at": fetched_at,
        }
        note_zh = src.get("note_zh") if "note_zh" in src else sm.get("notes")
        if note_zh:
            entry["note_zh"] = note_zh
        enriched.append(entry)
    return enriched


def _build_spark(
    primary_series: list[tuple[str, float]],
    *,
    as_of: str,
    freq: str,
    decimals: int,
    thresholds: list[dict[str, Any]],
) -> dict[str, Any]:
    if not primary_series:
        return {"dates": [], "values": [], "thresholds": list(thresholds)}

    end_d = dt.date.fromisoformat(as_of)
    try:
        cutoff_d = end_d.replace(year=end_d.year - 5)
    except ValueError:  # Feb 29 -> Feb 28
        cutoff_d = end_d.replace(year=end_d.year - 5, day=28)
    cutoff_iso = cutoff_d.isoformat()

    window = [(d, v) for d, v in primary_series if d >= cutoff_iso]
    if len(window) < 2:
        window = primary_series[-min(len(primary_series), 260) :]

    if freq == "D":
        # Resample to weekly last (ISO year, ISO week), keeping latest daily point
        by_week: dict[tuple[int, int], tuple[str, float]] = {}
        order: list[tuple[int, int]] = []
        for d_iso, val in window:
            iso = dt.date.fromisoformat(d_iso).isocalendar()
            wk = (iso.year, iso.week)
            if wk not in by_week:
                order.append(wk)
            by_week[wk] = (d_iso, val)
        pts = [by_week[wk] for wk in order]
        last_pt = window[-1]
        if pts and pts[-1][0] < last_pt[0]:
            pts.append(last_pt)
    else:
        pts = list(window)

    if len(pts) > 260:
        pts = pts[-260:]

    return {
        "dates": [d for d, _ in pts],
        "values": [_round_num(v, decimals) for _, v in pts],
        "thresholds": list(thresholds),
    }


def _compute_1y_delta(
    primary_series: list[tuple[str, float]],
    *,
    as_of: str,
    latest_val: float,
    decimals: int,
    unit: str,
    ind_id: str,
) -> dict[str, Any] | None:
    if not primary_series:
        return None
    target_iso = (dt.date.fromisoformat(as_of) - dt.timedelta(days=365)).isoformat()
    prev = _asof_value(primary_series, target_iso)
    if prev is None:
        return None
    diff = _round_num(latest_val - prev, decimals)
    if ind_id == "5-net-liquidity":
        sign = "+" if diff >= 0 else "-"
        display = f"{sign}${abs(diff):.0f}B"
    elif unit == "%":
        display = f"{diff:+.{decimals}f}pp"
    else:
        display = f"{diff:+.{decimals}f}"
    return {"label_zh": "较1年前", "value": diff, "display": display}


def _format_card(
    meta: dict[str, Any],
    indicator_payload: dict[str, Any],
    primary_series: list[tuple[str, float]],
    units_map: dict[str, str],
    decimals_map: dict[str, int],
) -> dict[str, Any]:
    ind_id = meta["id"]
    primary = meta["primary_metric"]
    stats = indicator_payload["stats"]
    signals = indicator_payload.get("signals") or {}
    regime = indicator_payload["regime"]
    as_of = indicator_payload["as_of"]

    pstat = stats[primary]
    val = float(pstat["current"])
    dec = decimals_map.get(primary, 2)
    unit = units_map.get(primary, "")

    if ind_id == "0-buffett":
        display = f"{val:.1f}%"
        dev = signals.get("trend_dev_sigma")
        pct_i = round(float(pstat["pct"]))
        if dev is not None:
            secondary = {"label_zh": "分位 / 偏离", "display": f"P{pct_i} · {float(dev):+.2f}σ"}
        else:
            secondary = {"label_zh": "历史分位", "display": f"P{pct_i}"}
    elif ind_id == "1-shiller-ecy":
        display = f"{val:.2f}%"
        cape_cur = stats.get("cape", {}).get("current")
        secondary = (
            {"label_zh": "CAPE", "display": f"CAPE {float(cape_cur):.1f}"}
            if cape_cur is not None
            else {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}
        )
    elif ind_id == "2-yield-curve":
        display = f"{val:+.2f}%"
        s3m = stats.get("s10y3m", {}).get("current")
        secondary = (
            {"label_zh": "10Y-3M", "display": f"10Y-3M {float(s3m):+.2f}%"}
            if s3m is not None
            else {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}
        )
    elif ind_id == "3-hy-oas":
        display = f"{val:.2f}%"
        secondary = {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}
    elif ind_id == "4-vix-term":
        display = f"{val:.2f}"
        vix_cur = stats.get("vix", {}).get("current")
        secondary = (
            {"label_zh": "VIX", "display": f"VIX {float(vix_cur):.2f}"}
            if vix_cur is not None
            else {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}
        )
    elif ind_id == "5-net-liquidity":
        display = f"${val / 1000.0:.2f}T"
        chg13 = signals.get("chg_13w")
        if chg13 is not None:
            c13 = float(chg13)
            sign = "+" if c13 >= 0 else "-"
            secondary = {"label_zh": "13W 变化", "display": f"13W Δ {sign}${abs(c13):.0f}B"}
        else:
            secondary = {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}
    elif ind_id == "6-margin-debt":
        display = f"{val:+.1f}%"
        peak12 = signals.get("peak_12m")
        if isinstance(peak12, dict) and peak12.get("value") is not None:
            secondary = {"label_zh": "近12M峰值", "display": f"前高 {float(peak12['value']):+.1f}%"}
        else:
            mg = stats.get("margin_gdp", {}).get("current")
            secondary = (
                {"label_zh": "Margin/GDP", "display": f"{float(mg):.2f}%"}
                if mg is not None
                else {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}
            )
    else:  # pragma: no cover
        display = f"{val:.{dec}f}{unit}"
        secondary = {"label_zh": "历史分位", "display": f"P{round(float(pstat['pct']))}"}

    delta = _compute_1y_delta(
        primary_series,
        as_of=as_of,
        latest_val=val,
        decimals=dec,
        unit=unit,
        ind_id=ind_id,
    )

    card_regime: dict[str, Any] = {
        "code": regime["code"],
        "state": regime["state"],
        "label_zh": regime["label_zh"],
        "badge_zh": regime["badge_zh"],
    }
    if "stage" in regime and regime["stage"] is not None:
        card_regime["stage"] = int(regime["stage"])

    spark = _build_spark(
        primary_series,
        as_of=as_of,
        freq=meta["freq"],
        decimals=dec,
        thresholds=meta["spark_thresholds"],
    )

    return {
        "value": _round_num(val, dec),
        "display": display,
        "label_zh": meta["card_label_zh"],
        "secondary": secondary,
        "delta": delta,
        "regime": card_regime,
        "spark": spark,
    }


def _build_freshness(
    meta: dict[str, Any],
    as_of: str,
    generated_at: str,
    obs_spans: dict[str, tuple[str, str, int, str]],
    series_meta: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    gen_date = dt.date.fromisoformat(generated_at[:10])
    obs_date = dt.date.fromisoformat(as_of)
    threshold_days = STALE_DAYS_BY_FREQ.get(meta["freq"], 14)
    stale = (gen_date - obs_date).days > threshold_days

    components: list[dict[str, Any]] = []
    for sid in meta["components"]:
        span = obs_spans.get(sid)
        latest = span[1] if span else None
        comp: dict[str, Any] = {"series_id": sid, "latest": latest}
        freq = (series_meta.get(sid) or {}).get("freq")
        if latest and freq == "Q":
            comp["note_zh"] = _quarter_note(latest)
        components.append(comp)

    return {
        "latest_obs": as_of,
        "stale": stale,
        "components": components,
    }


def build_synthesis(manifest_indicators: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic macro cycle resonance banner per docs/implementation-spec.md §3.2."""
    counts: dict[str, int] = {state: 0 for state, _ in STATE_SUMMARY_ORDER}
    by_state: dict[str, list[str]] = {state: [] for state, _ in STATE_SUMMARY_ORDER}

    for ind in manifest_indicators:
        st = ind["card"]["regime"]["state"]
        if st in counts:
            counts[st] += 1
            by_state[st].append(ind["short_zh"])

    parts = [f"{counts[st]} 项{lbl}" for st, lbl in STATE_SUMMARY_ORDER if counts[st] > 0]
    summary_zh = "当前信号全景：" + (" · ".join(parts) if parts else "暂无信号")

    clauses: list[str] = []
    if counts["TOP_ESCAPE"] >= 3:
        clauses.append(f"高估值/周期/杠杆逃顶信号共振（{'、'.join(by_state['TOP_ESCAPE'])}）")
    if counts["BOTTOM_BUY"] >= 3:
        clauses.append(f"多维抄底信号共振（{'、'.join(by_state['BOTTOM_BUY'])}）")
    if counts["TACTICAL_ARMED"] >= 1 and counts["TOP_ESCAPE"] >= 1:
        clauses.append("同时短期恐慌未出清：右侧信号确认前不宜重仓抄底")
    if counts["TACTICAL_ARMED"] >= 1 and counts["BOTTOM_BUY"] >= 2:
        clauses.append("恐慌与估值底部共振，关注右侧确认")
    if not clauses:
        clauses.append("信号分化，暂无系统性共振")

    resonance_zh = "；".join(clauses) + "。"
    return {
        "counts": counts,
        "summary_zh": summary_zh,
        "resonance_zh": resonance_zh,
    }


def assemble_benchmark(
    conn: sqlite3.Connection,
    series_meta: dict[str, dict[str, Any]],
    obs_spans: dict[str, tuple[str, str, int, str]],
    source_status: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, str]], list[tuple[str, float]]]:
    """Read benchmark_result from SQLite and return (benchmark_payload, recessions, spx_daily_series)."""
    row = conn.execute("SELECT computed_at, result_json FROM benchmark_result WHERE id = 1").fetchone()
    if row is None:
        raise ValueError("Missing benchmark_result row in SQLite; run `tracker compute` first.")
    raw = json.loads(row[1])
    _check_finite_tree(raw, "benchmark_result")

    recessions = raw.get("recessions")
    if not isinstance(recessions, list) or not recessions:
        recessions = _compute_recessions_from_db(conn)

    raw_src = raw.get("source") or {}
    gspc_meta = series_meta.get("YAHOO.GSPC", {})
    gspc_span = obs_spans.get("YAHOO.GSPC")
    gspc_status = source_status.get(gspc_meta.get("source_id", "yahoo"), {})
    fetched_at = raw_src.get("fetched_at") or gspc_status.get("last_success_at") or (gspc_span[3] if gspc_span else None)

    d_dates = list(raw["d"]["dates"])
    d_close = [_round_num(v, 2) for v in raw["d"]["close"]]
    d_dd = [min(0.0, _round_num(v, 1)) for v in raw["d"]["drawdown_pct"]]

    w_dates = list(raw["w"]["dates"])
    w_close = [_round_num(v, 2) for v in raw["w"]["close"]]

    m_dates = list(raw["m"]["dates"])
    m_close = [_round_num(v, 2) for v in raw["m"]["close"]]

    ath = {
        "date": raw["ath"]["date"],
        "close": _round_num(raw["ath"]["close"], 2),
    }

    payload = {
        "schema_version": 1,
        "id": "spx",
        "title_zh": raw.get("title_zh") or "标普500指数",
        "source": {
            "series_id": raw_src.get("series_id") or "YAHOO.GSPC",
            "url": raw_src.get("url")
            or gspc_meta.get("source_url")
            or "https://finance.yahoo.com/quote/%5EGSPC/history",
            "fetched_at": fetched_at,
        },
        "as_of": raw.get("as_of") or d_dates[-1],
        "d": {"dates": d_dates, "close": d_close, "drawdown_pct": d_dd},
        "w": {"dates": w_dates, "close": w_close},
        "m": {"dates": m_dates, "close": m_close},
        "ath": ath,
    }

    # Prefer full-precision YAHOO.GSPC from observations for exact SPX lookups if available
    obs_rows = conn.execute(
        "SELECT obs_date, value FROM observations WHERE series_id = 'YAHOO.GSPC' ORDER BY obs_date ASC"
    ).fetchall()
    if obs_rows:
        spx_daily = [(r[0], float(r[1])) for r in obs_rows]
    else:
        spx_daily = list(zip(d_dates, d_close))

    return payload, recessions, spx_daily


def assemble_all_payloads(
    conn: sqlite3.Connection,
    *,
    content_dir: Path,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build manifest, benchmark, and all 7 indicator payload dicts ready for validation & serialization."""
    gen_at = generated_at or db.utc_now()

    series_meta = _read_series_meta(conn)
    source_status = _read_source_status(conn)
    obs_spans = _read_obs_spans(conn)
    validation = _extract_validation_summary(conn)

    benchmark_payload, recessions, spx_daily = assemble_benchmark(conn, series_meta, obs_spans, source_status)

    events_raw = load_events(content_dir)
    valid_event_ids = {ev["id"] for ev in events_raw}
    events_enriched = []
    for ev in events_raw:
        spx_val = _asof_value(spx_daily, ev["date"])
        events_enriched.append(
            {
                "id": ev["id"],
                "date": ev["date"],
                "label_zh": ev["label_zh"],
                "kind": ev["kind"],
                "spx_close": _round_opt(spx_val, 2),
            }
        )

    indicator_payloads: dict[str, dict[str, Any]] = {}
    manifest_indicators: list[dict[str, Any]] = []

    for meta in INDICATOR_META:
        ind_id = meta["id"]
        row = conn.execute(
            "SELECT as_of, computed_at, result_json FROM indicator_results WHERE indicator_id = ?",
            (ind_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Missing indicator_results row for {ind_id!r}; run `tracker compute` first.")

        as_of = row[0]
        raw_compute = json.loads(row[2])
        _check_finite_tree(raw_compute, f"indicator_results[{ind_id}]")

        rounded_series, units_map, decimals_map = _round_series_groups(raw_compute["series"])
        rounded_stats = _round_stats(raw_compute["stats"], units_map, decimals_map)
        rounded_thresholds = _round_thresholds(raw_compute.get("thresholds") or [], decimals_map)
        enriched_extremes = _enrich_extremes(raw_compute.get("extremes") or [], decimals_map, events_enriched)
        enriched_sources = _enrich_sources(
            raw_compute.get("sources"),
            meta,
            series_meta,
            obs_spans,
            source_status,
        )

        # Gather full-precision metric series for commentary rendering and sparklines
        metric_series_map = _read_indicator_series_map(conn, ind_id)
        for grp in raw_compute["series"].values():
            dates = grp["dates"]
            for mname, arr in grp["values"].items():
                if mname not in metric_series_map:
                    metric_series_map[mname] = [(d, float(v)) for d, v in zip(dates, arr) if v is not None]

        primary_metric = meta["primary_metric"]
        primary_series = metric_series_map.get(primary_metric, [])
        pstat_window_start = rounded_stats[primary_metric]["window_start"]
        stats_window_vals = [v for d, v in primary_series if d >= pstat_window_start]

        commentary = load_commentary(content_dir, ind_id, valid_event_ids)
        rendered_reviews = render_reviews(
            commentary["reviews"],
            indicator_id=ind_id,
            primary_metric=primary_metric,
            decimals_map=decimals_map,
            metric_series_map=metric_series_map,
            stats_window_values=stats_window_vals,
            spx_series=spx_daily,
        )

        regime_obj = dict(raw_compute["regime"])
        signals_obj = raw_compute.get("signals") or {}
        _check_finite_tree(signals_obj, f"{ind_id}.signals")

        ind_payload: dict[str, Any] = {
            "schema_version": 1,
            "id": ind_id,
            "index": meta["index"],
            "slug": meta["slug"],
            "title_zh": meta["title_zh"],
            "title_en": meta["title_en"],
            "as_of": as_of,
            "generated_at": gen_at,
            "series": rounded_series,
            "stats": rounded_stats,
            "thresholds": rounded_thresholds,
            "regime": regime_obj,
            "signals": signals_obj,
            "extremes": enriched_extremes,
            "formula": raw_compute["formula"],
            "sources": enriched_sources,
            "guide": commentary["guide"],
            "current_note_zh": commentary["current_note_zh"],
            "reviews": rendered_reviews,
            "event_ids": commentary["event_ids"],
        }
        indicator_payloads[ind_id] = ind_payload

        card = _format_card(meta, ind_payload, primary_series, units_map, decimals_map)
        freshness = _build_freshness(meta, as_of, gen_at, obs_spans, series_meta)
        manifest_indicators.append(
            {
                "id": ind_id,
                "index": meta["index"],
                "slug": meta["slug"],
                "title_zh": meta["title_zh"],
                "short_zh": meta["short_zh"],
                "tag_zh": meta["tag_zh"],
                "tagline_zh": meta["tagline_zh"],
                "title_en": meta["title_en"],
                "file": f"data/indicators/{ind_id}.json",
                "js_file": f"data/indicators/{ind_id}.js",
                "as_of": as_of,
                "freq": meta["freq"],
                "card": card,
                "freshness": freshness,
            }
        )

    synthesis = build_synthesis(manifest_indicators)

    # Compute deterministic 8-hex digest over all data payloads (excluding generated_at)
    hasher = hashlib.sha256()
    hasher.update(dumps_json(benchmark_payload).encode("utf-8"))
    for meta in INDICATOR_META:
        ind_copy = dict(indicator_payloads[meta["id"]])
        ind_copy.pop("generated_at", None)
        hasher.update(dumps_json(ind_copy).encode("utf-8"))
    digest8 = hasher.hexdigest()[:8]
    ts_compact = gen_at.replace("-", "").replace(":", "")
    build_id = f"{ts_compact}-{digest8}"

    manifest_payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": gen_at,
        "build_id": build_id,
        "app": {
            "title_zh": "美股宏观抄底逃顶观测台",
            "title_en": "US Market Macro Top/Bottom Tracker",
            "version": APP_VERSION,
        },
        "validation": validation,
        "indicators": manifest_indicators,
        "events": events_enriched,
        "recessions": recessions,
        "synthesis": synthesis,
        "benchmark": {
            "file": "data/benchmark.json",
            "js_file": "data/benchmark.js",
            "as_of": benchmark_payload["as_of"],
        },
    }

    return {
        "manifest": manifest_payload,
        "benchmark": benchmark_payload,
        "indicators": indicator_payloads,
    }
