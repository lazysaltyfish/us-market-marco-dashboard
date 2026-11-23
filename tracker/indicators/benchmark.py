"""S&P 500 benchmark series, forward return helpers, and NBER recession bands (§2.5.3, §3.4)."""

from __future__ import annotations

import bisect
import json
import sqlite3
from typing import Sequence

from tracker import db
from tracker.indicators.alignment import add_months, month_end
from tracker.indicators.base import build_source_info, utc_now_iso
from tracker.indicators.math_stats import resample_last

SPX_START = "1989-01-01"
SPX_PUBLIC_URL = "https://finance.yahoo.com/quote/%5EGSPC/history"


class BenchmarkHelper:
    """Fast as-of close and forward return lookup on S&P 500 daily closes."""

    def __init__(self, spx_series: Sequence[tuple[str, float]]) -> None:
        self._dates = [d for d, _ in spx_series]
        self._closes = [float(v) for _, v in spx_series]
        self._last_date = self._dates[-1] if self._dates else ""

    @property
    def dates(self) -> list[str]:
        return self._dates

    @property
    def closes(self) -> list[float]:
        return self._closes

    @property
    def last_date(self) -> str:
        return self._last_date

    def spx_close_asof(self, d: str) -> float | None:
        """Close on the last trading day <= d, or None if before series start."""
        if not self._dates:
            return None
        idx = bisect.bisect_right(self._dates, d) - 1
        if idx < 0:
            return None
        return self._closes[idx]

    def spx_fwd_return(self, d: str, months: int) -> float | None:
        """Forward return in % (rounded to 1 decimal) over calendar months.

        Start = close on last trading day <= d.
        Target = d + months calendar months (day clamped to month end).
        End = close on first trading day >= target.
        Returns None if start missing or target > last SPX date.
        """
        start_close = self.spx_close_asof(d)
        if start_close is None or start_close <= 0.0:
            return None
        target = add_months(d, months)
        if target > self._last_date:
            return None
        end_idx = bisect.bisect_left(self._dates, target)
        if end_idx >= len(self._dates):
            return None
        end_close = self._closes[end_idx]
        ret = (end_close / start_close - 1.0) * 100.0
        val = round(ret, 1)
        return 0.0 if val == 0.0 else val

    def spx_fwd_map(
        self,
        d: str | None,
        horizons: Sequence[int] = (3, 6, 12, 24),
    ) -> dict[str, float | None]:
        """Return {'3m': ..., '6m': ..., ...} for the given month horizons."""
        if d is None:
            return {f"{m}m": None for m in horizons}
        return {f"{m}m": self.spx_fwd_return(d, m) for m in horizons}


def recession_bands(usrec: Sequence[tuple[str, float]]) -> list[dict[str, str]]:
    """Convert FRED.USREC monthly 0/1 series into [{'start': ..., 'end': ...}] bands.

    Each contiguous run of 1s becomes [first_month_date, last_day_of_last_month].
    """
    bands: list[dict[str, str]] = []
    run_start: str | None = None
    run_last: str | None = None
    for d, v in usrec:
        if float(v) >= 0.5:
            if run_start is None:
                run_start = d
            run_last = d
        else:
            if run_start is not None and run_last is not None:
                bands.append({"start": run_start, "end": month_end(run_last)})
                run_start = None
                run_last = None
    if run_start is not None and run_last is not None:
        bands.append({"start": run_start, "end": month_end(run_last)})
    return bands


def load_benchmark_helper(
    conn: sqlite3.Connection,
    *,
    as_of: str | None = None,
) -> BenchmarkHelper:
    """Read YAHOO.GSPC from SQLite and return a BenchmarkHelper."""
    spx = db.read_series(conn, "YAHOO.GSPC", start=SPX_START, end=as_of)
    return BenchmarkHelper(spx)


def compute_benchmark(
    conn: sqlite3.Connection,
    *,
    as_of: str | None = None,
) -> tuple[dict, BenchmarkHelper]:
    """Compute S&P 500 benchmark payload (§3.4), persist to benchmark_result, return (dict, helper)."""
    spx = db.read_series(conn, "YAHOO.GSPC", start=SPX_START, end=as_of)
    if not spx:
        raise ValueError("YAHOO.GSPC has no observations on or after 1989-01-01")

    helper = BenchmarkHelper(spx)

    d_dates: list[str] = []
    d_close: list[float] = []
    d_dd: list[float] = []
    running_max = -1.0
    ath_date = spx[0][0]
    ath_close = float(spx[0][1])

    for dt, close in spx:
        c = float(close)
        if c > running_max:
            running_max = c
        if c > ath_close:
            ath_close = c
            ath_date = dt
        dd = round((c / running_max - 1.0) * 100.0, 1) if running_max > 0 else 0.0
        if dd == 0.0:
            dd = 0.0
        d_dates.append(dt)
        d_close.append(c)
        d_dd.append(dd)

    weekly = resample_last(spx, "W")
    monthly = resample_last(spx, "M")

    src_info = build_source_info(
        conn,
        "YAHOO.GSPC",
        url=SPX_PUBLIC_URL,
        as_of=as_of,
    )

    payload = {
        "schema_version": 1,
        "id": "spx",
        "title_zh": "标普500指数",
        "source": {
            "series_id": "YAHOO.GSPC",
            "url": SPX_PUBLIC_URL,
            "fetched_at": src_info["fetched_at"],
        },
        "as_of": d_dates[-1],
        "d": {
            "dates": d_dates,
            "close": d_close,
            "drawdown_pct": d_dd,
        },
        "w": {
            "dates": [dt for dt, _ in weekly],
            "close": [v for _, v in weekly],
        },
        "m": {
            "dates": [f"{dt[:7]}-01" for dt, _ in monthly],
            "close": [v for _, v in monthly],
        },
        "ath": {
            "date": ath_date,
            "close": ath_close,
        },
    }

    now_iso = utc_now_iso()
    conn.execute(
        """
        INSERT INTO benchmark_result (id, computed_at, result_json)
        VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            computed_at = excluded.computed_at,
            result_json = excluded.result_json
        """,
        (now_iso, json.dumps(payload, ensure_ascii=False, allow_nan=False)),
    )
    conn.commit()
    return payload, helper
