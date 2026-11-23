"""Tests for seed export/import, SHA-256 verification, and CLI offline commands."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from tracker import cli, db
from tracker.config import COMPOSITE_SERIES, SEED_SERIES, SERIES
from tracker.fetchers.seed_loader import (
    SeedError,
    export_seeds,
    import_seeds,
    verify_seed_checksums,
)


def test_committed_seeds_checksums_and_coverage(seed_dir: Path) -> None:
    verified = verify_seed_checksums(seed_dir)
    csv_series = {name[:-4] for name in verified if name.endswith(".csv")}

    assert csv_series == set(SEED_SERIES)
    assert "ARCHIVE.BAMLH0A0HYM2" in csv_series
    for comp in COMPOSITE_SERIES:
        assert comp not in csv_series

    sources_md = (seed_dir / "SOURCES.md").read_text(encoding="utf-8")
    for sid in SEED_SERIES:
        assert f"`{sid}`" in sources_md


def test_seed_sha_mismatch_aborts_cleanly(
    seed_dir: Path,
    tmp_path: Path,
    empty_db: sqlite3.Connection,
) -> None:
    tampered = tmp_path / "seed_bad"
    shutil.copytree(seed_dir, tampered)

    # Corrupt 1 byte in FRED.GDP.csv
    gdp_csv = tampered / "FRED.GDP.csv"
    gdp_csv.write_bytes(gdp_csv.read_bytes() + b"\n")

    with pytest.raises(SeedError, match="SHA-256 mismatch"):
        import_seeds(empty_db, seed_dir=tampered)

    # Nothing should have been written to DB
    assert not db.has_any_observations(empty_db)


def test_seed_missing_file_aborts(
    seed_dir: Path,
    tmp_path: Path,
    empty_db: sqlite3.Connection,
) -> None:
    broken = tmp_path / "seed_missing"
    shutil.copytree(seed_dir, broken)
    (broken / "FINRA.DEBIT.csv").unlink()

    with pytest.raises(SeedError, match="missing"):
        import_seeds(empty_db, seed_dir=broken)


def test_seed_export_import_roundtrip_preserves_data_and_shiller_metadata(
    tmp_db: sqlite3.Connection,
    tmp_path: Path,
    empty_db: sqlite3.Connection,
) -> None:
    out_seed = tmp_path / "exported_seed"
    exp = export_seeds(tmp_db, seed_dir=out_seed)
    assert exp["series_count"] == len(SEED_SERIES)

    imp = import_seeds(empty_db, seed_dir=out_seed, stitch=True)
    assert imp["series_count"] == len(SEED_SERIES)
    assert set(imp["stitched"]) == set(COMPOSITE_SERIES)

    for sid in SERIES:
        assert db.series_span(empty_db, sid) == db.series_span(tmp_db, sid)

    # Shiller provisional flags and footnotes survive seed round-trip
    assert db.read_provisional_dates(empty_db, "SHILLER.ECY") == db.read_provisional_dates(
        tmp_db, "SHILLER.ECY"
    )
    assert "Nov" in (db.get_series_meta(empty_db, "SHILLER.ECY")["notes"] or "")


def test_cli_status_seed_import_and_build_refusal(
    seed_dir: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "cli_test.sqlite3"

    rc_imp = cli.main(["--db", str(db_file), "seed", "import", "--dir", str(seed_dir)])
    assert rc_imp == 0
    out_imp = capsys.readouterr().out
    assert "[seed import] OK:" in out_imp

    rc_st = cli.main(["--db", str(db_file), "status"])
    assert rc_st == 0
    out_st = capsys.readouterr().out
    assert "HY_OAS" in out_st
    assert "VIX3M" in out_st
    assert "FINRA.DEBIT" in out_st

    # Verify CLI seed import fails cleanly on corrupted directory
    bad_dir = tmp_path / "bad_seed"
    bad_dir.mkdir()
    rc_bad = cli.main(["--db", str(db_file), "seed", "import", "--dir", str(bad_dir)])
    assert rc_bad == 1


def test_cli_fetch_partial_exit_3_and_build_refusal_on_failed_validation(
    seed_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = tmp_path / "cli_partial.sqlite3"
    assert cli.main(["--db", str(db_file), "seed", "import", "--dir", str(seed_dir)]) == 0
    capsys.readouterr()

    # Simulate partial fetch failure -> CLI must return exit code 3
    monkeypatch.setattr(
        cli,
        "fetch_all",
        lambda conn, **kw: {
            "fred": {"status": "ok", "rows": 100, "error": None, "file_id": None},
            "yahoo": {"status": "failed", "rows": 0, "error": "simulated 429", "file_id": None},
        },
    )
    rc_partial = cli.main(["--db", str(db_file), "fetch", "--only", "fred,yahoo"])
    assert rc_partial == 3
    err_out = capsys.readouterr().err
    assert "yahoo" in err_out and "FAILED" in err_out

    # Record a failed validation run -> build without --force must refuse with exit code 1
    conn = db.connect(db_file)
    try:
        with conn:
            conn.execute(
                "INSERT INTO validation_runs (at, ok, report_json) VALUES (?, 0, '{}')",
                (db.utc_now(),),
            )
    finally:
        conn.close()

    # Build without --force must fail when latest validation failed
    rc_refused = cli.main(["--db", str(db_file), "build", "--offline", "--out", str(tmp_path / "dist")])
    assert rc_refused == 1
