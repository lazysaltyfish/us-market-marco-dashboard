"""Unit tests for tracker.db schema, migrations, upsert/revision rules, and offline guard."""

from __future__ import annotations

import math
import socket
import sqlite3

import pytest

from tracker import db
from tracker.config import SERIES


def test_offline_network_guard_blocks_sockets() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(RuntimeError, match="Outbound network blocked"):
            sock.connect(("1.1.1.1", 443))
    finally:
        sock.close()


def test_schema_tables_pragmas_and_series_meta(empty_db: sqlite3.Connection) -> None:
    uv = empty_db.execute("PRAGMA user_version").fetchone()[0]
    assert uv == 1

    fk = empty_db.execute("PRAGMA foreign_keys").fetchone()[0]
    assert fk == 1

    tables = {
        row[0]
        for row in empty_db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }
    expected_tables = {
        "fetch_runs",
        "raw_files",
        "series_meta",
        "observations",
        "revisions",
        "source_status",
        "indicator_series",
        "indicator_results",
        "benchmark_result",
        "validation_runs",
    }
    assert expected_tables.issubset(tables)

    meta_ids = {
        row["series_id"]
        for row in empty_db.execute("SELECT series_id FROM series_meta").fetchall()
    }
    assert meta_ids == set(SERIES.keys())


def test_migrate_is_idempotent_and_preserves_custom_notes(empty_db: sqlite3.Connection) -> None:
    db.set_series_notes(empty_db, "SHILLER.ECY", "Custom Shiller footnote")
    db.migrate(empty_db)
    meta = db.get_series_meta(empty_db, "SHILLER.ECY")
    assert meta is not None
    assert meta["notes"] == "Custom Shiller footnote"


def test_upsert_revisions_never_delete_and_seed_protection(
    empty_db: sqlite3.Connection,
    tmp_db: sqlite3.Connection,
) -> None:
    # Pull a few real GDP observations from the seed-loaded tmp_db
    real_gdp = db.read_series(tmp_db, "FRED.GDP")[-5:]
    assert len(real_gdp) == 5

    run1 = db.start_fetch_run(empty_db, "live")
    f1 = db.record_raw_file(
        empty_db,
        run_id=run1,
        source_id="fred",
        url="https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDP",
        rel_path="data/raw/fred/GDP/test.csv",
        sha256="a" * 64,
        nbytes=123,
        http_status=200,
    )

    # Initial live insert
    st1 = db.upsert_observations(
        empty_db,
        "FRED.GDP",
        real_gdp,
        origin="live",
        file_id=f1,
        run_id=run1,
    )
    assert st1["inserted"] == 5
    assert st1["updated"] == 0
    assert st1["revised"] == []

    # Never-delete rule: incoming batch with only last 2 rows keeps earlier 3 rows
    # Revision logging: perturb latest row by +1.25 (> 1e-9), leave second-to-last unchanged (within 1e-12)
    d_prev, v_prev = real_gdp[-2]
    d_last, v_last = real_gdp[-1]
    revised_val = v_last + 1.25
    st2 = db.upsert_observations(
        empty_db,
        "FRED.GDP",
        [(d_prev, v_prev + 1e-12), (d_last, revised_val)],
        origin="live",
        file_id=f1,
        run_id=run1,
    )
    assert st2["inserted"] == 0
    assert st2["updated"] == 1
    assert st2["unchanged"] == 1
    assert len(st2["revised"]) == 1
    assert st2["revised"][0][0] == d_last
    assert st2["revised"][0][1] == pytest.approx(v_last)
    assert st2["revised"][0][2] == pytest.approx(revised_val)

    # All 5 rows still exist (never deleted)
    stored = db.read_series(empty_db, "FRED.GDP")
    assert len(stored) == 5
    assert stored[-1] == (d_last, revised_val)

    # Revision table recorded the change
    revs = empty_db.execute("SELECT * FROM revisions WHERE series_id = 'FRED.GDP'").fetchall()
    assert len(revs) == 1
    assert revs[0]["obs_date"] == d_last
    assert float(revs[0]["old_value"]) == pytest.approx(v_last)
    assert float(revs[0]["new_value"]) == pytest.approx(revised_val)

    # Seed upsert must NOT overwrite live rows
    st3 = db.upsert_observations(
        empty_db,
        "FRED.GDP",
        [(d_last, v_last)],
        origin="seed",
        file_id=None,
        run_id=None,
    )
    assert st3["updated"] == 0
    assert st3["unchanged"] == 1
    assert db.latest_obs(empty_db, "FRED.GDP") == (d_last, revised_val)


def test_upsert_rejects_non_finite_values(empty_db: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="Non-finite"):
        db.upsert_observations(
            empty_db,
            "FRED.GDP",
            [("2026-07-01", math.nan)],
            origin="seed",
            file_id=None,
            run_id=None,
        )


def test_read_series_filters_span_and_latest(tmp_db: sqlite3.Connection) -> None:
    sub = db.read_series(tmp_db, "FRED.GDP", start="2020-01-01", end="2020-10-01")
    assert [d for d, _ in sub] == ["2020-01-01", "2020-04-01", "2020-07-01", "2020-10-01"]

    span = db.series_span(tmp_db, "FRED.GDP")
    assert span is not None
    assert span[0] == "1947-01-01"
    assert span[1] >= "2026-07-01"
    assert span[2] >= 319

    lat = db.latest_obs(tmp_db, "FRED.GDP")
    assert lat is not None
    assert lat[0] == span[1]


def test_write_and_read_indicator_roundtrip(
    empty_db: sqlite3.Connection,
    tmp_db: sqlite3.Connection,
) -> None:
    sample_oas = db.read_series(tmp_db, "HY_OAS")[-3:]
    result_obj = {"id": "3-hy-oas", "as_of": sample_oas[-1][0], "regime": {"code": "NORMAL"}}

    db.write_indicator(empty_db, "3-hy-oas", {"oas": sample_oas}, result_obj, as_of=sample_oas[-1][0])
    assert db.read_indicator_metric(empty_db, "3-hy-oas", "oas") == sample_oas
    assert db.read_indicator_result(empty_db, "3-hy-oas") == result_obj

    # Rewriting replaces prior indicator_series rows cleanly
    shorter = sample_oas[-2:]
    db.write_indicator(empty_db, "3-hy-oas", {"oas": shorter}, result_obj, as_of=shorter[-1][0])
    assert db.read_indicator_metric(empty_db, "3-hy-oas", "oas") == shorter

    with pytest.raises(KeyError):
        db.read_indicator_result(empty_db, "nonexistent-indicator")
