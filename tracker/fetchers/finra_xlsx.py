"""FINRA margin statistics scraper and .xlsx parser."""

from __future__ import annotations

import io
import math
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import openpyxl

from tracker import db
from tracker.config import FINRA_FALLBACK_XLSX_URL, FINRA_LANDING_URL
from tracker.fetchers import http_client, raw_store

XLSX_HREF_RE = re.compile(r'href="([^"]*margin-statistics\.xlsx)"')
YM_RE = re.compile(r"^(\d{4})-(\d{2})$")


def find_xlsx_url(page_html: str, *, fallback: bool = True) -> str:
    """Extract margin-statistics.xlsx URL from FINRA landing page HTML."""
    match = XLSX_HREF_RE.search(page_html)
    if match:
        return urljoin(FINRA_LANDING_URL, match.group(1).strip())
    if fallback:
        return FINRA_FALLBACK_XLSX_URL
    raise ValueError("Could not find margin-statistics.xlsx href in FINRA HTML")


def _parse_year_month(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return f"{raw.year:04d}-{raw.month:02d}-01"
    if isinstance(raw, date):
        return f"{raw.year:04d}-{raw.month:02d}-01"
    s = str(raw).strip()
    if not s:
        return None
    m = YM_RE.match(s)
    if not m:
        return None
    year, month = int(m.group(1)), int(m.group(2))
    if not (1 <= month <= 12):
        raise ValueError(f"Invalid FINRA Year-Month: {s!r}")
    return f"{year:04d}-{month:02d}-01"


def _to_float(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    s = str(raw).strip().replace(",", "")
    if not s:
        return None
    val = float(s)
    return val if math.isfinite(val) else None


def parse_margin_xlsx(data: bytes) -> dict[str, list[tuple[str, float]]]:
    """Parse FINRA margin-statistics.xlsx first sheet into ascending FINRA.* series."""
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        row_iter = ws.iter_rows(values_only=True)
        try:
            header = next(row_iter)
        except StopIteration as exc:
            raise ValueError("Empty FINRA workbook") from exc

        col_a = str(header[0]).strip() if len(header) > 0 and header[0] is not None else ""
        col_b = str(header[1]).strip() if len(header) > 1 and header[1] is not None else ""
        if col_a != "Year-Month":
            raise ValueError(f"Unexpected FINRA col A header: {col_a!r} (expected 'Year-Month')")
        if not col_b.startswith("Debit Balances"):
            raise ValueError(
                f"Unexpected FINRA col B header: {col_b!r} (expected prefix 'Debit Balances')"
            )

        debit: dict[str, float] = {}
        free_cash: dict[str, float] = {}
        free_margin: dict[str, float] = {}

        for row in row_iter:
            if not row:
                continue
            obs_date = _parse_year_month(row[0] if len(row) > 0 else None)
            if obs_date is None:
                continue
            v_debit = _to_float(row[1] if len(row) > 1 else None)
            v_cash = _to_float(row[2] if len(row) > 2 else None)
            v_margin = _to_float(row[3] if len(row) > 3 else None)
            if v_debit is not None:
                debit[obs_date] = v_debit
            if v_cash is not None:
                free_cash[obs_date] = v_cash
            if v_margin is not None:
                free_margin[obs_date] = v_margin

        if not debit:
            raise ValueError("No margin debt rows parsed from FINRA workbook")

        return {
            "FINRA.DEBIT": sorted(debit.items(), key=lambda x: x[0]),
            "FINRA.FREE_CASH": sorted(free_cash.items(), key=lambda x: x[0]),
            "FINRA.FREE_MARGIN": sorted(free_margin.items(), key=lambda x: x[0]),
        }
    finally:
        wb.close()


def fetch_finra(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    from_raw: bool = False,
    raw_dir: Path | None = None,
) -> dict[str, Any]:
    """Scrape FINRA margin statistics page, download xlsx (conditional GET), and upsert FINRA.*."""
    attempt_at = db.utc_now()
    db.update_source_status(conn, "finra", attempt_at=attempt_at)

    try:
        if from_raw:
            body, meta = raw_store.load_latest("finra", "margin_statistics", "xlsx", raw_dir=raw_dir)
            fetched_at = meta.get("fetched_at")
            file_id = db.record_raw_file(
                conn,
                run_id=run_id,
                source_id="finra",
                url=meta.get("url") or FINRA_FALLBACK_XLSX_URL,
                rel_path=meta["rel_path"],
                sha256=meta["sha256"],
                nbytes=int(meta["bytes"]),
                http_status=meta.get("http_status"),
                etag=meta.get("etag"),
                last_modified=meta.get("last_modified"),
                fetched_at=fetched_at,
            )
            url_used = meta.get("url") or FINRA_FALLBACK_XLSX_URL
            digest = meta["sha256"]
            etag = meta.get("etag")
            last_modified = meta.get("last_modified")
        else:
            try:
                landing = http_client.get(FINRA_LANDING_URL, source_id="finra", expect="html")
                assert isinstance(landing, http_client.FetchResponse)
                xlsx_url = find_xlsx_url(landing.content.decode("utf-8", errors="replace"), fallback=True)
            except Exception:
                xlsx_url = FINRA_FALLBACK_XLSX_URL

            prev = db.get_source_status(conn, "finra") or {}
            has_existing = db.series_span(conn, "FINRA.DEBIT") is not None
            use_cond = has_existing and prev.get("last_url") == xlsx_url

            resp = http_client.get(
                xlsx_url,
                source_id="finra",
                expect="xlsx",
                etag=prev.get("etag") if use_cond else None,
                last_modified=prev.get("last_modified") if use_cond else None,
            )
            if isinstance(resp, http_client.NotModified):
                db.update_source_status(
                    conn,
                    "finra",
                    clear_error=True,
                    url=xlsx_url,
                    etag=resp.etag,
                    last_modified=resp.last_modified,
                )
                return {"status": "not_modified", "rows": 0, "error": None, "file_id": None}

            fetched_at = db.utc_now()
            rel_path, digest, nbytes = raw_store.save(
                "finra",
                "margin_statistics",
                resp.content,
                "xlsx",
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
                source_id="finra",
                url=resp.url,
                rel_path=rel_path,
                sha256=digest,
                nbytes=nbytes,
                http_status=resp.status_code,
                etag=resp.etag,
                last_modified=resp.last_modified,
                fetched_at=fetched_at,
            )
            body = resp.content
            url_used = resp.url
            etag = resp.etag
            last_modified = resp.last_modified

        series_map = parse_margin_xlsx(body)
        total_rows = 0
        for sid, rows in series_map.items():
            db.upsert_observations(
                conn,
                sid,
                rows,
                origin="live",
                file_id=file_id,
                run_id=run_id,
            )
            total_rows += len(rows)

        db.update_source_status(
            conn,
            "finra",
            success_at=fetched_at or db.utc_now(),
            clear_error=True,
            url=url_used,
            sha256=digest,
            etag=etag,
            last_modified=last_modified,
        )
        return {"status": "ok", "rows": total_rows, "error": None, "file_id": file_id}
    except Exception as exc:
        db.update_source_status(conn, "finra", error=str(exc))
        return {"status": "failed", "rows": 0, "error": str(exc), "file_id": None}
