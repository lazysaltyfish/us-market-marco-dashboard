"""FRED series downloader and parser (official JSON API when FRED_API_KEY is set, else CSV)."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlencode

import httpx

from tracker import db
from tracker.config import FRED_API_OBS_URL, FRED_CSV_URL, FRED_SERIES_IDS, RAW_DIR, USER_AGENT
from tracker.fetchers import http_client, raw_store

USREC_MIN_DATE = "1985-01-01"


def build_fred_api_url(
    series_id: str,
    api_key: str,
    *,
    min_date: str | None = None,
) -> str:
    """Build an official FRED series/observations JSON API URL."""
    params: dict[str, str] = {
        "series_id": series_id,
        "api_key": api_key,
        "file_type": "json",
    }
    if min_date:
        params["observation_start"] = min_date
    return f"{FRED_API_OBS_URL}?{urlencode(params)}"


def parse_fred_json(
    data: str | bytes | dict[str, Any],
    *,
    min_date: str | None = None,
) -> list[tuple[str, float]]:
    """Parse an official FRED series/observations JSON payload into sorted (YYYY-MM-DD, float) tuples."""
    if isinstance(data, dict):
        obj = data
    elif isinstance(data, bytes):
        obj = json.loads(http_client.maybe_gunzip(data).decode("utf-8-sig"))
    else:
        obj = json.loads(data)

    if not isinstance(obj, dict):
        raise ValueError(f"Expected FRED JSON object, got {type(obj).__name__}")
    if "error_code" in obj or "error_message" in obj:
        raise ValueError(f"FRED API error {obj.get('error_code')}: {obj.get('error_message')}")

    observations = obj.get("observations")
    if not isinstance(observations, list):
        raise ValueError("Invalid FRED JSON: missing 'observations' list")

    limit = obj.get("limit")
    count = obj.get("count")
    if isinstance(limit, int) and isinstance(count, int) and count > limit and len(observations) < count:
        raise ValueError(f"Truncated FRED JSON response: received {len(observations)} of {count} observations")

    by_date: dict[str, float] = {}
    for idx, item in enumerate(observations):
        if not isinstance(item, dict):
            raise ValueError(f"Malformed FRED JSON observation at index {idx}: {item!r}")
        raw_date = str(item.get("date", "")).strip()
        raw_val = str(item.get("value", "")).strip()
        if raw_val in ("", "."):
            continue
        try:
            dt = datetime.strptime(raw_date, "%Y-%m-%d").date().isoformat()
        except ValueError as exc:
            raise ValueError(f"Invalid ISO date in FRED JSON index {idx}: {raw_date!r}") from exc
        if min_date is not None and dt < min_date:
            continue
        try:
            val = float(raw_val)
        except ValueError as exc:
            raise ValueError(f"Invalid float in FRED JSON index {idx}: {raw_val!r}") from exc
        if not math.isfinite(val):
            raise ValueError(f"Non-finite float in FRED JSON index {idx}: {raw_val!r}")
        by_date[dt] = val

    return sorted(by_date.items(), key=lambda x: x[0])


def _select_raw_fred_ext(fred_id: str, raw_dir: Path | None) -> str:
    """Choose between cached latest.json and latest.csv snapshots for offline --from-raw."""
    base_raw = Path(raw_dir) if raw_dir is not None else RAW_DIR
    series_dir = base_raw / "fred" / fred_id
    json_path = series_dir / "latest.json"
    csv_path = series_dir / "latest.csv"
    if json_path.is_file() and csv_path.is_file():
        return "json" if json_path.stat().st_mtime >= csv_path.stat().st_mtime else "csv"
    if json_path.is_file():
        return "json"
    return "csv"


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
    api_key: str | None = None,
    max_consecutive_transport_errors: int = 2,
) -> dict[str, Any]:
    """Fetch and upsert all configured FRED series sequentially.

    Uses the official FRED JSON API when `api_key` or `FRED_API_KEY` is provided
    (avoiding Akamai bot blocks on fredgraph.csv in cloud CI), otherwise falls back
    to public fredgraph.csv downloads. Fails fast after repeated transport/timeout
    errors instead of hanging across all series.
    """
    attempt_at = db.utc_now()
    db.update_source_status(conn, "fred", attempt_at=attempt_at)

    resolved_api_key = (api_key if api_key is not None else os.environ.get("FRED_API_KEY", "")).strip() or None
    effective_sleep = min(sleep_s, 0.25) if resolved_api_key else sleep_s

    total_rows = 0
    last_file_id: int | None = None
    last_url: str | None = None
    last_sha: str | None = None
    max_fetched_at: str | None = None
    errors: list[str] = []
    per_series: dict[str, dict[str, Any]] = {}
    consecutive_transport_errors = 0

    series_list = list(series_ids)
    total_series = len(series_list)
    http = (
        None
        if from_raw
        else httpx.Client(
            follow_redirects=True,
            timeout=http_client.make_timeout(),
            headers={"User-Agent": USER_AGENT},
        )
    )

    try:
        for idx, fred_id in enumerate(series_list):
            if not from_raw and idx > 0 and effective_sleep > 0:
                time.sleep(effective_sleep)

            canonical_id = f"FRED.{fred_id}"
            min_date = USREC_MIN_DATE if fred_id == "USREC" else None
            t0 = time.monotonic()

            try:
                if from_raw:
                    ext = _select_raw_fred_ext(fred_id, raw_dir)
                    fallback_url = FRED_CSV_URL.format(series=fred_id)
                    body, meta = raw_store.load_latest("fred", fred_id, ext, raw_dir=raw_dir)
                    item_fetched_at = meta.get("fetched_at")
                    safe_meta_url = http_client.redact_url(meta.get("url") or fallback_url)
                    file_id = db.record_raw_file(
                        conn,
                        run_id=run_id,
                        source_id="fred",
                        url=safe_meta_url,
                        rel_path=meta["rel_path"],
                        sha256=meta["sha256"],
                        nbytes=int(meta["bytes"]),
                        http_status=meta.get("http_status"),
                        etag=meta.get("etag"),
                        last_modified=meta.get("last_modified"),
                        fetched_at=item_fetched_at,
                    )
                    last_url = safe_meta_url
                    last_sha = meta["sha256"]
                    mode_label = f"raw-{ext}"
                else:
                    if resolved_api_key:
                        url = build_fred_api_url(fred_id, resolved_api_key, min_date=min_date)
                        ext = "json"
                        mode_label = "api"
                    else:
                        url = FRED_CSV_URL.format(series=fred_id)
                        ext = "csv"
                        mode_label = "csv"

                    resp = http_client.get(url, source_id="fred", expect=ext, client=http)
                    assert isinstance(resp, http_client.FetchResponse)
                    item_fetched_at = db.utc_now()
                    safe_resp_url = http_client.redact_url(resp.url)
                    rel_path, digest, nbytes = raw_store.save(
                        "fred",
                        fred_id,
                        resp.content,
                        ext,
                        url=safe_resp_url,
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
                        url=safe_resp_url,
                        rel_path=rel_path,
                        sha256=digest,
                        nbytes=nbytes,
                        http_status=resp.status_code,
                        etag=resp.etag,
                        last_modified=resp.last_modified,
                        fetched_at=item_fetched_at,
                    )
                    body = resp.content
                    last_url = safe_resp_url
                    last_sha = digest

                if item_fetched_at and (max_fetched_at is None or item_fetched_at > max_fetched_at):
                    max_fetched_at = item_fetched_at

                if ext == "json":
                    rows = parse_fred_json(body, min_date=min_date)
                else:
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
                consecutive_transport_errors = 0
                per_series[canonical_id] = {
                    "rows": len(rows),
                    "inserted": stats["inserted"],
                    "updated": stats["updated"],
                }
                if not from_raw:
                    print(
                        f"  [fetch:fred] {idx + 1}/{total_series} {fred_id:14s} OK   "
                        f"rows={len(rows):<6d} ({mode_label}, {time.monotonic() - t0:.1f}s)",
                        flush=True,
                    )
            except Exception as exc:
                err_str = str(exc)
                errors.append(f"{fred_id}: {err_str}")
                per_series[canonical_id] = {"error": err_str}
                if not from_raw:
                    print(
                        f"  [fetch:fred] {idx + 1}/{total_series} {fred_id:14s} FAIL "
                        f"({time.monotonic() - t0:.1f}s): {err_str}",
                        flush=True,
                    )
                    if "Transport/timeout error" in err_str:
                        consecutive_transport_errors += 1
                        if (
                            max_consecutive_transport_errors > 0
                            and consecutive_transport_errors >= max_consecutive_transport_errors
                            and idx + 1 < total_series
                        ):
                            remaining = series_list[idx + 1 :]
                            abort_msg = (
                                f"aborted remaining {len(remaining)} FRED series after "
                                f"{consecutive_transport_errors} consecutive transport/timeout errors"
                            )
                            errors.append(abort_msg)
                            print(f"  [fetch:fred] FAIL-FAST: {abort_msg}", flush=True)
                            break
                    else:
                        consecutive_transport_errors = 0
    finally:
        if http is not None:
            http.close()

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
