"""Unit tests for all fetcher parsers, content guards, and offline --from-raw round-trip."""

from __future__ import annotations

import gzip
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl
import pytest
import xlrd

from tracker import db
from tracker.config import RAW_DIR
from tracker.fetchers import fetch_all, http_client, raw_store
from tracker.fetchers.cboe_csv import parse_cboe_csv
from tracker.fetchers.finra_xlsx import find_xlsx_url, parse_margin_xlsx
from tracker.fetchers.fred_csv import build_fred_api_url, fetch_fred, parse_fred_csv, parse_fred_json
from tracker.fetchers.shiller_xls import find_xls_url, parse_ie_data
from tracker.fetchers.treasury import parse_treasury_csv
from tracker.fetchers.wayback import parse_archived_hy_oas
from tracker.fetchers.yahoo_chart import parse_chart_json


def test_http_validate_content_guards() -> None:
    http_client.validate_content(b"observation_date,GDP\n2026-07-01,33010.036\n", expect="csv")
    http_client.validate_content(gzip.compress(b"observation_date,GDP\n2026-07-01,33010.036\n"), expect="csv")
    http_client.validate_content(b"\xd0\xcf\x11\xe0dummy", expect="xls")
    http_client.validate_content(b"PK\x03\x04dummy", expect="xlsx")
    http_client.validate_content(b'{"chart":{"result":[]}}', expect="json")
    http_client.validate_content(b"<!DOCTYPE html><html><body>ok</body></html>", expect="html")

    with pytest.raises(http_client.FetchError):
        http_client.validate_content(b"<html><body>404</body></html>", expect="csv")
    with pytest.raises(http_client.FetchError):
        http_client.validate_content(b"no_commas_here\n123\n", expect="csv")
    with pytest.raises(http_client.FetchError):
        http_client.validate_content(b"NOT_XLS", expect="xls")
    with pytest.raises(http_client.FetchError):
        http_client.validate_content(b"NOT_XLSX", expect="xlsx")
    with pytest.raises(http_client.FetchError):
        http_client.validate_content(b"[1, 2, 3]", expect="json")
    with pytest.raises(http_client.FetchError):
        http_client.validate_content(b"plain text", expect="html")


def test_parse_fred_csv_real_format_and_strictness(tmp_db: sqlite3.Connection) -> None:
    rows = db.read_series(tmp_db, "FRED.T10Y2Y")[-10:]
    lines = ["observation_date,T10Y2Y", "2026-11-11,", "2026-11-12,."]
    for d, v in rows:
        lines.append(f"{d},{v}")
    csv_text = "\n".join(lines) + "\n"

    parsed = parse_fred_csv(csv_text, expected_id="T10Y2Y")
    assert parsed == rows

    # Legacy DATE header + gzipped bytes
    legacy = csv_text.replace("observation_date,T10Y2Y", "DATE,T10Y2Y")
    assert parse_fred_csv(gzip.compress(legacy.encode("utf-8")), expected_id="T10Y2Y") == rows

    # min_date filter
    cutoff = rows[5][0]
    assert parse_fred_csv(csv_text, min_date=cutoff) == rows[5:]

    # Strict header rejections
    with pytest.raises(ValueError):
        parse_fred_csv("bad_col,T10Y2Y\n2026-11-20,0.29\n")
    with pytest.raises(ValueError):
        parse_fred_csv(csv_text, expected_id="WRONG_ID")


def test_parse_archived_hy_oas_gzip_and_bounds(tmp_db: sqlite3.Connection) -> None:
    arch = db.read_series(tmp_db, "ARCHIVE.BAMLH0A0HYM2")
    body_lines = ["observation_date,BAMLH0A0HYM2"] + [f"{d},{v}" for d, v in arch]
    gz = gzip.compress(("\n".join(body_lines) + "\n").encode("utf-8"))

    parsed = parse_archived_hy_oas(gz)
    assert len(parsed) == len(arch)
    assert parsed[0][0] == "1996-12-31"
    assert parsed[-1][0] >= "2025-11-03"

    # Truncated archive must fail loudly
    short_csv = "observation_date,BAMLH0A0HYM2\n" + "\n".join(f"{d},{v}" for d, v in arch[-100:])
    with pytest.raises(ValueError, match="too short"):
        parse_archived_hy_oas(short_csv)


def test_parse_cboe_csv_mmddyyyy_and_header_strictness(tmp_db: sqlite3.Connection) -> None:
    vix = db.read_series(tmp_db, "CBOE.VIX")[-10:]
    lines = ["DATE,OPEN,HIGH,LOW,CLOSE"]
    for d, v in vix:
        dt = datetime.strptime(d, "%Y-%m-%d").strftime("%m/%d/%Y")
        lines.append(f"{dt},{v},{v},{v},{v}")
    lines.append("11/21/2026,,,,")  # blank close skipped
    parsed = parse_cboe_csv("\n".join(lines) + "\n")
    assert parsed == vix

    with pytest.raises(ValueError, match="Unexpected CBOE CSV header"):
        parse_cboe_csv("Date,Close\n11/20/2026,35.89\n")


def test_parse_yahoo_chart_json_offset_nulls_dedupe_and_intraday_drop(tmp_db: sqlite3.Connection) -> None:
    gspc = db.read_series(tmp_db, "YAHOO.GSPC")[-5:]
    # Build realistic Yahoo v8 chart JSON from real ^GSPC closes with gmtoffset=-18000 (EST)
    gmtoffset = -18000
    timestamps: list[int] = []
    closes: list[float | None] = []
    for d, v in gspc:
        dt = datetime.strptime(d, "%Y-%m-%d").replace(hour=14, minute=30, tzinfo=timezone.utc)
        timestamps.append(int(dt.timestamp()))
        closes.append(v)

    # Inject a null close bar and a duplicate bar for the last date keeping last
    last_dt = datetime.strptime(gspc[-1][0], "%Y-%m-%d").replace(hour=19, minute=0, tzinfo=timezone.utc)
    timestamps.insert(2, int(last_dt.timestamp()) - 86400 * 10)
    closes.insert(2, None)
    timestamps.append(int(last_dt.timestamp()))
    closes.append(gspc[-1][1])

    obj = {
        "chart": {
            "result": [
                {
                    "meta": {"gmtoffset": gmtoffset, "regularMarketTime": timestamps[-1]},
                    "timestamp": timestamps,
                    "indicators": {"quote": [{"close": closes}]},
                }
            ],
            "error": None,
        }
    }

    # After 16:30 NY on the last bar's date (21:35 UTC = 16:35 EST) -> keep last bar
    after_close_utc = datetime.strptime(gspc[-1][0], "%Y-%m-%d").replace(
        hour=21, minute=35, tzinfo=timezone.utc
    )
    assert parse_chart_json(obj, now_utc=after_close_utc) == gspc

    # Before 16:30 NY on the last bar's date (19:00 UTC = 14:00 EST) -> drop intraday partial bar
    intraday_utc = datetime.strptime(gspc[-1][0], "%Y-%m-%d").replace(
        hour=19, minute=0, tzinfo=timezone.utc
    )
    assert parse_chart_json(obj, now_utc=intraday_utc) == gspc[:-1]


def test_shiller_find_url_and_parse_date_provisional_and_headers(
    tmp_db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample_html = (
        '<html><body><a href="//img1.wsimg.com/blobby/go/abc/downloads/def/ie_data.xls?ver=123">Data</a></body></html>'
    )
    assert find_xls_url(sample_html) == "https://img1.wsimg.com/blobby/go/abc/downloads/def/ie_data.xls?ver=123"
    with pytest.raises(ValueError):
        find_xls_url("<html><body>no link</body></html>")

    # Build an xlrd-compatible sheet stub populated exclusively with REAL Shiller seed rows
    # specifically verifying 2026.01 -> Jan, 2026.1 -> October, 2026.11 -> Nov + provisional detection
    real_dates = ["2026-01-01", "2026-09-01", "2026-10-01", "2026-11-01"]
    col_series = {
        1: dict(db.read_series(tmp_db, "SHILLER.P")),
        2: dict(db.read_series(tmp_db, "SHILLER.D")),
        3: dict(db.read_series(tmp_db, "SHILLER.E")),
        4: dict(db.read_series(tmp_db, "SHILLER.CPI")),
        6: dict(db.read_series(tmp_db, "SHILLER.GS10")),
        12: dict(db.read_series(tmp_db, "SHILLER.CAPE")),
        16: dict(db.read_series(tmp_db, "SHILLER.ECY")),
        19: dict(db.read_series(tmp_db, "SHILLER.RET10")),
    }

    class _FakeCell:
        def __init__(self, val: Any):
            if val is None or val == "":
                self.ctype = xlrd.XL_CELL_EMPTY
                self.value = ""
            elif isinstance(val, (int, float)):
                self.ctype = xlrd.XL_CELL_NUMBER
                self.value = float(val)
            else:
                self.ctype = xlrd.XL_CELL_TEXT
                self.value = str(val)

    class _FakeSheet:
        def __init__(self, grid: list[list[Any]]):
            self._grid = grid
            self.nrows = len(grid)
            self.ncols = max(len(r) for r in grid)

        def cell(self, r: int, c: int) -> _FakeCell:
            row = self._grid[r]
            return _FakeCell(row[c] if c < len(row) else "")

        def cell_value(self, r: int, c: int) -> Any:
            return self.cell(r, c).value

    class _FakeBook:
        def __init__(self, sheet: _FakeSheet):
            self._sheet = sheet

        def sheet_names(self) -> list[str]:
            return ["Disclaimer", "Data"]

        def sheet_by_name(self, name: str) -> _FakeSheet:
            assert name == "Data"
            return self._sheet

    grid: list[list[Any]] = [[""] * 20 for _ in range(8)]
    grid[6][16] = "Excess CAPE"
    grid[7][12] = "CAPE"
    grid[7][16] = "Yield"

    # Encode dates as Shiller float YYYY.MM (notice 2026.10 == float 2026.1!)
    for iso_d in real_dates:
        y, m, _ = (int(p) for p in iso_d.split("-"))
        shiller_num = float(f"{y}.{m:02d}")
        row = [""] * 20
        row[0] = shiller_num
        for col_idx, mapping in col_series.items():
            if iso_d in mapping:
                row[col_idx] = mapping[iso_d]
        grid.append(row)

    # Add authentic trailing footnote row
    note_row = [""] * 20
    note_row[1] = "Nov price is Nov 12th close"
    note_row[4] = "Oct/Nov CPI estimated"
    grid.append(note_row)

    monkeypatch.setattr(xlrd, "open_workbook", lambda file_contents: _FakeBook(_FakeSheet(grid)))
    series_map, notes, provisional = parse_ie_data(b"\xd0\xcf\x11\xe0")
    assert [d for d, _ in series_map["SHILLER.CAPE"]] == real_dates
    assert provisional == {"2026-10-01", "2026-11-01"}
    assert notes == ["Nov price is Nov 12th close", "Oct/Nov CPI estimated"]

    # Header move must fail loudly
    bad_grid = [list(r) for r in grid]
    bad_grid[7][12] = "MOVED"
    monkeypatch.setattr(xlrd, "open_workbook", lambda file_contents: _FakeBook(_FakeSheet(bad_grid)))
    with pytest.raises(ValueError, match="header mismatch"):
        parse_ie_data(b"\xd0\xcf\x11\xe0")


def test_parse_real_raw_shiller_xls_if_present() -> None:
    raw_xls = RAW_DIR / "shiller" / "ie_data" / "latest.xls"
    if not raw_xls.exists():
        pytest.skip("raw Shiller xls snapshot not present in data/raw")
    series_map, notes, provisional = parse_ie_data(raw_xls.read_bytes())
    assert series_map["SHILLER.CAPE"][0][0] == "1881-01-01"
    assert len(series_map["SHILLER.ECY"]) >= 1750
    assert "2026-11-01" in provisional
    assert len(notes) >= 1


def test_finra_find_url_and_parse_newest_first_xlsx(tmp_db: sqlite3.Connection) -> None:
    html = '<a href="/sites/default/files/2021-03/margin-statistics.xlsx">Download</a>'
    assert (
        find_xlsx_url(html)
        == "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx"
    )
    assert find_xlsx_url("<html></html>", fallback=True).endswith("margin-statistics.xlsx")
    with pytest.raises(ValueError):
        find_xlsx_url("<html></html>", fallback=False)

    # Build an in-memory .xlsx from real FINRA seed rows sorted newest-first (incl. pre-2010 row with None col D)
    debit = dict(db.read_series(tmp_db, "FINRA.DEBIT"))
    cash = dict(db.read_series(tmp_db, "FINRA.FREE_CASH"))
    margin = dict(db.read_series(tmp_db, "FINRA.FREE_MARGIN"))
    chosen = ["2026-10-01", "2026-09-01", "2007-07-01"]  # newest-first!

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(
        [
            "Year-Month",
            "Debit Balances in Customers' Securities Margin Accounts",
            "Free Credit Balances in Customers' Cash Accounts",
            "Free Credit Balances in Customers' Securities Margin Accounts",
        ]
    )
    for idx, d in enumerate(chosen):
        ym_cell: Any = datetime.strptime(d, "%Y-%m-%d") if idx == 1 else d[:7]
        ws.append([ym_cell, debit[d], cash.get(d), margin.get(d)])

    buf = io.BytesIO()
    wb.save(buf)
    parsed = parse_margin_xlsx(buf.getvalue())

    assert parsed["FINRA.DEBIT"] == [(d, debit[d]) for d in sorted(chosen)]
    assert parsed["FINRA.FREE_MARGIN"] == [(d, margin[d]) for d in sorted(chosen) if d in margin]

    # Bad header fails loudly
    wb_bad = openpyxl.Workbook()
    wb_bad.active.append(["Month", "Wrong Col"])
    buf_bad = io.BytesIO()
    wb_bad.save(buf_bad)
    with pytest.raises(ValueError, match="Unexpected FINRA"):
        parse_margin_xlsx(buf_bad.getvalue())


def test_parse_treasury_csv_format(tmp_db: sqlite3.Connection) -> None:
    d10 = dict(db.read_series(tmp_db, "FRED.DGS10"))
    d2 = dict(db.read_series(tmp_db, "FRED.DGS2"))
    d3m = dict(db.read_series(tmp_db, "FRED.DGS3MO"))
    common = sorted(set(d10) & set(d2) & set(d3m))[-3:]

    lines = ['Date,"3 Mo","2 Yr","10 Yr"']
    for d in reversed(common):  # Treasury CSV is newest-first
        dt = datetime.strptime(d, "%Y-%m-%d").strftime("%m/%d/%Y")
        lines.append(f'{dt},{d3m[d]},{d2[d]},{d10[d]}')
    parsed = parse_treasury_csv("\n".join(lines) + "\n")
    assert [d for d, _ in parsed["DGS10"]] == common
    assert parsed["T10Y2Y"][-1][1] == pytest.approx(d10[common[-1]] - d2[common[-1]])
    assert parsed["T10Y3M"][-1][1] == pytest.approx(d10[common[-1]] - d3m[common[-1]])


def test_from_raw_roundtrip_offline(
    tmp_path: Path,
    tmp_db: sqlite3.Connection,
    empty_db: sqlite3.Connection,
) -> None:
    """Populate a temp raw_dir from real seed data and verify offline fetch_all(from_raw=True)."""
    raw_dir = tmp_path / "raw"

    # 1. CBOE VIX & VIX3M raw CSV snapshots with explicit historical fetched_at timestamps
    for key, sid, ts in (
        ("VIX", "CBOE.VIX", "2026-11-23T02:21:03Z"),
        ("VIX3M", "CBOE.VIX3M", "2026-11-23T02:21:04Z"),
    ):
        rows = db.read_series(tmp_db, sid)[-10:]
        lines = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [
            f"{datetime.strptime(d, '%Y-%m-%d').strftime('%m/%d/%Y')},{v},{v},{v},{v}"
            for d, v in rows
        ]
        raw_store.save(
            "cboe",
            key,
            ("\n".join(lines) + "\n").encode("utf-8"),
            "csv",
            fetched_at=ts,
            raw_dir=raw_dir,
        )

    # 2. FINRA raw XLSX snapshot with explicit fetched_at
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Year-Month", "Debit Balances in Customers' Securities Margin Accounts", "Free Cash", "Free Margin"])
    debit = db.read_series(tmp_db, "FINRA.DEBIT")[-5:]
    cash = dict(db.read_series(tmp_db, "FINRA.FREE_CASH"))
    margin = dict(db.read_series(tmp_db, "FINRA.FREE_MARGIN"))
    for d, v in reversed(debit):
        ws.append([d[:7], v, cash.get(d), margin.get(d)])
    buf = io.BytesIO()
    wb.save(buf)
    raw_store.save(
        "finra",
        "margin_statistics",
        buf.getvalue(),
        "xlsx",
        fetched_at="2026-11-23T02:21:06Z",
        raw_dir=raw_dir,
    )

    # Point seed_dir to an empty temp dir so fetch_all does not auto-import seeds
    empty_seed_dir = tmp_path / "no_seeds"
    empty_seed_dir.mkdir()

    res = fetch_all(
        empty_db,
        from_raw=True,
        only=["cboe", "finra"],
        raw_dir=raw_dir,
        seed_dir=empty_seed_dir,
    )
    assert res["cboe"]["status"] == "ok"
    assert res["finra"]["status"] == "ok"
    assert len(db.read_series(empty_db, "CBOE.VIX")) == 10
    assert len(db.read_series(empty_db, "FINRA.DEBIT")) == 5

    # Regression check (§6.2 #5): --from-raw must preserve snapshot fetched_at, never clobber with wall-clock time
    assert db.get_source_status(empty_db, "cboe")["last_success_at"] == "2026-11-23T02:21:04Z"
    assert db.get_source_status(empty_db, "finra")["last_success_at"] == "2026-11-23T02:21:06Z"


def test_http_redact_url_and_fred_json_parser(tmp_db: sqlite3.Connection) -> None:
    raw_url = build_fred_api_url("GDP", "supersecretfredkey123", min_date="1990-01-01")
    redacted = http_client.redact_url(raw_url)
    assert "supersecretfredkey123" not in redacted
    assert "api_key=REDACTED" in redacted
    assert "series_id=GDP" in redacted
    assert "observation_start=1990-01-01" in redacted

    # Non-sensitive URLs remain unchanged
    plain = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDP"
    assert http_client.redact_url(plain) == plain

    rows = db.read_series(tmp_db, "FRED.T10Y2Y")[-10:]
    payload = {
        "count": len(rows) + 2,
        "limit": 100000,
        "observations": [
            {"date": "2026-11-11", "value": "."},
            {"date": "2026-11-12", "value": ""},
            *[{"date": d, "value": str(v)} for d, v in rows],
        ],
    }
    assert parse_fred_json(json.dumps(payload).encode("utf-8")) == rows
    assert parse_fred_json(payload, min_date=rows[5][0]) == rows[5:]

    with pytest.raises(ValueError, match="FRED API error"):
        parse_fred_json({"error_code": 400, "error_message": "Bad Request"})
    with pytest.raises(ValueError, match="Truncated FRED JSON"):
        parse_fred_json({"count": 100005, "limit": 100000, "observations": [{"date": "2026-01-01", "value": "1.0"}]})


def test_fetch_fred_api_mode_redacts_secret_and_from_raw_roundtrip(
    tmp_path: Path,
    tmp_db: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret_key = "test_fred_secret_987654321"
    gdp_rows = db.read_series(tmp_db, "FRED.GDP")[-5:]
    api_body = json.dumps(
        {
            "count": len(gdp_rows),
            "limit": 100000,
            "observations": [{"date": d, "value": str(v)} for d, v in gdp_rows],
        }
    ).encode("utf-8")

    seen_urls: list[str] = []

    def fake_get(url: str, **kwargs: Any) -> http_client.FetchResponse:
        seen_urls.append(url)
        assert kwargs.get("expect") == "json"
        return http_client.FetchResponse(
            url=http_client.redact_url(url),
            status_code=200,
            content=api_body,
            headers={"content-type": "application/json"},
        )

    monkeypatch.setattr(http_client, "get", fake_get)

    raw_dir = tmp_path / "raw"
    db_file = tmp_path / "api_test.sqlite3"
    conn = db.connect(db_file)
    try:
        res = fetch_fred(conn, raw_dir=raw_dir, sleep_s=0, series_ids=["GDP"], api_key=secret_key)
        assert res["status"] == "ok"
        assert res["rows"] == len(gdp_rows)
        assert len(seen_urls) == 1
        assert f"api_key={secret_key}" in seen_urls[0]

        # Secret must NEVER leak to stdout, SQLite raw_files, source_status, or latest.meta.json
        captured = capsys.readouterr()
        assert secret_key not in captured.out and secret_key not in captured.err

        rf_url = conn.execute("SELECT url FROM raw_files ORDER BY file_id DESC LIMIT 1").fetchone()[0]
        assert secret_key not in rf_url and "api_key=REDACTED" in rf_url

        st = db.get_source_status(conn, "fred")
        assert st is not None and secret_key not in (st["last_url"] or "")

        meta_text = (raw_dir / "fred" / "GDP" / "latest.meta.json").read_text(encoding="utf-8")
        assert secret_key not in meta_text and "api_key=REDACTED" in meta_text
    finally:
        conn.close()

    # Verify offline --from-raw loads the saved latest.json snapshot cleanly
    conn2 = db.connect(tmp_path / "api_from_raw.sqlite3")
    try:
        res2 = fetch_fred(conn2, from_raw=True, raw_dir=raw_dir, sleep_s=0, series_ids=["GDP"])
        assert res2["status"] == "ok"
        assert db.read_series(conn2, "FRED.GDP") == gdp_rows
    finally:
        conn2.close()


def test_fetch_fred_fail_fast_after_consecutive_timeouts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def always_timeout(url: str, **kwargs: Any) -> http_client.FetchResponse:
        calls.append(url)
        raise http_client.FetchError(f"[fred] Transport/timeout error for {url}: timed out")

    monkeypatch.setattr(http_client, "get", always_timeout)

    conn = db.connect(tmp_path / "failfast.sqlite3")
    try:
        res = fetch_fred(
            conn,
            raw_dir=tmp_path / "raw",
            sleep_s=0,
            series_ids=["GDP", "DGS10", "DGS2", "T10Y2Y", "WALCL"],
            api_key="",
            max_consecutive_transport_errors=2,
        )
        assert res["status"] == "failed"
        assert len(calls) == 2
        assert "aborted remaining 3 FRED series" in (res["error"] or "")
    finally:
        conn.close()
