"""Tests for Indicator #6: FINRA Margin Debt & point-in-time as_of isolation (§2.5.5, §6.1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracker import db, indicators
from tracker.fetchers.seed_loader import import_seeds
from tracker.fetchers.stitcher import rebuild_composites


def test_ind6_margin_debt_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["6-margin-debt"]

    assert res["as_of"] == "2026-10-01"
    st_debit = res["stats"]["debit_b"]
    st_mg = res["stats"]["margin_gdp"]
    st_yoy = res["stats"]["yoy"]

    assert st_debit["current"] == pytest.approx(1448.4, abs=0.5)
    assert st_mg["current"] == pytest.approx(4.388, abs=0.05)
    assert st_mg["pct"] == pytest.approx(99.2, abs=0.5)
    assert st_yoy["current"] == pytest.approx(22.4, abs=0.2)

    assert res["regime"]["code"] == "ROLLOVER"
    assert res["regime"]["state"] == "TOP_ESCAPE"

    sig = res["signals"]
    eps = sig["episodes"]
    assert len(eps) == 6
    assert [(e["arm"], e["peak_date"], e["rollover"]) for e in eps] == [
        ("1998-04-01", "1998-04-01", "1998-06-01"),
        ("1999-10-01", "2000-03-01", "2000-10-01"),
        ("2007-05-01", "2007-07-01", "2007-11-01"),
        ("2010-04-01", "2010-04-01", "2010-05-01"),
        ("2021-01-01", "2021-03-01", "2021-11-01"),
        ("2025-10-01", "2026-05-01", "2026-10-01"),
    ]
    assert eps[1]["peak"] == pytest.approx(80.5, abs=0.2)
    assert eps[1]["spx_fwd_from_rollover"]["12m"] == pytest.approx(-27.7, abs=0.2)
    assert eps[2]["peak"] == pytest.approx(62.6, abs=0.2)
    assert eps[2]["spx_fwd_from_rollover"]["12m"] == pytest.approx(-35.9, abs=0.2)
    assert eps[4]["peak"] == pytest.approx(71.6, abs=0.2)
    assert eps[4]["spx_fwd_from_rollover"]["12m"] == pytest.approx(-16.4, abs=0.2)
    assert eps[5]["peak"] == pytest.approx(53.7, abs=0.2)
    assert eps[5]["spx_fwd_from_rollover"]["12m"] is None

    assert sig["pending"] is None
    assert sig["peak_12m"]["date"] == "2026-05-01"
    assert sig["peak_12m"]["value"] == pytest.approx(53.7, abs=0.2)
    assert len(sig["prior_tops_margin_gdp"]) == 3
    assert [t["date"][:4] for t in sig["prior_tops_margin_gdp"]] == ["2000", "2007", "2021"]
    assert sig["free_credit_latest"]["date"] == "2026-10-01"
    assert sig["free_credit_latest"]["cash_b"] is not None
    assert sig["free_credit_latest"]["margin_b"] is not None

    # YoY historical troughs (§2.5.5)
    yoy_map = dict(db.read_indicator_metric(tmp_db, "6-margin-debt", "yoy"))
    assert yoy_map["2001-03-01"] == pytest.approx(-41.7, abs=0.3)
    assert yoy_map["2009-02-01"] == pytest.approx(-47.1, abs=0.3)
    assert yoy_map["2022-12-01"] == pytest.approx(-33.3, abs=0.3)

    # Monthly series: first 12 months have yoy=None
    m_grp = res["series"]["m"]
    assert m_grp["dates"][0] == "1997-01-01"
    assert all(v is None for v in m_grp["values"]["yoy"][:12])
    assert m_grp["values"]["yoy"][12] is not None
    for k in ("debit_b", "margin_gdp", "yoy"):
        assert len(m_grp["values"][k]) == len(m_grp["dates"])


def test_compute_all_point_in_time_as_of_truncation(tmp_path: Path, seed_dir: Path) -> None:
    """Verify as_of strictly truncates all inputs with zero future leakage (e.g. 2020-03-27)."""
    conn = db.connect(tmp_path / "pit.sqlite3")
    try:
        import_seeds(conn, seed_dir=seed_dir, stitch=False)
        rebuild_composites(conn)
        results = indicators.compute_all(conn, as_of="2020-03-27")

        for ind_id, res in results.items():
            assert res["as_of"] <= "2020-03-27", f"{ind_id} leaked future date {res['as_of']}"
            for grp in res["series"].values():
                assert grp["dates"][-1] <= "2020-03-27"

        # On 2020-03-27, HY OAS turned down on 2020-03-26 -> CRISIS_TURN / BOTTOM_BUY!
        assert results["3-hy-oas"]["regime"]["code"] == "CRISIS_TURN"
        assert results["3-hy-oas"]["regime"]["state"] == "BOTTOM_BUY"
        # Yield curve 10Y-3M uninverted 2019-10-11 (<540d before 2020-03-27) -> UNINVERTED_WATCH
        assert results["2-yield-curve"]["regime"]["code"] == "UNINVERTED_WATCH"
    finally:
        conn.close()
