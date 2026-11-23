"""Step/as-of time alignment helpers. Never interpolates."""

from __future__ import annotations

import bisect
import calendar
from datetime import date
from typing import Callable, Sequence


def quarter_start(d: str) -> str:
    """Map an ISO date to the 1st day of its calendar quarter, e.g. '2026-11-20' -> '2026-10-01'."""
    year = int(d[:4])
    month = int(d[5:7])
    q_month = ((month - 1) // 3) * 3 + 1
    return f"{year:04d}-{q_month:02d}-01"


def add_months(d: str, months: int) -> str:
    """Add calendar months to ISO date d, clamping day to the target month's last day."""
    year = int(d[:4])
    month = int(d[5:7])
    day = int(d[8:10])
    total = (year * 12 + (month - 1)) + months
    new_year, new_month0 = divmod(total, 12)
    new_month = new_month0 + 1
    max_day = calendar.monthrange(new_year, new_month)[1]
    return f"{new_year:04d}-{new_month:02d}-{min(day, max_day):02d}"


def month_end(d: str) -> str:
    """Return the last calendar day of the month containing ISO date d."""
    year = int(d[:4])
    month = int(d[5:7])
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-{last_day:02d}"


def step_quarterly(q_series: Sequence[tuple[str, float]]) -> Callable[[str], float | None]:
    """Return a lookup function giving the value of the quarter containing d.

    If that quarter is not yet published, returns the latest published quarter.
    Returns None for dates before the first published quarter.
    """
    if not q_series:
        return lambda _d: None
    q_dates = [quarter_start(dt) for dt, _ in q_series]
    vals = [float(v) for _, v in q_series]
    first_q = q_dates[0]

    def lookup(d: str) -> float | None:
        q = quarter_start(d)
        if q < first_q:
            return None
        idx = bisect.bisect_right(q_dates, q) - 1
        if idx < 0:
            return None
        return vals[idx]

    return lookup


def asof(series: Sequence[tuple[str, float]]) -> Callable[[str], float | None]:
    """Return a lookup function giving the last observation with date <= d, or None."""
    if not series:
        return lambda _d: None
    dates = [dt for dt, _ in series]
    vals = [float(v) for _, v in series]

    def lookup(d: str) -> float | None:
        idx = bisect.bisect_right(dates, d) - 1
        if idx < 0:
            return None
        return vals[idx]

    return lookup


def asof_limited(
    series: Sequence[tuple[str, float]],
    max_days: int,
) -> Callable[[str], float | None]:
    """Like asof, but returns None if the gap exceeds max_days calendar days."""
    if not series:
        return lambda _d: None
    dates = [dt for dt, _ in series]
    parsed = [date.fromisoformat(dt) for dt in dates]
    vals = [float(v) for _, v in series]

    def lookup(d: str) -> float | None:
        idx = bisect.bisect_right(dates, d) - 1
        if idx < 0:
            return None
        gap = (date.fromisoformat(d) - parsed[idx]).days
        if gap > max_days:
            return None
        return vals[idx]

    return lookup
