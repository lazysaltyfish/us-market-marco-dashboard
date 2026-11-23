"""Tests for Indicator #4: VIX & Term Structure (VIX / VIX3M) on real seed DB (§2.5.5, §6.1)."""

from __future__ import annotations

import pytest

from tracker import indicators


def test_ind4_vix_term_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["4-vix-term"]

    assert res["as_of"] == "2026-11-20"
    st_ratio = res["stats"]["ratio"]
    st_vix = res["stats"]["vix"]
    st_vix3m = res["stats"]["vix3m"]

    assert st_vix["current"] == pytest.approx(35.89, abs=0.02)
    assert st_vix3m["current"] == pytest.approx(30.94, abs=0.02)
    assert st_ratio["current"] == pytest.approx(1.160, abs=0.002)
    assert st_vix["pct"] == pytest.approx(96.5, abs=0.3)
    assert st_vix["z"] == pytest.approx(2.14, abs=0.05)
    assert st_ratio["pct"] == pytest.approx(98.6, abs=0.3)

    # Landmarks in stats
    assert st_vix["max"]["date"] == "2020-03-16"
    assert st_vix["max"]["value"] == pytest.approx(82.69, abs=0.01)
    assert st_ratio["max"]["date"] == "2008-10-24"
    assert st_ratio["max"]["value"] == pytest.approx(1.431, abs=0.003)

    # Regime: active pending inverted panic
    assert res["regime"]["code"] == "INVERTED_PANIC"
    assert res["regime"]["state"] == "TACTICAL_ARMED"

    sig = res["signals"]
    washouts = sig["washouts"]
    assert len(washouts) == 33
    assert [w["signal_date"] for w in washouts[-4:]] == [
        "2025-04-25",
        "2026-03-10",
        "2026-03-31",
        "2026-11-09",
    ]
    assert washouts[-4]["peak_date"] == "2025-04-07"
    assert washouts[-4]["peak"] == pytest.approx(1.274, abs=0.002)
    assert washouts[-1]["peak"] == pytest.approx(1.103, abs=0.002)
    assert all("spx_close" in w and "spx_fwd" in w for w in washouts)

    pending = sig["pending"]
    assert pending is not None
    assert pending["arm_date"] == "2026-11-19"
    assert pending["peak_date"] == "2026-11-20"
    assert pending["peak"] == pytest.approx(1.160, abs=0.002)

    hs = sig["hit_stats"]
    assert hs["3m"]["n"] == 32
    assert hs["3m"]["win_rate"] == pytest.approx(75.0, abs=0.1)
    assert hs["3m"]["median"] == pytest.approx(5.75, abs=0.1)
    assert hs["12m"]["n"] == 30
    assert hs["12m"]["win_rate"] == pytest.approx(90.0, abs=0.1)
    assert hs["12m"]["median"] == pytest.approx(16.75, abs=0.1)

    # Payload starts 1990-01-02; vix3m & ratio are None before 2007-12-04
    d_grp = res["series"]["d"]
    assert d_grp["dates"][0] == "1990-01-02"
    assert d_grp["values"]["vix"][0] is not None
    assert d_grp["values"]["vix3m"][0] is None
    assert d_grp["values"]["ratio"][0] is None
    for k in ("vix", "vix3m", "ratio"):
        assert len(d_grp["values"][k]) == len(d_grp["dates"])
