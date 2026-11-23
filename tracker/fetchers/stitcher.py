"""Composite series stitcher (HY_OAS and VIX3M) with overlap consistency checks."""

from __future__ import annotations

import sqlite3
from typing import Any

from tracker import db

MAX_OVERLAP_DIFF = 0.011
MIN_OVERLAP_DAYS = 250

COMPOSITE_SPECS: tuple[tuple[str, str, str], ...] = (
    # (composite_id, older_series_id, newer_series_id)
    ("HY_OAS", "ARCHIVE.BAMLH0A0HYM2", "FRED.BAMLH0A0HYM2"),
    ("VIX3M", "FRED.VXVCLS", "CBOE.VIX3M"),
)


class StitchError(Exception):
    """Raised when component overlap is missing, too short, or inconsistent."""


def stitch_series(
    older: list[tuple[str, float]],
    newer: list[tuple[str, float]],
    *,
    name: str = "composite",
    max_diff: float = MAX_OVERLAP_DIFF,
    min_overlap: int = MIN_OVERLAP_DAYS,
) -> tuple[list[tuple[str, float]], dict[str, Any]]:
    """Verify overlap between older and newer series, then splice older (< first_newer) + newer."""
    if not older or not newer:
        raise StitchError(
            f"[{name}] Missing component rows: older={len(older)}, newer={len(newer)}"
        )

    older_map = dict(older)
    newer_map = dict(newer)
    common_dates = sorted(set(older_map.keys()) & set(newer_map.keys()))

    if len(common_dates) < min_overlap:
        raise StitchError(
            f"[{name}] Insufficient overlap: {len(common_dates)} days (required >= {min_overlap})"
        )

    max_abs_diff = 0.0
    worst_date = common_dates[0]
    for d in common_dates:
        diff = abs(older_map[d] - newer_map[d])
        if diff > max_abs_diff:
            max_abs_diff = diff
            worst_date = d

    if max_abs_diff > max_diff:
        raise StitchError(
            f"[{name}] Overlap discrepancy {max_abs_diff:.6f} on {worst_date} exceeds tolerance {max_diff}"
        )

    first_newer = min(newer_map.keys())
    combined_map: dict[str, float] = {d: v for d, v in older_map.items() if d < first_newer}
    combined_map.update(newer_map)
    combined = sorted(combined_map.items(), key=lambda x: x[0])

    meta = {
        "overlap_days": len(common_dates),
        "max_abs_diff": max_abs_diff,
        "worst_date": worst_date,
        "splice_date": first_newer,
        "first": combined[0][0],
        "last": combined[-1][0],
        "rows": len(combined),
    }
    return combined, meta


def rebuild_composites(
    conn: sqlite3.Connection,
    *,
    max_diff: float = MAX_OVERLAP_DIFF,
    min_overlap: int = MIN_OVERLAP_DAYS,
) -> dict[str, dict[str, Any]]:
    """Rebuild HY_OAS and VIX3M composite series in SQLite.

    Validates each composite before writing; on StitchError, existing composite rows are untouched.
    """
    results: dict[str, dict[str, Any]] = {}
    for composite_id, older_id, newer_id in COMPOSITE_SPECS:
        older = db.read_series(conn, older_id)
        newer = db.read_series(conn, newer_id)
        combined, meta = stitch_series(
            older,
            newer,
            name=composite_id,
            max_diff=max_diff,
            min_overlap=min_overlap,
        )
        upsert_stats = db.upsert_observations(
            conn,
            composite_id,
            combined,
            origin="stitch",
            file_id=None,
            run_id=None,
        )
        results[composite_id] = {
            **meta,
            "older": older_id,
            "newer": newer_id,
            "inserted": upsert_stats["inserted"],
            "updated": upsert_stats["updated"],
            "unchanged": upsert_stats["unchanged"],
        }

    # Keep deterministic composite fetch timestamp derived from component sources
    comp_timestamps: list[str] = []
    for src_id in ("fred", "wayback", "cboe"):
        st = db.get_source_status(conn, src_id)
        if st and st.get("last_success_at"):
            comp_timestamps.append(str(st["last_success_at"]))
    if comp_timestamps:
        db.update_source_status(
            conn,
            "stitch",
            success_at=max(comp_timestamps),
            clear_error=True,
        )

    return results
