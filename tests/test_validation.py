"""Tests for validation gates G1-G8 and all 35 landmarks L01-L35 (§5, §6.1)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from tracker import db, indicators
from tracker.fetchers.seed_loader import import_seeds
from tracker.fetchers.stitcher import rebuild_composites
from tracker.validation.landmarks import LANDMARKS
from tracker.validation.validator import (
    check_series_monotonic_and_gaps,
    run_validation,
)


def _fresh_seed_db(tmp_path: Path, seed_dir: Path, name: str = "val.sqlite3") -> sqlite3.Connection:
    conn = db.connect(tmp_path / name)
    import_seeds(conn, seed_dir=seed_dir, stitch=False)
    rebuild_composites(conn)
    indicators.compute_all(conn)
    return conn


def _gate_by_id(report, gate_id: str) -> dict:
    return next(g for g in report.gates if g["gate"] == gate_id)


def test_landmarks_table_complete() -> None:
    assert len(LANDMARKS) == 35
    ids = [lm["id"] for lm in LANDMARKS]
    assert ids == [f"L{i:02d}" for i in range(1, 36)]


def test_all_validation_gates_pass_on_real_seeds(tmp_path: Path, seed_dir: Path) -> None:
    conn = _fresh_seed_db(tmp_path, seed_dir, "pass.sqlite3")
    try:
        report = run_validation(
            conn,
            live_landmarks=True,
            today=date(2026, 11, 23),
            seed_dir=seed_dir,
        )
        assert report.ok is True, f"Validation failed: {report.gates}"
        assert [g["gate"] for g in report.gates] == [f"G{i}" for i in range(1, 9)]
        for g in report.gates:
            assert g["ok"] is True, f"Gate {g['gate']} failed: {g['details']}"

        # Recorded in validation_runs table
        row = conn.execute(
            "SELECT ok, report_json FROM validation_runs ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        assert row is not None
        assert int(row["ok"]) == 1
        stored = json.loads(row["report_json"])
        assert stored["ok"] is True
        assert len(stored["gates"]) == 8

        # --no-live-landmarks skips G5 with warn
        rep_no_lm = run_validation(
            conn,
            live_landmarks=False,
            today=date(2026, 11, 23),
            seed_dir=seed_dir,
        )
        assert rep_no_lm.ok is True
        g5 = _gate_by_id(rep_no_lm, "G5")
        assert g5["severity"] == "warn"
        assert "skipped" in g5["details"][0]
    finally:
        conn.close()


def test_g3_pure_helper_catches_duplicates_non_monotonic_non_finite_and_gaps() -> None:
    # Duplicate date
    errs, _ = check_series_monotonic_and_gaps(
        "CBOE.VIX",
        [("2024-01-02", 14.0), ("2024-01-02", 14.5)],
        "D",
    )
    assert any("duplicate" in e for e in errs)

    # Non-monotonic
    errs, _ = check_series_monotonic_and_gaps(
        "CBOE.VIX",
        [("2024-01-05", 14.0), ("2024-01-03", 14.5)],
        "D",
    )
    assert any("non-monotonic" in e for e in errs)

    # Non-finite
    errs, _ = check_series_monotonic_and_gaps(
        "CBOE.VIX",
        [("2024-01-02", float("nan"))],
        "D",
    )
    assert any("non-finite" in e for e in errs)

    # Gap > 10d on normal daily series -> error
    errs, _ = check_series_monotonic_and_gaps(
        "CBOE.VIX",
        [("2024-01-02", 14.0), ("2024-01-25", 15.0)],
        "D",
    )
    assert any("gap" in e for e in errs)

    # Gap > 10d on YAHOO.W5000 -> warning only
    errs, warns = check_series_monotonic_and_gaps(
        "YAHOO.W5000",
        [("2024-01-02", 50000.0), ("2024-01-25", 51000.0)],
        "D",
    )
    assert not errs
    assert any("gap" in w for w in warns)


def test_injected_g1_provenance_failure(tmp_path: Path, seed_dir: Path) -> None:
    conn = _fresh_seed_db(tmp_path, seed_dir, "g1_fail.sqlite3")
    try:
        # Inject live observation with no raw file and not in seed CSV
        with conn:
            conn.execute(
                """
                INSERT INTO observations (series_id, obs_date, value, origin, file_id, provisional, updated_at)
                VALUES ('CBOE.VIX', '2026-11-21', 25.0, 'live', NULL, 0, '2026-11-23T00:00:00Z')
                """
            )
        rep = run_validation(conn, live_landmarks=False, today=date(2026, 11, 23), seed_dir=seed_dir)
        assert rep.ok is False
        assert _gate_by_id(rep, "G1")["ok"] is False
    finally:
        conn.close()


def test_injected_g2_span_and_g3_gap_failures(tmp_path: Path, seed_dir: Path) -> None:
    conn = _fresh_seed_db(tmp_path, seed_dir, "g2_g3_fail.sqlite3")
    try:
        with conn:
            # Break G2 span by deleting early HY_OAS rows
            conn.execute("DELETE FROM observations WHERE series_id = 'HY_OAS' AND obs_date < '2005-01-01'")
            # Break G3 gap by deleting 3 weeks of CBOE.VIX in 2024
            conn.execute(
                "DELETE FROM observations WHERE series_id = 'CBOE.VIX' AND obs_date BETWEEN '2024-05-01' AND '2024-05-25'"
            )
        rep = run_validation(conn, live_landmarks=False, today=date(2026, 11, 23), seed_dir=seed_dir)
        assert rep.ok is False
        assert _gate_by_id(rep, "G2")["ok"] is False
        assert _gate_by_id(rep, "G3")["ok"] is False
    finally:
        conn.close()


def test_injected_g4_unit_x1000_failure(tmp_path: Path, seed_dir: Path) -> None:
    conn = _fresh_seed_db(tmp_path, seed_dir, "g4_fail.sqlite3")
    try:
        with conn:
            conn.execute(
                "UPDATE observations SET value = value * 1000.0 WHERE series_id = 'FRED.WALCL' AND obs_date = '2026-11-18'"
            )
        rep = run_validation(conn, live_landmarks=False, today=date(2026, 11, 23), seed_dir=seed_dir)
        assert rep.ok is False
        g4 = _gate_by_id(rep, "G4")
        assert g4["ok"] is False
        assert any("FRED.WALCL" in d for d in g4["details"])
    finally:
        conn.close()


def test_injected_g5_landmark_and_g6_identity_failures(tmp_path: Path, seed_dir: Path) -> None:
    conn = _fresh_seed_db(tmp_path, seed_dir, "g5_g6_fail.sqlite3")
    try:
        with conn:
            # Perturb landmark L01 (CBOE.VIX 2020-03-16)
            conn.execute(
                "UPDATE observations SET value = 70.0 WHERE series_id = 'CBOE.VIX' AND obs_date = '2020-03-16'"
            )
            # Tamper with computed indicator_series for G6
            conn.execute(
                "UPDATE indicator_series SET value = value + 5.0 "
                "WHERE indicator_id = '0-buffett' AND metric = 'ratio' AND obs_date = '2026-11-20'"
            )
        rep = run_validation(conn, live_landmarks=True, today=date(2026, 11, 23), seed_dir=seed_dir)
        assert rep.ok is False
        g5 = _gate_by_id(rep, "G5")
        assert g5["ok"] is False
        assert any("L01" in d for d in g5["details"])
        g6 = _gate_by_id(rep, "G6")
        assert g6["ok"] is False
        assert any("0-buffett" in d for d in g6["details"])
    finally:
        conn.close()


def test_injected_g7_freshness_and_g8_stitch_failures(tmp_path: Path, seed_dir: Path) -> None:
    conn = _fresh_seed_db(tmp_path, seed_dir, "g7_g8_fail.sqlite3")
    try:
        # Perturb overlap date between ARCHIVE.BAMLH0A0HYM2 and FRED.BAMLH0A0HYM2
        with conn:
            conn.execute(
                "UPDATE observations SET value = value + 0.5 "
                "WHERE series_id = 'FRED.BAMLH0A0HYM2' AND obs_date = '2024-06-03'"
            )
        # Future date far beyond 30d fail threshold triggers G7 fail
        rep = run_validation(conn, live_landmarks=False, today=date(2027, 6, 1), seed_dir=seed_dir)
        assert rep.ok is False
        assert _gate_by_id(rep, "G7")["ok"] is False
        assert _gate_by_id(rep, "G8")["ok"] is False
    finally:
        conn.close()
