"""Tests for Indicator #3: High-Yield OAS on real seed DB (§2.5.5, §6.1)."""

from __future__ import annotations

import pytest

from tracker import indicators


def test_ind3_hy_oas_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["3-hy-oas"]

    assert res["as_of"] == "2026-11-19"
    st = res["stats"]["oas"]
    assert st["current"] == pytest.approx(3.52, abs=0.01)
    assert st["pct"] == pytest.approx(27.3, abs=0.2)
    assert st["z"] == pytest.approx(-0.64, abs=0.02)
    assert st["mean"] == pytest.approx(5.146, abs=0.01)
    assert st["std"] == pytest.approx(2.531, abs=0.01)

    assert res["regime"]["code"] == "NORMAL"
    assert res["regime"]["state"] == "NEUTRAL"

    sig = res["signals"]
    assert sig["line_2sd"] == pytest.approx(10.21, abs=0.02)

    # Exact 5 crisis episodes from §2.5.5
    eps = sig["episodes"]
    assert len(eps) == 5
    assert [
        (e["arm_date"], e["peak"], e["peak_date"], e["turn_date"], e["end_date"], e["spx_fwd_from_turn"]["12m"])
        for e in eps
    ] == [
        ("2000-11-20", 11.20, "2002-10-10", "2002-11-18", "2003-07-08", 14.9),
        ("2008-03-10", 21.82, "2008-12-15", "2008-12-22", "2010-01-11", 28.3),
        ("2011-09-23", 9.10, "2011-10-04", "2011-10-21", "2012-02-29", 15.8),
        ("2016-01-20", 8.87, "2016-02-11", "2016-03-02", "2016-05-31", 19.9),
        ("2020-03-16", 10.87, "2020-03-23", "2020-03-26", "2020-06-03", 51.1),
    ]
    assert eps[0]["failed_turns"] == ["2001-02-01", "2001-11-15"]
    assert eps[1]["failed_turns"] == ["2008-04-22"]
    assert eps[0]["turn_value"] == pytest.approx(9.70, abs=0.01)
    assert eps[1]["turn_value"] == pytest.approx(20.18, abs=0.01)
    assert eps[4]["turn_value"] == pytest.approx(9.29, abs=0.01)

    # Distribution & radar signals
    dist = sig["distribution"]
    assert len(dist["buckets"]) == 6
    assert dist["current_bucket"] == 1
    assert sum(b["days"] for b in dist["buckets"]) == st["n"]
    assert sig["chg_20d"] is not None
    assert sig["chg_60d"] is not None
    assert sig["off_high_60d"] >= 0.0

    # Top peaks and troughs (§2.5.5)
    peaks = [e for e in res["extremes"] if e["kind"] == "peak"]
    troughs = [e for e in res["extremes"] if e["kind"] == "trough"]
    assert [(e["date"], round(e["value"], 2)) for e in peaks] == [
        ("2008-12-15", 21.82),
        ("2002-10-10", 11.20),
        ("2020-03-23", 10.87),
        ("2001-09-28", 10.25),
        ("2011-10-04", 9.10),
        ("2016-02-11", 8.87),
    ]
    assert troughs[0]["date"] == "2007-06-01"
    assert troughs[0]["value"] == pytest.approx(2.41, abs=0.01)

    # Provenance source note mentions Wayback archive + live FRED
    assert "web.archive.org" in res["sources"][0]["note_zh"]
    assert "fred.stlouisfed.org" in res["sources"][0]["note_zh"]
