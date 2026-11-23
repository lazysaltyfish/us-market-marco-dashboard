"""Yahoo Finance v8 chart JSON downloader and parser (^W5000 and ^GSPC)."""

from __future__ import annotations

import json
import math
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tracker import db
from tracker.config import YAHOO_CHART_URL
from tracker.fetchers import http_client, raw_store

GSPC_MIN_DATE = "1985-01-01"

YAHOO_FEEDS: tuple[tuple[str, str, str, str | None], ...] = (
    ("W5000", "%5EW5000", "YAHOO.W5000", None),
    ("GSPC", "%5EGSPC", "YAHOO.GSPC", GSPC_MIN_DATE),
)


def _ny_tz():
    try:
        return ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-5))


def _parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_chart_json(
    obj: dict[str, Any],
    *,
    now_utc: datetime | None = None,
    min_date: str | None = None,
) -> list[tuple[str, float]]:
    """Parse Yahoo Finance v8 chart JSON into sorted (YYYY-MM-DD, close) tuples.

    Uses meta.gmtoffset for date conversion, skips null closes, deduplicates by date
    keeping the last bar, and drops today's intraday partial bar if NY time < 16:30.
    """
    chart = obj.get("chart")
    if not isinstance(chart, dict):
        raise ValueError("Invalid Yahoo JSON: missing 'chart' object")
    results = chart.get("result")
    if not isinstance(results, list) or not results:
        raise ValueError(f"Invalid Yahoo JSON: empty chart.result (error={chart.get('error')!r})")

    r = results[0]
    meta = r.get("meta")
    if not isinstance(meta, dict):
        raise ValueError("Invalid Yahoo JSON: missing meta")
    gmtoffset = int(meta.get("gmtoffset", 0))

    timestamps = r.get("timestamp")
    indicators = r.get("indicators", {})
    quotes = indicators.get("quote")
    if not isinstance(timestamps, list) or not isinstance(quotes, list) or not quotes:
        raise ValueError("Invalid Yahoo JSON: missing timestamp or quote arrays")
    closes = quotes[0].get("close")
    if not isinstance(closes, list):
        raise ValueError("Invalid Yahoo JSON: missing close array")

    by_date: dict[str, float] = {}
    for ts, close in zip(timestamps, closes):
        if ts is None or close is None:
            continue
        val = float(close)
        if not math.isfinite(val):
            continue
        obs_date = datetime.fromtimestamp(int(ts) + gmtoffset, tz=timezone.utc).date().isoformat()
        if min_date is not None and obs_date < min_date:
            continue
        by_date[obs_date] = val

    rows = sorted(by_date.items(), key=lambda x: x[0])

    # Drop intraday partial bar if last bar date == today in America/New_York and NY time < 16:30
    ref_utc = now_utc or datetime.now(timezone.utc)
    ny_now = ref_utc.astimezone(_ny_tz())
    ny_today = ny_now.date().isoformat()
    if rows and rows[-1][0] == ny_today and (ny_now.hour, ny_now.minute) < (16, 30):
        rows.pop()

    return rows


def fetch_yahoo(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    from_raw: bool = False,
    raw_dir: Path | None = None,
) -> dict[str, Any]:
    """Fetch and upsert YAHOO.W5000 and YAHOO.GSPC daily close series."""
    attempt_at = db.utc_now()
    db.update_source_status(conn, "yahoo", attempt_at=attempt_at)

    total_rows = 0
    last_file_id: int | None = None
    last_url: str | None = None
    last_sha: str | None = None
    max_fetched_at: str | None = None
    errors: list[str] = []

    period2 = int(time.time()) + 86400

    for key, encoded_symbol, series_id, min_date in YAHOO_FEEDS:
        url = YAHOO_CHART_URL.format(symbol=encoded_symbol, period2=period2)
        try:
            if from_raw:
                body, meta = raw_store.load_latest("yahoo", key, "json", raw_dir=raw_dir)
                item_fetched_at = meta.get("fetched_at")
                file_id = db.record_raw_file(
                    conn,
                    run_id=run_id,
                    source_id="yahoo",
                    url=meta.get("url") or url,
                    rel_path=meta["rel_path"],
                    sha256=meta["sha256"],
                    nbytes=int(meta["bytes"]),
                    http_status=meta.get("http_status"),
                    etag=meta.get("etag"),
                    last_modified=meta.get("last_modified"),
                    fetched_at=item_fetched_at,
                )
                now_utc = _parse_iso_utc(item_fetched_at)
                last_url = meta.get("url") or url
                last_sha = meta["sha256"]
            else:
                resp = http_client.get(url, source_id="yahoo", expect="json")
                assert isinstance(resp, http_client.FetchResponse)
                item_fetched_at = db.utc_now()
                rel_path, digest, nbytes = raw_store.save(
                    "yahoo",
                    key,
                    resp.content,
                    "json",
                    url=resp.url,
                    http_status=resp.status_code,
                    etag=resp.etag,
                    last_modified=resp.last_modified,
                    fetched_at=item_fetched_at,
                    raw_dir=raw_dir,
                )
                file_id = db.record_raw_file(
                    conn,
                    run_id=run_id,
                    source_id="yahoo",
                    url=resp.url,
                    rel_path=rel_path,
                    sha256=digest,
                    nbytes=nbytes,
                    http_status=resp.status_code,
                    etag=resp.etag,
                    last_modified=resp.last_modified,
                    fetched_at=item_fetched_at,
                )
                body = resp.content
                now_utc = _parse_iso_utc(item_fetched_at)
                last_url = resp.url
                last_sha = digest

            if item_fetched_at and (max_fetched_at is None or item_fetched_at > max_fetched_at):
                max_fetched_at = item_fetched_at

            obj = json.loads(body.decode("utf-8"))
            rows = parse_chart_json(obj, now_utc=now_utc, min_date=min_date)
            db.upsert_observations(
                conn,
                series_id,
                rows,
                origin="live",
                file_id=file_id,
                run_id=run_id,
            )
            total_rows += len(rows)
            last_file_id = file_id
        except Exception as exc:
            errors.append(f"{key}: {exc}")

    if errors:
        err_msg = "; ".join(errors)
        db.update_source_status(conn, "yahoo", error=err_msg, url=last_url, sha256=last_sha)
        return {"status": "failed", "rows": total_rows, "error": err_msg, "file_id": last_file_id}

    db.update_source_status(
        conn,
        "yahoo",
        success_at=max_fetched_at or db.utc_now(),
        clear_error=True,
        url=last_url,
        sha256=last_sha,
    )
    return {"status": "ok", "rows": total_rows, "error": None, "file_id": last_file_id}
