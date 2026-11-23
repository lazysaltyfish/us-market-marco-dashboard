"""Robert Shiller ie_data.xls scraper and BIFF .xls parser."""

from __future__ import annotations

import html as html_lib
import math
import re
import sqlite3
from pathlib import Path
from typing import Any

import xlrd

from tracker import db
from tracker.config import SHILLER_LANDING_URL
from tracker.fetchers import http_client, raw_store

XLS_URL_RE = re.compile(r"""(?:https?:)?//img1\.wsimg\.com/[^"' <>]*?ie_data\.xls[^"' <>]*""")

SHILLER_COLUMNS: dict[str, int] = {
    "SHILLER.P": 1,
    "SHILLER.D": 2,
    "SHILLER.E": 3,
    "SHILLER.CPI": 4,
    "SHILLER.GS10": 6,
    "SHILLER.CAPE": 12,
    "SHILLER.ECY": 16,
    "SHILLER.RET10": 19,
}


def find_xls_url(page_html: str) -> str:
    """Extract the live img1.wsimg.com ie_data.xls download URL from shillerdata.com HTML."""
    match = XLS_URL_RE.search(page_html)
    if not match:
        raise ValueError("Could not locate ie_data.xls URL in shillerdata.com HTML")
    raw_url = html_lib.unescape(match.group(0))
    if raw_url.startswith("//"):
        return "https:" + raw_url
    return raw_url


def _as_float(cell: xlrd.sheet.Cell) -> float | None:
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        val = float(cell.value)
        return val if math.isfinite(val) else None
    if cell.ctype == xlrd.XL_CELL_TEXT:
        txt = cell.value.strip()
        if not txt or txt.upper() == "NA":
            return None
        try:
            val = float(txt)
            return val if math.isfinite(val) else None
        except ValueError:
            return None
    return None


def parse_ie_data(
    data: bytes,
) -> tuple[dict[str, list[tuple[str, float]]], list[str], set[str]]:
    """Parse Shiller ie_data.xls ('Data' sheet) into series rows, footnotes, and provisional dates.

    Returns (series_map, notes, provisional_dates).
    """
    wb = xlrd.open_workbook(file_contents=data)
    if "Data" not in wb.sheet_names():
        raise ValueError(f"Sheet 'Data' not found in Shiller workbook; sheets={wb.sheet_names()!r}")
    sheet = wb.sheet_by_name("Data")

    if sheet.nrows < 10 or sheet.ncols < 20:
        raise ValueError(f"Unexpected Shiller Data sheet dimensions: {sheet.nrows}x{sheet.ncols}")

    # Strict header validation: fail loudly if Shiller moves columns
    hdr_cape = str(sheet.cell_value(7, 12)).strip()
    hdr_ecy_top = str(sheet.cell_value(6, 16)).strip()
    hdr_ecy_sub = str(sheet.cell_value(7, 16)).strip()
    if hdr_cape != "CAPE":
        raise ValueError(f"Shiller header mismatch at (7, 12): expected 'CAPE', got {hdr_cape!r}")
    if "CAPE" not in hdr_ecy_top or hdr_ecy_sub != "Yield":
        raise ValueError(
            f"Shiller ECY header mismatch at (6,16)/(7,16): got {hdr_ecy_top!r} / {hdr_ecy_sub!r}"
        )

    series_data: dict[str, list[tuple[str, float]]] = {sid: [] for sid in SHILLER_COLUMNS}
    ordered_dates: list[str] = []
    missing_de_dates: set[str] = set()
    notes: list[str] = []
    seen_notes: set[str] = set()

    row_idx = 8
    while row_idx < sheet.nrows:
        cell0 = sheet.cell(row_idx, 0)
        if cell0.ctype != xlrd.XL_CELL_NUMBER:
            break
        x = float(cell0.value)
        year = int(x)
        month = int(round((x - year) * 100))
        if not (1 <= month <= 12):
            raise ValueError(f"Invalid Shiller YYYY.MM date at row {row_idx}: {x!r} -> month={month}")
        obs_date = f"{year:04d}-{month:02d}-01"
        ordered_dates.append(obs_date)

        d_val: float | None = None
        e_val: float | None = None
        for sid, col_idx in SHILLER_COLUMNS.items():
            if col_idx >= sheet.ncols:
                continue
            val = _as_float(sheet.cell(row_idx, col_idx))
            if sid == "SHILLER.D":
                d_val = val
            elif sid == "SHILLER.E":
                e_val = val
            if val is not None:
                series_data[sid].append((obs_date, val))

        if d_val is None or e_val is None:
            missing_de_dates.add(obs_date)

        row_idx += 1

    # Collect trailing footnote strings across all columns after data ends
    for note_row in range(row_idx, sheet.nrows):
        for col in range(sheet.ncols):
            cell = sheet.cell(note_row, col)
            if cell.ctype == xlrd.XL_CELL_TEXT:
                txt = cell.value.strip()
                if txt and txt not in seen_notes:
                    seen_notes.add(txt)
                    notes.append(txt)

    if not ordered_dates:
        raise ValueError("No data rows parsed from Shiller ie_data.xls")

    # Provisional: last row always; also any trailing row where D or E is blank
    provisional_dates: set[str] = {ordered_dates[-1]}
    for obs_date in reversed(ordered_dates):
        if obs_date in missing_de_dates:
            provisional_dates.add(obs_date)
        elif obs_date != ordered_dates[-1]:
            break

    return series_data, notes, provisional_dates


def fetch_shiller(
    conn: sqlite3.Connection,
    *,
    run_id: int | None = None,
    from_raw: bool = False,
    raw_dir: Path | None = None,
) -> dict[str, Any]:
    """Scrape shillerdata.com, download ie_data.xls (with conditional GET), and upsert SHILLER.*."""
    attempt_at = db.utc_now()
    db.update_source_status(conn, "shiller", attempt_at=attempt_at)

    try:
        if from_raw:
            body, meta = raw_store.load_latest("shiller", "ie_data", "xls", raw_dir=raw_dir)
            fetched_at = meta.get("fetched_at")
            file_id = db.record_raw_file(
                conn,
                run_id=run_id,
                source_id="shiller",
                url=meta.get("url") or SHILLER_LANDING_URL,
                rel_path=meta["rel_path"],
                sha256=meta["sha256"],
                nbytes=int(meta["bytes"]),
                http_status=meta.get("http_status"),
                etag=meta.get("etag"),
                last_modified=meta.get("last_modified"),
                fetched_at=fetched_at,
            )
            url_used = meta.get("url") or SHILLER_LANDING_URL
            digest = meta["sha256"]
            etag = meta.get("etag")
            last_modified = meta.get("last_modified")
        else:
            landing = http_client.get(SHILLER_LANDING_URL, source_id="shiller", expect="html")
            assert isinstance(landing, http_client.FetchResponse)
            xls_url = find_xls_url(landing.content.decode("utf-8", errors="replace"))

            prev = db.get_source_status(conn, "shiller") or {}
            has_existing = db.series_span(conn, "SHILLER.ECY") is not None
            use_cond = has_existing and prev.get("last_url") == xls_url

            resp = http_client.get(
                xls_url,
                source_id="shiller",
                expect="xls",
                etag=prev.get("etag") if use_cond else None,
                last_modified=prev.get("last_modified") if use_cond else None,
            )
            if isinstance(resp, http_client.NotModified):
                db.update_source_status(
                    conn,
                    "shiller",
                    clear_error=True,
                    url=xls_url,
                    etag=resp.etag,
                    last_modified=resp.last_modified,
                )
                return {"status": "not_modified", "rows": 0, "error": None, "file_id": None}

            fetched_at = db.utc_now()
            rel_path, digest, nbytes = raw_store.save(
                "shiller",
                "ie_data",
                resp.content,
                "xls",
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
                source_id="shiller",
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

        series_map, notes, provisional_dates = parse_ie_data(body)
        total_rows = 0
        for sid, rows in series_map.items():
            db.upsert_observations(
                conn,
                sid,
                rows,
                origin="live",
                file_id=file_id,
                run_id=run_id,
                provisional_dates=provisional_dates,
            )
            total_rows += len(rows)

        if notes:
            joined_notes = "\n".join(notes)
            db.set_series_notes(conn, "SHILLER.CAPE", joined_notes)
            db.set_series_notes(conn, "SHILLER.ECY", joined_notes)

        db.update_source_status(
            conn,
            "shiller",
            success_at=fetched_at or db.utc_now(),
            clear_error=True,
            url=url_used,
            sha256=digest,
            etag=etag,
            last_modified=last_modified,
        )
        return {
            "status": "ok",
            "rows": total_rows,
            "error": None,
            "file_id": file_id,
            "notes": notes,
            "provisional_dates": sorted(provisional_dates),
        }
    except Exception as exc:
        db.update_source_status(conn, "shiller", error=str(exc))
        return {"status": "failed", "rows": 0, "error": str(exc), "file_id": None}
