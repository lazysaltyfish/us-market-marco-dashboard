"""CBOE VIX and VIX3M historical CSV downloader and parser."""

from __future__ import annotations

import csv
import io
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from tracker import db
from tracker.config import CBOE_VIX3M_URL, CBOE_VIX_URL
from tracker.fetchers import http_client, raw_store

EXPECTED_HEADER = ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]

CBOE_FEEDS: tuple[tuple[str, str, str], ...] = (
    ("VIX", "CBOE.VIX", CBOE_VIX_URL),
    ("VIX3M", "CBOE.VIX3M", CBOE_VIX3M_URL),
)


def parse_cboe_csv(data: str | bytes) -> list[tuple[str, float]]:
    """Parse CBOE daily prices CSV (DATE,OPEN,HIGH,LOW,CLOSE; MM/DD/YYYY) taking CLOSE."""
    if isinstance(data, bytes):
        text = http_client.maybe_gunzip(data).decode("utf-8-sig")
    else:
        text = data.lstrip("\ufeff")

    reader = csv.reader(io.StringIO(text))
    try:
        header = [c.strip() for c in next(reader)]
    except StopIteration as exc:
        raise ValueError("Empty CBOE CSV") from exc

    if header != EXPECTED_HEADER:
        raise ValueError(f"Unexpected CBOE CSV header: {header!r} (expected {EXPECTED_HEADER!r})")

    by_date: dict[str, float] = {}
    for line_no, row in enumerate(reader, start=2):
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) < 5:
            raise ValueError(f"Malformed CBOE CSV row at line {line_no}: {row!r}")
        raw_date = row[0].strip()
        raw_close = row[4].strip()
        if raw_close in ("", "."):
            continue
        try:
            dt = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        except ValueError as exc:
            raise ValueError(f"Invalid CBOE date at line {line_no}: {raw_date!r}") from exc
        try:
            val = float(raw_close)
        except ValueError as exc:
            raise ValueError(f"Invalid CBOE close at line {line_no}: {raw_close!r}") from exc
        if not math.isfinite(val):
            raise ValueError(f"Non-finite CBOE close at line {line_no}: {raw_close!r}")
        by_date[dt] = val

    return sorted(by_date.items(), key=lambda x: x[0])


def fetch_cboe(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    from_raw: bool = False,
    raw_dir: Path | None = None,
) -> dict[str, Any]:
    """Fetch and upsert CBOE.VIX and CBOE.VIX3M daily close series."""
    attempt_at = db.utc_now()
    db.update_source_status(conn, "cboe", attempt_at=attempt_at)

    total_rows = 0
    last_file_id: int | None = None
    last_url: str | None = None
    last_sha: str | None = None
    max_fetched_at: str | None = None
    errors: list[str] = []

    for key, series_id, url in CBOE_FEEDS:
        try:
            if from_raw:
                body, meta = raw_store.load_latest("cboe", key, "csv", raw_dir=raw_dir)
                item_fetched_at = meta.get("fetched_at")
                file_id = db.record_raw_file(
                    conn,
                    run_id=run_id,
                    source_id="cboe",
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
                resp = http_client.get(url, source_id="cboe", expect="csv")
                assert isinstance(resp, http_client.FetchResponse)
                item_fetched_at = db.utc_now()
                rel_path, digest, nbytes = raw_store.save(
                    "cboe",
                    key,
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
                    source_id="cboe",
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

            rows = parse_cboe_csv(body)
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
        db.update_source_status(conn, "cboe", error=err_msg, url=last_url, sha256=last_sha)
        return {"status": "failed", "rows": total_rows, "error": err_msg, "file_id": last_file_id}

    db.update_source_status(
        conn,
        "cboe",
        success_at=max_fetched_at or db.utc_now(),
        clear_error=True,
        url=last_url,
        sha256=last_sha,
    )
    return {"status": "ok", "rows": total_rows, "error": None, "file_id": last_file_id}
