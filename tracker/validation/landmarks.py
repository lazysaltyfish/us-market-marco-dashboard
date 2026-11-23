"""Historical landmark table (L01-L35, §5.3) as structured data + evaluator."""

from __future__ import annotations

import sqlite3
from typing import Any

from tracker import db

# All 35 verified historical landmarks from implementation-spec.md §5.3.
LANDMARKS: list[dict[str, Any]] = [
    # VIX & Term Structure (L01-L06)
    {
        "id": "L01",
        "kind": "series_value",
        "series_id": "CBOE.VIX",
        "date": "2020-03-16",
        "expected": 82.69,
        "tol": 0.01,
        "desc": "CBOE.VIX close 2020-03-16 == 82.69",
    },
    {
        "id": "L02",
        "kind": "series_value",
        "series_id": "CBOE.VIX",
        "date": "2008-11-20",
        "expected": 80.86,
        "tol": 0.01,
        "desc": "CBOE.VIX close 2008-11-20 == 80.86",
    },
    {
        "id": "L03",
        "kind": "series_max_date",
        "series_id": "CBOE.VIX",
        "expected_date": "2020-03-16",
        "desc": "max(CBOE.VIX) over all history is on 2020-03-16",
    },
    {
        "id": "L04",
        "kind": "series_value",
        "series_id": "VIX3M",
        "date": "2020-03-16",
        "expected": 67.70,
        "tol": 0.01,
        "desc": "VIX3M 2020-03-16 == 67.70",
    },
    {
        "id": "L05",
        "kind": "indicator_value",
        "indicator_id": "4-vix-term",
        "metric": "ratio",
        "date": "2008-10-24",
        "expected": 1.431,
        "tol": 0.003,
        "desc": "VIX/VIX3M ratio 2008-10-24 == 1.431",
    },
    {
        "id": "L06",
        "kind": "indicator_max_ge_in_prefix",
        "indicator_id": "4-vix-term",
        "metric": "ratio",
        "min_value": 1.40,
        "date_prefix": "2008-10",
        "desc": "max VIX/VIX3M ratio >= 1.40 and occurs in 2008-10",
    },
    # Treasury Yield Curve Spreads (L07-L10)
    {
        "id": "L07",
        "kind": "series_min_in_range",
        "series_id": "FRED.T10Y2Y",
        "start": "2022-01-01",
        "end": "2024-12-31",
        "expected": -1.08,
        "expected_date": "2023-07-03",
        "tol": 0.005,
        "desc": "FRED.T10Y2Y min over 2022-2024 == -1.08 on 2023-07-03",
    },
    {
        "id": "L08",
        "kind": "series_min_in_range",
        "series_id": "FRED.T10Y3M",
        "start": "2022-01-01",
        "end": "2024-12-31",
        "expected": -1.89,
        "expected_date": "2023-05-04",
        "tol": 0.005,
        "desc": "FRED.T10Y3M min over 2022-2024 == -1.89 on 2023-05-04",
    },
    {
        "id": "L09",
        "kind": "yield_episode_uninvert",
        "indicator_id": "2-yield-curve",
        "spread": "s10y2y",
        "start": "2022-07-06",
        "expected_uninvert": "2024-09-06",
        "desc": "10Y2Y episode starting 2022-07-06 has uninvert 2024-09-06",
    },
    {
        "id": "L10",
        "kind": "yield_episode_uninvert",
        "indicator_id": "2-yield-curve",
        "spread": "s10y3m",
        "start": "2022-10-18",
        "expected_uninvert": "2024-12-13",
        "desc": "10Y3M episode starting 2022-10-18 has uninvert 2024-12-13",
    },
    # High-Yield OAS (L11-L14)
    {
        "id": "L11",
        "kind": "series_value",
        "series_id": "HY_OAS",
        "date": "2008-12-15",
        "expected": 21.82,
        "tol": 0.01,
        "desc": "HY_OAS 2008-12-15 == 21.82",
    },
    {
        "id": "L12",
        "kind": "series_value",
        "series_id": "HY_OAS",
        "date": "2020-03-23",
        "expected": 10.87,
        "tol": 0.01,
        "desc": "HY_OAS 2020-03-23 == 10.87",
    },
    {
        "id": "L13",
        "kind": "series_max_in_range",
        "series_id": "HY_OAS",
        "start": "2022-01-01",
        "end": "2022-12-31",
        "expected": 5.99,
        "expected_date": "2022-07-05",
        "tol": 0.01,
        "desc": "HY_OAS max in 2022 == 5.99 on 2022-07-05",
    },
    {
        "id": "L14",
        "kind": "series_first",
        "series_id": "HY_OAS",
        "expected_date": "1996-12-31",
        "expected": 3.13,
        "tol": 1e-9,
        "desc": "HY_OAS first date == 1996-12-31 (3.13)",
    },
    # Shiller CAPE & ECY (L15-L18)
    {
        "id": "L15",
        "kind": "series_value",
        "series_id": "SHILLER.CAPE",
        "date": "1999-12-01",
        "expected": 44.20,
        "tol": 0.5,
        "desc": "Shiller CAPE 1999-12 == 44.20",
    },
    {
        "id": "L16",
        "kind": "series_value",
        "series_id": "SHILLER.CAPE",
        "date": "2009-03-01",
        "expected": 13.32,
        "tol": 0.5,
        "desc": "Shiller CAPE 2009-03 == 13.32",
    },
    {
        "id": "L17",
        "kind": "indicator_value",
        "indicator_id": "1-shiller-ecy",
        "metric": "ecy",
        "date": "2009-03-01",
        "expected": 7.26,
        "tol": 0.25,
        "desc": "ECY (%) 2009-03 == 7.26",
    },
    {
        "id": "L18",
        "kind": "indicator_value",
        "indicator_id": "1-shiller-ecy",
        "metric": "ecy",
        "date": "2000-01-01",
        "expected": -1.52,
        "tol": 0.25,
        "desc": "ECY (%) 2000-01 == -1.52",
    },
    # Buffett Indicator & Z.1 (L19-L22)
    {
        "id": "L19",
        "kind": "indicator_value",
        "indicator_id": "0-buffett",
        "metric": "ratio",
        "date": "2000-03-24",
        "expected": 147.5,
        "tol": 5.0,
        "desc": "Buffett ratio 2000-03-24 == 147.5",
    },
    {
        "id": "L20",
        "kind": "indicator_value",
        "indicator_id": "0-buffett",
        "metric": "ratio",
        "date": "2009-03-09",
        "expected": 47.5,
        "tol": 3.0,
        "desc": "Buffett ratio 2009-03-09 == 47.5",
    },
    {
        "id": "L21",
        "kind": "indicator_value",
        "indicator_id": "0-buffett",
        "metric": "ratio",
        "date": "2021-11-08",
        "expected": 197.2,
        "tol": 6.0,
        "desc": "Buffett ratio 2021-11-08 == 197.2",
    },
    {
        "id": "L22",
        "kind": "z1_bounds",
        "indicator_id": "0-buffett",
        "metric": "z1_ratio",
        "low_date": "2009-01-01",
        "low_max": 75.0,
        "high_date": "2021-10-01",
        "high_min": 180.0,
        "desc": "Z.1 ratio 2009Q1 < 75 and 2021Q4 > 180",
    },
    # Fed Net Liquidity (L23-L25)
    {
        "id": "L23",
        "kind": "indicator_value",
        "indicator_id": "5-net-liquidity",
        "metric": "netliq_b",
        "date": "2021-09-15",
        "expected": 7137.1,
        "tol": 15.0,
        "desc": "netliq_b 2021-09-15 == 7137.1",
    },
    {
        "id": "L24",
        "kind": "indicator_value",
        "indicator_id": "5-net-liquidity",
        "metric": "netliq_b",
        "date": "2022-12-28",
        "expected": 5830.0,
        "tol": 15.0,
        "desc": "netliq_b 2022-12-28 == 5830",
    },
    {
        "id": "L25",
        "kind": "series_value",
        "series_id": "FRED.RRPONTSYD",
        "date": "2022-12-30",
        "expected": 2553.716,
        "tol": 0.01,
        "desc": "FRED.RRPONTSYD 2022-12-30 == 2553.716",
    },
    # FINRA Margin Debt (L26-L30)
    {
        "id": "L26",
        "kind": "series_value",
        "series_id": "FINRA.DEBIT",
        "date": "2007-07-01",
        "expected": 416403.0,
        "tol": 0.0,
        "desc": "FINRA.DEBIT 2007-07 == 416403 (exact)",
    },
    {
        "id": "L27",
        "kind": "indicator_value",
        "indicator_id": "6-margin-debt",
        "metric": "yoy",
        "date": "2000-03-01",
        "expected": 80.5,
        "tol": 1.0,
        "desc": "margin yoy 2000-03 == 80.5",
    },
    {
        "id": "L28",
        "kind": "indicator_value",
        "indicator_id": "6-margin-debt",
        "metric": "yoy",
        "date": "2007-07-01",
        "expected": 62.6,
        "tol": 1.0,
        "desc": "margin yoy 2007-07 == 62.6",
    },
    {
        "id": "L29",
        "kind": "indicator_value",
        "indicator_id": "6-margin-debt",
        "metric": "yoy",
        "date": "2021-03-01",
        "expected": 71.6,
        "tol": 1.0,
        "desc": "margin yoy 2021-03 == 71.6",
    },
    {
        "id": "L30",
        "kind": "indicator_min_in_range",
        "indicator_id": "6-margin-debt",
        "metric": "yoy",
        "start": "2009-01-01",
        "end": "2009-12-31",
        "expected": -47.1,
        "expected_date": "2009-02-01",
        "tol": 1.0,
        "desc": "margin yoy min 2009 == -47.1 on 2009-02-01",
    },
    # S&P 500 & Wilshire 5000 (L31-L33)
    {
        "id": "L31",
        "kind": "series_value",
        "series_id": "YAHOO.GSPC",
        "date": "2009-03-09",
        "expected": 676.53,
        "tol": 0.02,
        "desc": "YAHOO.GSPC 2009-03-09 == 676.53",
    },
    {
        "id": "L32",
        "kind": "series_value",
        "series_id": "YAHOO.GSPC",
        "date": "2007-10-09",
        "expected": 1565.15,
        "tol": 0.02,
        "desc": "YAHOO.GSPC 2007-10-09 == 1565.15",
    },
    {
        "id": "L33",
        "kind": "series_value",
        "series_id": "YAHOO.W5000",
        "date": "2009-03-09",
        "expected": 6858.0,
        "tol": 2.0,
        "desc": "YAHOO.W5000 2009-03-09 == 6858",
    },
    # Signal / Episode Landmarks (L34-L35)
    {
        "id": "L34",
        "kind": "margin_rollovers_include",
        "indicator_id": "6-margin-debt",
        "expected_dates": ("2000-10-01", "2007-11-01", "2021-11-01"),
        "desc": "margin euphoria rollovers include 2000-10, 2007-11, 2021-11",
    },
    {
        "id": "L35",
        "kind": "hy_turns_include",
        "indicator_id": "3-hy-oas",
        "expected_dates": ("2002-11-18", "2008-12-22", "2020-03-26"),
        "desc": "HY crisis turns include 2002-11-18, 2008-12-22, 2020-03-26",
    },
]


def _get_series_map(cache: dict[str, dict[str, float]], conn: sqlite3.Connection, series_id: str) -> dict[str, float]:
    if series_id not in cache:
        cache[series_id] = dict(db.read_series(conn, series_id))
    return cache[series_id]


def _get_series_list(cache: dict[str, list[tuple[str, float]]], conn: sqlite3.Connection, series_id: str) -> list[tuple[str, float]]:
    if series_id not in cache:
        cache[series_id] = db.read_series(conn, series_id)
    return cache[series_id]


def _get_ind_metric_list(
    cache: dict[tuple[str, str], list[tuple[str, float]]],
    conn: sqlite3.Connection,
    indicator_id: str,
    metric: str,
) -> list[tuple[str, float]]:
    key = (indicator_id, metric)
    if key not in cache:
        cache[key] = db.read_indicator_metric(conn, indicator_id, metric)
    return cache[key]


def _get_ind_result(
    cache: dict[str, dict | None],
    conn: sqlite3.Connection,
    indicator_id: str,
) -> dict | None:
    if indicator_id not in cache:
        try:
            cache[indicator_id] = db.read_indicator_result(conn, indicator_id)
        except Exception:
            cache[indicator_id] = None
    return cache[indicator_id]


def evaluate_landmarks(conn: sqlite3.Connection) -> list[str]:
    """Evaluate all 35 landmarks (L01-L35) and return a list of failure descriptions."""
    failures: list[str] = []
    series_list_cache: dict[str, list[tuple[str, float]]] = {}
    series_map_cache: dict[str, dict[str, float]] = {}
    ind_metric_cache: dict[tuple[str, str], list[tuple[str, float]]] = {}
    ind_result_cache: dict[str, dict | None] = {}

    for lm in LANDMARKS:
        lid = lm["id"]
        kind = lm["kind"]

        if kind == "series_value":
            smap = _get_series_map(series_map_cache, conn, lm["series_id"])
            val = smap.get(lm["date"])
            if val is None:
                failures.append(f"{lid}: missing {lm['series_id']} on {lm['date']}")
            elif abs(val - lm["expected"]) > lm["tol"]:
                failures.append(
                    f"{lid}: {lm['series_id']}@{lm['date']} = {val} != {lm['expected']} ± {lm['tol']}"
                )

        elif kind == "series_max_date":
            rows = _get_series_list(series_list_cache, conn, lm["series_id"])
            if not rows:
                failures.append(f"{lid}: empty series {lm['series_id']}")
            else:
                mx_d, mx_v = max(rows, key=lambda item: (item[1], item[0]))
                if mx_d != lm["expected_date"]:
                    failures.append(
                        f"{lid}: max({lm['series_id']}) on {mx_d} ({mx_v}), expected {lm['expected_date']}"
                    )

        elif kind == "series_first":
            rows = _get_series_list(series_list_cache, conn, lm["series_id"])
            if not rows:
                failures.append(f"{lid}: empty series {lm['series_id']}")
            else:
                first_d, first_v = rows[0]
                if first_d != lm["expected_date"] or abs(first_v - lm["expected"]) > lm["tol"]:
                    failures.append(
                        f"{lid}: first({lm['series_id']}) = ({first_d}, {first_v}), "
                        f"expected ({lm['expected_date']}, {lm['expected']})"
                    )

        elif kind in ("series_min_in_range", "series_max_in_range"):
            rows = [
                (d, v)
                for d, v in _get_series_list(series_list_cache, conn, lm["series_id"])
                if lm["start"] <= d <= lm["end"]
            ]
            if not rows:
                failures.append(
                    f"{lid}: no {lm['series_id']} obs in [{lm['start']}, {lm['end']}]"
                )
            else:
                if kind == "series_min_in_range":
                    ext_d, ext_v = min(rows, key=lambda item: (item[1], item[0]))
                else:
                    ext_d, ext_v = max(rows, key=lambda item: (item[1], item[0]))
                if ext_d != lm["expected_date"] or abs(ext_v - lm["expected"]) > lm["tol"]:
                    failures.append(
                        f"{lid}: {lm['series_id']} extremum in {lm['start']}..{lm['end']} = "
                        f"{ext_v} on {ext_d}, expected {lm['expected']} ± {lm['tol']} on {lm['expected_date']}"
                    )

        elif kind == "indicator_value":
            rows = _get_ind_metric_list(ind_metric_cache, conn, lm["indicator_id"], lm["metric"])
            mmap = dict(rows)
            val = mmap.get(lm["date"])
            if val is None:
                failures.append(
                    f"{lid}: missing {lm['indicator_id']}.{lm['metric']} on {lm['date']}"
                )
            elif abs(val - lm["expected"]) > lm["tol"]:
                failures.append(
                    f"{lid}: {lm['indicator_id']}.{lm['metric']}@{lm['date']} = {val} "
                    f"!= {lm['expected']} ± {lm['tol']}"
                )

        elif kind == "indicator_max_ge_in_prefix":
            rows = _get_ind_metric_list(ind_metric_cache, conn, lm["indicator_id"], lm["metric"])
            if not rows:
                failures.append(f"{lid}: empty {lm['indicator_id']}.{lm['metric']}")
            else:
                mx_d, mx_v = max(rows, key=lambda item: (item[1], item[0]))
                if mx_v < lm["min_value"] or not mx_d.startswith(lm["date_prefix"]):
                    failures.append(
                        f"{lid}: max({lm['indicator_id']}.{lm['metric']}) = {mx_v} on {mx_d}, "
                        f"expected >= {lm['min_value']} in {lm['date_prefix']}*"
                    )

        elif kind == "indicator_min_in_range":
            rows = [
                (d, v)
                for d, v in _get_ind_metric_list(ind_metric_cache, conn, lm["indicator_id"], lm["metric"])
                if lm["start"] <= d <= lm["end"]
            ]
            if not rows:
                failures.append(
                    f"{lid}: no {lm['indicator_id']}.{lm['metric']} obs in [{lm['start']}, {lm['end']}]"
                )
            else:
                mn_d, mn_v = min(rows, key=lambda item: (item[1], item[0]))
                if mn_d != lm["expected_date"] or abs(mn_v - lm["expected"]) > lm["tol"]:
                    failures.append(
                        f"{lid}: min({lm['indicator_id']}.{lm['metric']}) in {lm['start']}..{lm['end']} = "
                        f"{mn_v} on {mn_d}, expected {lm['expected']} ± {lm['tol']} on {lm['expected_date']}"
                    )

        elif kind == "z1_bounds":
            rows = _get_ind_metric_list(ind_metric_cache, conn, lm["indicator_id"], lm["metric"])
            mmap = dict(rows)
            v_low = mmap.get(lm["low_date"])
            v_high = mmap.get(lm["high_date"])
            if v_low is None or v_high is None:
                failures.append(
                    f"{lid}: missing {lm['indicator_id']}.{lm['metric']} on {lm['low_date']} or {lm['high_date']}"
                )
            elif not (v_low < lm["low_max"] and v_high > lm["high_min"]):
                failures.append(
                    f"{lid}: Z.1 bounds failed: {lm['low_date']}={v_low} (need <{lm['low_max']}), "
                    f"{lm['high_date']}={v_high} (need >{lm['high_min']})"
                )

        elif kind == "yield_episode_uninvert":
            res = _get_ind_result(ind_result_cache, conn, lm["indicator_id"])
            if not res:
                failures.append(f"{lid}: missing indicator_result for {lm['indicator_id']}")
            else:
                eps = res.get("signals", {}).get("episodes", {}).get(lm["spread"], [])
                matched = [ep for ep in eps if ep.get("start") == lm["start"]]
                if not matched:
                    failures.append(
                        f"{lid}: no {lm['spread']} episode starting {lm['start']}"
                    )
                elif matched[0].get("uninvert") != lm["expected_uninvert"]:
                    failures.append(
                        f"{lid}: {lm['spread']} episode {lm['start']} uninvert = "
                        f"{matched[0].get('uninvert')}, expected {lm['expected_uninvert']}"
                    )

        elif kind == "margin_rollovers_include":
            res = _get_ind_result(ind_result_cache, conn, lm["indicator_id"])
            if not res:
                failures.append(f"{lid}: missing indicator_result for {lm['indicator_id']}")
            else:
                eps = res.get("signals", {}).get("episodes", [])
                rollovers = {ep.get("rollover") for ep in eps if ep.get("rollover")}
                missing = [d for d in lm["expected_dates"] if d not in rollovers]
                if missing:
                    failures.append(
                        f"{lid}: margin rollovers {sorted(rollovers)} missing expected {missing}"
                    )

        elif kind == "hy_turns_include":
            res = _get_ind_result(ind_result_cache, conn, lm["indicator_id"])
            if not res:
                failures.append(f"{lid}: missing indicator_result for {lm['indicator_id']}")
            else:
                eps = res.get("signals", {}).get("episodes", [])
                turns = {ep.get("turn_date") for ep in eps if ep.get("turn_date")}
                missing = [d for d in lm["expected_dates"] if d not in turns]
                if missing:
                    failures.append(
                        f"{lid}: HY crisis turns {sorted(turns)} missing expected {missing}"
                    )

        else:
            failures.append(f"{lid}: unknown landmark kind {kind!r}")

    return failures
