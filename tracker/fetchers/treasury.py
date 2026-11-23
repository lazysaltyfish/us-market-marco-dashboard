"""Optional US Treasury daily yield curve CSV cross-check (not in default fetch)."""

from __future__ import annotations

import csv
import io
import math
from datetime import datetime
from typing import Any

from tracker.config import TREASURY_YIELD_CURVE_URL
from tracker.fetchers import http_client


def parse_treasury_csv(data: str | bytes) -> dict[str, list[tuple[str, float]]]:
    """Parse Treasury daily yield curve CSV into DGS10, DGS2, DGS3MO, T10Y2Y, T10Y3M."""
    if isinstance(data, bytes):
        text = http_client.maybe_gunzip(data).decode("utf-8-sig")
    else:
        text = data.lstrip("\ufeff")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "Date" not in reader.fieldnames:
        raise ValueError(f"Unexpected Treasury CSV header: {reader.fieldnames!r}")

    out: dict[str, dict[str, float]] = {
        "DGS10": {},
        "DGS2": {},
        "DGS3MO": {},
        "T10Y2Y": {},
        "T10Y3M": {},
    }

    for row in reader:
        raw_date = (row.get("Date") or "").strip()
        if not raw_date:
            continue
        obs_date = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()

        def _get(col: str) -> float | None:
            raw = (row.get(col) or "").strip()
            if not raw:
                return None
            val = float(raw)
            return val if math.isfinite(val) else None

        y10 = _get("10 Yr")
        y2 = _get("2 Yr")
        y3m = _get("3 Mo")
        if y10 is not None:
            out["DGS10"][obs_date] = y10
        if y2 is not None:
            out["DGS2"][obs_date] = y2
        if y3m is not None:
            out["DGS3MO"][obs_date] = y3m
        if y10 is not None and y2 is not None:
            out["T10Y2Y"][obs_date] = round(y10 - y2, 6)
        if y10 is not None and y3m is not None:
            out["T10Y3M"][obs_date] = round(y10 - y3m, 6)

    return {k: sorted(v.items(), key=lambda x: x[0]) for k, v in out.items()}


def fetch_treasury_year(year: int) -> dict[str, Any]:
    """Fetch one calendar year of Treasury daily yield curve CSV for cross-checking."""
    url = TREASURY_YIELD_CURVE_URL.format(year=year)
    resp = http_client.get(url, source_id="treasury", expect="csv")
    assert isinstance(resp, http_client.FetchResponse)
    parsed = parse_treasury_csv(resp.content)
    return {"url": resp.url, "year": year, "series": parsed}
