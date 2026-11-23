"""Tests for Indicator #1: Shiller CAPE & ECY on real seed DB (§2.5.5, §6.1)."""

from __future__ import annotations

import pytest

from tracker import db, indicators


def test_ind1_shiller_ecy_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["1-shiller-ecy"]

    assert res["as_of"] == "2026-11-01"

    st_ecy = res["stats"]["ecy"]
    st_ecy90 = res["stats"]["ecy@1990"]
    st_cape = res["stats"]["cape"]
    st_cape90 = res["stats"]["cape@1990"]

    assert st_cape["current"] == pytest.approx(39.37, abs=0.5)
    assert st_ecy["current"] == pytest.approx(1.13, abs=0.15)
    assert st_cape["pct"] == pytest.approx(98.3, abs=1.0)
    assert st_cape90["pct"] == pytest.approx(93.5, abs=1.5)
    assert st_ecy["pct"] == pytest.approx(20.3, abs=1.0)
    assert st_ecy90["pct"] == pytest.approx(17.8, abs=1.5)
    assert st_cape["max"]["date"] == "1999-12-01"
    assert st_cape["max"]["value"] == pytest.approx(44.20, abs=0.5)

    # Regime
    assert res["regime"]["code"] == "BUBBLE"
    assert res["regime"]["state"] == "TOP_ESCAPE"

    # Historical ECY landmarks (§2.5.5)
    ecy_map = dict(db.read_indicator_metric(tmp_db, "1-shiller-ecy", "ecy"))
    assert ecy_map["2000-01-01"] == pytest.approx(-1.52, abs=0.25)
    assert ecy_map["2009-03-01"] == pytest.approx(7.26, abs=0.25)
    assert ecy_map["2011-09-01"] == pytest.approx(5.54, abs=0.25)
    assert ecy_map["2020-03-01"] == pytest.approx(4.88, abs=0.25)
    assert ecy_map["2020-03-01"] < 5.0
    assert ecy_map["2022-10-01"] == pytest.approx(2.28, abs=0.25)
    assert ecy_map["2023-10-01"] == pytest.approx(1.47, abs=0.25)

    # Signals: provisional months, notes, decomposition, fwd10_by_bucket
    sig = res["signals"]
    assert "2026-11-01" in sig["provisional_months"]
    assert len(sig["shiller_notes"]) >= 1
    decomp = sig["decomp_latest"]
    assert decomp["earnings_yield"] - decomp["real10"] == pytest.approx(decomp["ecy"], abs=1e-6)
    assert sig["ecy_tips_latest"] is not None

    # Verify fwd10_by_bucket against §2.5.5 exact counts & means
    by_key = {(b["window_start"], b["bucket"]): b for b in sig["fwd10_by_bucket"]}
    assert by_key[("1881-01-01", "<1.5")]["n"] == 405
    assert by_key[("1881-01-01", "<1.5")]["mean_pct"] == pytest.approx(4.06, abs=0.05)
    assert by_key[("1881-01-01", "1.5–3")]["n"] == 330
    assert by_key[("1881-01-01", "1.5–3")]["mean_pct"] == pytest.approx(4.58, abs=0.05)
    assert by_key[("1881-01-01", "3–5")]["n"] == 260
    assert by_key[("1881-01-01", "3–5")]["mean_pct"] == pytest.approx(6.66, abs=0.05)
    assert by_key[("1881-01-01", "≥5")]["n"] == 636
    assert by_key[("1881-01-01", "≥5")]["mean_pct"] == pytest.approx(9.58, abs=0.05)

    assert by_key[("1950-01-01", "<1.5")]["n"] == 138
    assert by_key[("1950-01-01", "<1.5")]["mean_pct"] == pytest.approx(0.99, abs=0.05)
    assert by_key[("1950-01-01", "1.5–3")]["n"] == 223
    assert by_key[("1950-01-01", "1.5–3")]["mean_pct"] == pytest.approx(4.56, abs=0.05)
    assert by_key[("1950-01-01", "3–5")]["n"] == 161
    assert by_key[("1950-01-01", "3–5")]["mean_pct"] == pytest.approx(8.93, abs=0.05)
    assert by_key[("1950-01-01", "≥5")]["n"] == 281
    assert by_key[("1950-01-01", "≥5")]["mean_pct"] == pytest.approx(10.75, abs=0.05)

    # Monthly series group alignment & null before 2003 for ecy_tips
    m_grp = res["series"]["m"]
    assert m_grp["dates"][0] == "1881-01-01"
    assert m_grp["values"]["ecy_tips"][0] is None
    for k in ("ecy", "cape", "real10", "ecy_tips"):
        assert len(m_grp["values"][k]) == len(m_grp["dates"])

    # Extremes include both ecy and cape (6 peaks + 6 troughs each)
    ecy_ext = [e for e in res["extremes"] if e["metric"] == "ecy"]
    cape_ext = [e for e in res["extremes"] if e["metric"] == "cape"]
    assert len(ecy_ext) == 12
    assert len(cape_ext) == 12
