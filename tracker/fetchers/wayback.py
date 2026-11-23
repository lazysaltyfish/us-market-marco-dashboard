"""One-shot Wayback archived FRED CSV fetcher for full HY OAS history (1996-2025)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from tracker import db
from tracker.config import WAYBACK_HY_OAS_URL
from tracker.fetchers import http_client, raw_store
from tracker.fetchers.fred_csv import parse_fred_csv

ARCHIVE_SERIES_ID = "ARCHIVE.BAMLH0A0HYM2"
EXPECTED_FIRST_DATE = "1996-12-31"
MIN_LAST_DATE = "2025-11-03"
MIN_ROWS = 7500


def parse_archived_hy_oas(data: bytes | str) -> list[tuple[str, float]]:
    """Gunzip (if needed), parse archived FRED HY OAS CSV, and verify completeness invariants."""
    rows = parse_fred_csv(data, expected_id="BAMLH0A0HYM2")
    if len(rows) < MIN_ROWS:
        raise ValueError(f"Archived HY OAS too short: {len(rows)} rows (expected >= {MIN_ROWS})")
    if rows[0][0] != EXPECTED_FIRST_DATE:
        raise ValueError(
            f"Archived HY OAS first date mismatch: got {rows[0][0]!r}, expected {EXPECTED_FIRST_DATE!r}"
        )
    if rows[-1][0] < MIN_LAST_DATE:
        raise ValueError(
            f"Archived HY OAS last date too early: got {rows[-1][0]!r}, expected >= {MIN_LAST_DATE!r}"
        )
    return rows


def fetch_archived_hy_oas(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    from_raw: bool = False,
    raw_dir: Path | None = None,
) -> dict[str, Any]:
    """Fetch archived FRED BAMLH0A0HYM2 CSV from Internet Archive and upsert with origin='archive'."""
    attempt_at = db.utc_now()
    db.update_source_status(conn, "wayback", attempt_at=attempt_at)

    try:
        if from_raw:
            body, meta = raw_store.load_latest("wayback", "BAMLH0A0HYM2", "csv", raw_dir=raw_dir)
            fetched_at = meta.get("fetched_at")
            file_id = db.record_raw_file(
                conn,
                run_id=run_id,
                source_id="wayback",
                url=meta.get("url") or WAYBACK_HY_OAS_URL,
                rel_path=meta["rel_path"],
                sha256=meta["sha256"],
                nbytes=int(meta["bytes"]),
                http_status=meta.get("http_status"),
                etag=meta.get("etag"),
                last_modified=meta.get("last_modified"),
                fetched_at=fetched_at,
            )
            url_used = meta.get("url") or WAYBACK_HY_OAS_URL
            digest = meta["sha256"]
        else:
            resp = http_client.get(WAYBACK_HY_OAS_URL, source_id="wayback", expect="csv")
            assert isinstance(resp, http_client.FetchResponse)
            # Store decompressed CSV bytes so raw snapshot is directly inspectable as CSV
            body = http_client.maybe_gunzip(resp.content)
            fetched_at = db.utc_now()
            rel_path, digest, nbytes = raw_store.save(
                "wayback",
                "BAMLH0A0HYM2",
                body,
                "csv",
                url=resp.url,
                http_status=resp.status_code,
                etag=resp.etag,
                last_modified=resp.last_modified,
                fetched_at=fetched_at,
                raw_dir=raw_dir,
            )
            file_id = db.record_raw_file(
                conn,
                run_id=run_id,
                source_id="wayback",
                url=resp.url,
                rel_path=rel_path,
                sha256=digest,
                nbytes=nbytes,
                http_status=resp.status_code,
                etag=resp.etag,
                last_modified=resp.last_modified,
                fetched_at=fetched_at,
            )
            url_used = resp.url

        rows = parse_archived_hy_oas(body)
        db.upsert_observations(
            conn,
            ARCHIVE_SERIES_ID,
            rows,
            origin="archive",
            file_id=file_id,
            run_id=run_id,
        )
        db.update_source_status(
            conn,
            "wayback",
            success_at=fetched_at or db.utc_now(),
            clear_error=True,
            url=url_used,
            sha256=digest,
        )
        return {
            "status": "ok",
            "rows": len(rows),
            "error": None,
            "file_id": file_id,
        }
    except Exception as exc:
        db.update_source_status(conn, "wayback", error=str(exc))
        return {
            "status": "failed",
            "rows": 0,
            "error": str(exc),
            "file_id": None,
        }
