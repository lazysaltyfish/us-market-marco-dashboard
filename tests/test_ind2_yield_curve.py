"""Tests for Indicator #2: Treasury Yield Curve Spreads on real seed DB (§2.5.5, §6.1)."""

from __future__ import annotations

import pytest

from tracker import indicators


def test_ind2_yield_curve_pinned_2026_11_20(tmp_db) -> None:
    results = indicators.compute_all(tmp_db, as_of="2026-11-20")
    res = results["2-yield-curve"]

    assert res["as_of"] == "2026-11-20"
    st_2y = res["stats"]["s10y2y"]
    st_3m = res["stats"]["s10y3m"]
    assert st_2y["current"] == pytest.approx(0.29, abs=0.01)
    assert st_3m["current"] == pytest.approx(0.60, abs=0.01)
    assert st_2y["mean"] == pytest.approx(0.995, abs=0.01)
    assert st_2y["std"] == pytest.approx(0.909, abs=0.01)
    assert st_2y["pct"] == pytest.approx(27.95, abs=0.2)
    assert st_3m["pct"] == pytest.approx(28.6, abs=0.3)

    # Regime & 4-stage stepper
    assert res["regime"]["code"] == "UNINVERTED_WATCH"
    assert res["regime"]["state"] == "TOP_ESCAPE"
    assert res["regime"]["stage"] == 4

    # Exact episodes table from §2.5.5
    eps_2y = res["signals"]["episodes"]["s10y2y"]
    assert [(e["start"], e["min_date"], e["neg_days"], e["uninvert"], e["confirm"]) for e in eps_2y] == [
        ("1988-12-13", "1989-03-28", 132, "1989-06-30", "1989-07-28"),
        ("2000-02-02", "2000-04-07", 227, "2000-12-29", "2001-01-29"),
        ("2006-06-08", "2006-11-15", 203, "2007-06-07", "2007-07-05"),
        ("2022-07-06", "2023-07-03", 539, "2024-09-06", "2024-10-03"),
    ]
    assert [e["spx_fwd"]["12m"] for e in eps_2y] == [13.1, -13.0, -8.7, 20.1]
    assert [e["recession_start"] for e in eps_2y] == ["1990-08-01", "2001-04-01", "2008-01-01", None]

    eps_3m = res["signals"]["episodes"]["s10y3m"]
    assert [(e["start"], e["min_date"], e["neg_days"], e["uninvert"], e["confirm"]) for e in eps_3m] == [
        ("1989-05-22", "1989-06-09", 60, "1989-08-28", "1989-09-25"),
        ("2000-07-07", "2001-01-02", 134, "2001-02-12", "2001-03-12"),
        ("2006-07-17", "2007-02-27", 218, "2007-05-30", "2007-06-26"),
        ("2019-05-13", "2019-08-28", 99, "2019-10-11", "2019-11-08"),
        ("2022-10-18", "2023-05-04", 535, "2024-12-13", "2025-01-13"),
        ("2025-02-26", "2025-04-04", 85, "2025-09-17", "2025-10-15"),
    ]
    assert [e["spx_fwd"]["12m"] for e in eps_3m] == [-8.7, -16.7, -8.5, 19.0, 12.6, 15.7]
    assert [e["recession_start"] for e in eps_3m] == [
        "1990-08-01",
        "2001-04-01",
        "2008-01-01",
        "2020-03-01",
        None,
        None,
    ]

    # Daily payload starts 1990-01-02
    d_grp = res["series"]["d"]
    assert d_grp["dates"][0] == "1990-01-02"
    for k in ("s10y2y", "s10y3m", "dgs10", "dgs2", "dgs3mo"):
        assert len(d_grp["values"][k]) == len(d_grp["dates"])
