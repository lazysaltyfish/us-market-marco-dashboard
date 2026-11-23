"""Unit tests for composite series stitching (HY_OAS and VIX3M) and error guards."""

from __future__ import annotations

import sqlite3

import pytest

from tracker import db
from tracker.fetchers.stitcher import StitchError, rebuild_composites, stitch_series


def test_real_stitched_composites_match_landmarks(tmp_db: sqlite3.Connection) -> None:
    hy = dict(db.read_series(tmp_db, "HY_OAS"))
    assert min(hy.keys()) == "1996-12-31"
    assert hy["1996-12-31"] == pytest.approx(3.13, abs=0.01)
    assert hy["2008-12-15"] == pytest.approx(21.82, abs=0.01)
    assert hy["2020-03-23"] == pytest.approx(10.87, abs=0.01)

    vix3m = dict(db.read_series(tmp_db, "VIX3M"))
    assert min(vix3m.keys()) == "2007-12-04"
    assert vix3m["2020-03-16"] == pytest.approx(67.70, abs=0.01)

    # Verify exact overlap consistency on real component series
    _, hy_meta = stitch_series(
        db.read_series(tmp_db, "ARCHIVE.BAMLH0A0HYM2"),
        db.read_series(tmp_db, "FRED.BAMLH0A0HYM2"),
        name="HY_OAS",
    )
    assert hy_meta["overlap_days"] >= 250
    assert hy_meta["max_abs_diff"] <= 0.011

    _, vix_meta = stitch_series(
        db.read_series(tmp_db, "FRED.VXVCLS"),
        db.read_series(tmp_db, "CBOE.VIX3M"),
        name="VIX3M",
    )
    assert vix_meta["overlap_days"] >= 250
    assert vix_meta["max_abs_diff"] <= 0.011


def test_stitch_overlap_discrepancy_aborts_and_preserves_existing(
    tmp_db: sqlite3.Connection,
    empty_db: sqlite3.Connection,
) -> None:
    arch = db.read_series(tmp_db, "ARCHIVE.BAMLH0A0HYM2")
    live = db.read_series(tmp_db, "FRED.BAMLH0A0HYM2")
    vxv = db.read_series(tmp_db, "FRED.VXVCLS")
    cboe = db.read_series(tmp_db, "CBOE.VIX3M")

    # Populate valid components and build initial valid composite
    db.upsert_observations(empty_db, "ARCHIVE.BAMLH0A0HYM2", arch, origin="archive", file_id=None, run_id=None)
    db.upsert_observations(empty_db, "FRED.BAMLH0A0HYM2", live, origin="live", file_id=None, run_id=None)
    db.upsert_observations(empty_db, "FRED.VXVCLS", vxv, origin="live", file_id=None, run_id=None)
    db.upsert_observations(empty_db, "CBOE.VIX3M", cboe, origin="live", file_id=None, run_id=None)

    res = rebuild_composites(empty_db)
    assert res["HY_OAS"]["rows"] == len(db.read_series(tmp_db, "HY_OAS"))
    before_hy = db.read_series(empty_db, "HY_OAS")

    # Perturb one overlapping observation in FRED.BAMLH0A0HYM2 by +0.05 (> 0.011 tolerance)
    overlap_date = live[0][0]
    perturbed_val = live[0][1] + 0.05
    db.upsert_observations(
        empty_db,
        "FRED.BAMLH0A0HYM2",
        [(overlap_date, perturbed_val)],
        origin="live",
        file_id=None,
        run_id=None,
    )

    with pytest.raises(StitchError, match="Overlap discrepancy"):
        rebuild_composites(empty_db)

    # Previous composite rows must remain completely unchanged
    assert db.read_series(empty_db, "HY_OAS") == before_hy


def test_stitch_insufficient_overlap_and_empty_components_raise(tmp_db: sqlite3.Connection) -> None:
    arch = db.read_series(tmp_db, "ARCHIVE.BAMLH0A0HYM2")
    live = db.read_series(tmp_db, "FRED.BAMLH0A0HYM2")

    # Trim archive so overlap is only 10 days (< 250)
    first_live = live[0][0]
    cutoff_idx = next(i for i, (d, _) in enumerate(arch) if d >= first_live) + 10
    short_arch = arch[:cutoff_idx]

    with pytest.raises(StitchError, match="Insufficient overlap"):
        stitch_series(short_arch, live, name="HY_OAS")

    with pytest.raises(StitchError, match="Missing component"):
        stitch_series([], live, name="HY_OAS")
