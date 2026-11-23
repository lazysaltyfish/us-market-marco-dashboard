"""Pure math & statistics unit tests using synthetic_* inputs only (§6.1)."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from tracker.indicators.math_stats import (
    change_over,
    describe,
    eval_loglinear_trend,
    loglinear_trend,
    mean_std,
    percentile_rank,
    quantile,
    resample_last,
    topk_extremes,
    trend_dev_sigma,
    yoy,
)


def test_synthetic_mean_std() -> None:
    m, sd = mean_std([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0])
    assert m == pytest.approx(5.0)
    assert sd == pytest.approx(2.0)

    assert mean_std([42.0]) == (42.0, 0.0)
    assert mean_std([3.0, 3.0, 3.0]) == (3.0, 0.0)

    with pytest.raises(ValueError):
        mean_std([])


def test_synthetic_percentile_rank_edges_and_ties() -> None:
    synthetic_vals = [10.0, 20.0, 20.0, 30.0, 40.0]
    assert percentile_rank(synthetic_vals, 5.0) == pytest.approx(0.0)
    assert percentile_rank(synthetic_vals, 10.0) == pytest.approx(20.0)
    # Ties: both 20.0 values are <= 20.0 -> 3 / 5 = 60%
    assert percentile_rank(synthetic_vals, 20.0) == pytest.approx(60.0)
    assert percentile_rank(synthetic_vals, 40.0) == pytest.approx(100.0)
    assert percentile_rank(synthetic_vals, 99.0) == pytest.approx(100.0)

    with pytest.raises(ValueError):
        percentile_rank([], 1.0)


def test_synthetic_quantile() -> None:
    synthetic_vals = [50.0, 10.0, 40.0, 20.0, 30.0]
    assert quantile(synthetic_vals, 0.0) == 10.0
    assert quantile(synthetic_vals, 0.5) == 30.0
    assert quantile(synthetic_vals, 0.8) == 50.0
    assert quantile(synthetic_vals, 0.99) == 50.0

    with pytest.raises(ValueError):
        quantile([], 0.5)
    with pytest.raises(ValueError):
        quantile(synthetic_vals, -0.1)


def test_synthetic_describe_and_start_window() -> None:
    synthetic_series = [
        ("2020-01-01", 10.0),
        ("2021-01-01", 20.0),
        ("2022-01-01", 30.0),
        ("2023-01-01", 40.0),
    ]
    st = describe(synthetic_series)
    assert st["current"] == 40.0
    assert st["current_date"] == "2023-01-01"
    assert st["window_start"] == "2020-01-01"
    assert st["n"] == 4
    assert st["mean"] == pytest.approx(25.0)
    assert st["std"] == pytest.approx(math.sqrt(125.0))
    assert st["pct"] == pytest.approx(100.0)
    assert st["min"] == {"date": "2020-01-01", "value": 10.0}
    assert st["max"] == {"date": "2023-01-01", "value": 40.0}

    st_sub = describe(synthetic_series, start="2022-01-01")
    assert st_sub["n"] == 2
    assert st_sub["window_start"] == "2022-01-01"
    assert st_sub["mean"] == pytest.approx(35.0)


def test_synthetic_yoy() -> None:
    synthetic_monthly = [
        ("2020-01-01", 100.0),
        ("2020-02-01", 200.0),
        # 2020-03 missing on purpose
        ("2021-01-01", 150.0),
        ("2021-02-01", 150.0),
        ("2021-03-01", 300.0),
    ]
    res = yoy(synthetic_monthly)
    assert len(res) == 2
    assert res[0][0] == "2021-01-01"
    assert res[0][1] == pytest.approx(50.0)
    assert res[1][0] == "2021-02-01"
    assert res[1][1] == pytest.approx(-25.0)


def test_synthetic_change_over() -> None:
    synthetic_series = [("2024-01-01", 10.0), ("2024-01-02", 12.5), ("2024-01-03", 15.0)]
    assert change_over(synthetic_series, 0) == pytest.approx(0.0)
    assert change_over(synthetic_series, 1) == pytest.approx(2.5)
    assert change_over(synthetic_series, 2) == pytest.approx(5.0)
    assert change_over(synthetic_series, 3) is None


def test_synthetic_topk_extremes_separation() -> None:
    synthetic_series = [
        ("2020-01-01", 100.0),
        ("2020-02-01", 99.0),   # within 365d of 2020-01-01 -> rejected
        ("2021-01-05", 95.0),   # >= 365d from 2020-01-01 -> accepted
        ("2021-06-01", 10.0),
        ("2021-07-01", 12.0),   # within 365d of 2021-06-01 -> rejected for troughs
        ("2022-07-01", 15.0),   # >= 365d from 2021-06-01 -> accepted for troughs
    ]
    peaks = topk_extremes(synthetic_series, k=3, sep_days=365, kind="peak")
    assert [d for d, _ in peaks] == ["2020-01-01", "2021-01-05", "2022-07-01"]

    troughs = topk_extremes(synthetic_series, k=2, sep_days=365, kind="trough")
    assert [d for d, _ in troughs] == ["2021-06-01", "2022-07-01"]


def test_synthetic_loglinear_trend_exact_fit() -> None:
    a_true = 4.0
    b_true = 0.03
    t0 = date(2000, 1, 1)
    synthetic_series = []
    for yr in range(0, 20):
        d = t0 + timedelta(days=int(round(yr * 365.25)))
        t_yrs = (d - t0).days / 365.25
        synthetic_series.append((d.isoformat(), math.exp(a_true + b_true * t_yrs)))

    tr = loglinear_trend(synthetic_series)
    assert tr["t0"] == "2000-01-01"
    assert tr["a"] == pytest.approx(a_true, abs=1e-12)
    assert tr["b"] == pytest.approx(b_true, abs=1e-12)
    assert tr["resid_sd"] == pytest.approx(0.0, abs=1e-12)

    mid_d, mid_v = synthetic_series[10]
    assert eval_loglinear_trend(tr, mid_d) == pytest.approx(mid_v, rel=1e-12)
    assert trend_dev_sigma(tr, mid_d, mid_v) == 0.0

    # Non-positive values rejected
    with pytest.raises(ValueError):
        loglinear_trend([("2020-01-01", 1.0), ("2021-01-01", 0.0)])


def test_synthetic_resample_last() -> None:
    synthetic_daily = [
        ("2024-01-02", 1.0),  # ISO W01 Tue
        ("2024-01-05", 2.0),  # ISO W01 Fri
        ("2024-01-08", 3.0),  # ISO W02 Mon
        ("2024-01-31", 4.0),  # ISO W05 Wed, Jan end
        ("2024-02-02", 5.0),  # ISO W05 Fri, Feb
    ]
    w = resample_last(synthetic_daily, freq="W")
    assert w == [("2024-01-05", 2.0), ("2024-01-08", 3.0), ("2024-02-02", 5.0)]

    m = resample_last(synthetic_daily, freq="M")
    assert m == [("2024-01-31", 4.0), ("2024-02-02", 5.0)]
