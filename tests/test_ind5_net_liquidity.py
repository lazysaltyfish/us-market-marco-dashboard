"""Tests for Indicator #5: Fed Net Liquidity on real seed DB (§2.5.5, §6.1)."""

from __future__ import annotations

import pytest

from tracker import indicators


def test_ind5_net_liquidity_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["5-net-liquidity"]

    assert res["as_of"] == "2026-11-18"
    st_nl = res["stats"]["netliq_b"]
    st_wa = res["stats"]["walcl_b"]
    st_tg = res["stats"]["tga_b"]
    st_rr = res["stats"]["rrp_b"]

    assert st_wa["current"] == pytest.approx(6741.5, abs=1.0)
    assert st_tg["current"] == pytest.approx(916.6, abs=1.0)
    assert st_rr["current"] == pytest.approx(0.3, abs=0.2)
    assert st_nl["current"] == pytest.approx(5824.5, abs=1.0)
    assert st_nl["max"]["date"] == "2021-09-15"
    assert st_nl["max"]["value"] == pytest.approx(7137.1, abs=1.0)

    assert res["regime"]["code"] == "STABLE"
    assert res["regime"]["state"] == "NEUTRAL"

    sig = res["signals"]
    assert sig["as_of"] == "2026-11-18"
    assert sig["chg_13w"] == pytest.approx(32.7, abs=0.5)
    assert sig["chg_52w"] == pytest.approx(212.3, abs=0.5)
    assert sig["yoy_pct"] == pytest.approx(3.8, abs=0.1)
    assert sig["rrp_peak"]["date"] == "2022-12-30"
    assert sig["rrp_peak"]["value"] == pytest.approx(2553.716, abs=0.05)

    cd = sig["components_delta"]
    for key in ("walcl_b", "tga_b", "rrp_b", "netliq_b"):
        assert set(cd[key].keys()) == {"latest", "d4w", "d13w"}
        assert cd[key]["d4w"] is not None
        assert cd[key]["d13w"] is not None
    # Net liquidity identity on latest & deltas
    assert cd["walcl_b"]["latest"] - cd["tga_b"]["latest"] - cd["rrp_b"]["latest"] == pytest.approx(
        cd["netliq_b"]["latest"], abs=1e-6
    )

    w_grp = res["series"]["w"]
    assert w_grp["dates"][0] == "2002-12-18"
    for k in ("walcl_b", "tga_b", "rrp_b", "netliq_b"):
        assert len(w_grp["values"][k]) == len(w_grp["dates"])
