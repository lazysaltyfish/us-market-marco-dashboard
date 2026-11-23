"""SQLite persistence layer, schema migrations, and observation/indicator helpers."""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from tracker.config import DB_PATH, SERIES

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fetch_runs (
  run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  mode        TEXT NOT NULL CHECK (mode IN ('live','from_raw','seed')),
  status      TEXT NOT NULL CHECK (status IN ('running','ok','partial','failed')),
  summary_json TEXT
);

CREATE TABLE IF NOT EXISTS raw_files (
  file_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id        INTEGER REFERENCES fetch_runs(run_id),
  source_id     TEXT NOT NULL,
  url           TEXT NOT NULL,
  rel_path      TEXT NOT NULL,
  sha256        TEXT NOT NULL,
  bytes         INTEGER NOT NULL,
  http_status   INTEGER,
  etag          TEXT,
  last_modified TEXT,
  fetched_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS series_meta (
  series_id   TEXT PRIMARY KEY,
  source_id   TEXT NOT NULL,
  title       TEXT NOT NULL,
  units       TEXT NOT NULL,
  freq        TEXT NOT NULL CHECK (freq IN ('D','W','M','Q')),
  source_url  TEXT NOT NULL,
  notes       TEXT
);

CREATE TABLE IF NOT EXISTS observations (
  series_id   TEXT NOT NULL REFERENCES series_meta(series_id),
  obs_date    TEXT NOT NULL,
  value       REAL NOT NULL,
  origin      TEXT NOT NULL CHECK (origin IN ('live','seed','archive','stitch')),
  file_id     INTEGER REFERENCES raw_files(file_id),
  provisional INTEGER NOT NULL DEFAULT 0,
  updated_at  TEXT NOT NULL,
  PRIMARY KEY (series_id, obs_date)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS revisions (
  series_id   TEXT NOT NULL,
  obs_date    TEXT NOT NULL,
  old_value   REAL NOT NULL,
  new_value   REAL NOT NULL,
  run_id      INTEGER,
  recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_status (
  source_id       TEXT PRIMARY KEY,
  last_attempt_at TEXT,
  last_success_at TEXT,
  last_error      TEXT,
  last_url        TEXT,
  last_sha256     TEXT,
  etag            TEXT,
  last_modified   TEXT
);

CREATE TABLE IF NOT EXISTS indicator_series (
  indicator_id TEXT NOT NULL,
  metric       TEXT NOT NULL,
  obs_date     TEXT NOT NULL,
  value        REAL NOT NULL,
  PRIMARY KEY (indicator_id, metric, obs_date)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS indicator_results (
  indicator_id TEXT PRIMARY KEY,
  as_of        TEXT NOT NULL,
  computed_at  TEXT NOT NULL,
  result_json  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS benchmark_result (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  computed_at TEXT NOT NULL,
  result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_runs (
  run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  at          TEXT NOT NULL,
  ok          INTEGER NOT NULL,
  report_json TEXT NOT NULL
);
"""


def utc_now() -> str:
    """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Open SQLite connection with WAL + foreign_keys, row_factory=sqlite3.Row, and run migrate()."""
    if path is None:
        db_target: str = str(DB_PATH)
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    elif str(path) == ":memory:":
        db_target = ":memory:"
    else:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        db_target = str(p)

    conn = sqlite3.connect(db_target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    """Idempotently create schema tables, set user_version=1, and register canonical SERIES."""
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.executescript(SCHEMA_SQL)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
    with conn:
        for series_id, meta in SERIES.items():
            conn.execute(
                """
                INSERT INTO series_meta (series_id, source_id, title, units, freq, source_url, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(series_id) DO UPDATE SET
                    source_id  = excluded.source_id,
                    title      = excluded.title,
                    units      = excluded.units,
                    freq       = excluded.freq,
                    source_url = excluded.source_url,
                    notes      = COALESCE(series_meta.notes, excluded.notes)
                """,
                (
                    series_id,
                    meta["source_id"],
                    meta["title"],
                    meta["units"],
                    meta["freq"],
                    meta["source_url"],
                    meta.get("notes"),
                ),
            )


def upsert_observations(
    conn: sqlite3.Connection,
    series_id: str,
    rows: Iterable[tuple[str, float]],
    *,
    origin: str,
    file_id: int | None,
    run_id: int | None,
    provisional_dates: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Upsert observations without deleting missing dates; log value revisions (> 1e-9).

    When origin == 'seed', existing rows with origin in ('live', 'archive') are never overwritten.
    """
    if origin not in ("live", "seed", "archive", "stitch"):
        raise ValueError(f"Invalid origin: {origin!r}")

    # Normalize & dedupe incoming rows (keep last occurrence per date)
    deduped: dict[str, float] = {}
    for obs_date, raw_val in rows:
        val = float(raw_val)
        if not math.isfinite(val):
            raise ValueError(f"Non-finite value for {series_id} @ {obs_date}: {raw_val!r}")
        deduped[str(obs_date)] = val

    if not deduped:
        return {"inserted": 0, "updated": 0, "unchanged": 0, "revised": []}

    existing_rows = conn.execute(
        "SELECT obs_date, value, origin, file_id, provisional FROM observations WHERE series_id = ?",
        (series_id,),
    ).fetchall()
    existing = {
        r["obs_date"]: (float(r["value"]), r["origin"], r["file_id"], int(r["provisional"]))
        for r in existing_rows
    }

    now = utc_now()
    to_insert: list[tuple[Any, ...]] = []
    to_update: list[tuple[Any, ...]] = []
    revisions_to_insert: list[tuple[Any, ...]] = []
    revised: list[tuple[str, float, float]] = []
    inserted = 0
    updated = 0
    unchanged = 0

    for obs_date in sorted(deduped.keys()):
        new_val = deduped[obs_date]
        prov = 1 if obs_date in provisional_dates else 0

        if obs_date not in existing:
            to_insert.append((series_id, obs_date, new_val, origin, file_id, prov, now))
            inserted += 1
            continue

        old_val, old_origin, old_file_id, old_prov = existing[obs_date]

        # Seed import must never overwrite live or archive rows
        if origin == "seed" and old_origin in ("live", "archive"):
            unchanged += 1
            continue

        if abs(new_val - old_val) > 1e-9:
            to_update.append((new_val, origin, file_id, prov, now, series_id, obs_date))
            revisions_to_insert.append((series_id, obs_date, old_val, new_val, run_id, now))
            revised.append((obs_date, old_val, new_val))
            updated += 1
        else:
            # Value unchanged within tolerance; still refresh metadata when upgrading origin
            # (e.g. seed -> live/archive) or updating provisional flag/file provenance.
            meta_changed = (
                (old_origin == "seed" and origin in ("live", "archive"))
                or (old_prov != prov)
                or (origin in ("live", "archive") and file_id is not None and old_file_id != file_id)
            )
            if meta_changed:
                to_update.append((old_val, origin, file_id, prov, now, series_id, obs_date))
            unchanged += 1

    with conn:
        if to_insert:
            conn.executemany(
                """
                INSERT INTO observations
                    (series_id, obs_date, value, origin, file_id, provisional, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                to_insert,
            )
        if to_update:
            conn.executemany(
                """
                UPDATE observations
                SET value = ?, origin = ?, file_id = ?, provisional = ?, updated_at = ?
                WHERE series_id = ? AND obs_date = ?
                """,
                to_update,
            )
        if revisions_to_insert:
            conn.executemany(
                """
                INSERT INTO revisions
                    (series_id, obs_date, old_value, new_value, run_id, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                revisions_to_insert,
            )

    return {
        "inserted": inserted,
        "updated": updated,
        "unchanged": unchanged,
        "revised": revised,
    }


def read_series(
    conn: sqlite3.Connection,
    series_id: str,
    start: str | None = None,
    end: str | None = None,
) -> list[tuple[str, float]]:
    """Read (obs_date, value) pairs for series_id sorted ascending by obs_date."""
    clauses = ["series_id = ?"]
    params: list[Any] = [series_id]
    if start is not None:
        clauses.append("obs_date >= ?")
        params.append(start)
    if end is not None:
        clauses.append("obs_date <= ?")
        params.append(end)
    sql = (
        "SELECT obs_date, value FROM observations "
        f"WHERE {' AND '.join(clauses)} ORDER BY obs_date ASC"
    )
    rows = conn.execute(sql, params).fetchall()
    return [(str(r["obs_date"]), float(r["value"])) for r in rows]


def latest_obs(conn: sqlite3.Connection, series_id: str) -> tuple[str, float] | None:
    """Return latest (obs_date, value) for series_id, or None if no observations exist."""
    row = conn.execute(
        "SELECT obs_date, value FROM observations WHERE series_id = ? ORDER BY obs_date DESC LIMIT 1",
        (series_id,),
    ).fetchone()
    if row is None:
        return None
    return (str(row["obs_date"]), float(row["value"]))


def series_span(conn: sqlite3.Connection, series_id: str) -> tuple[str, str, int] | None:
    """Return (first_date, last_date, count) for series_id, or None if empty."""
    row = conn.execute(
        "SELECT MIN(obs_date) AS first_d, MAX(obs_date) AS last_d, COUNT(*) AS n "
        "FROM observations WHERE series_id = ?",
        (series_id,),
    ).fetchone()
    if row is None or int(row["n"]) == 0:
        return None
    return (str(row["first_d"]), str(row["last_d"]), int(row["n"]))


def write_indicator(
    conn: sqlite3.Connection,
    indicator_id: str,
    metrics: dict[str, list[tuple[str, float]]],
    result: dict[str, Any],
    as_of: str,
) -> None:
    """Replace indicator_series rows for indicator_id and upsert indicator_results."""
    now = utc_now()
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False)

    series_rows: list[tuple[str, str, str, float]] = []
    for metric, pairs in metrics.items():
        for obs_date, raw_val in pairs:
            val = float(raw_val)
            if not math.isfinite(val):
                raise ValueError(
                    f"Non-finite indicator value for {indicator_id}.{metric} @ {obs_date}: {raw_val!r}"
                )
            series_rows.append((indicator_id, metric, str(obs_date), val))

    with conn:
        conn.execute("DELETE FROM indicator_series WHERE indicator_id = ?", (indicator_id,))
        if series_rows:
            conn.executemany(
                """
                INSERT INTO indicator_series (indicator_id, metric, obs_date, value)
                VALUES (?, ?, ?, ?)
                """,
                series_rows,
            )
        conn.execute(
            """
            INSERT INTO indicator_results (indicator_id, as_of, computed_at, result_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(indicator_id) DO UPDATE SET
                as_of       = excluded.as_of,
                computed_at = excluded.computed_at,
                result_json = excluded.result_json
            """,
            (indicator_id, as_of, now, payload),
        )


def read_indicator_metric(
    conn: sqlite3.Connection,
    indicator_id: str,
    metric: str,
) -> list[tuple[str, float]]:
    """Read (obs_date, value) pairs for an indicator metric sorted ascending."""
    rows = conn.execute(
        """
        SELECT obs_date, value FROM indicator_series
        WHERE indicator_id = ? AND metric = ?
        ORDER BY obs_date ASC
        """,
        (indicator_id, metric),
    ).fetchall()
    return [(str(r["obs_date"]), float(r["value"])) for r in rows]


def read_indicator_result(conn: sqlite3.Connection, indicator_id: str) -> dict[str, Any]:
    """Read parsed result_json for indicator_id; raises KeyError if missing."""
    row = conn.execute(
        "SELECT result_json FROM indicator_results WHERE indicator_id = ?",
        (indicator_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"Indicator result not found: {indicator_id}")
    return json.loads(row["result_json"])


# ---------------------------------------------------------------------------
# Additional operational helpers (fetch runs, raw files, status, metadata)
# ---------------------------------------------------------------------------


def read_provisional_dates(conn: sqlite3.Connection, series_id: str) -> list[str]:
    """Return sorted list of obs_date strings flagged provisional=1 for series_id."""
    rows = conn.execute(
        "SELECT obs_date FROM observations WHERE series_id = ? AND provisional = 1 ORDER BY obs_date ASC",
        (series_id,),
    ).fetchall()
    return [str(r["obs_date"]) for r in rows]


def set_series_notes(conn: sqlite3.Connection, series_id: str, notes: str) -> None:
    """Update notes column on series_meta (e.g. Shiller footnotes)."""
    with conn:
        conn.execute(
            "UPDATE series_meta SET notes = ? WHERE series_id = ?",
            (notes, series_id),
        )


def get_series_meta(conn: sqlite3.Connection, series_id: str) -> dict[str, Any] | None:
    """Return series_meta row as a dict, or None."""
    row = conn.execute(
        "SELECT series_id, source_id, title, units, freq, source_url, notes FROM series_meta WHERE series_id = ?",
        (series_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def start_fetch_run(conn: sqlite3.Connection, mode: str) -> int:
    """Insert a new fetch_runs row in 'running' state and return run_id."""
    with conn:
        cur = conn.execute(
            "INSERT INTO fetch_runs (started_at, mode, status) VALUES (?, ?, 'running')",
            (utc_now(), mode),
        )
        assert cur.lastrowid is not None
        return int(cur.lastrowid)


def finish_fetch_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    summary: dict[str, Any],
) -> None:
    """Finalize a fetch_runs row with finished_at, status, and summary_json."""
    with conn:
        conn.execute(
            """
            UPDATE fetch_runs
            SET finished_at = ?, status = ?, summary_json = ?
            WHERE run_id = ?
            """,
            (utc_now(), status, json.dumps(summary, ensure_ascii=False), run_id),
        )


def record_raw_file(
    conn: sqlite3.Connection,
    *,
    run_id: int | None,
    source_id: str,
    url: str,
    rel_path: str,
    sha256: str,
    nbytes: int,
    http_status: int | None,
    etag: str | None = None,
    last_modified: str | None = None,
    fetched_at: str | None = None,
) -> int:
    """Record a saved raw file snapshot and return file_id."""
    ts = fetched_at or utc_now()
    with conn:
        cur = conn.execute(
            """
            INSERT INTO raw_files
                (run_id, source_id, url, rel_path, sha256, bytes, http_status, etag, last_modified, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (run_id, source_id, url, rel_path, sha256, nbytes, http_status, etag, last_modified, ts),
        )
        assert cur.lastrowid is not None
        return int(cur.lastrowid)


def update_source_status(
    conn: sqlite3.Connection,
    source_id: str,
    *,
    attempt_at: str | None = None,
    success_at: str | None = None,
    error: str | None = None,
    clear_error: bool = False,
    url: str | None = None,
    sha256: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
) -> None:
    """Upsert status fields for a fetch source."""
    existing = get_source_status(conn, source_id) or {}
    new_attempt = attempt_at if attempt_at is not None else existing.get("last_attempt_at")
    new_success = success_at if success_at is not None else existing.get("last_success_at")
    if clear_error:
        new_error = None
    elif error is not None:
        new_error = error
    else:
        new_error = existing.get("last_error")
    new_url = url if url is not None else existing.get("last_url")
    new_sha = sha256 if sha256 is not None else existing.get("last_sha256")
    new_etag = etag if etag is not None else existing.get("etag")
    new_lm = last_modified if last_modified is not None else existing.get("last_modified")

    with conn:
        conn.execute(
            """
            INSERT INTO source_status
                (source_id, last_attempt_at, last_success_at, last_error, last_url, last_sha256, etag, last_modified)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                last_attempt_at = excluded.last_attempt_at,
                last_success_at = excluded.last_success_at,
                last_error      = excluded.last_error,
                last_url        = excluded.last_url,
                last_sha256     = excluded.last_sha256,
                etag            = excluded.etag,
                last_modified   = excluded.last_modified
            """,
            (source_id, new_attempt, new_success, new_error, new_url, new_sha, new_etag, new_lm),
        )


def get_source_status(conn: sqlite3.Connection, source_id: str) -> dict[str, Any] | None:
    """Return source_status row as a dict, or None."""
    row = conn.execute(
        """
        SELECT source_id, last_attempt_at, last_success_at, last_error,
               last_url, last_sha256, etag, last_modified
        FROM source_status WHERE source_id = ?
        """,
        (source_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def has_any_observations(conn: sqlite3.Connection) -> bool:
    """Return True if the observations table contains at least one row."""
    row = conn.execute("SELECT 1 FROM observations LIMIT 1").fetchone()
    return row is not None
