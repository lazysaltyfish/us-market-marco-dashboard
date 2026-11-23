"""FRED CSV downloader and parser (no API key required)."""

from __future__ import annotations

import csv
import io
import math
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from tracker import db
from tracker.config import FRED_CSV_URL, FRED_SERIES_IDS
from tracker.fetchers import http_client, raw_store

USREC_MIN_DATE = "1985-01-01"


def parse_fred_csv(
    data: str | bytes,
    *,
    expected_id: str | None = None,
    min_date: str | None = None,
) -> list[tuple[str, float]]:
    """Parse a FRED fredgraph.csv payload into sorted (YYYY-MM-DD, float) tuples.

    Accepts headers 'observation_date,<ID>' or legacy 'DATE,<ID>'.
    Skips blank and '.' missing values.
    """
    if isinstance(data, bytes):
        text = http_client.maybe_gunzip(data).decode("utf-8-sig")
    else:
        text = data.lstrip("\ufeff")

    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ValueError("Empty FRED CSV") from exc

    if len(header) < 2:
        raise ValueError(f"Malformed FRED CSV header: {header!r}")

    date_col = header[0].strip()
    val_col = header[1].strip()
    if date_col not in ("observation_date", "DATE"):
        raise ValueError(f"Unexpected FRED CSV date column: {date_col!r}")
    if not val_col:
        raise ValueError(f"Missing FRED CSV series column in header: {header!r}")
    if expected_id is not None and val_col != expected_id:
        raise ValueError(f"FRED CSV series mismatch: expected {expected_id!r}, got {val_col!r}")

    by_date: dict[str, float] = {}
    for line_no, row in enumerate(reader, start=2):
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) < 2:
            raise ValueError(f"Malformed FRED CSV row at line {line_no}: {row!r}")
        raw_date = row[0].strip()
        raw_val = row[1].strip()
        if raw_val in ("", "."):
            continue
        try:
            dt = datetime.strptime(raw_date, "%Y-%m-%d").date().isoformat()
        except ValueError as exc:
            raise ValueError(f"Invalid ISO date in FRED CSV line {line_no}: {raw_date!r}") from exc
        if min_date is not None and dt < min_date:
            continue
        try:
            val = float(raw_val)
        except ValueError as exc:
            raise ValueError(f"Invalid float in FRED CSV line {line_no}: {raw_val!r}") from exc
        if not math.isfinite(val):
            raise ValueError(f"Non-finite float in FRED CSV line {line_no}: {raw_val!r}")
        by_date[dt] = val

    return sorted(by_date.items(), key=lambda x: x[0])


def fetch_fred(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    from_raw: bool = False,
    raw_dir: Path | None = None,
    sleep_s: float = 0.5,
    series_ids: Iterable[str] = FRED_SERIES_IDS,
) -> dict[str, Any]:
    """Fetch and upsert all configured FRED CSV series sequentially."""
    attempt_at = db.utc_now()
    db.update_source_status(conn, "fred", attempt_at=attempt_at)

    total_rows = 0
    last_file_id: int | None = None
    last_url: str | None = None
    last_sha: str | None = None
    max_fetched_at: str | None = None
    errors: list[str] = []
    per_series: dict[str, dict[str, Any]] = {}

    series_list = list(series_ids)
    for idx, fred_id in enumerate(series_list):
        if not from_raw and idx > 0 and sleep_s > 0:
            time.sleep(sleep_s)

        canonical_id = f"FRED.{fred_id}"
        url = FRED_CSV_URL.format(series=fred_id)
        min_date = USREC_MIN_DATE if fred_id == "USREC" else None

        try:
            if from_raw:
                body, meta = raw_store.load_latest("fred", fred_id, "csv", raw_dir=raw_dir)
                item_fetched_at = meta.get("fetched_at")
                file_id = db.record_raw_file(
                    conn,
                    run_id=run_id,
                    source_id="fred",
                    url=meta.get("url") or url,
                    rel_path=meta["rel_path"],
                    sha256=meta["sha256"],
                    nbytes=int(meta["bytes"]),
                    http_status=meta.get("http_status"),
                    etag=meta.get("etag"),
                    last_modified=meta.get("last_modified"),
                    fetched_at=item_fetched_at,
                )
                last_url = meta.get("url") or url
                last_sha = meta["sha256"]
            else:
                resp = http_client.get(url, source_id="fred", expect="csv")
                assert isinstance(resp, http_client.FetchResponse)
                item_fetched_at = db.utc_now()
                rel_path, digest, nbytes = raw_store.save(
                    "fred",
                    fred_id,
                    resp.content,
                    "csv",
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
                    source_id="fred",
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
                last_url = resp.url
                last_sha = digest

            if item_fetched_at and (max_fetched_at is None or item_fetched_at > max_fetched_at):
                max_fetched_at = item_fetched_at

            rows = parse_fred_csv(body, expected_id=fred_id, min_date=min_date)
            stats = db.upsert_observations(
                conn,
                canonical_id,
                rows,
                origin="live",
                file_id=file_id,
                run_id=run_id,
            )
            total_rows += len(rows)
            last_file_id = file_id
            per_series[canonical_id] = {
                "rows": len(rows),
                "inserted": stats["inserted"],
                "updated": stats["updated"],
            }
        except Exception as exc:
            errors.append(f"{fred_id}: {exc}")
            per_series[canonical_id] = {"error": str(exc)}

    if errors:
        err_msg = "; ".join(errors)
        db.update_source_status(conn, "fred", error=err_msg, url=last_url, sha256=last_sha)
        return {
            "status": "failed",
            "rows": total_rows,
            "error": err_msg,
            "file_id": last_file_id,
            "details": per_series,
        }

    db.update_source_status(
        conn,
        "fred",
        success_at=max_fetched_at or db.utc_now(),
        clear_error=True,
        url=last_url,
        sha256=last_sha,
    )
    return {
        "status": "ok",
        "rows": total_rows,
        "error": None,
        "file_id": last_file_id,
        "details": per_series,
    }
