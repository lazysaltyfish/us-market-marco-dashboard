"""Pure stdlib mathematical and statistical primitives for indicator calculations."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Iterable, Sequence

Series = list[tuple[str, float]]


def _parse_date(d: str) -> date:
    return date.fromisoformat(d)


def mean_std(vals: Sequence[float]) -> tuple[float, float]:
    """Return (mean, population std dev) using statistics.pstdev."""
    if not vals:
        raise ValueError("mean_std requires a non-empty sequence")
    if len(vals) == 1:
        return (float(vals[0]), 0.0)
    m = statistics.fmean(vals)
    sd = statistics.pstdev(vals, mu=m)
    return (float(m), float(sd))


def percentile_rank(vals: Sequence[float], v: float) -> float:
    """Return 100 * count(x <= v) / len(vals)."""
    if not vals:
        raise ValueError("percentile_rank requires a non-empty sequence")
    count = sum(1 for x in vals if x <= v)
    return 100.0 * count / len(vals)


def zscore(vals: Sequence[float], v: float) -> float:
    """Return population z-score of v relative to vals (0.0 if std == 0)."""
    m, sd = mean_std(vals)
    if sd == 0.0:
        return 0.0
    return (float(v) - m) / sd


def quantile(vals: Sequence[float], q: float) -> float:
    """Return sorted(vals)[int(q * len(vals))] for q in [0, 1)."""
    if not vals:
        raise ValueError("quantile requires a non-empty sequence")
    if q < 0.0 or q > 1.0:
        raise ValueError(f"quantile q must be in [0, 1], got {q}")
    s = sorted(vals)
    idx = int(q * len(s))
    if idx >= len(s):
        idx = len(s) - 1
    return float(s[idx])


def describe(series: Sequence[tuple[str, float]], start: str | None = None) -> dict:
    """Return the §3.3 stats dictionary for the latest observation in series."""
    if start is not None:
        filtered = [(d, float(v)) for d, v in series if d >= start]
    else:
        filtered = [(d, float(v)) for d, v in series]
    if not filtered:
        raise ValueError(f"describe requires non-empty series (start={start!r})")

    vals = [v for _, v in filtered]
    latest_date, latest_val = filtered[-1]
    m, sd = mean_std(vals)
    z = 0.0 if sd == 0.0 else (latest_val - m) / sd
    pct = percentile_rank(vals, latest_val)

    min_date, min_val = min(filtered, key=lambda item: (item[1], item[0]))
    max_date, max_val = max(filtered, key=lambda item: (item[1], item[0]))

    return {
        "current": latest_val,
        "current_date": latest_date,
        "window_start": filtered[0][0],
        "n": len(filtered),
        "mean": m,
        "std": sd,
        "z": z,
        "pct": pct,
        "p10": quantile(vals, 0.10),
        "p50": quantile(vals, 0.50),
        "p90": quantile(vals, 0.90),
        "min": {"date": min_date, "value": min_val},
        "max": {"date": max_date, "value": max_val},
    }


def yoy(series_monthly: Sequence[tuple[str, float]]) -> Series:
    """Compute (value(m) / value(m-12 same month) - 1) * 100 when exact prior-year month exists."""
    by_date: dict[str, float] = {d: float(v) for d, v in series_monthly}
    out: Series = []
    for d, v in series_monthly:
        prev_year = int(d[:4]) - 1
        prev_date = f"{prev_year:04d}{d[4:]}"
        prev_val = by_date.get(prev_date)
        if prev_val is not None and prev_val != 0.0:
            out.append((d, (float(v) / prev_val - 1.0) * 100.0))
    return out


def change_over(series: Sequence[tuple[str, float]], n_obs: int) -> float | None:
    """Return last value minus value n_obs observations earlier, or None if insufficient data."""
    if n_obs < 0 or len(series) <= n_obs:
        return None
    return float(series[-1][1]) - float(series[-1 - n_obs][1])


def topk_extremes(
    series: Sequence[tuple[str, float]],
    k: int = 6,
    sep_days: int = 365,
    kind: str = "peak",
) -> Series:
    """Greedy top-k peaks or troughs separated by at least sep_days calendar days."""
    if kind not in ("peak", "trough"):
        raise ValueError(f"kind must be 'peak' or 'trough', got {kind!r}")
    if k <= 0 or not series:
        return []

    parsed = [(d, float(v), _parse_date(d)) for d, v in series]
    if kind == "peak":
        ordered = sorted(parsed, key=lambda item: (-item[1], item[0]))
    else:
        ordered = sorted(parsed, key=lambda item: (item[1], item[0]))

    accepted: list[tuple[str, float, date]] = []
    for d, v, dt in ordered:
        if all(abs((dt - adt).days) >= sep_days for _, _, adt in accepted):
            accepted.append((d, v, dt))
            if len(accepted) >= k:
                break
    return [(d, v) for d, v, _ in accepted]


def loglinear_trend(series: Sequence[tuple[str, float]]) -> dict:
    """OLS fit of ln(v) on t_years = (date - first_date).days / 365.25.

    Returns {"t0": first_date, "a": intercept, "b": slope, "resid_sd": pstdev(residuals)}.
    """
    if len(series) < 2:
        raise ValueError("loglinear_trend requires at least 2 points")

    t0_str = series[0][0]
    t0 = _parse_date(t0_str)
    ts: list[float] = []
    ys: list[float] = []
    for d, v in series:
        fv = float(v)
        if fv <= 0.0:
            raise ValueError(f"loglinear_trend requires strictly positive values; got {fv} on {d}")
        ts.append((_parse_date(d) - t0).days / 365.25)
        ys.append(math.log(fv))

    t_bar = statistics.fmean(ts)
    y_bar = statistics.fmean(ys)
    sxx = sum((t - t_bar) ** 2 for t in ts)
    if sxx == 0.0:
        raise ValueError("loglinear_trend requires distinct dates")
    sxy = sum((t - t_bar) * (y - y_bar) for t, y in zip(ts, ys))
    b = sxy / sxx
    a = y_bar - b * t_bar
    residuals = [y - (a + b * t) for t, y in zip(ts, ys)]
    resid_sd = statistics.pstdev(residuals)
    return {
        "t0": t0_str,
        "a": float(a),
        "b": float(b),
        "resid_sd": float(resid_sd),
    }


def eval_loglinear_trend(trend: dict, d: str) -> float:
    """Evaluate fitted log-linear value exp(a + b * t_years(d))."""
    t0 = _parse_date(trend["t0"])
    t_years = (_parse_date(d) - t0).days / 365.25
    return math.exp(trend["a"] + trend["b"] * t_years)


def trend_dev_sigma(trend: dict, d: str, v: float) -> float:
    """Return (ln(v) - (a + b * t_years(d))) / resid_sd."""
    if v <= 0.0:
        raise ValueError(f"trend_dev_sigma requires v > 0, got {v}")
    resid_sd = trend["resid_sd"]
    if resid_sd == 0.0:
        return 0.0
    t0 = _parse_date(trend["t0"])
    t_years = (_parse_date(d) - t0).days / 365.25
    return (math.log(v) - (trend["a"] + trend["b"] * t_years)) / resid_sd


def resample_last(series: Iterable[tuple[str, float]], freq: str = "W") -> Series:
    """Take the last observation per ISO week ('W') or calendar month ('M').

    Preserves the observation's own ISO date string. Assumes input is sorted ascending by date.
    """
    if freq not in ("W", "M"):
        raise ValueError(f"freq must be 'W' or 'M', got {freq!r}")

    out: Series = []
    cur_key: object = None
    cur_item: tuple[str, float] | None = None
    for d, v in series:
        if freq == "W":
            iso = _parse_date(d).isocalendar()
            key: object = (iso[0], iso[1])
        else:
            key = d[:7]
        if cur_key is not None and key != cur_key and cur_item is not None:
            out.append(cur_item)
        cur_key = key
        cur_item = (d, float(v))
    if cur_item is not None:
        out.append(cur_item)
    return out
