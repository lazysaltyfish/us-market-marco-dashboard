"""Live public data source verification tests (`pytest -m live`)."""

from __future__ import annotations

import json
import time

import pytest

from tracker.config import (
    CBOE_VIX3M_URL,
    CBOE_VIX_URL,
    FINRA_LANDING_URL,
    FRED_CSV_URL,
    SHILLER_LANDING_URL,
    WAYBACK_HY_OAS_URL,
    YAHOO_CHART_URL,
)
from tracker.fetchers import http_client
from tracker.fetchers.cboe_csv import parse_cboe_csv
from tracker.fetchers.finra_xlsx import find_xlsx_url, parse_margin_xlsx
from tracker.fetchers.fred_csv import parse_fred_csv
from tracker.fetchers.shiller_xls import find_xls_url, parse_ie_data
from tracker.fetchers.wayback import parse_archived_hy_oas
from tracker.fetchers.yahoo_chart import parse_chart_json

pytestmark = pytest.mark.live


def test_live_fred_csv_headers_and_parse() -> None:
    for series_id in ("T10Y2Y", "GDP", "BAMLH0A0HYM2"):
        resp = http_client.get(FRED_CSV_URL.format(series=series_id), source_id="fred", expect="csv")
        assert isinstance(resp, http_client.FetchResponse)
        rows = parse_fred_csv(resp.content, expected_id=series_id)
        assert len(rows) > 250


def test_live_wayback_hy_oas_archive() -> None:
    resp = http_client.get(WAYBACK_HY_OAS_URL, source_id="wayback", expect="csv")
    assert isinstance(resp, http_client.FetchResponse)
    rows = parse_archived_hy_oas(resp.content)
    assert rows[0][0] == "1996-12-31"
    assert len(rows) >= 7500


def test_live_cboe_vix_and_vix3m() -> None:
    for url, min_rows in ((CBOE_VIX_URL, 9000), (CBOE_VIX3M_URL, 4000)):
        resp = http_client.get(url, source_id="cboe", expect="csv")
        assert isinstance(resp, http_client.FetchResponse)
        rows = parse_cboe_csv(resp.content)
        assert len(rows) >= min_rows


def test_live_shiller_scrape_and_xls_magic() -> None:
    landing = http_client.get(SHILLER_LANDING_URL, source_id="shiller", expect="html")
    assert isinstance(landing, http_client.FetchResponse)
    xls_url = find_xls_url(landing.content.decode("utf-8", errors="replace"))
    assert "ie_data.xls" in xls_url

    resp = http_client.get(xls_url, source_id="shiller", expect="xls")
    assert isinstance(resp, http_client.FetchResponse)
    assert resp.content.startswith(b"\xd0\xcf\x11\xe0")
    series_map, notes, provisional = parse_ie_data(resp.content)
    assert len(series_map["SHILLER.CAPE"]) >= 1750
    assert len(provisional) >= 1


def test_live_finra_scrape_and_xlsx_magic() -> None:
    landing = http_client.get(FINRA_LANDING_URL, source_id="finra", expect="html")
    assert isinstance(landing, http_client.FetchResponse)
    xlsx_url = find_xlsx_url(landing.content.decode("utf-8", errors="replace"), fallback=False)
    assert xlsx_url.endswith("margin-statistics.xlsx")

    resp = http_client.get(xlsx_url, source_id="finra", expect="xlsx")
    assert isinstance(resp, http_client.FetchResponse)
    assert resp.content.startswith(b"PK\x03\x04")
    series_map = parse_margin_xlsx(resp.content)
    assert len(series_map["FINRA.DEBIT"]) >= 350


def test_live_yahoo_w5000_and_gspc_bars() -> None:
    period2 = int(time.time()) + 86400
    for symbol in ("%5EW5000", "%5EGSPC"):
        url = YAHOO_CHART_URL.format(symbol=symbol, period2=period2)
        resp = http_client.get(url, source_id="yahoo", expect="json")
        assert isinstance(resp, http_client.FetchResponse)
        rows = parse_chart_json(json.loads(resp.content.decode("utf-8")))
        assert len(rows) > 9000
