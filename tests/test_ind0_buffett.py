"""Tests for Indicator #0: Buffett Indicator on real seed DB (§2.5.5, §6.1)."""

from __future__ import annotations

import pytest

from tracker import db, indicators
from tracker.indicators.math_stats import trend_dev_sigma


def test_ind0_buffett_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["0-buffett"]

    assert res["as_of"] == "2026-11-20"
    st = res["stats"]["ratio"]
    assert st["current_date"] == "2026-11-20"
    assert st["current"] == pytest.approx(208.9, abs=3.0)
    assert st["pct"] == pytest.approx(97.0, abs=1.0)
    assert st["z"] == pytest.approx(2.38, abs=0.15)

    sig = res["signals"]
    tr = sig["trend"]
    assert tr["t0"] == "1989-01-03"
    assert tr["b"] == pytest.approx(0.0283, abs=0.002)
    assert tr["resid_sd"] == pytest.approx(0.206, abs=0.015)
    assert sig["trend_dev_sigma"] == pytest.approx(0.89, abs=0.15)

    # Historical trend dev sigma landmarks (§2.5.5)
    ratio_map = dict(db.read_indicator_metric(tmp_db, "0-buffett", "ratio"))
    assert ratio_map["2000-03-24"] == pytest.approx(147.5, abs=5.0)
    assert ratio_map["2009-03-09"] == pytest.approx(47.5, abs=3.0)
    assert ratio_map["2021-11-08"] == pytest.approx(197.2, abs=6.0)
    assert trend_dev_sigma(tr, "2000-03-24", ratio_map["2000-03-24"]) == pytest.approx(2.86, abs=0.25)
    assert trend_dev_sigma(tr, "2009-03-09", ratio_map["2009-03-09"]) == pytest.approx(-3.86, abs=0.25)
    assert trend_dev_sigma(tr, "2021-11-08", ratio_map["2021-11-08"]) == pytest.approx(1.30, abs=0.25)

    # Scissors since first W5000 >= 2000-01-01
    sc = sig["scissors"]
    assert sc["base_date"] == "2000-01-03"
    assert sc["mktcap_multiple"] == pytest.approx(5.03, abs=0.15)
    assert sc["gdp_multiple"] == pytest.approx(3.30, abs=0.15)
    assert sig["abs_lines"] == [80, 120, 160, 200]

    # Regime
    assert res["regime"]["code"] == "EXTREME"
    assert res["regime"]["state"] == "TOP_ESCAPE"
    assert res["regime"]["badge_zh"].startswith("▲ 逃顶警戒 · ")

    # Series payload alignment & latest daily point appended
    w_grp = res["series"]["w"]
    assert w_grp["dates"][-1] == "2026-11-20"
    for k in ("ratio", "trend", "band_m2", "band_m1", "band_p1", "band_p2"):
        assert len(w_grp["values"][k]) == len(w_grp["dates"])
    q_grp = res["series"]["q"]
    assert len(q_grp["values"]["z1_ratio"]) == len(q_grp["dates"])
    assert len(q_grp["values"]["gdp_b"]) == len(q_grp["dates"])

    # Extremes
    peaks = [e for e in res["extremes"] if e["kind"] == "peak"]
    troughs = [e for e in res["extremes"] if e["kind"] == "trough"]
    assert len(peaks) == 6
    assert len(troughs) == 6
    assert peaks[0]["date"] == "2026-08-13"
    assert "2009-03-09" in [e["date"] for e in troughs]
    assert "2002-10-09" in [e["date"] for e in troughs]
