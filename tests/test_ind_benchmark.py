"""Tests for S&P 500 benchmark, forward returns, and NBER recession bands on real seed DB."""

from __future__ import annotations

import json

import pytest

from tracker import db
from tracker.indicators.benchmark import compute_benchmark, recession_bands


def test_benchmark_real_seed_data(tmp_db) -> None:
    payload, helper = compute_benchmark(tmp_db, as_of="2026-11-20")

    assert payload["schema_version"] == 1
    assert payload["id"] == "spx"
    assert payload["as_of"] == "2026-11-20"
    assert payload["d"]["dates"][0] == "1989-01-03"
    assert len(payload["d"]["dates"]) == len(payload["d"]["close"]) == len(payload["d"]["drawdown_pct"])
    assert max(payload["d"]["drawdown_pct"]) <= 0.0

    # Verified landmarks (§2.B data-sources.md & §3.4)
    assert helper.spx_close_asof("2009-03-09") == pytest.approx(676.53, abs=0.02)
    assert helper.spx_close_asof("2007-10-09") == pytest.approx(1565.15, abs=0.02)
    assert helper.spx_close_asof("2008-12-15") == pytest.approx(868.57, abs=0.05)
    assert payload["ath"]["date"] == "2026-10-06"
    assert payload["ath"]["close"] == pytest.approx(7818.93, abs=0.05)

    # §3.3 example forward returns on 2008-12-15
    fwd = helper.spx_fwd_map("2008-12-15", (3, 6, 12, 24))
    assert fwd["3m"] == pytest.approx(-13.2, abs=0.2)
    assert fwd["6m"] == pytest.approx(6.3, abs=0.2)
    assert fwd["12m"] == pytest.approx(27.6, abs=0.2)
    assert fwd["24m"] == pytest.approx(42.2, abs=0.2)

    # Future target past as_of returns None
    assert helper.spx_fwd_return("2026-11-01", 3) is None

    # Monthly benchmark dates stamped YYYY-MM-01
    assert all(d.endswith("-01") for d in payload["m"]["dates"])

    # Persisted to benchmark_result table
    row = tmp_db.execute("SELECT result_json FROM benchmark_result WHERE id = 1").fetchone()
    assert row is not None
    stored = json.loads(row["result_json"])
    assert stored["as_of"] == "2026-11-20"


def test_recession_bands_real_seed(tmp_db) -> None:
    usrec = db.read_series(tmp_db, "FRED.USREC", end="2026-11-20")
    bands = recession_bands(usrec)
    assert bands == [
        {"start": "1990-08-01", "end": "1991-03-31"},
        {"start": "2001-04-01", "end": "2001-11-30"},
        {"start": "2008-01-01", "end": "2009-06-30"},
        {"start": "2020-03-01", "end": "2020-04-30"},
    ]
