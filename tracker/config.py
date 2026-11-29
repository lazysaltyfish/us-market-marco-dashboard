"""Configuration, canonical paths, series registry, and source definitions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def _env_backoff(name: str, default: tuple[float, ...]) -> tuple[float, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return tuple(float(part.strip()) for part in raw.split(",") if part.strip())


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SEED_DIR = DATA_DIR / "seed"
DB_PATH = DATA_DIR / "market_tracker.sqlite3"
DIST_DIR = ROOT / "dist"
WEB_DIR = ROOT / "web"
CONTENT_DIR = ROOT / "content"
SCHEMA_DIR = ROOT / "schemas"

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) us-market-tracker/1.0"
HTTP_CONNECT_TIMEOUT = _env_float("TRACKER_HTTP_CONNECT_TIMEOUT", 15.0)
HTTP_TIMEOUT = _env_float("TRACKER_HTTP_TIMEOUT", 30.0)
HTTP_RETRIES = _env_int("TRACKER_HTTP_RETRIES", 2)
HTTP_BACKOFF = _env_backoff("TRACKER_HTTP_BACKOFF", (2.0, 5.0))

FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
FRED_API_OBS_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_PAGE_URL = "https://fred.stlouisfed.org/series/{series}"
WAYBACK_HY_OAS_URL = (
    "https://web.archive.org/web/20251104204105id_/"
    "https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2"
)
SHILLER_LANDING_URL = "https://shillerdata.com/"
CBOE_VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
CBOE_VIX3M_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv"
FINRA_LANDING_URL = "https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics"
FINRA_FALLBACK_XLSX_URL = "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx"
YAHOO_CHART_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    "?period1=0&period2={period2}&interval=1d&events=history"
)
YAHOO_CHART_FALLBACK_URL = (
    "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
    "?period1=0&period2={period2}&interval=1d&events=history"
)
TREASURY_YIELD_CURVE_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value={year}&page&_format=csv"
)

# Canonical series registry (the ONLY keys used in observations.series_id)
SERIES: dict[str, dict[str, Any]] = {
    # Buffett Indicator & GDP
    "FRED.GDP": {
        "source_id": "fred",
        "title": "US Nominal Gross Domestic Product (SAAR)",
        "units": "USD bn SAAR",
        "freq": "Q",
        "source_url": FRED_PAGE_URL.format(series="GDP"),
        "notes": "Quarterly nominal GDP, seasonally adjusted annual rate, dated at quarter start.",
        "earliest_expected": "1947-01-01",
    },
    "FRED.NCBEILQ027S": {
        "source_id": "fred",
        "title": "Nonfinancial Corporate Business; Corporate Equities; Liability (Fed Z.1)",
        "units": "USD mn",
        "freq": "Q",
        "source_url": FRED_PAGE_URL.format(series="NCBEILQ027S"),
        "notes": "Fed Z.1 quarterly cross-check series for Buffett Indicator.",
        "earliest_expected": "1945-10-01",
    },
    "YAHOO.W5000": {
        "source_id": "yahoo",
        "title": "FT Wilshire 5000 Full Cap Price Index (^W5000)",
        "units": "index pts",
        "freq": "D",
        "source_url": "https://finance.yahoo.com/quote/%5EW5000/history",
        "notes": "Daily close; 1 index point ≈ US$1 billion of total US market cap.",
        "earliest_expected": "1989-01-03",
    },
    "YAHOO.GSPC": {
        "source_id": "yahoo",
        "title": "S&P 500 Index (^GSPC)",
        "units": "index pts",
        "freq": "D",
        "source_url": "https://finance.yahoo.com/quote/%5EGSPC/history",
        "notes": "Daily close benchmark; stored from 1985-01-01 onward.",
        "earliest_expected": "1985-01-02",
    },
    # Shiller CAPE & ECY
    "SHILLER.P": {
        "source_id": "shiller",
        "title": "Shiller S&P Composite Monthly Average Price",
        "units": "USD",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Monthly average close from Robert Shiller ie_data.xls.",
        "earliest_expected": "1871-01-01",
    },
    "SHILLER.D": {
        "source_id": "shiller",
        "title": "Shiller S&P Composite Dividend",
        "units": "USD",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Trailing 12-month dividend from Shiller ie_data.xls.",
        "earliest_expected": "1871-01-01",
    },
    "SHILLER.E": {
        "source_id": "shiller",
        "title": "Shiller S&P Composite Earnings",
        "units": "USD",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Trailing 12-month earnings from Shiller ie_data.xls.",
        "earliest_expected": "1871-01-01",
    },
    "SHILLER.CPI": {
        "source_id": "shiller",
        "title": "Shiller Consumer Price Index (CPI)",
        "units": "index",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Monthly CPI from Shiller ie_data.xls.",
        "earliest_expected": "1871-01-01",
    },
    "SHILLER.GS10": {
        "source_id": "shiller",
        "title": "Shiller 10-Year Treasury Constant Maturity Rate (GS10)",
        "units": "%",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Monthly 10Y Treasury yield (%) from Shiller ie_data.xls.",
        "earliest_expected": "1871-01-01",
    },
    "SHILLER.CAPE": {
        "source_id": "shiller",
        "title": "Shiller Cyclically Adjusted P/E Ratio (CAPE / P/E10)",
        "units": "x",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "CAPE ratio from Shiller ie_data.xls (col 12); latest months may be provisional.",
        "earliest_expected": "1881-01-01",
    },
    "SHILLER.ECY": {
        "source_id": "shiller",
        "title": "Shiller Excess CAPE Yield (ECY)",
        "units": "decimal",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Excess CAPE Yield stored in source-native decimal (col 16); multiply by 100 for %.",
        "earliest_expected": "1881-01-01",
    },
    "SHILLER.RET10": {
        "source_id": "shiller",
        "title": "Shiller 10-Year Annualized Real Stock Return (Forward)",
        "units": "decimal",
        "freq": "M",
        "source_url": SHILLER_LANDING_URL,
        "notes": "Forward 10-year annualized real total stock return in decimal (col 19).",
        "earliest_expected": "1871-01-01",
    },
    # Treasury Yield Spreads & Components
    "FRED.T10Y2Y": {
        "source_id": "fred",
        "title": "10-Year Treasury Constant Maturity Minus 2-Year (T10Y2Y)",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="T10Y2Y"),
        "notes": "Daily yield curve spread in percentage points.",
        "earliest_expected": "1976-06-01",
    },
    "FRED.T10Y3M": {
        "source_id": "fred",
        "title": "10-Year Treasury Constant Maturity Minus 3-Month (T10Y3M)",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="T10Y3M"),
        "notes": "Daily yield curve spread in percentage points.",
        "earliest_expected": "1982-01-04",
    },
    "FRED.DGS10": {
        "source_id": "fred",
        "title": "Market Yield on U.S. Treasury Securities at 10-Year Constant Maturity",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="DGS10"),
        "notes": "Daily 10Y Treasury yield (%).",
        "earliest_expected": "1962-01-02",
    },
    "FRED.DGS2": {
        "source_id": "fred",
        "title": "Market Yield on U.S. Treasury Securities at 2-Year Constant Maturity",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="DGS2"),
        "notes": "Daily 2Y Treasury yield (%).",
        "earliest_expected": "1976-06-01",
    },
    "FRED.DGS3MO": {
        "source_id": "fred",
        "title": "Market Yield on U.S. Treasury Securities at 3-Month Constant Maturity",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="DGS3MO"),
        "notes": "Daily 3M Treasury yield (%).",
        "earliest_expected": "1981-09-01",
    },
    "FRED.DFII10": {
        "source_id": "fred",
        "title": "Market Yield on U.S. Treasury Securities at 10-Year Constant Maturity, Inflation-Indexed (TIPS)",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="DFII10"),
        "notes": "Daily 10Y TIPS real yield (%), optional ECY_TIPS comparison.",
        "earliest_expected": "2003-01-02",
    },
    # High-Yield OAS (Live + Archive + Stitched Composite)
    "FRED.BAMLH0A0HYM2": {
        "source_id": "fred",
        "title": "ICE BofA US High Yield Index Option-Adjusted Spread (Live 3Y Window)",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="BAMLH0A0HYM2"),
        "notes": "Live FRED rolling 3-year window; old rows are never deleted.",
        "earliest_expected": "2023-11-21",
    },
    "ARCHIVE.BAMLH0A0HYM2": {
        "source_id": "wayback",
        "title": "ICE BofA US High Yield Index OAS (Wayback Archived FRED CSV 1996-2025)",
        "units": "%",
        "freq": "D",
        "source_url": WAYBACK_HY_OAS_URL,
        "notes": "One-shot archived copy of FRED BAMLH0A0HYM2 CSV (1996-12-31 to 2025-11-03).",
        "earliest_expected": "1996-12-31",
    },
    "HY_OAS": {
        "source_id": "stitch",
        "title": "ICE BofA US High Yield Index Option-Adjusted Spread (Stitched Composite)",
        "units": "%",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="BAMLH0A0HYM2"),
        "notes": "Composite stitched from ARCHIVE.BAMLH0A0HYM2 (< first FRED live) and FRED.BAMLH0A0HYM2.",
        "earliest_expected": "1996-12-31",
        "composite": True,
    },
    # VIX & Term Structure
    "CBOE.VIX": {
        "source_id": "cboe",
        "title": "CBOE Volatility Index (VIX Close)",
        "units": "index",
        "freq": "D",
        "source_url": CBOE_VIX_URL,
        "notes": "CBOE official daily VIX CLOSE column.",
        "earliest_expected": "1990-01-02",
    },
    "CBOE.VIX3M": {
        "source_id": "cboe",
        "title": "CBOE 3-Month Volatility Index (VIX3M Close)",
        "units": "index",
        "freq": "D",
        "source_url": CBOE_VIX3M_URL,
        "notes": "CBOE official daily VIX3M CLOSE column (from 2009-09-18).",
        "earliest_expected": "2009-09-18",
    },
    "FRED.VIXCLS": {
        "source_id": "fred",
        "title": "CBOE Volatility Index: VIX (FRED VIXCLS)",
        "units": "index",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="VIXCLS"),
        "notes": "FRED VIX close fallback / cross-check.",
        "earliest_expected": "1990-01-02",
    },
    "FRED.VXVCLS": {
        "source_id": "fred",
        "title": "CBOE S&P 500 3-Month Volatility Index (FRED VXVCLS)",
        "units": "index",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="VXVCLS"),
        "notes": "FRED VXV/VIX3M close (from 2007-12-04); stitched with CBOE.VIX3M.",
        "earliest_expected": "2007-12-04",
    },
    "VIX3M": {
        "source_id": "stitch",
        "title": "CBOE 3-Month Volatility Index (Stitched Composite)",
        "units": "index",
        "freq": "D",
        "source_url": CBOE_VIX3M_URL,
        "notes": "Composite stitched from FRED.VXVCLS (< first CBOE.VIX3M) and CBOE.VIX3M.",
        "earliest_expected": "2007-12-04",
        "composite": True,
    },
    # Fed Net Liquidity
    "FRED.WALCL": {
        "source_id": "fred",
        "title": "Federal Reserve Total Assets (H.4.1 Weekly Wednesday Level)",
        "units": "USD mn",
        "freq": "W",
        "source_url": FRED_PAGE_URL.format(series="WALCL"),
        "notes": "Weekly Wednesday level in millions of USD.",
        "earliest_expected": "2002-12-18",
    },
    "FRED.WTREGEN": {
        "source_id": "fred",
        "title": "U.S. Treasury General Account (H.4.1 Weekly Wednesday Level)",
        "units": "USD mn",
        "freq": "W",
        "source_url": FRED_PAGE_URL.format(series="WTREGEN"),
        "notes": "Weekly Wednesday level in millions of USD.",
        "earliest_expected": "2002-12-18",
    },
    "FRED.RRPONTSYD": {
        "source_id": "fred",
        "title": "Overnight Reverse Repurchase Agreements: Total Securities Sold by the Fed",
        "units": "USD bn",
        "freq": "D",
        "source_url": FRED_PAGE_URL.format(series="RRPONTSYD"),
        "notes": "Daily business-day accepted volume in billions of USD.",
        "earliest_expected": "2003-02-07",
    },
    # FINRA Margin Debt
    "FINRA.DEBIT": {
        "source_id": "finra",
        "title": "FINRA Debit Balances in Customers' Securities Margin Accounts",
        "units": "USD mn",
        "freq": "M",
        "source_url": FINRA_LANDING_URL,
        "notes": "Monthly margin debt in millions of USD (pre-2010-02 NYSE-collected).",
        "earliest_expected": "1997-01-01",
    },
    "FINRA.FREE_CASH": {
        "source_id": "finra",
        "title": "FINRA Free Credit Balances in Customers' Cash Accounts",
        "units": "USD mn",
        "freq": "M",
        "source_url": FINRA_LANDING_URL,
        "notes": "Monthly cash-account free credit balances in millions of USD.",
        "earliest_expected": "1997-01-01",
    },
    "FINRA.FREE_MARGIN": {
        "source_id": "finra",
        "title": "FINRA Free Credit Balances in Customers' Securities Margin Accounts",
        "units": "USD mn",
        "freq": "M",
        "source_url": FINRA_LANDING_URL,
        "notes": "Monthly margin-account free credit balances in millions of USD (from 2010-02).",
        "earliest_expected": "2010-02-01",
    },
    # NBER Recession Indicator
    "FRED.USREC": {
        "source_id": "fred",
        "title": "NBER based Recession Indicators for the United States",
        "units": "0/1",
        "freq": "M",
        "source_url": FRED_PAGE_URL.format(series="USREC"),
        "notes": "Monthly binary recession indicator; stored from 1985-01-01 onward.",
        "earliest_expected": "1985-01-01",
    },
}

COMPOSITE_SERIES: tuple[str, ...] = tuple(
    sid for sid, meta in SERIES.items() if meta.get("composite")
)

SEED_SERIES: tuple[str, ...] = tuple(
    sid for sid, meta in SERIES.items() if not meta.get("composite")
)

FRED_SERIES_IDS: tuple[str, ...] = (
    "GDP",
    "NCBEILQ027S",
    "T10Y2Y",
    "T10Y3M",
    "DGS10",
    "DGS2",
    "DGS3MO",
    "DFII10",
    "BAMLH0A0HYM2",
    "VIXCLS",
    "VXVCLS",
    "WALCL",
    "WTREGEN",
    "RRPONTSYD",
    "USREC",
)

# Default fetch job order per §2.1
DEFAULT_FETCH_ORDER: tuple[str, ...] = ("fred", "cboe", "yahoo", "shiller", "finra", "wayback")

# Sources registry (fetch metadata; callables wired in tracker.fetchers)
SOURCES: dict[str, dict[str, Any]] = {
    "fred": {
        "id": "fred",
        "urls": [FRED_CSV_URL.format(series=s) for s in FRED_SERIES_IDS],
        "expect": "csv",
        "conditional": False,
        "series": [f"FRED.{s}" for s in FRED_SERIES_IDS],
    },
    "cboe": {
        "id": "cboe",
        "urls": [CBOE_VIX_URL, CBOE_VIX3M_URL],
        "expect": "csv",
        "conditional": False,
        "series": ["CBOE.VIX", "CBOE.VIX3M"],
    },
    "yahoo": {
        "id": "yahoo",
        "urls": [
            "https://query1.finance.yahoo.com/v8/finance/chart/%5EW5000",
            "https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC",
        ],
        "expect": "json",
        "conditional": False,
        "series": ["YAHOO.W5000", "YAHOO.GSPC"],
    },
    "shiller": {
        "id": "shiller",
        "urls": [SHILLER_LANDING_URL],
        "expect": "xls",
        "conditional": True,
        "series": [
            "SHILLER.P",
            "SHILLER.D",
            "SHILLER.E",
            "SHILLER.CPI",
            "SHILLER.GS10",
            "SHILLER.CAPE",
            "SHILLER.ECY",
            "SHILLER.RET10",
        ],
    },
    "finra": {
        "id": "finra",
        "urls": [FINRA_LANDING_URL, FINRA_FALLBACK_XLSX_URL],
        "expect": "xlsx",
        "conditional": True,
        "series": ["FINRA.DEBIT", "FINRA.FREE_CASH", "FINRA.FREE_MARGIN"],
    },
    "wayback": {
        "id": "wayback",
        "urls": [WAYBACK_HY_OAS_URL],
        "expect": "csv",
        "conditional": False,
        "series": ["ARCHIVE.BAMLH0A0HYM2"],
    },
    "treasury": {
        "id": "treasury",
        "urls": [TREASURY_YIELD_CURVE_URL],
        "expect": "csv",
        "conditional": False,
        "series": [],
        "optional": True,
    },
}
