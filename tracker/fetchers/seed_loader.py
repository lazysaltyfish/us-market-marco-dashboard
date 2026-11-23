"""Seed snapshot exporter/importer with SHA-256 verification and SOURCES.md generation."""

from __future__ import annotations

import csv
import io
import json
import math
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from tracker import db
from tracker.config import SEED_DIR, SEED_SERIES, SERIES
from tracker.fetchers import raw_store
from tracker.fetchers.stitcher import COMPOSITE_SPECS, rebuild_composites

SEED_META_FILENAME = "seed_meta.json"
CHECKSUMS_FILENAME = "SHA256SUMS"
SOURCES_MD_FILENAME = "SOURCES.md"


class SeedError(Exception):
    """Raised when seed files or SHA256SUMS fail verification."""


def verify_seed_checksums(seed_dir: Path | None = None) -> dict[str, str]:
    """Verify every file listed in SHA256SUMS; raise SeedError on any mismatch or missing file."""
    base = Path(seed_dir) if seed_dir is not None else SEED_DIR
    sums_path = base / CHECKSUMS_FILENAME
    if not sums_path.exists():
        raise SeedError(f"Missing checksum manifest: {sums_path}")

    verified: dict[str, str] = {}
    lines = sums_path.read_text(encoding="utf-8").splitlines()
    for line_no, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise SeedError(f"Malformed SHA256SUMS line {line_no}: {raw_line!r}")
        expected_hex, filename = parts[0].lower(), parts[1].lstrip("*").strip()
        if len(expected_hex) != 64:
            raise SeedError(f"Invalid SHA-256 digest at line {line_no}: {expected_hex!r}")
        target = base / filename
        if not target.exists():
            raise SeedError(f"Seed file missing for SHA256SUMS entry: {filename}")
        actual_hex = raw_store.sha256_file(target)
        if actual_hex != expected_hex:
            raise SeedError(
                f"SHA-256 mismatch for {filename}: expected {expected_hex}, got {actual_hex}"
            )
        verified[filename] = actual_hex

    if not verified:
        raise SeedError(f"Empty SHA256SUMS manifest: {sums_path}")
    return verified


def export_seeds(
    conn: sqlite3.Connection,
    series_ids: Iterable[str] | None = None,
    *,
    seed_dir: Path | None = None,
) -> dict[str, Any]:
    """Export stored non-composite series to data/seed/<SERIES_ID>.csv, SHA256SUMS, and SOURCES.md."""
    base = Path(seed_dir) if seed_dir is not None else SEED_DIR
    base.mkdir(parents=True, exist_ok=True)

    target_ids = list(series_ids) if series_ids is not None else list(SEED_SERIES)
    exported_at = db.utc_now()

    checksum_entries: list[tuple[str, str]] = []
    summary_rows: list[dict[str, Any]] = []
    provisional_map: dict[str, list[str]] = {}
    series_notes: dict[str, str] = {}

    for sid in target_ids:
        if sid not in SERIES:
            raise SeedError(f"Unknown series_id for seed export: {sid!r}")
        if SERIES[sid].get("composite"):
            continue  # Composites are never exported; rebuilt by stitcher

        rows = db.read_series(conn, sid)
        if not rows:
            raise SeedError(f"Cannot export empty series to seed: {sid}")

        buf = io.StringIO()
        buf.write("date,value\n")
        for obs_date, val in rows:
            buf.write(f"{obs_date},{repr(float(val))}\n")
        csv_bytes = buf.getvalue().encode("utf-8")

        filename = f"{sid}.csv"
        out_path = base / filename
        out_path.write_bytes(csv_bytes)
        digest = raw_store.sha256_bytes(csv_bytes)
        checksum_entries.append((filename, digest))

        prov = db.read_provisional_dates(conn, sid)
        if prov:
            provisional_map[sid] = prov

        meta_row = db.get_series_meta(conn, sid)
        if meta_row and meta_row.get("notes") and meta_row["notes"] != SERIES[sid].get("notes"):
            series_notes[sid] = meta_row["notes"]

        summary_rows.append(
            {
                "series_id": sid,
                "source_id": SERIES[sid]["source_id"],
                "units": SERIES[sid]["units"],
                "freq": SERIES[sid]["freq"],
                "source_url": SERIES[sid]["source_url"],
                "rows": len(rows),
                "first": rows[0][0],
                "last": rows[-1][0],
                "sha256": digest,
            }
        )

    # Persist lightweight seed metadata (provisional dates, Shiller notes, source timestamps)
    source_status_snapshot: dict[str, dict[str, Any]] = {}
    for src_row in conn.execute(
        "SELECT source_id, last_success_at, last_url, last_sha256 FROM source_status ORDER BY source_id"
    ).fetchall():
        source_status_snapshot[str(src_row["source_id"])] = {
            "last_success_at": src_row["last_success_at"],
            "last_url": src_row["last_url"],
            "last_sha256": src_row["last_sha256"],
        }

    seed_meta = {
        "exported_at": exported_at,
        "provisional_dates": provisional_map,
        "series_notes": series_notes,
        "source_status": source_status_snapshot,
    }
    meta_bytes = (json.dumps(seed_meta, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    meta_path = base / SEED_META_FILENAME
    meta_path.write_bytes(meta_bytes)
    checksum_entries.append((SEED_META_FILENAME, raw_store.sha256_bytes(meta_bytes)))

    # Write SHA256SUMS sorted by filename
    checksum_entries.sort(key=lambda item: item[0])
    sums_text = "".join(f"{digest}  {fname}\n" for fname, digest in checksum_entries)
    (base / CHECKSUMS_FILENAME).write_text(sums_text, encoding="utf-8")

    # Regenerate SOURCES.md
    md_lines = [
        "# Seed Data Sources",
        "",
        f"Exported at (UTC): `{exported_at}`",
        "",
        "All seed CSV files are exported strictly from real public data downloads and verified via `SHA256SUMS`.",
        "Composite series (`HY_OAS`, `VIX3M`) are intentionally omitted from CSV seeds and deterministically rebuilt by `tracker/fetchers/stitcher.py`.",
        "",
        "| Series ID | Source | Units | Freq | Rows | First | Last | Source URL |",
        "|---|---|---|---|---:|---|---|---|",
    ]
    for item in summary_rows:
        md_lines.append(
            f"| `{item['series_id']}` | {item['source_id']} | {item['units']} | {item['freq']} "
            f"| {item['rows']} | {item['first']} | {item['last']} | {item['source_url']} |"
        )
    md_lines.append("")
    (base / SOURCES_MD_FILENAME).write_text("\n".join(md_lines), encoding="utf-8")

    return {
        "exported_at": exported_at,
        "series_count": len(summary_rows),
        "seed_dir": str(base),
    }


def _parse_seed_csv(path: Path) -> list[tuple[str, float]]:
    text = path.read_text(encoding="utf-8")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise SeedError(f"Empty seed CSV: {path}") from exc
    if header != ["date", "value"]:
        raise SeedError(f"Unexpected seed CSV header in {path.name}: {header!r}")

    rows: list[tuple[str, float]] = []
    for line_no, row in enumerate(reader, start=2):
        if not row:
            continue
        if len(row) != 2:
            raise SeedError(f"Malformed seed CSV row in {path.name}:{line_no}: {row!r}")
        val = float(row[1])
        if not math.isfinite(val):
            raise SeedError(f"Non-finite value in {path.name}:{line_no}: {row[1]!r}")
        rows.append((row[0].strip(), val))
    return rows


def import_seeds(
    conn: sqlite3.Connection,
    *,
    seed_dir: Path | None = None,
    stitch: bool = True,
) -> dict[str, Any]:
    """Verify SHA256SUMS, import seed CSVs without overwriting live/archive rows, and optionally stitch."""
    base = Path(seed_dir) if seed_dir is not None else SEED_DIR
    verified = verify_seed_checksums(base)

    meta_path = base / SEED_META_FILENAME
    seed_meta: dict[str, Any] = {}
    if meta_path.exists():
        seed_meta = json.loads(meta_path.read_text(encoding="utf-8"))

    provisional_map: dict[str, list[str]] = seed_meta.get("provisional_dates", {})
    series_notes: dict[str, str] = seed_meta.get("series_notes", {})
    source_status_map: dict[str, dict[str, Any]] = seed_meta.get("source_status", {})

    run_id = db.start_fetch_run(conn, "seed")
    imported: dict[str, dict[str, int]] = {}
    total_inserted = 0
    total_updated = 0
    total_unchanged = 0

    try:
        for filename in sorted(verified.keys()):
            if not filename.endswith(".csv"):
                continue
            sid = filename[:-4]
            if sid not in SERIES:
                raise SeedError(f"Unknown series in seed directory: {sid!r}")
            rows = _parse_seed_csv(base / filename)
            prov_set = set(provisional_map.get(sid, []))
            stats = db.upsert_observations(
                conn,
                sid,
                rows,
                origin="seed",
                file_id=None,
                run_id=run_id,
                provisional_dates=prov_set,
            )
            imported[sid] = {
                "rows": len(rows),
                "inserted": stats["inserted"],
                "updated": stats["updated"],
                "unchanged": stats["unchanged"],
            }
            total_inserted += stats["inserted"]
            total_updated += stats["updated"]
            total_unchanged += stats["unchanged"]

        for sid, note_text in series_notes.items():
            if sid in SERIES and note_text:
                existing_meta = db.get_series_meta(conn, sid)
                default_note = SERIES[sid].get("notes")
                if existing_meta is None or not existing_meta.get("notes") or existing_meta.get("notes") == default_note:
                    db.set_series_notes(conn, sid, note_text)

        for src_id, st in source_status_map.items():
            if db.get_source_status(conn, src_id) is None:
                db.update_source_status(
                    conn,
                    src_id,
                    attempt_at=st.get("last_success_at"),
                    success_at=st.get("last_success_at"),
                    url=st.get("last_url"),
                    sha256=st.get("last_sha256"),
                )

        stitch_summary: dict[str, Any] = {}
        if stitch:
            # Rebuild composites whenever all required component series exist in DB
            components_present = all(
                db.series_span(conn, older_id) is not None and db.series_span(conn, newer_id) is not None
                for _, older_id, newer_id in COMPOSITE_SPECS
            )
            if components_present:
                stitch_summary = rebuild_composites(conn)

        summary = {
            "series_count": len(imported),
            "inserted": total_inserted,
            "updated": total_updated,
            "unchanged": total_unchanged,
            "stitched": sorted(stitch_summary.keys()),
        }
        db.finish_fetch_run(conn, run_id, "ok", summary)
        return {**summary, "series": imported, "stitch": stitch_summary}
    except Exception as exc:
        db.finish_fetch_run(conn, run_id, "failed", {"error": str(exc)})
        raise
