"""Pure time alignment unit tests using synthetic_* inputs only (§6.1)."""

from __future__ import annotations

from tracker.indicators.alignment import (
    add_months,
    asof,
    asof_limited,
    month_end,
    quarter_start,
    step_quarterly,
)


def test_synthetic_quarter_start() -> None:
    assert quarter_start("2026-01-01") == "2026-01-01"
    assert quarter_start("2026-03-31") == "2026-01-01"
    assert quarter_start("2026-04-15") == "2026-04-01"
    assert quarter_start("2026-09-30") == "2026-07-01"
    assert quarter_start("2026-11-20") == "2026-10-01"


def test_synthetic_add_months_and_month_end() -> None:
    assert add_months("2020-01-31", 1) == "2020-02-29"  # leap year clamp
    assert add_months("2021-01-31", 1) == "2021-02-28"  # non-leap clamp
    assert add_months("2008-12-15", 3) == "2009-03-15"
    assert add_months("2008-12-15", 24) == "2010-12-15"
    assert month_end("2020-02-01") == "2020-02-29"
    assert month_end("2001-11-01") == "2001-11-30"


def test_synthetic_step_quarterly_no_interpolation() -> None:
    synthetic_gdp = [
        ("2025-01-01", 30000.0),
        ("2025-04-01", 30500.0),
        ("2025-07-01", 31000.0),
    ]
    fn = step_quarterly(synthetic_gdp)
    # Before first quarter -> None
    assert fn("2024-12-31") is None
    # Exact quarter start and mid-quarter stay constant (step, never interpolated)
    assert fn("2025-01-01") == 30000.0
    assert fn("2025-02-15") == 30000.0
    assert fn("2025-03-31") == 30000.0
    assert fn("2025-05-01") == 30500.0
    # Unpublished Q4 forward-fills latest published Q3
    assert fn("2025-11-20") == 31000.0
    assert fn("2026-02-01") == 31000.0


def test_synthetic_asof_and_asof_limited() -> None:
    synthetic_rrp = [
        ("2024-01-03", 100.0),
        ("2024-01-05", 120.0),
        ("2024-01-20", 150.0),
    ]
    fn = asof(synthetic_rrp)
    assert fn("2024-01-02") is None
    assert fn("2024-01-03") == 100.0
    assert fn("2024-01-04") == 100.0
    assert fn("2024-01-05") == 120.0
    assert fn("2024-01-19") == 120.0
    assert fn("2024-01-25") == 150.0

    lim = asof_limited(synthetic_rrp, max_days=5)
    assert lim("2024-01-02") is None
    assert lim("2024-01-10") == 120.0  # gap == 5 days -> allowed
    assert lim("2024-01-11") is None   # gap == 6 days -> None
    assert lim("2024-01-25") == 150.0  # gap == 5 days -> allowed
    assert lim("2024-01-26") is None
