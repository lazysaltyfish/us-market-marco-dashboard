# Implementation Spec — `us-market-tracker` (execution contract)

> Owner: `@spec`. Inputs: [architecture.md](./architecture.md), [frontend-plan.md](./frontend-plan.md) (both `@architect`), [data-sources.md](./data-sources.md) (`@spec`).
> This document is the **binding contract** between parallel workers. Where it is more specific than architecture.md, this document wins; where it conflicts with a *data fact* in data-sources.md, data-sources.md wins.
> All expected numbers below were computed from the real downloads on 2026-11-23 by a reference script (`scratch/algo_check.py` in the spec agent's artifact dir); they are acceptance values, not targets to fake.

---

## 0. Ground rules for every worker

1. **Real data only.** No literal numeric series, no placeholder arrays, no "sample" JSON with invented values — not even in tests. Tests use (a) tiny hand-built *synthetic* inputs **only for pure math unit tests** (clearly named `synthetic_*`, never written to `data/` or `dist/`), and (b) the real seeds in `data/seed/` for everything else.
2. **Python 3 stdlib + `.venv`** created with `python3 -m venv --system-site-packages .venv`; `requirements.txt` = `xlrd==2.0.2`, `openpyxl==3.1.5`, `pytest>=8`. Reuse system `httpx`, `PyYAML`, `Jinja2`. **No pandas/numpy/lxml.** No Node at any point.
3. **Network only in `tracker fetch`** (and `scripts/vendor_assets.py`). `compute`, `validate`, `build`, `serve`, and the whole test suite except `-m live` must pass with the network disabled.
4. **File ownership is exclusive** (see §1.2). If you need a change in another lane's file, post on the board to its owner.
5. Dates are ISO `YYYY-MM-DD` strings everywhere (SQLite, JSON). Monthly obs are stamped on the **1st of the month**, quarterly obs on the **1st day of the quarter** (FRED convention), weekly obs on the **actual observation day** (Wednesday for H.4.1).
6. Units in SQLite `observations` are **source-native** (documented in `series_meta.units`); conversions happen only in `tracker/indicators/`.

---

## 1. Directory tree & lanes

### 1.1 Tree (final)

```text
us-market-tracker/
├── README.md                         [L3]  quickstart, daily refresh, deploy
├── requirements.txt                  [L1]
├── .gitignore                        [L1]  .venv/ data/raw/ data/*.sqlite3* dist/ dist.build_tmp/ __pycache__/
├── pyproject.toml                    [L1]  pytest config: markers = live, browser; testpaths = tests
├── docs/                             [architect, spec]
├── tracker/
│   ├── __init__.py                   [L1]  __version__ = "1.0.0"
│   ├── __main__.py                   [L1]  from tracker.cli import main; raise SystemExit(main())
│   ├── cli.py                        [L1]
│   ├── config.py                     [L1]  paths, SOURCES registry, SERIES registry, HTTP settings
│   ├── db.py                         [L1]  schema + migrations + read/write helpers
│   ├── fetchers/
│   │   ├── __init__.py               [L1]  fetch_all()
│   │   ├── http_client.py            [L1]
│   │   ├── raw_store.py              [L1]  raw snapshot write/read + sha256
│   │   ├── seed_loader.py            [L1]  seed import/export + SHA256SUMS
│   │   ├── stitcher.py               [L1]  composite series HY_OAS, VIX3M
│   │   ├── fred_csv.py               [L1]
│   │   ├── wayback.py                [L1]  one-shot archived FRED CSV (HY OAS history)
│   │   ├── shiller_xls.py            [L1]
│   │   ├── cboe_csv.py               [L1]
│   │   ├── finra_xlsx.py             [L1]
│   │   ├── yahoo_chart.py            [L1]
│   │   └── treasury.py               [L1]  optional cross-check (yield curve CSV); not in default fetch
│   ├── indicators/
│   │   ├── __init__.py               [L2]  compute_all(), INDICATORS registry
│   │   ├── base.py                   [L2]  IndicatorResult dataclass, helpers to persist
│   │   ├── math_stats.py             [L2]
│   │   ├── alignment.py              [L2]
│   │   ├── benchmark.py              [L2]  S&P series + forward returns + recession bands
│   │   ├── ind0_buffett.py           [L2]
│   │   ├── ind1_shiller_ecy.py       [L2]
│   │   ├── ind2_yield_curve.py       [L2]
│   │   ├── ind3_hy_oas.py            [L2]
│   │   ├── ind4_vix_term.py          [L2]
│   │   ├── ind5_net_liquidity.py     [L2]
│   │   └── ind6_margin_debt.py       [L2]
│   ├── validation/
│   │   ├── __init__.py               [L2]
│   │   ├── landmarks.py              [L2]  LANDMARKS table (§5.3) as data
│   │   └── validator.py              [L2]  run_validation()
│   └── builder/
│       ├── __init__.py               [L3]
│       ├── commentary_loader.py      [L3]
│       ├── payload.py                [L3]  assemble manifest / indicator / benchmark dicts
│       ├── schema_check.py           [L3]  stdlib validator for schemas/*.json subset
│       └── static_builder.py         [L3]  build_site()
├── schemas/
│   ├── manifest.schema.json          [L3]
│   ├── indicator.schema.json         [L3]
│   └── benchmark.schema.json         [L3]
├── content/
│   ├── events.yaml                   [L3]
│   └── commentary/0-buffett.yaml … 6-margin-debt.yaml   [L3]
├── data/
│   ├── seed/                         [L1]  committed: <SERIES_ID>.csv, SHA256SUMS, SOURCES.md
│   ├── raw/                          (gitignored, runtime)
│   └── market_tracker.sqlite3        (gitignored, runtime)
├── web/                              [L4]  everything under web/
│   ├── index.html
│   ├── vendor/echarts/echarts.min.js, LICENSE, VERSION, SHA256SUMS
│   ├── css/tokens.css, layout.css, views.css
│   └── js/data-loader.js, formatters.js, sparkline-svg.js, chart-helpers.js, shared-panels.js, app.js,
│          views/view-0-buffett.js … view-6-margin-debt.js
├── scripts/
│   ├── vendor_assets.py              [L4]
│   └── daily_refresh.sh              [L3]
└── tests/
    ├── conftest.py                   [L1]  fixtures: tmp_db (seed-loaded), seed_dir, offline guard
    ├── test_db.py, test_fetch_parsers.py, test_stitcher.py, test_seed.py          [L1]
    ├── test_math_stats.py, test_alignment.py, test_ind*.py, test_validation.py      [L2]
    ├── test_builder.py, test_payload_schema.py, test_commentary.py                  [L3]
    ├── test_web_static.py                                                         [L4]
    ├── test_live_sources.py   (marker live)                                        [L1]
    └── smoke/browser_smoke.py (marker browser, optional)                            [L5 verifier]
```

### 1.2 Lanes (parallel, zero collisions)

| Lane | Owns | Depends on (interfaces only) | Delivers first |
|---|---|---|---|
| **L1 backend-fetch** | `tracker/{__init__,__main__,cli,config,db}.py`, `tracker/fetchers/**`, `data/seed/**`, `requirements.txt`, `.gitignore`, `pyproject.toml`, `tests/conftest.py`, L1 tests | signatures of `compute_all`, `run_validation`, `build_site` (§2.6) | `db.py` + seeds committed within the first milestone so L2/L3 can test offline |
| **L2 compute+validate** | `tracker/indicators/**`, `tracker/validation/**`, L2 tests | `db.read_series`, schema §2 | `indicator_results` rows matching §3.3 |
| **L3 builder+content** | `tracker/builder/**`, `schemas/**`, `content/**`, `scripts/daily_refresh.sh`, `README.md`, L3 tests | §2 tables (read-only), §3 payloads | `dist/data/**` |
| **L4 frontend** | `web/**`, `scripts/vendor_assets.py`, `tests/test_web_static.py` | §3 payload contract only | working UI on real `dist/data` |
| **L5 verifier** | `tests/smoke/**`, verification report | everything (read-only) | §6 checklist results |

Integration order: L1 `db.py`+seeds → (L2 ∥ L3 ∥ L4). L3 and L4 can start immediately against §3; L4 tests its UI by running `python3 -m tracker build --offline` once L2+L3 land (until then, it can build the shell, CSS, loader, and chart helpers).

---

## 2. Backend contracts

### 2.1 `config.py` registries (L1)

```python
ROOT = Path(__file__).resolve().parents[1]
DATA_DIR, RAW_DIR, SEED_DIR = ROOT/"data", ROOT/"data/raw", ROOT/"data/seed"
DB_PATH = DATA_DIR/"market_tracker.sqlite3"
DIST_DIR, WEB_DIR, CONTENT_DIR, SCHEMA_DIR = ROOT/"dist", ROOT/"web", ROOT/"content", ROOT/"schemas"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) us-market-tracker/1.0"
HTTP_TIMEOUT = 60; HTTP_RETRIES = 3; HTTP_BACKOFF = (2, 5, 15)
```

`SERIES` — the canonical series registry (id → meta). These IDs are the **only** keys used in `observations.series_id`:

| series_id | source_id | units (native) | freq | earliest expected | Notes |
|---|---|---|---|---|---|
| `FRED.GDP` | fred | USD bn SAAR | Q | 1947-01-01 | |
| `FRED.NCBEILQ027S` | fred | USD mn | Q | 1945-10-01 | Z.1 cross-check |
| `YAHOO.W5000` | yahoo | index pts (≈USD bn) | D | 1989-01-03 | `^W5000` close |
| `YAHOO.GSPC` | yahoo | index pts | D | ≤1990-01-02 | store ≥ 1985-01-01 only |
| `SHILLER.P` `SHILLER.D` `SHILLER.E` `SHILLER.CPI` `SHILLER.GS10` `SHILLER.CAPE` `SHILLER.ECY` `SHILLER.RET10` | shiller | P/D/E USD, CPI index, GS10 %, CAPE x, **ECY decimal**, RET10 decimal (col 19, fwd 10y real annualized stock return) | M | 1871-01-01 (CAPE/ECY 1881-01-01; RET10 ends ~2016-11) | provisional flag, see §2.3 |
| `FRED.T10Y2Y` `FRED.T10Y3M` `FRED.DGS10` `FRED.DGS2` `FRED.DGS3MO` `FRED.DFII10` | fred | % | D | 1976-06-01 / 1982-01-04 / 1962 / 1976-06 / 1981-09 / 2003-01-02 | |
| `FRED.BAMLH0A0HYM2` | fred | % | D | 2023-11-21 (live window) | never delete old rows |
| `ARCHIVE.BAMLH0A0HYM2` | wayback | % | D | 1996-12-31 → 2025-11-03 | one-shot |
| `HY_OAS` | stitch | % | D | 1996-12-31 | composite |
| `CBOE.VIX` `CBOE.VIX3M` | cboe | index | D | 1990-01-02 / 2009-09-18 | CLOSE column |
| `FRED.VIXCLS` `FRED.VXVCLS` | fred | index | D | 1990-01-02 / 2007-12-04 | fallback / stitch |
| `VIX3M` | stitch | index | D | 2007-12-04 | composite |
| `FRED.WALCL` `FRED.WTREGEN` | fred | USD mn | W (Wed) | 2002-12-18 | |
| `FRED.RRPONTSYD` | fred | USD bn | D | 2003-02-07 | |
| `FINRA.DEBIT` `FINRA.FREE_CASH` `FINRA.FREE_MARGIN` | finra | USD mn | M | 1997-01-01 (FREE_MARGIN 2010-02) | |
| `FRED.USREC` | fred | 0/1 | M | 1854-12-01 | store ≥ 1985-01-01 |

`SOURCES` — fetch jobs (id → callable, url(s), expected content-type/magic, series produced). Default `fetch` order: `fred`, `cboe`, `yahoo`, `shiller`, `finra`, then `wayback` **only if** `ARCHIVE.BAMLH0A0HYM2` has 0 rows in DB *and* no seed exists, then `stitch`.

### 2.2 SQLite schema (`db.py`, L1) — `PRAGMA user_version = 1`

```sql
PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS fetch_runs (
  run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at  TEXT NOT NULL,              -- UTC ISO 8601 'YYYY-MM-DDTHH:MM:SSZ'
  finished_at TEXT,
  mode        TEXT NOT NULL CHECK (mode IN ('live','from_raw','seed')),
  status      TEXT NOT NULL CHECK (status IN ('running','ok','partial','failed')),
  summary_json TEXT                        -- {source_id: {"status":..,"rows":..,"error":..}}
);

CREATE TABLE IF NOT EXISTS raw_files (
  file_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      INTEGER REFERENCES fetch_runs(run_id),
  source_id   TEXT NOT NULL,
  url         TEXT NOT NULL,
  rel_path    TEXT NOT NULL,              -- relative to repo root, e.g. data/raw/fred/T10Y2Y/20261123T014800Z.csv
  sha256      TEXT NOT NULL,
  bytes       INTEGER NOT NULL,
  http_status INTEGER,
  etag        TEXT, last_modified TEXT,
  fetched_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS series_meta (
  series_id   TEXT PRIMARY KEY,
  source_id   TEXT NOT NULL,
  title       TEXT NOT NULL,
  units       TEXT NOT NULL,
  freq        TEXT NOT NULL CHECK (freq IN ('D','W','M','Q')),
  source_url  TEXT NOT NULL,
  notes       TEXT
);

CREATE TABLE IF NOT EXISTS observations (
  series_id   TEXT NOT NULL REFERENCES series_meta(series_id),
  obs_date    TEXT NOT NULL,
  value       REAL NOT NULL,              -- NULL/blank upstream values are NOT stored
  origin      TEXT NOT NULL CHECK (origin IN ('live','seed','archive','stitch')),
  file_id     INTEGER REFERENCES raw_files(file_id),   -- NULL only for origin='seed'/'stitch'
  provisional INTEGER NOT NULL DEFAULT 0,  -- 1 for Shiller partial month etc.
  updated_at  TEXT NOT NULL,
  PRIMARY KEY (series_id, obs_date)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS revisions (
  series_id TEXT NOT NULL, obs_date TEXT NOT NULL,
  old_value REAL NOT NULL, new_value REAL NOT NULL,
  run_id INTEGER, recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_status (
  source_id TEXT PRIMARY KEY,
  last_attempt_at TEXT, last_success_at TEXT, last_error TEXT,
  last_url TEXT, last_sha256 TEXT, etag TEXT, last_modified TEXT
);

CREATE TABLE IF NOT EXISTS indicator_series (
  indicator_id TEXT NOT NULL, metric TEXT NOT NULL, obs_date TEXT NOT NULL, value REAL NOT NULL,
  PRIMARY KEY (indicator_id, metric, obs_date)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS indicator_results (
  indicator_id TEXT PRIMARY KEY,
  as_of        TEXT NOT NULL,             -- latest obs date of the primary metric
  computed_at  TEXT NOT NULL,
  result_json  TEXT NOT NULL              -- IndicatorResult (§3.3 "compute section")
);

CREATE TABLE IF NOT EXISTS benchmark_result (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  computed_at TEXT NOT NULL,
  result_json TEXT NOT NULL               -- §3.4
);

CREATE TABLE IF NOT EXISTS validation_runs (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL, ok INTEGER NOT NULL, report_json TEXT NOT NULL
);
```

**`db.py` public API (exact):**
```python
def connect(path: Path | None = None) -> sqlite3.Connection        # row_factory=sqlite3.Row; runs migrate()
def migrate(conn) -> None                                           # idempotent; registers SERIES into series_meta
def upsert_observations(conn, series_id: str, rows: Iterable[tuple[str, float]], *, origin: str,
                        file_id: int | None, run_id: int | None, provisional_dates: set[str] = frozenset()
                        ) -> dict  # {"inserted":n,"updated":n,"unchanged":n,"revised":[(date,old,new),...]}
def read_series(conn, series_id: str, start: str | None = None, end: str | None = None) -> list[tuple[str, float]]  # sorted asc
def latest_obs(conn, series_id: str) -> tuple[str, float] | None
def series_span(conn, series_id: str) -> tuple[str, str, int] | None   # (first, last, n)
def write_indicator(conn, indicator_id: str, metrics: dict[str, list[tuple[str, float]]], result: dict, as_of: str) -> None
                                                                    # DELETE+INSERT indicator_series for that id, UPSERT indicator_results
def read_indicator_metric(conn, indicator_id: str, metric: str) -> list[tuple[str, float]]
def read_indicator_result(conn, indicator_id: str) -> dict
```
Upsert rules: a value differing by > 1e-9 from the stored value is updated **and** a `revisions` row written (GDP/Z.1/FINRA revisions are real). Rows not present in the incoming batch are **never deleted**. Float values are stored as parsed (no rounding).

### 2.3 Fetch layer (L1)

`fetch_all(conn, *, from_raw: bool = False, only: list[str] | None = None) -> dict[str, dict]` — returns per-source `{"status": "ok"|"not_modified"|"failed"|"skipped", "rows": int, "error": str|None, "file_id": int|None}`; one source failing never aborts the others. Exit code of `tracker fetch`: 0 if all ok/not_modified, 3 if any failed (pipeline continues with last good data).

**http_client.get(url, *, source_id, headers=None, expect: str) -> Response | NotModified**
- Uses `httpx.Client(follow_redirects=True, timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT})`.
- Conditional request with stored `etag`/`last_modified` (from `source_status`) **only** for monthly sources (shiller xls, finra xlsx); FRED/CBOE/Yahoo always full GET.
- Retries on 429/5xx/timeouts with `HTTP_BACKOFF`; Yahoo: on 429 retry once against `query2.finance.yahoo.com`.
- Content guard (`expect`): `csv` → body (after gunzip if starts `\x1f\x8b`) must not start with `<` and first line must contain `,`; `xls` → starts with `D0 CF 11 E0`; `xlsx` → starts with `PK\x03\x04`; `json` → parses and is a dict; `html` → contains `<html`. Violations → `FetchError` (source failed, nothing written).
- Every successful body is written by `raw_store.save(source_id, key, body, ext) -> (rel_path, sha256, bytes)` to `data/raw/<source_id>/<key>/<UTC yyyymmddTHHMMSSZ>.<ext>` plus `latest.<ext>` copy and `latest.meta.json` (`url, sha256, bytes, fetched_at, etag, last_modified, http_status`). `--from-raw` re-parses `latest.<ext>` files only.

**Parsers (pure functions, unit-tested on real seed/raw files):**

| Module | Function | Exact behaviour |
|---|---|---|
| `fred_csv` | `parse_fred_csv(text) -> list[(date, float)]` | header must be `observation_date,<ID>` (also accept legacy `DATE,<ID>`); skip values `''` and `'.'`. URL `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<ID>`. Series fetched: GDP, NCBEILQ027S, T10Y2Y, T10Y3M, DGS10, DGS2, DGS3MO, DFII10, BAMLH0A0HYM2, VIXCLS, VXVCLS, WALCL, WTREGEN, RRPONTSYD, USREC (filter USREC ≥1985). One request per series, sequential, 0.5 s sleep between. |
| `wayback` | `fetch_archived_hy_oas()` | GET `https://web.archive.org/web/20251104204105id_/https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2`; gunzip if needed; `parse_fred_csv`; assert first date `1996-12-31`, last ≥ `2025-11-03`, ≥ 7,500 rows; write `ARCHIVE.BAMLH0A0HYM2` origin=`archive`. |
| `cboe_csv` | `parse_cboe_csv(text) -> list[(date, close)]` | header exactly `DATE,OPEN,HIGH,LOW,CLOSE`; date `%m/%d/%Y`; take CLOSE. URLs `https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv`, `…/VIX3M_History.csv`. |
| `yahoo_chart` | `parse_chart_json(obj) -> list[(date, close)]` | `r = obj["chart"]["result"][0]`; `off = r["meta"]["gmtoffset"]`; date = `datetime.fromtimestamp(ts + off, UTC).date()`; skip `close is None`; dedupe by date keeping last. URL `https://query1.finance.yahoo.com/v8/finance/chart/<SYM>?period1=0&period2=<now+86400>&interval=1d&events=history` with `<SYM>` = `%5EGSPC`, `%5EW5000`. Drop today's bar if `r["meta"]["regularMarketTime"]` < the bar's session close (i.e. intraday partial) — simplest rule: drop the last bar if its date == today in America/New_York and current NY time < 16:30. |
| `shiller_xls` | `find_xls_url(html) -> str`; `parse_ie_data(bytes) -> dict[series_id, rows], notes: list[str], provisional_dates: set` | Regex `(?:https?:)?//img1\.wsimg\.com/[^"' ]*?ie_data\.xls[^"' ]*`, prefix `https:` if `//`. Sheet `Data`, data rows from index 8 while col0 is float; `month = int(round((x-int(x))*100))`, must be 1..12; columns P=1, D=2, E=3, CPI=4, GS10=6, CAPE=12, ECY=16, RET10=19 (assert header row 7 col 12 == 'CAPE' and row 6 col 16 contains 'CAPE' / row 7 col 16 == 'Yield'; fail loudly if Shiller moves columns); skip cells that are `''`/`'NA'`/non-float per column. Rows after data whose col0 or col1 is a str → `notes`. **Provisional:** last row always; also any trailing row where `D` or `E` is blank. |
| `finra_xlsx` | `find_xlsx_url(html)`; `parse_margin_xlsx(bytes)` | Page `https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics`, regex `href="([^"]*margin-statistics\.xlsx)"`, fallback constant `https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx`. openpyxl `read_only=True, data_only=True`, first sheet; header row 1 must have col A `Year-Month` and col B starting `Debit Balances`; col A `YYYY-MM` string (also accept datetime) → `YYYY-MM-01`; cols B,C,D → DEBIT, FREE_CASH, FREE_MARGIN (skip None). |

**Stitcher (`stitcher.py`)** — `rebuild_composites(conn) -> dict` (runs after every fetch, also in `from_raw` and seed modes):
```
HY_OAS  = ARCHIVE.BAMLH0A0HYM2 for d < first(FRED.BAMLH0A0HYM2)  ∪  FRED.BAMLH0A0HYM2 (all rows ever stored)
VIX3M   = FRED.VXVCLS          for d < first(CBOE.VIX3M)           ∪  CBOE.VIX3M
```
Before writing, compute overlap max |a−b| on common dates: must be ≤ **0.011** (verified 0.00 for both) and overlap ≥ 250 days; else raise `StitchError` and keep the previous composite. Composite rows written with origin `stitch`, file_id NULL (provenance via components). Also for VIX: if `CBOE.VIX` fetch failed, the validator compares latest of `CBOE.VIX` vs `FRED.VIXCLS` only as a warning.

**Seeds (`seed_loader.py`)**
- `export_seeds(conn, series_ids=ALL_STORED) -> None` writes `data/seed/<series_id>.csv` (`date,value` header, values `repr(float)`), `data/seed/SHA256SUMS` (sha256sum format), and regenerates `data/seed/SOURCES.md` (series, source URL, rows, first, last, exported_at). Composite series are **not** exported (rebuilt by stitcher). `ARCHIVE.BAMLH0A0HYM2` **must** be exported.
- `import_seeds(conn) -> dict` verifies SHA256SUMS first (mismatch → abort), then upserts with origin `seed` **without** overwriting rows whose origin is `live`/`archive`.
- CLI: `tracker seed export`, `tracker seed import`. `tracker fetch` auto-imports seeds when the DB is empty.
- L1 must commit seeds produced from a real live fetch as its first milestone.

### 2.4 CLI (`cli.py`, L1) — argparse, `python3 -m tracker <cmd>`

| Command | Behaviour | Exit codes |
|---|---|---|
| `fetch [--from-raw] [--only fred,cboe,…]` | `fetch_all` then `rebuild_composites` | 0 ok, 3 partial |
| `seed export` / `seed import` | §2.3 | 0 / 1 |
| `compute [--as-of YYYY-MM-DD]` | `tracker.indicators.compute_all(conn, as_of=…)` | 0 / 1 |
| `validate [--no-live-landmarks] [--json PATH]` | `tracker.validation.validator.run_validation(conn)`; prints table; writes report | 0 ok, 2 gate failure |
| `build [--offline] [--out dist] [--base-url /]` | `tracker.builder.static_builder.build_site(conn, out_dir=…)` ; refuses if latest `validation_runs.ok == 0` unless `--force` | 0 / 1 |
| `update` | fetch → compute → validate → build; stops before build on validate failure (old `dist/` kept) | 0 / 2 / 3 |
| `serve [--port 8080] [--dir dist]` | `http.server.ThreadingHTTPServer` + `SimpleHTTPRequestHandler` with `.js`→`text/javascript`, `.json`→`application/json` | — |
| `status` | prints per-series span/latest/origin counts and source_status | 0 |

`--offline` for build is a no-op flag kept for docs compatibility (build never uses network).

### 2.5 Indicator engine (L2)

#### 2.5.1 `math_stats.py` (pure, unit-tested)
```python
def mean_std(vals) -> tuple[float, float]                 # population std (statistics.pstdev)
def percentile_rank(vals, v) -> float                      # 100 * count(x <= v) / len(vals)
def zscore(vals, v) -> float
def quantile(vals, q) -> float                             # sorted(vals)[int(q*len(vals))], q in [0,1)
def describe(series, start=None) -> dict                   # §3.3 stats object for the latest point
def yoy(series_monthly) -> list[(date, pct)]               # value(m)/value(m-12 same month) - 1, ×100; only when exact prior-year month exists
def change_over(series, n_obs) -> float | None             # last - value n_obs observations earlier
def topk_extremes(series, k=6, sep_days=365, kind="peak"|"trough") -> list[(date, value)]
     # greedy: sort by value (desc for peak, asc for trough), accept if |Δdays| >= sep_days from all accepted; stop at k
def loglinear_trend(series) -> dict                        # OLS of ln(v) on t_years = (date - first_date).days/365.25
     # returns {"t0": first_date, "a":, "b":, "resid_sd": pstdev(residuals)}; fitted(d) = exp(a + b*t_years(d))
def resample_last(series, freq="W") -> list                # last obs per ISO week ("W") or month ("M"); date = that obs's own date
```

#### 2.5.2 `alignment.py`
```python
def quarter_start(d: str) -> str                          # '2026-11-20' -> '2026-10-01'
def step_quarterly(q_series) -> Callable[[str], float|None]
     # value of the quarter containing d; if that quarter is not yet published, the latest published quarter; None before first
def asof(series) -> Callable[[str], float|None]            # last value with date <= d (bisect); None if none
def asof_limited(series, max_days) -> Callable              # like asof but None if gap > max_days calendar days
```
No interpolation anywhere. GDP is never linearly interpolated.

#### 2.5.3 `benchmark.py`
- `spx = read_series("YAHOO.GSPC", start="1989-01-01")`.
- `spx_close_asof(d)` = asof close; `spx_fwd_return(d, months) -> float|None`: start = close on last trading day ≤ d; target = `d + months` calendar months (day clamped to month end); end = close on **first trading day ≥ target**; `None` if target > last SPX date. Returned in % rounded to 1 decimal.
- `recession_bands()` from `FRED.USREC`: runs of 1 → `[first_month_date, last_day_of_last_month]`.
- Writes `benchmark_result` (§3.4) with daily closes from 1989-01-03, plus `drawdown_pct` computed vs running max (rounded 1 decimal).

#### 2.5.4 Common result rules
- `compute_all(conn, *, as_of=None) -> dict[str, dict]` runs benchmark first, then indicators 0–6; each wrapped in try/except so one failure is reported (raises at end with all errors) but does not prevent writing the others.
- If `as_of` given, every input series is truncated to `<= as_of` (enables point-in-time tests).
- Each indicator writes full-precision metric series to `indicator_series` and its compute section to `indicator_results` via `db.write_indicator`.
- **Extremes** for every indicator: `topk_extremes` on the *primary metric*, k=6 peaks + k=6 troughs, `sep_days` = 365 (D/W) — for monthly 365 too; restricted to dates ≥ `extremes_start` (per indicator below). Each extreme gets `spx_close`, `spx_fwd = {"3m","6m","12m","24m"}`, and `z`/`pct` of its value relative to the primary metric's stats window. The builder (L3) adds `event_id`/`event_label_zh` = nearest `events.yaml` entry within ±120 days (else null).
- **Regime**: exactly one `{code, state, label_zh, badge_zh, summary_zh}` per indicator, evaluated on the latest observation. `code` is indicator-specific (below); `state` is the frontend-plan 5-state enum that drives all colour/icon encoding:

  | `state` | icon | badge prefix (frontend-plan §1.3) |
  |---|---|---|
  | `BOTTOM_BUY` | ● | 抄底击球 |
  | `TACTICAL_ARMED` | ◎ | 右侧盯盘 |
  | `TOP_ESCAPE` | ▲ | 逃顶警戒 |
  | `WATCH_ELEVATED` | ◆ | 偏热潜伏 / 保持警惕 |
  | `NEUTRAL` | ○ | 中性常态 |

  `badge_zh` = `"<icon> <prefix> · <label_zh>"` (e.g. `"▲ 逃顶警戒 · 极度高估"`). `summary_zh` is produced from a fixed per-indicator template filled with real numbers (no free text in code paths).
- Threshold objects (§3.3) carry `state` (same enum) instead of a colour.

#### 2.5.5 Indicator algorithms

**#0 `0-buffett`** (primary metric `ratio`, %, daily)
```
gdp_b(d)   = step_quarterly(FRED.GDP)(d)
ratio(d)   = YAHOO.W5000(d) / gdp_b(d) * 100                        for every W5000 date (1989-01-03 →)
z1_ratio(q)= FRED.NCBEILQ027S(q)/1000 / FRED.GDP(q) * 100            quarterly, q >= 1985-01-01, where both exist
trend      = loglinear_trend(ratio)    → trend(d), band(k) = trend(d)*exp(k*resid_sd), k ∈ {-2,-1,+1,+2}
trend_dev_sigma(latest) = (ln ratio - (a + b t)) / resid_sd
```
Stats window: full (1989-01-03 →). Extremes start 1990-01-01.
Regime by `ratio` (code → state): `<75` UNDERVALUED 显著低估 → BOTTOM_BUY · `75–120` FAIR 合理区间 → NEUTRAL · `120–160` ELEVATED 偏高 → NEUTRAL · `160–200` OVERVALUED 高估 → WATCH_ELEVATED · `≥200` EXTREME 极度高估（"玩火区"） → TOP_ESCAPE. (Absolute lines 80/120/160/200 drawn in the "传统绝对水位" chart mode; the trend-channel mode uses bands ±1σ, +2σ, −1.5σ, −2σ.)
Extra signal: `scissors` = `{base_date: first W5000 obs ≥ 2000-01-01, mktcap_multiple: W5000(now)/W5000(base), gdp_multiple: GDP_q(now)/GDP_q(base)}` (expected base 2000-01-03 = 13,710.46; multiples now 5.03× vs 3.30×).
Expected now (2026-11-20): ratio **208.9** (±3), pct ≈ 97.0, z ≈ 2.38, trend `b ≈ 0.0283/yr`, `resid_sd ≈ 0.206`, `trend_dev_sigma ≈ +0.89`, regime EXTREME. Dev σ at 2000-03-24 ≈ +2.86, 2009-03-09 ≈ −3.86, 2021-11-08 ≈ +1.30.
Payload series: group `w` = `resample_last(…, "W")` of ratio, trend, bands (rounded 1 dp) **plus** the latest daily point appended if not already the week's last; group `q` = z1_ratio (1 dp), gdp_b (1 dp).

**#1 `1-shiller-ecy`** (primary metric `ecy`, %, monthly)
```
cape(m) = SHILLER.CAPE(m);  ecy(m) = SHILLER.ECY(m) * 100           (use Shiller's own column; m >= 1881-01-01)
real10(m) = SHILLER.GS10(m) - ((CPI(m)/CPI(m-120))**(1/10) - 1)*100  (recomputed; identity real10 == 100/CAPE − ECY% holds to 3e-14 on all 1,751 rows → validator G6, tol 1e-6)
ecy_tips(m) = 100/cape(m) - mean(FRED.DFII10 obs in month m)        (m >= 2003-01-01, optional secondary line)
```
Two stats windows per metric: `full` (1881-01 →) and `@1990` (1990-01 →). Extremes start 1990-01-01 (k=6 for ecy and cape separately; primary ecy).
Regime by `ecy` (%), bands aligned with frontend-plan: `<1.5` BUBBLE 泡沫极值·股不如债 → TOP_ESCAPE · `1.5–3.0` THIN 安全垫偏薄 → WATCH_ELEVATED · `3.0–5.0` NORMAL 常态溢价 → NEUTRAL · `≥5.0` CHEAP 世代级买点区 → BOTTOM_BUY.
Expected now (2026-11, provisional): cape **39.37** (±0.5), ecy **1.13%** (±0.15), regime BUBBLE/TOP_ESCAPE; CAPE pct full ≈ 98.3, @1990 ≈ 93.5; ECY pct full ≈ 20.3, @1990 ≈ 17.8. Landmarks: CAPE max 44.20 @1999-12; ECY 2000-01 −1.52% (min since 1990), 2009-03 +7.26%, 2011-09 +5.54%, **2020-03 +4.88% (did NOT reach 5%)**, 2022-10 +2.28%, 2023-10 +1.47%.
Extra signal `fwd10_by_bucket` (frontend "ECY 区间 → 后续 10 年标普年化真实回报"): uses new series `SHILLER.RET10` (col 19 "10 Year Annualized Stock Real Return", decimal, available through 2016-11). Buckets `<1.5`, `1.5–3`, `3–5`, `≥5`; two windows. Expected (window 1881→): n/mean% = 405/4.06, 330/4.58, 260/6.66, 636/9.58; (window 1950→): 138/0.99, 223/4.56, 161/8.93, 281/10.75. Output `[{bucket, from, to, window_start, n, mean_pct, median_pct}]`.
`provisional_months`: list of months flagged provisional (UI shows hollow marker + note text from Shiller footnotes).
Payload: monthly group `m` from 1881-01-01 (ecy 2 dp, cape 2 dp, real10 2 dp, ecy_tips 2 dp — null before 2003-01).

**#2 `2-yield-curve`** (metrics `s10y2y`, `s10y3m` from FRED T10Y2Y/T10Y3M; `dgs10`, `dgs2`, `dgs3mo` context)
Episode detection (run independently per spread, on all data from series start; report episodes with start ≥ 1985-01-01):
```
CONFIRM = 20 trading days;  MIN_NEG = 60 trading days
state: episode=None, pos_run=0
for (d, v) in series:
  if v < 0:   start episode at d if none; neg_days += 1; track min/min_date; pos_run = 0
  elif episode:
     if v > 0: if pos_run == 0: pos_start = d;  pos_run += 1
               if pos_run == CONFIRM: episode.uninvert = pos_start; episode.confirm = d;
                                       keep episode if neg_days >= MIN_NEG; episode=None; pos_run=0
     else (v == 0): pos_run = 0
open episode at end (neg_days >= MIN_NEG or currently negative) → uninvert = None (ongoing)
first_cross = first date > min_date with v > 0 (informational)
```
Expected episodes (exact dates, real data):

| spread | start | min (date) | neg_days | uninvert (confirm) | SPX +12m after uninvert |
|---|---|---|---|---|---|
| 10Y2Y | 1988-12-13 | −0.45 (1989-03-28) | 132 | 1989-06-30 (1989-07-28) | +13.1% |
| 10Y2Y | 2000-02-02 | −0.52 (2000-04-07) | 227 | 2000-12-29 (2001-01-29) | −13.0% |
| 10Y2Y | 2006-06-08 | −0.19 (2006-11-15) | 203 | 2007-06-07 (2007-07-05) | −8.7% |
| 10Y2Y | 2022-07-06 | −1.08 (2023-07-03) | 539 | **2024-09-06** (2024-10-03); first_cross 2024-08-27 | +20.1% |
| 10Y3M | 1989-05-22 | −0.35 (1989-06-09) | 60 | 1989-08-28 (1989-09-25) | −8.7% |
| 10Y3M | 2000-07-07 | −0.95 (2001-01-02) | 134 | 2001-02-12 (2001-03-12) | −16.7% |
| 10Y3M | 2006-07-17 | −0.64 (2007-02-27) | 218 | 2007-05-30 (2007-06-26) | −8.5% |
| 10Y3M | 2019-05-13 | −0.52 (2019-08-28) | 99 | 2019-10-11 (2019-11-08) | +19.0% |
| 10Y3M | 2022-10-18 | −1.89 (2023-05-04) | 535 | **2024-12-13** (2025-01-13) | +12.6% |
| 10Y3M | 2025-02-26 | −0.27 (2025-04-04) | 85 | 2025-09-17 (2025-10-15) | +15.7% |

Each episode in payload also carries `recession_start` = first USREC=1 month within 24 months after `uninvert` (or null) and `spx_fwd` 6m/12m/24m from `uninvert`.
Regime (combine both spreads, first match wins) — also gives the frontend 4-stage stepper `stage`:
1. any spread currently negative → INVERTED 深度倒挂潜伏期 → WATCH_ELEVATED, `stage=3`;
2. any spread with `uninvert` within the last **540 calendar days** → UNINVERTED_WATCH 倒挂解除回正窗口（历史衰退高发） → TOP_ESCAPE, `stage=4`;
3. `s10y2y < 0.5` → FLAT 曲线趋平 → NEUTRAL, `stage=2`;
4. else STEEP 正常陡峭 → NEUTRAL, `stage=1`.
`regime.stage` (1–4) is included in the regime object for this indicator only.
The "danger window" band drawn on the chart for each episode = `[uninvert, uninvert + 540 days]` (clipped to as_of).
Expected now: 10Y3M uninverted 2025-09-17 (432 days ago) → **UNINVERTED_WATCH**. s10y2y 0.29, s10y3m 0.60 (2026-11-20). Stats window 1990-01-01: s10y2y mean 0.995, std 0.909, pct 27.95; s10y3m pct 28.6.
Payload: daily group `d` from 1990-01-02 (s10y2y, s10y3m 2 dp; dgs10, dgs2, dgs3mo 2 dp).

**#3 `3-hy-oas`** (metric `oas`, %, daily from `HY_OAS`, 1996-12-31 →)
```
mean, sd over full history  →  line_2sd = mean + 2*sd   (≈ 10.21 now; recomputed each build)
Crisis episodes: ARM = 8.0, TURN = 1.5 pp, END = 6.0
for (d, v): if no episode and v >= ARM: open {arm_date=d, peak=v, peak_date=d, turn=None, failed_turns=[]}
            if episode: if v > peak: (if turn: failed_turns.append(turn); turn=None); peak=v; peak_date=d
                        elif turn is None and v <= peak - TURN: turn=d; turn_value=v
                        if v < END and turn: end_date=d; close episode
chg_60d = v(latest) - v(60 obs earlier)
```
Expected episodes: (arm 2000-11-20, peak **11.20 @2002-10-10**, turn **2002-11-18** (9.70), failed_turns [2001-02-01, 2001-11-15], end 2003-07-08, SPX+12m +14.9%); (2008-03-10, **21.82 @2008-12-15**, turn **2008-12-22** (20.18), failed [2008-04-22], end 2010-01-11, +28.3%); (2011-09-23, 9.10 @2011-10-04, turn 2011-10-21, end 2012-02-29, +15.8%); (2016-01-20, 8.87 @2016-02-11, turn 2016-03-02, end 2016-05-31, +19.9%); (2020-03-16, **10.87 @2020-03-23**, turn **2020-03-26** (9.29), end 2020-06-03, +51.1%).
Regime (first match; bands aligned with frontend-plan spectrum 3.5 / 5.5 / 8.0): open episode with turn → CRISIS_TURN 危机拐头确认 → BOTTOM_BUY · open episode no turn → CRISIS 利差急剧走阔·勿接飞刀 → TACTICAL_ARMED · `v ≥ 5.5` STRESS 信用紧缩承压 → WATCH_ELEVATED · `v < 3.5` COMPLACENT 极度自满 → WATCH_ELEVATED · else NORMAL 常态温和 → NEUTRAL.
Extra signals: `chg_20d` (pp, last − 20 obs earlier), `high_60d` and `off_high_60d` (= high_60d − v), `distribution` = day counts in buckets `<3, 3–4, 4–6, 6–8, 8–12, ≥12` over the full history with `current_bucket` index.
Expected now: oas 3.52 (2026-11-19) → NORMAL; pct 27.3; z −0.64; mean 5.146; sd 2.531. Top peaks (k=6, sep 365): 21.82 (2008-12-15), 11.20 (2002-10-10), 10.87 (2020-03-23), 10.25 (2001-09-28), 9.10 (2011-10-04), 8.87 (2016-02-11); troughs: 2.41 (2007-06-01), 2.44 (1997-10-17), 2.59 (2025-01-22), 2.60 (2026-08-28).
Payload: daily group `d` (oas, 2 dp); `source_note` stating archive+live stitching with URLs.

**#4 `4-vix-term`** (metrics `vix` from CBOE.VIX, `vix3m` from VIX3M, `ratio = vix/vix3m` on common dates)
```
Washout signal: ARM = 1.05, RELEASE = 1.00
armed=None
for (d, r) in ratio: if armed is None and r >= ARM: armed={arm_date=d, peak=r, peak_date=d}
                     elif armed: track peak; if r < RELEASE: signal(signal_date=d, signal_ratio=r, **armed); armed=None
hit stats over signals: spx_fwd 3m/12m → n, win_rate (% > 0), median
```
Expected: **33 signals** since 2007-12-04; 3m win 75.0% (n=32, median +5.75%), 12m win 90.0% (n=30, median +16.75%). Latest signals: 2025-04-25 (peak 1.274 @2025-04-07), 2026-03-10, 2026-03-31, 2026-11-09 (peak 1.103). **Pending armed now:** arm 2026-11-19, peak 1.160 @2026-11-20.
Regime (first match): armed pending → INVERTED_PANIC 倒挂蓄能·等待破 1 → TACTICAL_ARMED · signal within last 10 trading days → WASHOUT_BUY 破 1 击球·右侧洗盘买点 → BOTTOM_BUY · `vix ≥ 30` FEAR 高恐慌 → WATCH_ELEVATED · `ratio ≥ 1.0` FLAT_TERM 期限走平 → WATCH_ELEVATED · `vix < 13` COMPLACENT 极度平静 → WATCH_ELEVATED · else NORMAL 常态升水 → NEUTRAL.
ARM is **1.05 only** (no extra VIX>28 filter, so the signal table is reproducible); the frontend may display VIX alongside. `hit_stats` computed for 1m, 3m, 6m, 12m.
Expected now: vix 35.89, vix3m 30.94, ratio 1.160 (2026-11-20) → INVERTED_PANIC; VIX pct 96.5 (z 2.14); ratio pct 98.6.
Landmarks: VIX max 82.69 (2020-03-16); ratio max 1.431 (2008-10-24).
Payload: daily group `d` from 1990-01-02 (vix 2 dp; vix3m 2 dp, null before 2007-12-04; ratio 3 dp, null when vix3m null).

**#5 `5-net-liquidity`** (weekly on WALCL dates, $ bn)
```
walcl_b = WALCL/1000; tga_b = WTREGEN(w)/1000 (same date, required); rrp_b = asof(RRPONTSYD)(w) or 0.0 if before first obs
netliq_b = walcl_b - tga_b - rrp_b
chg_13w = netliq_b(w) - netliq_b(w-13 obs); chg_52w analog; yoy_pct = netliq_b(w)/netliq_b(w-52 obs) - 1
```
Regime by chg_13w: `> +150` EXPANDING 流动性扩张 → NEUTRAL · `< −150` CONTRACTING 流动性收缩（抽水） → WATCH_ELEVATED · else STABLE 平稳 → NEUTRAL.
Extra signal `components_delta`: for each of walcl_b, tga_b, rrp_b, netliq_b → `{latest, d4w, d13w}` ($bn; d4w = latest − value 4 obs earlier). Frontend renders the "抽水/注水" direction (TGA↑ or RRP↑ = drain).
Expected now (2026-11-18): walcl 6,741.5, tga 916.6, rrp 0.3, **netliq 5,824.5** (±1); chg_13w +32.7, chg_52w +212.3 → STABLE. Max 7,137.1 (2021-09-15). RRP peak 2,553.7 (2022-12-30, daily).
Payload: weekly group `w` (walcl_b, tga_b, rrp_b, netliq_b; 1 dp). SPX overlay recommended (weekly last close).

**#6 `6-margin-debt`** (monthly, FINRA.DEBIT)
```
debit_b = DEBIT/1000; margin_gdp = debit_b / step_quarterly(GDP)(m) * 100; yoy = math_stats.yoy(DEBIT)
Euphoria: ARM = 40.0, RELEASE = 30.0
ep=None; for (m, y) in yoy: if ep is None and y >= ARM: ep={arm=m, peak=y, peak_date=m}
                            elif ep: track peak; if y < RELEASE: ep.rollover=m; close
```
Expected episodes: (1998-04, peak 42.5 @1998-04, rollover 1998-06, +18.6% SPX 12m), (**1999-10, 80.5 @2000-03, rollover 2000-10, −27.7%**), (**2007-05, 62.6 @2007-07, rollover 2007-11, −35.9%**), (2010-04, 42.1, rollover 2010-05, +13.2%), (**2021-01, 71.6 @2021-03, rollover 2021-11, −16.4%**), (**2025-10, 53.7 @2026-05, rollover 2026-10**, n/a).
Regime (first match): rollover within last 12 months → ROLLOVER 冲高拐头（逃顶信号） → TOP_ESCAPE · open episode → EUPHORIA 杠杆狂热 → WATCH_ELEVATED · `yoy ≤ −25` DELEVERAGING 去杠杆出清 → BOTTOM_BUY · `margin_gdp` pct ≥ 90 → HIGH_LEVERAGE 杠杆高位 → WATCH_ELEVATED · else NORMAL → NEUTRAL.
Extra signals: `peak_12m` = `{date, value}` max yoy over the last 12 months (now +53.7 @2026-05); margin_gdp at prior tops for the gauge: 2000-03 3.00%, 2007-07 2.86%, 2021-10 3.77% (computed, not typed).
Expected now (2026-10): debit 1,448.4 bn, margin_gdp **4.388%** (pct 99.2), yoy **+22.4%** → ROLLOVER. YoY troughs: −41.7% (2001-03), −47.1% (2009-02), −33.3% (2022-12).
Payload: monthly group `m` (debit_b 1 dp, margin_gdp 3 dp, yoy 1 dp, null for first 12 months).

### 2.6 Cross-lane function signatures (frozen)

```python
# L2
tracker.indicators.compute_all(conn, *, as_of: str | None = None) -> dict[str, dict]
tracker.indicators.INDICATORS: list[dict]   # [{"id":"0-buffett","index":0,"slug":"buffett","title_zh":...,"title_en":...,"module":...}, ...]
tracker.validation.validator.run_validation(conn, *, live_landmarks: bool = True) -> "ValidationReport"
    # ValidationReport: .ok: bool, .gates: list[{"gate":str,"ok":bool,"severity":"fail"|"warn","details":[str]}], .to_dict()
    # also INSERTs into validation_runs
# L3
tracker.builder.static_builder.build_site(conn, *, out_dir: Path = DIST_DIR, web_dir: Path = WEB_DIR,
                                          content_dir: Path = CONTENT_DIR, force: bool = False) -> dict  # {"files": n, "bytes": n, "dist": str}
```

Indicator registry (ids/slugs/titles — used by everyone):

URL hash = the **id** (frontend-plan: `#0-buffett` … `#6-margin-debt`); the bare slug (`#buffett`) and digit (`#0`) are accepted as aliases. Card `tag_zh` / `short_zh` come from frontend-plan §3.3.

| index | id | slug (alias) | title_zh | short_zh | tag_zh | title_en | primary metric | card main / secondary | freq |
|---|---|---|---|---|---|---|---|---|---|
| 0 | `0-buffett` | `buffett` | 巴菲特指标 | 巴菲特指标 | #0 核心总锚 | Buffett Indicator | `ratio` | `208.9%` / 分位 + 趋势偏离σ | D (payload W) |
| 1 | `1-shiller-ecy` | `shiller-ecy` | 席勒超额收益率 | 席勒 ECY | #1 估值引力 | Shiller CAPE & ECY | `ecy` | `1.13%` / `CAPE 39.4` | M |
| 2 | `2-yield-curve` | `yield-curve` | 美债收益率曲线利差 | 美债利差 | #2 衰退计时 | Treasury Yield Spreads | `s10y2y` (+`s10y3m`) | `+0.29%` / `10Y-3M +0.60%` | D |
| 3 | `3-hy-oas` | `hy-oas` | 高收益债信用利差 | 高收益债 OAS | #3 大底之王 | High-Yield OAS | `oas` | `3.52%` / 分位 | D |
| 4 | `4-vix-term` | `vix-term` | VIX 恐慌指数 & 期限结构 | VIX 期限结构 | #4 右侧恐慌坑 | VIX & VIX/VIX3M | `ratio` (+`vix`) | `1.16` / `VIX 35.89` | D |
| 5 | `5-net-liquidity` | `net-liquidity` | 美联储净流动性 | 美联储净流动性 | #5 中期水源 | Fed Net Liquidity | `netliq_b` | `$5.82T` / `13W Δ +$33B` | W |
| 6 | `6-margin-debt` | `margin-debt` | 融资融券杠杆率 | FINRA 融资率 | #6 杠杆双生子 | FINRA Margin Debt | `yoy` (+`margin_gdp`) | `+22.4%` / `前高 +53.7%` | M |

---

## 3. Static payload contract (`dist/data/`)

### 3.1 Files

```
dist/data/manifest.json   + manifest.js
dist/data/benchmark.json  + benchmark.js
dist/data/indicators/<id>.json + <id>.js      (7 pairs)
```
`.js` twin content is exactly: `window.__USMT_LOAD__(<key>, <same JSON, minified>);\n` where `<key>` is `"manifest"`, `"benchmark"`, or the indicator id string. JSON is UTF-8, `ensure_ascii=False`, `separators=(",",":")`, `allow_nan=False` (NaN/Inf are bugs → build fails). Missing values are `null`.

### 3.2 `manifest.json`

```jsonc
{
  "schema_version": 1,
  "generated_at": "2026-11-23T01:30:00Z",           // UTC
  "build_id": "20261123T013000Z-<8 hex of sha256 of all payload bytes>",
  "app": {"title_zh": "美股宏观抄底逃顶观测台", "title_en": "US Market Macro Top/Bottom Tracker", "version": "1.0.0"},
  "validation": {"ok": true, "at": "...Z", "warnings": ["..."]},
  "indicators": [                                     // ordered by index 0..6
    {
      "id": "0-buffett", "index": 0, "slug": "buffett",
      "title_zh": "巴菲特指标", "title_en": "Buffett Indicator", "tagline_zh": "核心估值锚",
      "file": "data/indicators/0-buffett.json", "js_file": "data/indicators/0-buffett.js",
      "as_of": "2026-11-20", "freq": "D",
      "card": {
        "value": 208.9, "display": "208.9%", "label_zh": "总市值/GDP",
        "secondary": {"label_zh": "历史分位", "display": "97%"},
        "delta": {"label_zh": "较1年前", "value": 12.3, "display": "+12.3pp"},   // null if unavailable
        "regime": {"code": "EXTREME", "state": "TOP_ESCAPE", "label_zh": "极度高估", "badge_zh": "▲ 逃顶警戒 · 极度高估"},
        "spark": {"dates": ["2021-11-26", "..."], "values": [196.1, "..."],      // last 5 years, ≤ 260 points (weekly last / monthly)
                  "thresholds": [{"value": 200, "state": "TOP_ESCAPE"}, {"value": 75, "state": "BOTTOM_BUY"}]}
      },
      "freshness": {"latest_obs": "2026-11-20", "stale": false,
                    "components": [{"series_id": "YAHOO.W5000", "latest": "2026-11-20"}, {"series_id": "FRED.GDP", "latest": "2026-07-01", "note_zh": "2026Q3"}]}
    }
  ],
  "events": [ /* full content/events.yaml list, see §3.6 */ ],
  "recessions": [{"start": "2001-04-01", "end": "2001-11-30"}, "..."],
  "synthesis": {                                     // frontend-plan §3.2 banner; deterministic rules below
    "counts": {"TOP_ESCAPE": 4, "TACTICAL_ARMED": 1, "WATCH_ELEVATED": 0, "BOTTOM_BUY": 0, "NEUTRAL": 2},
    "summary_zh": "当前信号全景：4 项逃顶警戒 · 1 项右侧盯盘 · 2 项中性",
    "resonance_zh": "高估值/周期/杠杆逃顶信号共振（巴菲特指标、席勒 ECY、美债利差、FINRA 融资率），同时短期恐慌未出清：右侧信号确认前不宜重仓抄底。"
  },
  "benchmark": {"file": "data/benchmark.json", "js_file": "data/benchmark.js", "as_of": "2026-11-20"}
}
```
`synthesis` rules (builder, in order; concatenate all matching clauses with "；"): (a) `TOP_ESCAPE ≥ 3` → "高估值/周期/杠杆逃顶信号共振（<short_zh list>）"; (b) `BOTTOM_BUY ≥ 3` → "多维抄底信号共振（<list>）"; (c) `TACTICAL_ARMED ≥ 1` and `TOP_ESCAPE ≥ 1` → "同时短期恐慌未出清：右侧信号确认前不宜重仓抄底"; (d) `TACTICAL_ARMED ≥ 1` and `BOTTOM_BUY ≥ 2` → "恐慌与估值底部共振，关注右侧确认"; (e) none matched → "信号分化，暂无系统性共振". `summary_zh` lists non-zero counts in the order TOP_ESCAPE, TACTICAL_ARMED, WATCH_ELEVATED, BOTTOM_BUY, NEUTRAL. (Example counts above are what the 2026-11-23 data yields under §2.5.5: #0 TOP, #1 TOP, #2 TOP, #3 NEUTRAL, #4 ARMED, #5 NEUTRAL, #6 TOP.)
Card `delta.value` = primary value now − value at the last obs ≤ (as_of − 365 days) (units: pp for % metrics, absolute otherwise). `stale` = latest_obs older than: D 7 days, W 14, M 75, Q 200 (relative to `generated_at` date).

### 3.3 `indicators/<id>.json`

```jsonc
{
  "schema_version": 1,
  "id": "3-hy-oas", "index": 3, "slug": "hy-oas",
  "title_zh": "...", "title_en": "...", "as_of": "2026-11-19", "generated_at": "...Z",

  // ---------- compute section (from indicator_results.result_json, L2) ----------
  "series": {                                   // ≥1 group; arrays in a group are equal length to "dates"
    "d": {"freq": "D", "dates": ["1996-12-31", "..."],
          "values": {"oas": [3.13, "..."]},
          "units": {"oas": "%"}, "decimals": {"oas": 2}}
  },
  "stats": {                                    // key = metric or "metric@1990"
    "oas": {"current": 3.52, "current_date": "2026-11-19", "window_start": "1996-12-31", "n": 7805,
            "mean": 5.146, "std": 2.531, "z": -0.64, "pct": 27.3, "p10": 2.94, "p50": 4.48, "p90": 8.04,
            "min": {"date": "2007-06-01", "value": 2.41}, "max": {"date": "2008-12-15", "value": 21.82}}
  },
  "thresholds": [                               // drawn as markArea/markLine; ordered low→high
    {"metric": "oas", "type": "band", "from": null, "to": 3.5, "label_zh": "极度自满", "state": "WATCH_ELEVATED"},
    {"metric": "oas", "type": "band", "from": 8.0, "to": null, "label_zh": "系统性恐慌击球带", "state": "BOTTOM_BUY"},
    {"metric": "oas", "type": "line", "value": 10.21, "label_zh": "均值+2σ", "state": "BOTTOM_BUY", "dynamic": true}
  ],
  "regime": {"code": "NORMAL", "state": "NEUTRAL", "label_zh": "常态温和", "badge_zh": "○ 中性常态 · 常态温和",
             "summary_zh": "OAS 3.52%，处于 1996 年以来 27% 分位，信用市场未见压力。"},   // summary generated from template with real numbers
  "signals": { /* indicator-specific, §3.5 */ },
  "extremes": [
    {"metric": "oas", "kind": "peak", "rank": 1, "date": "2008-12-15", "value": 21.82,
     "z": 6.59, "pct": 100.0, "spx_close": 868.57, "spx_fwd": {"3m": -13.2, "6m": 6.3, "12m": 27.6, "24m": 42.2},
     "event_id": "gfc_2008_bottom", "event_label_zh": "信用利差峰值"}   // real values (2026-11-23 data); z/pct vs full window; event matched by builder (±120 days, nearest)
  ],
  "formula": {"text_zh": "ICE BofA US High Yield Index 期权调整利差（OAS），单位百分点", "expr": "OAS"},
  "sources": [
    {"series_id": "HY_OAS", "name": "ICE BofA US High Yield OAS (FRED BAMLH0A0HYM2)", "url": "https://fred.stlouisfed.org/series/BAMLH0A0HYM2",
     "units": "%", "freq": "D", "first": "1996-12-31", "last": "2026-11-19", "fetched_at": "...Z",
     "note_zh": "FRED 目前仅提供最近 3 年；1996-12-31 至 2025-11-03 历史来自 Internet Archive 对同一 FRED CSV 的存档（重叠 511 天差值 0.00）。"}
  ],

  // ---------- content section (L3, from content/commentary/<id>.yaml + events) ----------
  "guide": {"what_zh": "...", "why_zh": "...", "how_zh": ["..."], "blind_spots_zh": ["..."]},
  "current_note_zh": "",                        // optional user text
  "reviews": [
    {"event_id": "gfc_2008_bottom", "date": "2008-12-15", "signal_type": "bottom_fish",
     "headline_zh": "...", "body_zh": "... (placeholders already rendered)", "tags": ["..."],
     "auto": {"value": 21.82, "metric": "oas", "pct": 100.0, "spx_close": 868.57,
              "spx_fwd": {"3m": -13.2, "6m": 6.3, "12m": 27.6, "24m": 42.2}},       // filled by builder from SQLite
     "user_notes_zh": ["..."]}
  ],
  "event_ids": ["dotcom_bottom", "gfc_2008_bottom", "covid_bottom", "..."]   // which global events to pin on this view's chart
}
```
The example numbers above are the real values for 2008-12-15 (S&P 868.57; fwd returns per §2.5.3 rules), but the builder always recomputes them from SQLite — nothing is typed by hand.

**Rounding:** series values rounded to `decimals[metric]`; stats `current/mean/std/p*` to 3 dp (2 dp for %) — rounding happens only in the builder (`payload.py`), SQLite keeps full precision.

**Dates density:** daily groups start 1990-01-02 at the earliest (HY 1996-12-31, VIX3M null-padded). Expected raw sizes: VIX ≈ 300 KB, yield ≈ 380 KB, HY ≈ 150 KB, others < 120 KB; total `dist/data` < **1.6 MB** raw (assert < 2.5 MB in tests).

### 3.4 `benchmark.json`
```jsonc
{"schema_version": 1, "id": "spx", "title_zh": "标普500指数", "source": {"series_id": "YAHOO.GSPC", "url": "https://finance.yahoo.com/quote/%5EGSPC/history", "fetched_at": "...Z"},
 "as_of": "2026-11-20",
 "d": {"dates": ["1989-01-03", "..."], "close": [275.31, "..."], "drawdown_pct": [0.0, "..."]},
 "w": {"dates": [...], "close": [...]},                    // weekly last close (for weekly/monthly overlays)
 "m": {"dates": [...], "close": [...]},                    // month-end close, date = YYYY-MM-01 of that month (for monthly overlays)
 "ath": {"date": "2026-10-06", "close": 7818.93}}
```

### 3.5 `signals` per indicator (exact keys)

| id | `signals` object |
|---|---|
| 0 | `{"trend": {"t0","a","b","resid_sd"}, "trend_dev_sigma": 0.89, "z1_latest": {"date","value"}, "scissors": {"base_date","mktcap_multiple","gdp_multiple"}, "abs_lines": [80,120,160,200]}` |
| 1 | `{"provisional_months": ["2026-10-01","2026-11-01"], "shiller_notes": ["Nov price is Nov 12th close", …], "real10_latest": 1.41, "ecy_tips_latest": {"date","value"}, "decomp_latest": {"earnings_yield": 2.54, "real10": 1.41, "ecy": 1.13}, "fwd10_by_bucket": [...]}` (decomp drives the tug-of-war bar) |
| 2 | `{"episodes": {"s10y2y": [Episode…], "s10y3m": [Episode…]}, "state": {"s10y2y": {"code","days_since_uninvert"}, "s10y3m": {...}}}` — Episode = `{start, min, min_date, neg_days, first_cross, uninvert, confirm, recession_start, spx_fwd:{6m,12m,24m}, ongoing:bool}` |
| 3 | `{"line_2sd": 10.21, "episodes": [{arm_date, peak, peak_date, turn_date, turn_value, failed_turns, end_date, spx_fwd_from_turn:{3m,6m,12m}}], "chg_20d", "chg_60d", "high_60d", "off_high_60d", "distribution": {"buckets": [{"from","to","days","pct"}], "current_bucket": 1}}` |
| 4 | `{"washouts": [{arm_date, peak, peak_date, signal_date, signal_ratio, spx_fwd:{1m,3m,6m,12m}}], "pending": {arm_date, peak, peak_date} \| null, "hit_stats": {"1m"|"3m"|"6m"|"12m": {"n","win_rate","median"}}}` — each washout also carries `spx_close` at signal_date |
| 5 | `{"chg_13w": 32.7, "chg_52w": 212.3, "yoy_pct": 3.8, "components_delta": {"walcl_b"|"tga_b"|"rrp_b"|"netliq_b": {"latest","d4w","d13w"}}, "as_of": "2026-11-18", "rrp_peak": {"date","value"}}` |
| 6 | `{"episodes": [{arm, peak, peak_date, rollover, rollover_value, spx_fwd_from_rollover:{6m,12m,24m}}], "pending": {...} \| null, "peak_12m": {"date","value"}, "prior_tops_margin_gdp": [{"date","value"}], "free_credit_latest": {"cash_b","margin_b","date"}}` |

### 3.6 Content files (L3)

`content/events.yaml` — global, real dated events only; **no numbers** (builder looks up values):
```yaml
- id: dotcom_top          ; date: 2000-03-24 ; label_zh: 科网泡沫见顶 ; kind: top
- id: dotcom_bottom       ; date: 2002-10-09 ; label_zh: 科网熊市底 ; kind: bottom
- id: gfc_top             ; date: 2007-10-09 ; label_zh: 次贷前夜大顶 ; kind: top
- id: lehman              ; date: 2008-09-15 ; label_zh: 雷曼破产 ; kind: shock
- id: gfc_2008_bottom     ; date: 2008-12-15 ; label_zh: 信用利差峰值 ; kind: shock      # HY OAS peak day
- id: gfc_bottom          ; date: 2009-03-09 ; label_zh: 次贷危机大底 ; kind: bottom
- id: us_downgrade_2011   ; date: 2011-08-08 ; label_zh: 美债降级冲击 ; kind: shock
- id: bottom_2011         ; date: 2011-10-03 ; label_zh: 2011 调整低点 ; kind: bottom
- id: oil_hy_2016         ; date: 2016-02-11 ; label_zh: 油价/高收益债冲击底 ; kind: bottom
- id: volmageddon_2018    ; date: 2018-02-05 ; label_zh: 波动率末日 ; kind: shock
- id: qt_panic_2018       ; date: 2018-12-24 ; label_zh: 缩表恐慌底 ; kind: bottom
- id: covid_top           ; date: 2020-02-19 ; label_zh: 疫情前高点 ; kind: top
- id: covid_bottom        ; date: 2020-03-23 ; label_zh: 新冠流动性危机底 ; kind: bottom
- id: peak_2021           ; date: 2022-01-03 ; label_zh: 放水牛顶（标普收盘高点） ; kind: top    # note: Nasdaq/margin/Buffett peaked 2021-11
- id: bottom_2022         ; date: 2022-10-12 ; label_zh: 加息熊市底 ; kind: bottom
- id: svb_2023            ; date: 2023-03-10 ; label_zh: 硅谷银行倒闭 ; kind: shock
- id: yen_carry_2024      ; date: 2024-08-05 ; label_zh: 日元套息平仓 ; kind: shock
- id: tariff_2025         ; date: 2025-04-08 ; label_zh: 关税冲击低点 ; kind: bottom
```
(Real YAML uses one mapping per item; `;` above is only compact notation.) Each event in manifest gets `spx_close` looked up by the builder.

`content/commentary/<id>.yaml`:
```yaml
indicator_id: 3-hy-oas
event_ids: [dotcom_bottom, gfc_2008_bottom, oil_hy_2016, covid_bottom, bottom_2022]
guide:
  what_zh: "..."
  why_zh: "..."
  how_zh: ["...", "..."]
  blind_spots_zh: ["..."]
current_note_zh: ""
reviews:
  - event_id: gfc_2008_bottom     # optional
    date: 2008-12-15              # required; builder resolves value/pct/spx at the last obs <= date
    signal_type: bottom_fish      # bottom_fish | top_escape | watch_warning | lesson
    headline_zh: "信用冰封极值：OAS 升至 {{value}}%"
    body_zh: "当日标普收于 {{spx_close}}，此后 12 个月 {{spx_fwd_12m}}%。"
    tags: [系统性危机, 信用先行]
    user_notes_zh: []
```
**Placeholder rule (authenticity):** any number in `headline_zh`/`body_zh` that describes data **must** be a placeholder: `{{value}}`, `{{pct}}`, `{{spx_close}}`, `{{spx_fwd_3m|6m|12m|24m}}`, `{{metric:<name>}}` (value of another metric of the same indicator at that date), `{{date}}`. Builder renders with the indicator's decimals; unknown placeholder → build error. `test_commentary.py` fails if a review body contains a bare decimal number matching `\d+\.\d+%?` outside placeholders (years and integers like "2008"/"12 个月" are allowed).
Initial content: ≥ 4 reviews per indicator, chosen from the real episodes/extremes in §2.5.5 (e.g. #2 → 2000-12-29 & 2007-06-07 & 2024-09-06 un-inversions; #3 → 2002-11-18, 2008-12-22, 2020-03-26 turns; #4 → 2008-10-24, 2020-03-16, 2025-04-25 washout; #6 → 2000-10, 2007-11, 2021-11, 2026-10 rollovers; #0 → 2000-03-24, 2009-03-09, 2021-11-08, 2026-08-13; #1 → 1999-12/2000-01, 2009-03, 2021-11, 2026-11; #5 → 2008-12, 2020-03, 2021-09-15 peak, 2022-12 RRP peak).

---

## 4. Frontend implementation spec (L4)

Visual language, tokens, layouts and per-view widgets are defined in [frontend-plan.md](./frontend-plan.md); this section fixes the **code contracts** so L4 can implement it against §3 without guessing.

### 4.1 Build mapping & `index.html`

`build_site` copies: `web/index.html → dist/index.html`, `web/css/** → dist/assets/css/**`, `web/js/** → dist/assets/js/**`, `web/vendor/** → dist/assets/vendor/**`, and replaces the literal token `__BUILD_ID__` in `index.html` with `manifest.build_id` (cache-busting `?v=`). It also writes `dist/_headers` (architecture §7.2) and `dist/robots.txt` (`User-agent: *\nDisallow:` ).

`web/index.html` requirements:
- `<html lang="zh-CN" data-theme="light">`, `<meta charset="utf-8">`, viewport meta, `<title>美股宏观抄底逃顶观测台</title>`.
- **No inline `<script>` bodies and no `onclick=` attributes** (CSP `script-src 'self'`). No `type="module"`. No external URLs.
- Scripts, all `<script defer src="./assets/...?v=__BUILD_ID__">`, in this exact order:
  `vendor/echarts/echarts.min.js`, `js/formatters.js`, `js/data-loader.js`, `js/sparkline-svg.js`, `js/chart-helpers.js`, `js/shared-panels.js`, `js/views/view-0-buffett.js` … `view-6-margin-debt.js`, `js/app.js`.
- Static skeleton (ids are contracts used by app.js and the smoke test):
  `#app-header` (title, `#synthesis-banner`, `#toggle-spx`, `#toggle-events`, `#toggle-theme`), `#card-strip` (role=tablist), `#stage` (role=tabpanel) containing `#view-head` (title/current reading/regime badge), `#view-widget` (bespoke widget), `#view-controls` (range presets), `#view-chart` (chart container, min-height 520px desktop / 420px mobile), then `#panel-guide`, `#panel-extremes`, `#panel-reviews`, footer `#app-footer` (build id, generated_at, validation warnings, data provenance note). A `<noscript>` message in Chinese.

### 4.2 Global namespace & loader (`data-loader.js`)

```js
window.USMT = window.USMT || { views: {}, state: {} };
USMT.data = {
  load(key) -> Promise<object>,      // key: "manifest" | "benchmark" | indicator id
  cache: Map
};
window.__USMT_LOAD__ = function (key, payload) { /* resolve pending promise for key, store in cache */ };
```
- Path for key: `manifest` → `./data/manifest`, `benchmark` → `./data/benchmark`, id → `./data/indicators/<id>`.
- If `location.protocol === "file:"` → inject `<script src="<path>.js?v=<build>">` (removed after load); else `fetch("<path>.json?v=<build>", {cache: "no-cache"})` → `res.json()`; on fetch failure fall back to the script method once.
- The build id for data URLs comes from `document.querySelector('meta[name="usmt-build"]').content` (builder writes `<meta name="usmt-build" content="__BUILD_ID__">`).
- Timeout 20 s → rejected promise → `app.js` shows an inline error card "数据文件加载失败：<path>" (never shows stale fabricated values).
- Load order at startup: manifest → (render cards + banner) → benchmark ∥ active indicator → mount view. Other indicators load lazily on first switch.

### 4.3 `formatters.js` (`USMT.fmt`)
`num(v, d)`, `pct(v, d=1)` → "208.9%", `signedPct(v, d=1)` → "+22.4%", `pp(v, d=1)` → "+12.3pp", `bps(vPct)` → "352 bps" (×100), `usdB(v)` → "$916.6B", `usdT(vB, d=2)` → "$5.82T", `ratio(v, d=3)`, `date(iso)` → "2026-11-20", `month(iso)` → "2026-11", `pctile(p)` → "P97", `z(v)` → "+2.38σ", `fwd(v)` → `{text:"+27.6%", cls:"ret-up"|"ret-down"|"ret-na"}` (`null` → "—"). All numbers rendered in elements with class `num` (tabular mono). Return colours use tokens `--ret-up` / `--ret-down` (distinct from the 5-state palette; L4 chooses values consistent with frontend-plan).
`USMT.fmt.state(stateCode)` → `{icon, prefix, cls}` from the table in §2.5.4; CSS classes `state-BOTTOM_BUY`, `state-TACTICAL_ARMED`, `state-TOP_ESCAPE`, `state-WATCH_ELEVATED`, `state-NEUTRAL` map to frontend-plan §1.3 colours.

### 4.4 Cards (`sparkline-svg.js`, `app.js`)
- One `<button role="tab" class="card" data-id="<id>" aria-selected>` per `manifest.indicators[]`, contents: `tag_zh`, `short_zh`, `card.display` (big), `card.secondary.display`, badge from `card.regime` (`badge_zh`, state class), `<svg viewBox="0 0 140 36">` sparkline.
- `USMT.spark.render(svg, {values, thresholds, state})`: polyline over min/max of values ∪ threshold values (5% padding), dashed horizontal lines for thresholds, final point circle (class `spark-dot` with CSS pulse), `null` values break the line. No ECharts in cards.
- Layout per frontend-plan §3.3 (7 / 4+3 / snap strip).
- Routing: `location.hash` = `#<id>`; aliases `#<slug>` and `#<index>` are normalised via `history.replaceState`. Default `#0-buffett`. Keys `1`–`7` select index 0–6, `←`/`→` cycle (ignored when focus is in an input). `hashchange` re-renders.
- `#synthesis-banner` renders `manifest.synthesis.summary_zh` + `resonance_zh` with state-coloured count chips.

### 4.5 View module interface (each `views/view-N-*.js`)
```js
USMT.views["3-hy-oas"] = {
  mount(ctx) { },        // ctx = {payload, benchmark, manifest, els: {head, widget, controls, chart}, opts}
  update(opts) { },      // opts = {showSpx: bool, showEvents: bool, theme: "light"|"dark"}
  focusDate(iso) { },    // ensure iso in zoom window, showTip/highlight nearest point, pulse markPoint
  unmount() { }          // chart.dispose(), remove listeners/observers
};
```
`app.js` owns `#view-head`, the shared panels, toggles (`showSpx` default **true** for #0 #2 #5 #6, false for others; `showEvents` default true; both persisted in `localStorage` key `usmt.prefs`), theme (`usmt.theme`), and calls `view.update` on toggle. Theme change = `unmount` + `mount` (ECharts themes are init-time). Views never fetch data themselves and never hard-code data values; thresholds come from `payload.thresholds`, episodes/signals from `payload.signals`.

### 4.6 `chart-helpers.js` (`USMT.charts`)
| Function | Contract |
|---|---|
| `init(el, theme)` | `echarts.init(el, "usmt-"+theme, {renderer: "canvas"})`; attaches a throttled (100 ms) `ResizeObserver` → `resize()`; returns instance |
| `registerThemes()` | builds `usmt-light`/`usmt-dark` from CSS custom properties (`getComputedStyle(document.documentElement)`), called once on load |
| `pairs(dates, values)` | `[[date, v], …]` keeping `null` (lines break; `connectNulls: false`) |
| `bandAreas(thresholds, metric, yAxisIndex)` | `markArea` data for `type:"band"` (null from/to → axis min/max), coloured by `state`, opacity 0.08–0.12, label at right |
| `thresholdLines(thresholds, metric)` | `markLine` for `type:"line"` (dashed, labelled) |
| `recessionAreas(recessions)` | vertical gray `markArea` (`xAxis` ranges), label "衰退" |
| `eventPins(events, ids, seriesPairs)` | `markPoint` pins at `[event.date, value as-of event.date]` labelled ①②…; `kind` → symbol (top ▲ / bottom ● / shock ◆) ; click → `app.onEventPin(id)` |
| `spxSeries(benchmark, freq, yAxisIndex)` | line series from `benchmark[freq]` (`d`/`w`/`m`), `--sp500-line` colour, `yAxis.type:"log"`, name "S&P 500" |
| `rangePresets` | `{all:null, y10:[-10y,last], y5:[-5y,last], y1:[-1y,last], dotcom:["1999-01-01","2003-06-30"], gfc:["2007-01-01","2009-12-31"], covid22:["2020-01-01","2022-12-31"]}` |
| `applyRange(chart, key, lastDate)` | `dispatchAction({type:"dataZoom", startValue, endValue})` for all x-axes |
| `baseOption({grids, dataZoomXAxes})` | shared tooltip (`trigger:"axis"`, crosshair, formatter showing date + every series value via `USMT.fmt` + S&P), `dataZoom` inside+slider bound to all x-axes, `animation` off when any series > 4,000 points, `sampling:"lttb"` on daily series |
Multi-pane charts use **one ECharts instance with multiple `grid`s** sharing a `dataZoom` (so crosshair/zoom stay linked), not `echarts.connect`.

### 4.7 Per-view specifications (payload field → visual)

| View | Head widget (`#view-widget`) | Chart topology (`#view-chart`) | Default range | Data fields |
|---|---|---|---|---|
| **0 Buffett** | "双尺仪": `stats.ratio.pct` gauge + `signals.trend_dev_sigma` (−3σ…+3σ scale); scissors mini-bars `signals.scissors.mktcap_multiple` vs `gdp_multiple` since `base_date` | single grid; left y `ratio` %; mode toggle **[趋势通道]** (series `trend`, `band_m2`, `band_m1`, `band_p1`, `band_p2` from `series.w`; filled area between ±1σ grey, above +2σ crimson, below −1.5σ/−2σ emerald — compute −1.5σ as `trend*exp(-1.5*resid_sd)` client-side from `signals.trend`) vs **[绝对水位]** (`signals.abs_lines` markLines 80/120/160/200 + `thresholds` bands); secondary dotted series `series.q.z1_ratio` labelled "Fed Z.1 口径 (季度)"; right log y S&P (`benchmark.w`); recession areas; event pins | all | `series.w.{ratio,trend,band_*}`, `series.q.z1_ratio`, `signals.*` |
| **1 Shiller ECY** | tug-of-war equation bar from `signals.decomp_latest`: `[1/CAPE x%] − [Real10Y y%] = [ECY z%]`; provisional badge if latest month ∈ `signals.provisional_months` (tooltip shows `shiller_notes`); side table `signals.fwd10_by_bucket` (two windows) | 2 grids 60/40: top `ecy` with 4 bands from `thresholds` (<1.5 / 1.5–3 / 3–5 / ≥5); bottom `cape` (left y) vs `real10` (right y) + optional `ecy_tips` (toggle "叠加 TIPS 口径") | from 1990-01 (button "全部 1881→") | `series.m.{ecy,cape,real10,ecy_tips}` |
| **2 Yield curve** | 4-stage stepper (stage from `regime`/`signals.state`), stats chips: current episode/last episode `neg_days`, `min` (bps), `first_cross`, `uninvert`, days since, current s10y2y/s10y3m | 2 grids 45/55: top S&P log (`benchmark.d`) with amber `markArea` per episode `[start, uninvert]` and crimson hatched `markArea` `[uninvert, uninvert+540d]`; bottom `s10y2y` & `s10y3m`, bold 0-line, negative area fill, ◆ markPoints at each `uninvert` | all (1990→) | `series.d.{s10y2y,s10y3m}`, `signals.episodes` |
| **3 HY OAS** | 4-segment spectrum 3.5/5.5/8.0 with needle at `stats.oas.current`; turn radar: `chg_20d` (bps), `off_high_60d`, state text CRISIS vs CRISIS_TURN | grid 78% + histogram grid 22% (stack < 768px): main `oas` + markLines mean, +1σ, +2σ (`stats.oas`), bands; ↑ emerald markPoints at each episode `turn_date`; optional S&P; right horizontal bar chart of `signals.distribution.buckets` with `current_bucket` highlighted | all (1996-12→) | `series.d.oas`, `stats.oas`, `signals.*` |
| **4 VIX term** | contango/backwardation balance (`vix` vs `vix3m` latest); two-step lights: Step1 lit if `signals.pending` (armed date, peak), Step2 lit if latest washout within 10 trading days; hit-rate chips from `hit_stats` | 2 grids 55/45: top `ratio` with 1.00 bold line, ≥1.05 band, emerald dots at each `washouts[].signal_date`, crimson dot at `pending.peak_date`; bottom `vix` & `vix3m` + markLines 20/30/40 (+ optional S&P); signal table below chart: date, spx_close, 1m/3m/6m/12m fwd, win-rate footer | **5Y** (presets 1Y/5Y/2020/2008/全部 2007-12→) | `series.d.{vix,vix3m,ratio}`, `signals.*` |
| **5 Net liquidity** | formula deck `[WALCL] − [TGA] − [ON RRP] = [NetLiq]` in $T with `d4w`/`d13w` ($B) each from `signals.components_delta`, arrows: TGA↑/RRP↑ = "抽水↓", WALCL↑ = "注水↑" | 2 grids 62/38: top `netliq_b` ($T axis) vs S&P (right log, `benchmark.w`) + optional 13W Δ bars (client diff of netliq_b, 13 obs); bottom `walcl_b`, `tga_b`, `rrp_b` lines (or stacked areas) | from 2014-01-01 (button "全部 2002-12→") | `series.w.*`, `signals.*` |
| **6 Margin debt** | dual gauges: `margin_gdp` (with `prior_tops_margin_gdp` ticks) and `yoy` (with `peak_12m` → latest arrow) | 2 grids 50/50: top `margin_gdp` area + S&P log (`benchmark.m`); bottom `yoy` bars (≥40 crimson, ≤−25 emerald, else neutral), markLines +40/−25/0, ▲ markPoints at each `episodes[].rollover` | all (1997→) | `series.m.{margin_gdp,yoy,debit_b}`, `signals.*` |

Every view's `#view-head` (rendered by app.js) shows: `title_zh` + `title_en`, current primary value (`stats[primary].current` via the metric's formatter) with `current_date`, `pct` (P-value) and `z`, regime badge + `regime.summary_zh`, and a "最新数据" freshness line from `manifest.indicators[i].freshness` (stale → amber "数据滞后" chip).

### 4.8 Shared spine (`shared-panels.js`, `USMT.panels`)
- `renderGuide(el, payload, manifestEntry)`: 3 columns — (1) `guide.what_zh`, `guide.why_zh`, `formula.text_zh` + `<code>formula.expr</code>`; (2) `guide.how_zh[]` (playbook) + `guide.blind_spots_zh[]`; (3) provenance list from `payload.sources[]` (name, series_id, link `url` as plain text + `rel="noopener"` anchor, units, freq, first→last, fetched_at, `note_zh`) + build time.
- `renderExtremes(el, payload, onLocate)`: two tables (peaks left, troughs right; stacked < 768px) from `payload.extremes` (rank order), pinned first row "当前最新" from `stats[primary]`; columns: 日期, 周期节点 (`event_label_zh` or "—"), 指标值 (+ `z`σ · P`pct`), S&P 500, +6M, +1Y, +2Y, `[定位图表 ↗]` → `onLocate(date)` → scroll to `#view-chart` + `view.focusDate(date)`.
- `renderReviews(el, payload, onLocate)`: filter chips 全部 / ▲逃顶 (`top_escape`) / ●抄底 (`bottom_fish`) / ◆盲区与误判 (`watch_warning`+`lesson`); sort asc/desc toggle; each card: date, signal badge, data capsule from `auto` (value, S&P close, 12m fwd), `headline_zh`, `body_zh`, `user_notes_zh[]` as callouts, `tags`. Card element id `review-<date>`; event pin click → highlight & scroll card; card title click → `onLocate(date)`. Footer hint text from frontend-plan §5.3.
- All text inserted with `textContent` (never `innerHTML` with YAML-originated strings).

### 4.9 Compatibility checklist (L4 must self-verify)
- `file:///…/dist/index.html` works in Firefox and Chromium (loader script path), including switching all 7 views.
- Served from a sub-path (e.g. `python3 -m http.server` at repo root → `/dist/`): all URLs relative, works.
- CSP from `_headers` does not break anything (ECharts 6.1.0 only uses `new Function` in the GeoJSON string-parse fallback, which we never call).
- No console errors; no network requests to other origins.
- `vendor_assets.py`: downloads `https://cdn.jsdelivr.net/npm/echarts@6.1.0/dist/echarts.min.js` (fallback `https://unpkg.com/echarts@6.1.0/dist/echarts.min.js`) and `https://cdn.jsdelivr.net/npm/echarts@6.1.0/LICENSE`; verifies **sha256 `b66b25aeb4df84e33199dc21694014d336d222cbd9deb0e5a7c14bd6aa0d0fd0`** (1,121,883 bytes, verified identical on both CDNs 2026-11-23); writes `web/vendor/echarts/{echarts.min.js,LICENSE,VERSION,SHA256SUMS}`. The vendored file is committed; the script is only for (re)vendoring.

---

## 5. Validation gates (L2 `validator.py`)

Severity `fail` blocks build (exit 2); `warn` is surfaced in `manifest.validation.warnings` and the UI footer.

### 5.1 Gates
| Gate | Check | Severity |
|---|---|---|
| G1 Provenance | every `observations` row with origin `live`/`archive` has a `file_id` whose `rel_path` exists **or** a matching seed line in `data/seed/<id>.csv` (sha verified); every composite has both components | fail |
| G2 Span | earliest date ≤: W5000 1989-01-31, GDP 1990-01-01, CAPE 1990-01-01, T10Y2Y 1990-01-31, T10Y3M 1990-01-31, HY_OAS 1997-01-31, VIX 1990-01-31, VIX3M 2007-12-31, WALCL 2003-01-31, WTREGEN 2003-01-31, RRPONTSYD 2003-03-31, FINRA.DEBIT 1997-01-01, GSPC 1990-01-31 | fail |
| G3 Monotonic & gaps | strictly increasing unique dates; finite values; max gap: D series 10 calendar days (except known closures: 2001-09-10→2001-09-17; for W5000 also allow ≤ 7 days), W 14, M 62, Q 95 | fail (gaps → warn for YAHOO.W5000) |
| G4 Unit sanity | ranges: WALCL 5e5–1.2e7 (mn); WTREGEN 0–2.5e6; RRPONTSYD 0–3,000 (bn); GDP 5e3–6e4; W5000 1e3–2e5; T10Y2Y −3…4; HY_OAS 1.5–25; VIX 5–100; VIX3M 8–80; FINRA.DEBIT 5e4–5e6; CAPE 4–50; ECY −0.05…0.20 (decimal); day-over-day ratio jump > 3× (or < 1/3) on any level series (excl. RRPONTSYD, WTREGEN which legitimately move from ~0) | fail |
| G5 Landmarks | §5.3 table | fail |
| G6 Identities | 50 deterministic sample dates (every k-th) per indicator: recompute `ratio`, `ecy` identity (`real10 == 100/CAPE − ECY%`, real10 from CPI 120-month inflation), `ratio = vix/vix3m`, `netliq = walcl−tga−rrp`, `margin_gdp` from raw obs; abs err < 1e-6 | fail |
| G7 Freshness | per series latest vs today (UTC): D > 7 d warn, > 30 d fail; W > 14 warn, > 45 fail; M > 75 warn, > 150 fail; Q > 200 warn, > 300 fail | warn/fail |
| G8 Stitch overlap | HY_OAS & VIX3M overlap max diff ≤ 0.011, overlap ≥ 250 obs | fail |

### 5.2 Live-landmark tolerance policy
Market-data closes (VIX, CBOE, FRED daily rates/OAS, FINRA levels) are never revised → tight tolerance. GDP-based ratios get looser tolerance because BEA revises GDP. Shiller E/CPI revisions → CAPE tolerance 0.5.

### 5.3 Landmark table (`landmarks.py`, data — all verified 2026-11-23)

| # | Assertion | Expected | Tol |
|---|---|---|---|
| L01 | `CBOE.VIX` close 2020-03-16 | 82.69 | 0.01 |
| L02 | `CBOE.VIX` close 2008-11-20 | 80.86 | 0.01 |
| L03 | max(VIX) over all history is on 2020-03-16 | date match | — |
| L04 | `VIX3M` 2020-03-16 | 67.70 | 0.01 |
| L05 | ratio 2008-10-24 | 1.431 | 0.003 |
| L06 | max ratio ≥ 1.40 and occurs in 2008-10 | — | — |
| L07 | `FRED.T10Y2Y` min over 2022-2024 | −1.08 on 2023-07-03 | 0.005 |
| L08 | `FRED.T10Y3M` min over 2022-2024 | −1.89 on 2023-05-04 | 0.005 |
| L09 | 10Y2Y episode starting 2022-07-06 has uninvert 2024-09-06 (CONFIRM=20) | exact | — |
| L10 | 10Y3M episode starting 2022-10-18 has uninvert 2024-12-13 | exact | — |
| L11 | `HY_OAS` 2008-12-15 | 21.82 | 0.01 |
| L12 | `HY_OAS` 2020-03-23 | 10.87 | 0.01 |
| L13 | `HY_OAS` max in 2022 | 5.99 (2022-07-05) | 0.01 |
| L14 | `HY_OAS` first date | 1996-12-31 (3.13) | exact |
| L15 | Shiller CAPE 1999-12 | 44.20 | 0.5 |
| L16 | Shiller CAPE 2009-03 | 13.32 | 0.5 |
| L17 | ECY (%) 2009-03 | 7.26 | 0.25 |
| L18 | ECY (%) 2000-01 | −1.52 | 0.25 |
| L19 | Buffett ratio 2000-03-24 | 147.5 | 5.0 |
| L20 | Buffett ratio 2009-03-09 | 47.5 | 3.0 |
| L21 | Buffett ratio 2021-11-08 | 197.2 | 6.0 |
| L22 | Z.1 ratio 2009Q1 < 75 and 2021Q4 > 180 | — | — |
| L23 | netliq_b 2021-09-15 | 7137.1 | 15 |
| L24 | netliq_b 2022-12-28 | 5830 | 15 |
| L25 | `FRED.RRPONTSYD` 2022-12-30 | 2553.716 | 0.01 |
| L26 | `FINRA.DEBIT` 2007-07 | 416403 | 0 (exact) |
| L27 | margin yoy 2000-03 | 80.5 | 1.0 |
| L28 | margin yoy 2007-07 | 62.6 | 1.0 |
| L29 | margin yoy 2021-03 | 71.6 | 1.0 |
| L30 | margin yoy min 2009 | −47.1 (2009-02) | 1.0 |
| L31 | `YAHOO.GSPC` 2009-03-09 | 676.53 | 0.02 |
| L32 | `YAHOO.GSPC` 2007-10-09 | 1565.15 | 0.02 |
| L33 | `YAHOO.W5000` 2009-03-09 | 6858 | 2 |
| L34 | margin euphoria rollovers include 2000-10, 2007-11, 2021-11 | exact months | — |
| L35 | HY crisis turns include 2002-11-18, 2008-12-22, 2020-03-26 | exact | — |

---

## 6. Test & acceptance plan

### 6.1 Automated (pytest)
- `pytest -q` (default, **network-blocked** via `conftest.py` monkeypatching `socket.socket.connect` to raise unless marker `live`): all unit + seed-based tests.
- `tests/conftest.py` fixture `tmp_db`: new SQLite in `tmp_path`, `migrate`, `import_seeds`, `rebuild_composites` → session-scoped.
- **L1**: parsers on real seed/raw-format text (header strictness, blank/`.` skipping, gzip, MM/DD/YYYY, Shiller `2026.1`→October, FINRA newest-first), upsert/revision logging, never-delete rule, stitch overlap error path (by perturbing a copy of real rows in-memory), seed SHA mismatch abort, `--from-raw` round-trip.
- **L2**: `math_stats` on synthetic inputs (percentile edge cases, ties, topk separation, loglinear exact fit on `exp(a+bt)`); each `ind*` against `tmp_db` reproducing §2.5.5 expected values (as-of pinned: `compute_all(conn, as_of="2026-11-20")` — values for dates ≤ that are frozen except GDP-dependent ones (use tolerances)); validator: all gates pass on seeds; injected failures (unit ×1000, duplicate date, gap) are caught.
- **L3**: build into `tmp_path/dist`; every JSON validates against `schemas/*.json` (via `schema_check.py`); `.js` twin == `window.__USMT_LOAD__(key, json)`; no `NaN`; all `event_ids` exist; all placeholders rendered; total size bound; atomic swap (dist untouched if build raises); `_headers` present; all asset paths in `index.html` relative.
- **L4** `test_web_static.py`: parse `web/index.html` → every `src`/`href` relative & exists after build; no `http(s)://` in `web/**` except in comments/LICENSE; no `type="module"`; `vendor/echarts/SHA256SUMS` matches file; each `views/view-N-*.js` registers `USMT.views["<id>"]`.
- **Live** (`pytest -m live`, L1): each source URL returns expected header/magic; Shiller scrape finds a URL; FINRA scrape finds xlsx; Yahoo returns > 9,000 bars.

### 6.2 Pipeline acceptance (verifier runs, in order)
1. `python3 -m venv --system-site-packages .venv && .venv/bin/pip install -r requirements.txt`
2. Fresh clone state (no `data/market_tracker.sqlite3`): `.venv/bin/python -m tracker fetch` → exit 0 (or 3 with only optional sources failing); `tracker status` shows every §2.1 series with expected earliest date.
3. `tracker compute && tracker validate` → exit 0; report lists G1–G8 ok; spot-check 10 landmarks by hand against data-sources.md.
4. `tracker build` → `dist/` contains index.html, _headers, assets/vendor/echarts.min.js, data/manifest.{json,js}, benchmark.{json,js}, 7×indicator pairs.
5. **Offline rebuild:** `unshare -n` (or disable network) → `tracker fetch --from-raw && tracker compute && tracker validate && tracker build` → byte-identical `dist/data/indicators/*.json` except `generated_at`/`build_id`.
6. **Seed-only rebuild:** delete DB, offline: `tracker seed import && tracker compute && tracker validate && tracker build` → passes.
7. `pytest -q` green offline; `pytest -m live` green online.

### 6.3 Browser/HTTP smoke (L5)
- `tracker serve --port 8080` → `curl -sf` every file referenced by manifest (200, correct content-type for .js/.json).
- `grep -R "https\?://" dist/assets dist/index.html` → only inside vendor license comments.
- Headless (if available; else document manual): Chromium/Firefox `--headless` screenshot of `http://127.0.0.1:8080/#<slug>` for all 7 slugs and of `file:///…/dist/index.html#vix-term`; console has zero errors; 7 cards render with values equal to manifest `card.display`; switching via click, hash, and keys `1`–`7` works; each view shows chart canvas, guide, extremes table (≥ 6 rows), reviews (≥ 4).
- Values displayed for "current" in each view equal `stats[primary].current` formatted.
- Responsive check at 1440×900 and 390×844.
