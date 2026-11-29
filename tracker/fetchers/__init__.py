"""Fetch orchestration layer across all configured public market data sources."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from tracker import db
from tracker.config import DEFAULT_FETCH_ORDER, SEED_DIR
from tracker.fetchers.cboe_csv import fetch_cboe
from tracker.fetchers.finra_xlsx import fetch_finra
from tracker.fetchers.fred_csv import fetch_fred
from tracker.fetchers.seed_loader import CHECKSUMS_FILENAME, import_seeds
from tracker.fetchers.shiller_xls import fetch_shiller
from tracker.fetchers.wayback import ARCHIVE_SERIES_ID, fetch_archived_hy_oas
from tracker.fetchers.yahoo_chart import fetch_yahoo

SOURCE_FETCHERS: dict[str, Callable[..., dict[str, Any]]] = {
    "fred": fetch_fred,
    "cboe": fetch_cboe,
    "yahoo": fetch_yahoo,
    "shiller": fetch_shiller,
    "finra": fetch_finra,
    "wayback": fetch_archived_hy_oas,
}


def fetch_all(
    conn: sqlite3.Connection,
    *,
    from_raw: bool = False,
    only: list[str] | None = None,
    raw_dir: Path | None = None,
    seed_dir: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Run configured fetchers in canonical order without aborting on individual failures.

    Auto-imports committed seeds when the DB is empty and seeds exist.
    Runs wayback only when ARCHIVE.BAMLH0A0HYM2 has 0 rows and no seed exists (unless explicitly in `only`).
    Returns per-source status dicts: {"status", "rows", "error", "file_id"}.
    """
    base_seed_dir = Path(seed_dir) if seed_dir is not None else SEED_DIR
    seed_manifest = base_seed_dir / CHECKSUMS_FILENAME

    # Auto-import seeds on an empty DB so shrinking upstream windows (e.g. FRED HY OAS) never lose history
    if not db.has_any_observations(conn) and seed_manifest.exists():
        if not from_raw:
            print("[fetch] Empty DB detected; auto-importing verified data/seed/ baseline...", flush=True)
        import_seeds(conn, seed_dir=base_seed_dir, stitch=False)

    if only is not None:
        unknown = [s for s in only if s not in SOURCE_FETCHERS]
        if unknown:
            raise ValueError(f"Unknown fetch source(s): {', '.join(unknown)}")
        requested = list(only)
        explicit_only = True
    else:
        requested = list(DEFAULT_FETCH_ORDER)
        explicit_only = False

    run_id = db.start_fetch_run(conn, "from_raw" if from_raw else "live")
    results: dict[str, dict[str, Any]] = {}

    for source_id in requested:
        if source_id == "wayback" and not explicit_only:
            has_archive_rows = db.series_span(conn, ARCHIVE_SERIES_ID) is not None
            archive_seed_exists = (base_seed_dir / f"{ARCHIVE_SERIES_ID}.csv").exists()
            if has_archive_rows or archive_seed_exists:
                results[source_id] = {
                    "status": "skipped",
                    "rows": 0,
                    "error": None,
                    "file_id": None,
                }
                if not from_raw:
                    print(f"[fetch] -> {source_id:8s} SKIPPED (archive seed present)", flush=True)
                continue

        fetcher = SOURCE_FETCHERS[source_id]
        t0 = time.monotonic()
        if not from_raw:
            print(f"[fetch] -> {source_id:8s} starting...", flush=True)
        try:
            res = fetcher(conn, run_id=run_id, from_raw=from_raw, raw_dir=raw_dir)
            results[source_id] = {
                "status": res["status"],
                "rows": int(res.get("rows", 0)),
                "error": res.get("error"),
                "file_id": res.get("file_id"),
            }
        except Exception as exc:
            db.update_source_status(conn, source_id, error=str(exc))
            results[source_id] = {
                "status": "failed",
                "rows": 0,
                "error": str(exc),
                "file_id": None,
            }
        if not from_raw:
            info = results[source_id]
            elapsed = time.monotonic() - t0
            err_suffix = f" error={info['error']}" if info.get("error") else ""
            print(
                f"[fetch] <- {source_id:8s} {info['status'].upper():12s} "
                f"rows={info['rows']} ({elapsed:.1f}s){err_suffix}",
                flush=True,
            )

    statuses = [r["status"] for r in results.values()]
    failed_count = sum(1 for s in statuses if s == "failed")
    ok_count = sum(1 for s in statuses if s in ("ok", "not_modified"))
    if failed_count == 0:
        run_status = "ok"
    elif ok_count > 0:
        run_status = "partial"
    else:
        run_status = "failed"

    db.finish_fetch_run(conn, run_id, run_status, results)
    return results
