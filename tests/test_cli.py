"""Offline unit & integration tests for tracker.cli subcommands."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tracker import cli, db
from tracker.builder.payload import INDICATOR_META
from tracker.fetchers.seed_loader import verify_seed_checksums
from tracker.validation.validator import ValidationReport


@pytest.fixture(scope="module")
def seeded_db_file(tmp_path_factory: pytest.TempPathFactory, seed_dir: Path) -> Path:
    """Module-scoped SQLite DB file populated once from committed seeds."""
    db_file = tmp_path_factory.mktemp("cli_seeded") / "market_tracker.sqlite3"
    rc = cli.main(["--db", str(db_file), "seed", "import", "--dir", str(seed_dir)])
    assert rc == 0
    return db_file


def _copy_db(src: Path, dst: Path) -> Path:
    shutil.copy2(src, dst)
    return dst


def test_cli_full_offline_pipeline_compute_validate_build(
    seeded_db_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _copy_db(seeded_db_file, tmp_path / "pipeline.sqlite3")
    report_path = tmp_path / "reports" / "validation.json"
    dist_dir = tmp_path / "dist"

    rc_comp = cli.main(["--db", str(db_file), "compute"])
    assert rc_comp == 0
    comp_out = capsys.readouterr().out
    for meta in INDICATOR_META:
        assert f"[compute] {meta['id']}" in comp_out
        assert "as_of=" in comp_out and "regime=" in comp_out

    rc_val = cli.main(["--db", str(db_file), "validate", "--json", str(report_path)])
    assert rc_val == 0
    val_out = capsys.readouterr().out
    for gate_num in range(1, 9):
        assert f"G{gate_num}" in val_out
    assert report_path.is_file()
    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    assert report_data["ok"] is True
    assert len(report_data["gates"]) == 8

    rc_build = cli.main(["--db", str(db_file), "build", "--offline", "--out", str(dist_dir)])
    assert rc_build == 0
    build_out = capsys.readouterr().out
    assert "[build] OK:" in build_out
    assert (dist_dir / "index.html").is_file()
    assert (dist_dir / "data" / "manifest.json").is_file()
    assert (dist_dir / "data" / "manifest.js").is_file()
    assert (dist_dir / "_headers").is_file()


def test_cli_error_paths_compute_validate_build_and_force(
    seeded_db_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    empty_db_file = tmp_path / "empty.sqlite3"
    dist_dir = tmp_path / "dist_empty"

    # compute on empty DB -> exit 1
    assert cli.main(["--db", str(empty_db_file), "compute"]) == 1
    assert "[compute] FAILED:" in capsys.readouterr().err

    # validate on empty DB -> exit 2
    assert cli.main(["--db", str(empty_db_file), "validate"]) == 2
    assert "FAIL" in capsys.readouterr().out

    # build without validation run on computed DB -> refused (exit 1)
    db_file = _copy_db(seeded_db_file, tmp_path / "no_val.sqlite3")
    assert cli.main(["--db", str(db_file), "compute"]) == 0
    capsys.readouterr()

    assert cli.main(["--db", str(db_file), "build", "--offline", "--out", str(dist_dir)]) == 1
    assert "[build] FAILED:" in capsys.readouterr().err
    assert not dist_dir.exists()

    # build --force bypasses missing/failed validation cleanly -> exit 0
    assert cli.main(["--db", str(db_file), "build", "--offline", "--force", "--out", str(dist_dir)]) == 0
    assert "[build] OK:" in capsys.readouterr().out
    assert (dist_dir / "data" / "manifest.json").is_file()


def test_cli_update_pipeline_success_partial_and_validation_stop(
    seeded_db_file: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_file = _copy_db(seeded_db_file, tmp_path / "update.sqlite3")
    dist_dir = tmp_path / "dist"

    # 1. Full success -> exit 0 and dist/ built
    monkeypatch.setattr(
        cli,
        "fetch_all",
        lambda conn, **kw: {"fred": {"status": "ok", "rows": 10, "error": None, "file_id": None}},
    )
    rc_ok = cli.main(["--db", str(db_file), "update", "--out", str(dist_dir)])
    assert rc_ok == 0
    assert (dist_dir / "data" / "manifest.json").is_file()
    capsys.readouterr()

    # 2. Partial fetch failure -> pipeline still builds and propagates exit 3
    monkeypatch.setattr(
        cli,
        "fetch_all",
        lambda conn, **kw: {
            "fred": {"status": "ok", "rows": 10, "error": None, "file_id": None},
            "yahoo": {"status": "failed", "rows": 0, "error": "simulated 429", "file_id": None},
        },
    )
    rc_partial = cli.main(["--db", str(db_file), "update", "--out", str(dist_dir)])
    assert rc_partial == 3
    capsys.readouterr()

    # 3. Validation gate failure -> returns exit 2 and preserves existing dist/
    sentinel = dist_dir / "keep.txt"
    sentinel.write_text("KEEP", encoding="utf-8")
    monkeypatch.setattr(
        cli,
        "run_validation",
        lambda conn, **kw: ValidationReport(
            ok=False,
            at=db.utc_now(),
            gates=[{"gate": "G5", "ok": False, "severity": "fail", "details": ["simulated failure"]}],
        ),
    )
    rc_val_fail = cli.main(["--db", str(db_file), "update", "--out", str(dist_dir)])
    assert rc_val_fail == 2
    assert "Stopped before build" in capsys.readouterr().err
    assert sentinel.read_text(encoding="utf-8") == "KEEP"


def test_cli_seed_export_unknown_source_and_serve_missing_dir(
    seeded_db_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    export_dir = tmp_path / "exported_seeds"
    rc_exp = cli.main(["--db", str(seeded_db_file), "seed", "export", "--dir", str(export_dir)])
    assert rc_exp == 0
    assert "[seed export] OK:" in capsys.readouterr().out
    assert verify_seed_checksums(export_dir)
    assert (export_dir / "SOURCES.md").is_file()

    # Unknown fetch source -> exit 1
    rc_bad_src = cli.main(["--db", str(seeded_db_file), "fetch", "--only", "nonexistent_source"])
    assert rc_bad_src == 1
    assert "Unknown fetch source" in capsys.readouterr().err

    # serve with non-existent directory -> exit 1
    rc_srv = cli.main(["serve", "--dir", str(tmp_path / "no_such_dist")])
    assert rc_srv == 1
    assert "does not exist" in capsys.readouterr().err
