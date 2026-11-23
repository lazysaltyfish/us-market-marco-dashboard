# 数据源审计 · Data Sources Audit (live-verified)

> Owner: `@spec` · Probed live from this environment on **2026-11-23 (JST)**.
> Rule #1: **所有数据都是真实的。** Every series below was downloaded, parsed and sanity-checked against known historical landmarks. Nothing is mocked, interpolated into existence, or hand-typed. Where a public source has a hole, we document the hole and how it is filled with *other real data* (never synthetic data).

---

## 0. Environment facts

| Item | Finding |
|---|---|
| Internet | ✅ Full outbound HTTPS (FRED, CBOE, Treasury, Yahoo, FINRA, shillerdata.com, web.archive.org, pypi, jsdelivr, npm registry all 200). |
| Python | `python3` **3.15.2**, stdlib `sqlite3` (SQLite **3.54.1**), `zipfile`, `xml.etree`, `csv`, `json`, `statistics`. |
| Installed py pkgs | `httpx`, `requests`, `jinja2`, `yaml` (PyYAML). **NOT installed:** pandas, numpy, xlrd, openpyxl, pytest, playwright, lxml. |
| pip / venv | ✅ `python3 -m venv .venv && .venv/bin/pip install xlrd==2.0.2 openpyxl==3.1.5` works (verified). |
| Go | `go1.27.3` present (not needed). |
| Node | `node` exists at `~/.local/bin/node` but is **forbidden** by project rules. Not needed: chart libs are downloaded as prebuilt UMD files with `curl`. |
| `sqlite3` CLI | not installed (use Python stdlib). |

**Recommendation:** Python 3 + project-local `.venv` with exactly `xlrd==2.0.2` (Shiller BIFF `.xls`), `openpyxl==3.1.5` (FINRA `.xlsx`; stdlib `zipfile` parsing is an acceptable fallback), `PyYAML`, `Jinja2` (already present), `pytest` for tests. **No pandas/numpy** — all math is simple and done in stdlib (avoids missing 3.15 wheels).

### Charting library vendoring (no Node)

| Lib | Version (npm latest) | License | Download (verified 200) | Size |
|---|---|---|---|---|
| **Apache ECharts** (recommended) | **6.1.0** | Apache-2.0 | `https://cdn.jsdelivr.net/npm/echarts@6.1.0/dist/echarts.min.js` (mirror: `https://unpkg.com/echarts@6.1.0/dist/echarts.min.js`, tarball `https://registry.npmjs.org/echarts/-/echarts-6.1.0.tgz`) | 1,121,883 B |
| TradingView Lightweight Charts (alt) | 5.3.0 | Apache-2.0 | `https://cdn.jsdelivr.net/npm/lightweight-charts@5.3.0/dist/lightweight-charts.standalone.production.js` (verified 200) | 198,600 B |

ECharts is preferred: markArea (threshold zones), markPoint/markLine (events, extremes), dataZoom, dual axes, log axis, visualMap — all needed by the bespoke views. Vendor once into `vendor/echarts/echarts.min.js` + `LICENSE` + `SHA256SUMS`; the build copies it into `dist/assets/vendor/`. Runtime never touches a CDN.

---

## 1. Summary matrix

| # | Indicator | Primary real source(s) | Freq | History (verified) | Latest real obs (at probe) | Status |
|---|---|---|---|---|---|---|
| 0 | Buffett Indicator | Yahoo `^W5000` (FT Wilshire 5000 Full Cap, daily) ÷ FRED `GDP`; cross-check FRED Z.1 `NCBEILQ027S` | D / Q | W5000 1989-01-03→; GDP 1947Q1→; Z.1 1945Q4→ | W5000 2026-11-20; GDP 2026Q3; Z.1 2026Q2 | ✅ |
| 1 | Shiller CAPE & ECY | shillerdata.com `ie_data.xls` (sheet `Data`); optional FRED `DFII10` | M (D for TIPS) | 1871-01→ (CAPE from 1881-01) | 2026-11 (partial, "Nov 12th close") | ✅ (URL must be scraped) |
| 2 | Yield curve spreads | FRED `T10Y2Y`, `T10Y3M` (+`DGS10`,`DGS2`,`DGS3MO`); Treasury CSV cross-check | D | T10Y2Y 1976-06-01→; T10Y3M 1982-01-04→ | 2026-11-20 | ✅ |
| 3 | HY OAS | FRED `BAMLH0A0HYM2` (**3-yr window only**) + **Wayback archived FRED CSV** for 1996-12-31→2025-11-03 | D | 1996-12-31→ (stitched) | 2026-11-19 | ⚠️ ✅ (seed required) |
| 4 | VIX & VIX/VIX3M | CBOE `VIX_History.csv`, `VIX3M_History.csv`; FRED `VXVCLS` for 2007-12-04→2009-09-17 | D | VIX 1990-01-02→; VIX3M 2007-12-04→ (stitched) | 2026-11-20 | ✅ |
| 5 | Fed Net Liquidity | FRED `WALCL`, `WTREGEN`, `RRPONTSYD` | W (Wed) / D | 2002-12-18→ | 2026-11-18 (weekly) | ✅ |
| 6 | Margin Debt / GDP & YoY | FINRA `margin-statistics.xlsx` + FRED `GDP` | M | 1997-01→ | 2026-10 | ✅ |
| B | S&P 500 benchmark | Yahoo `^GSPC` (daily); fallback FRED `SP500` (10y) + Shiller monthly `P` | D | 1927→ (we use 1990→) | 2026-11-20 | ✅ |

### ⚠️ Critical findings (affect architecture)

1. **FRED truncates ALL ICE BofA series to a rolling 3-year window** (`BAMLH0A0HYM2` now begins 2023-11-21; `cosd=`, `vintage_date=`, ALFRED all return the same 3 years; DBnomics search returns nothing). The **only** free full-history copy found is the Internet Archive snapshot of FRED's own CSV (see §3). ⇒ the system **must** ship committed, checksummed **seed snapshots** (`data/seed/…`) and **never delete history** from SQLite when a live source shrinks.
2. **FRED Wilshire series (`WILL5000PRFC`, `WILL5000INDFC`) are gone** (HTML 404 page). Daily total-market proxy = Yahoo `^W5000`.
3. **Stooq is behind a JavaScript anti-bot challenge** → excluded (we do not bypass such gates).
4. **Yahoo v8 returns HTTP 429 without a browser `User-Agent`**; with `User-Agent: Mozilla/5.0 …` it returns 200 (query1 & query2 hosts). It is an unofficial endpoint → seed snapshot + documented fallbacks.
5. **Shiller download URL changes on every update** (UUID path on `img1.wsimg.com`). The old non-UUID wsimg URL is stale (Last-Modified 2024-09-04) and the Yale URL is stale (2023-10-17). Must scrape `https://shillerdata.com/` for the `href` containing `ie_data.xls`.
6. **CBOE CDN requires following a 307 redirect** (`curl -L` / `follow_redirects=True`) and a UA header.
7. **CBOE `VIX3M_History.csv` starts 2009-09-18**, not 2007. FRED `VXVCLS` (same CBOE series) starts 2007-12-04; overlap 4,320 days with **max diff 0.00** → stitch.
8. **Units differ:** `WALCL`, `WTREGEN` = **$ millions**; `RRPONTSYD` = **$ billions**; `GDP` = **$ billions SAAR**; Z.1 `NCBEILQ027S` = **$ millions**; FINRA = **$ millions**; OAS / yields = **percent** (not bps).
9. **Live market state at probe:** VIX 35.89 (2026-11-20, intraday high 40.03), VIX/VIX3M = **1.160** (inverted), HY OAS 3.52 (2026-11-19), T10Y2Y +0.29, T10Y3M +0.60, Buffett ≈ 209%, CAPE 39.37 (Nov-2026), margin debt $1.448T (Oct-2026). The dashboard will open in an *active stress* regime — copy should handle that honestly.

---

## 2. Per-source details

Common FRED endpoint (no API key, verified): `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<SERIES>`
- Response: `text/csv`, header `observation_date,<SERIES>`, ISO dates, missing values are **empty string** (older files used `.` — treat both as NULL).
- Latency ~0.15 s; full history in one request.

### 2.0 Buffett Indicator — 巴菲特指标

**A. Total market value, daily — Yahoo Finance `^W5000`**
- URL: `https://query1.finance.yahoo.com/v8/finance/chart/%5EW5000?period1=0&period2=9999999999&interval=1d&events=history` (header `User-Agent: Mozilla/5.0 (X11; Linux x86_64)`; fallback host `query2`).
- JSON path: `chart.result[0].timestamp[]` (unix s), `chart.result[0].indicators.quote[0].close[]`, `meta.gmtoffset` (0 for ^W5000, exchange tz `Europe/London`; bars stamped 08:00 UTC).
- **Date rule:** `date = utcfromtimestamp(ts + meta.gmtoffset).date()`.
- 9,713 bars 1989-01-03 → 2026-11-20; **269 null closes** (skip; e.g. 2022-01-03 is null); gaps >5d only 2001-09-11 week, 2010-12-24..28, 2021-12-24..28. Daily moves >9% only on genuine crash days (2008-10-13, 2020-03-16 −12.2%, 2025-04-09 …) → no bad ticks.
- **Units:** index points. The Wilshire 5000 Full Cap was designed so 1 point ≈ US$1 billion of total US market cap. Verified against Fed Z.1: `W5000 / (NCBEILQ027S/1000)` = 0.82–0.95 across 1999–2026 (Z.1 nonfinancial-only differs in scope), i.e. the "points ≈ $bn" convention gives the industry-standard Buffett levels.

**B. Nominal GDP — FRED `GDP`**
- Quarterly, **$ billions, SAAR**, dated at quarter **start** (`2026-07-01` = 2026Q3 = 33,010.036). 1947Q1 →. Latest 2026Q3.

**C. Cross-check market value — FRED Z.1 `NCBEILQ027S`** ("Nonfinancial corporate business; corporate equities; liability, Level")
- Quarterly, **$ millions**, end-of-quarter level stamped at quarter start. 1945Q4 → 2026Q2 (≈ 1 quarter publication lag). `NCBCEL` is an identical alias. (`BOGZ1FL893064105Q`, all-sector equities incl. foreign/closely-held, is too broad — do not use.)

**Exact formula (primary, daily):**
```
GDP_q(d)     = GDP value of the calendar quarter containing d; if not yet published, the latest published quarter (forward fill).
Buffett(d)   = W5000_close(d) [≈ $bn] / GDP_q(d) [$bn SAAR] × 100   (%)
```
**Cross-check (quarterly):** `Buffett_Z1(q) = NCBEILQ027S(q)/1000 / GDP(q) × 100`.

**Verified landmarks (computed from the real downloads):**

| Date | W5000 | Buffett (W5000/GDP) | Z.1/GDP (quarter) |
|---|---|---|---|
| 2000-03-24 (dot-com top) | 14,752 | **147.5%** (max 1999-2000) | 162.6% (2000Q1) |
| 2002-10-09 (bottom) | 7,343 | **66.4%** | 78.9% (2002Q3) |
| 2007-06-04 | — | 108.1% | 120.6% (2007Q3) |
| 2009-03-09 (GFC bottom) | 6,858 | **47.5%** | 69.0% (2009Q1) |
| 2021-11-08 (top) | — | **197.2%** | 218.7% (2021Q4) |
| 2022-10-14 (bottom) | — | 133.6% | 153.3% (2022Q3) |
| 2026-08-13 (all-time high) | — | **236.4%** | 255.0% (2026Q2) |
| 2026-11-20 (latest) | 68,957 | **208.9%** | — |

These match the widely cited landmarks (2000 ≈ 140–150%, 2009 ≈ 50–60%, 2021 ≈ 200%). Z.1 line runs ~10–20 pp higher by construction; show it only as a secondary "Fed Z.1 cross-check" series.

### 2.1 Shiller CAPE & ECY — 席勒超额收益率

- Landing page: `https://shillerdata.com/` → scrape first `href` matching `ie_data\.xls`, e.g. `//img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/249997aa-1eef-4237-93ec-2d319f7881ab/ie_data.xls?ver=1794837439406` (prefix `https:`). File 1,666,048 B, BIFF `.xls` → **`xlrd`** required.
- Sheets: `['Disclaimer', 'Data']`. Header text rows 0–7; **row index 7** holds short names; **data starts at row index 8** (1871.01); trailing footnote row(s) where col A is not a float (e.g. `'Nov price is Nov 12th close'`, `'Oct/Nov CPI estimated'`, `'Nov GS10 is Nov 12th value'`) — capture these as `notes` metadata.
- Columns (0-based): `0 Date` (float `YYYY.MM`), `1 P` (S&P Comp. monthly avg close), `2 D`, `3 E`, `4 CPI`, `5 Date Fraction`, `6 GS10` (%), `7 Real Price`, `8 Real Dividend`, `9 Real TR Price`, `10 Real Earnings`, `11 Real TR Scaled Earnings`, **`12 CAPE`** (P/E10, `'NA'` before 1881), `14 TR CAPE`, **`16 Excess CAPE Yield`** (decimal, e.g. 0.0113), `17 Monthly Total Bond Returns`, `18 Real Total Bond Returns`, `19–21` 10-yr forward annualized returns (blank for last 10 yrs).
- ⚠️ **Date parsing trap:** `2026.1` is **October** and `2026.01` is January. Parse `month = int(round((x - int(x)) * 100))`.
- Rows: 1,871 data rows 1871-01 → **2026-11**. Latest month is partial (mid-month price, estimated CPI) → flag `provisional=true` for the last 1–2 rows (detect via footnote text or blank `D`/`E`).
- **ECY formula verified exactly** (matches column 16 to 4 decimals for 1999-12, 2009-03, 2021-11, 2026-10, 2026-11):
  ```
  infl10(t) = (CPI(t) / CPI(t-120 months))^(1/10) - 1
  real10(t) = GS10(t)/100 - infl10(t)
  ECY(t)    = 1/CAPE(t) - real10(t)          (decimal; ×100 for %)
  ```
- Landmarks: CAPE max **44.20 (1999-12)**, 2009-03 **13.32** (post-1990 min), 2021-11 38.58, 2026-11 39.37. ECY: 1999-12 **−1.09%**, 2009-03 **+7.26%**, 2021-11 +3.11%, 2026-10 +0.80%, 2026-11 +1.13%.
- **Optional TIPS variant** (daily real rate, market-based): FRED `DFII10` (10-yr TIPS constant maturity, %, daily 2003-01-02 → 2026-11-19; min −1.19 on 2021-08-03, max 3.15 on 2008-11-21). `ECY_TIPS(m) = 1/CAPE(m) − mean(DFII10 in month m)/100`. Treasury real yield curve CSV (`type=daily_treasury_real_yield_curve`, columns `Date,"5 YR","7 YR","10 YR","20 YR","30 YR"`) is the official cross-check. Canonical indicator = Shiller column 16.

### 2.2 Treasury yield spreads — 美债收益率曲线利差

- FRED (primary): `T10Y2Y` (1976-06-01→2026-11-20, 13,169 rows, 554 empty holiday rows), `T10Y3M` (1982-01-04→2026-11-20), components `DGS10` (1962→), `DGS2` (1976-06→), `DGS3MO` (1981-09→). Units: percent. Note FRED publishes `T10Y2Y`/`T10Y3M` ~1 day before the `DGSxx` components.
- Consistency: `T10Y2Y == DGS10 − DGS2` on all but 2 days (1990-11-21, 1991-01-29) → use the published spread series directly.
- Treasury official (cross-check / fallback, slower, ~1–20 s): `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/<YYYY>/all?type=daily_treasury_yield_curve&field_tdr_date_value=<YYYY>&page&_format=csv` — header varies by year (2026: `Date,"1 Mo","1.5 Month","2 Mo","3 Mo","4 Mo","6 Mo","1 Yr","2 Yr","3 Yr","5 Yr","7 Yr","10 Yr","20 Yr","30 Yr"`; 2000: no 1/1.5/2/4 Mo), date `MM/DD/YYYY`, newest first. 2026-11-20: 10Y 4.92 − 2Y 4.63 = **0.29** = FRED `T10Y2Y`.
- **Verified inversion episodes** (raw sign changes; implementation applies hysteresis, see spec):

| Spread | Inversion | Min | Un-inversion (first >0) |
|---|---|---|---|
| 10Y−2Y | 2000-02-11 → 2000-12-26 | −0.52 | 2000-12-27 |
| 10Y−2Y | 2006-08-17 → 2007-03-20 | −0.19 | 2007-03-21 (plus 18 re-inverted days 2007-05-03 → 2007-06-05) |
| 10Y−2Y | 2019-08-27 → 2019-08-29 (3 days) | −0.04 | 2019-08-30 |
| 10Y−2Y | **2022-07-06 → 2024-08-26** | **−1.08 (2023-07-03)** | **2024-08-27** |
| 10Y−3M | 2000-07-19 → 2001-01-19 | −0.95 | 2001-01-22 |
| 10Y−3M | 2006-07-19 → 2007-05-29 | −0.64 | 2007-05-30 |
| 10Y−3M | 2019-07-24 → 2019-10-10 | −0.52 | 2019-10-11 |
| 10Y−3M | **2022-10-25 → 2024-12-12** | **−1.89 (2023-05-04)** | **2024-12-13** |

### 2.3 High-Yield OAS — 高收益债信用利差 ⚠️

- **Live:** `https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2` → only **2023-11-21 → 2026-11-19** (795 rows). Units: **percent** (3.52 = 352 bp). Same truncation for `BAMLH0A0HYM2EY`, `BAMLC0A0CM`, `BAMLH0A3HYC`, etc.
- **History (real, archived copy of the same FRED file):**
  `https://web.archive.org/web/20251104204105id_/https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2`
  - The `id_` modifier returns the original bytes; body is **gzip-compressed** (decompress if it starts with `\x1f\x8b`).
  - 7,622 lines, `observation_date,BAMLH0A0HYM2`, **1996-12-31 → 2025-11-03**, holidays as empty values.
  - CDX listing: `https://web.archive.org/cdx/search/cdx?url=fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2*&output=json` — 20251104204105 is the **only** full-history capture (length 32,013); all 2026 captures are the 3-yr window.
  - **Integrity check:** overlap with live FRED = 511 trading days (2023-11-21→2025-11-03), **max abs diff = 0.00**.
- **Stitch rule:** archive rows with date < first live date, live rows for everything ≥ first live date; persist all rows forever in SQLite + commit the stitched seed CSV with SHA-256.
- Landmarks (real): all-time max **21.82 (2008-12-15)**; 2008-12-10..19 ≥ 20.4; 2000-12-31 9.16; **2020-03-23 10.87**; 2022 max **5.99 (2022-07-05)**, 2022-10-12 5.31; all-time min **2.41 (2007-06-01)**; 2026-11-19 3.52.
  (Note: the brief's "2022.10 ≈ 5.8%" is approximate; the real 2022 peak was 5.99% in early July, Oct-2022 peaked ≈ 5.3–5.4%.)

### 2.4 VIX & term structure — VIX 恐慌指数 & 期限结构

- `https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv` (307 redirect → follow; send UA). Header `DATE,OPEN,HIGH,LOW,CLOSE`, date `MM/DD/YYYY`, oldest first. 9,321 rows 1990-01-02 → **2026-11-20**.
- `https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv` same format, **2009-09-18** → 2026-11-20. (`VXV_History.csv` → AccessDenied.)
- FRED `VXVCLS` (close only) 2007-12-04 → 2026-11-19; FRED `VIXCLS` 1990-01-02 → 2026-11-19 (CBOE is 1 day fresher → CBOE primary).
- Stitch VIX3M: FRED `VXVCLS` for dates < 2009-09-18, CBOE thereafter (overlap 4,320 days, max diff 0.00).
- Landmarks: VIX close max **82.69 (2020-03-16)** (intraday 83.56), 2008-11-20 **80.86**, 2008-10-24 79.13 (intraday 89.53), min 9.14 (2017-11-03). VIX/VIX3M max **1.431 (2008-10-24)**; 2011-08-08 1.260; 2015-08-24 1.308; 2018-02-05 1.327; 2018-12-24 1.251; 2020-03-16 **1.221**; 2024-08-05 1.144; 2025-04-08 1.261; **2026-11-20 1.160**.

### 2.5 Fed Net Liquidity — 美联储净流动性

| Series | Meaning | Units | Freq / stamp | Range |
|---|---|---|---|---|
| `WALCL` | Fed total assets (H.4.1) | **$ millions** | Weekly, Wednesday level | 2002-12-18 → 2026-11-18 |
| `WTREGEN` | Treasury General Account (H.4.1) | **$ millions** | Weekly, Wednesday level | 2002-12-18 → 2026-11-18 |
| `RRPONTSYD` | ON RRP total accepted (NY Fed) | **$ billions** | Daily (business days) | 2003-02-07 → 2026-11-20 |

**Formula (weekly, on each WALCL Wednesday `w`):**
```
RRP_B(w) = RRPONTSYD value on w, else latest prior observation (as-of join); 0.0 if none (before 2003-02-07)
NetLiq_B(w) = WALCL(w)/1000 - WTREGEN(w)/1000 - RRP_B(w)          ($ billions; /1000 for $ trillions)
```
Verified levels: 2002-12-18 $714B; 2008-12-31 $2,100B; 2014-10-29 $4,234B; 2019-09-11 $3,581B; **max $7,137B (2021-09-15)**; 2022-12-28 $5,830B (RRP peak $2,553.7B on 2022-12-30); 2024-12-25 $5,940B; **2026-11-18 $5,825B** (WALCL 6,741B − TGA 917B − RRP 0.3B). ✅ Matches the "~$6T in 2021-2024" landmark.
RRP is not 0 before 2013 — small operations exist from 2003; treat as real values.

Optional daily cross-checks (not primary):
- Treasury Fiscal Data DTS: `https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance?sort=-record_date&page[size]=…` ($ millions). ⚠️ `account_type` naming changed: ≤2021-09-30 `"Federal Reserve Account"` (value in `close_today_bal`); from 2021-10-01 `"Treasury General Account (TGA)"` (`close_today_bal`); later `"Treasury General Account (TGA) Closing Balance"` with the value in **`open_today_bal`** and `close_today_bal="null"`. Too messy for primary use.
- NY Fed: `https://markets.newyorkfed.org/api/rp/reverserepo/propositions/search.json?startDate=YYYY-MM-DD&endDate=YYYY-MM-DD` → `repo.operations[].totalAmtAccepted` in **dollars** (401,000,000 on 2026-11-20 = RRPONTSYD 0.401).

### 2.6 FINRA Margin Debt — 融资融券杠杆率

- Page: `https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics` (scrape `href` ending `margin-statistics.xlsx` — currently still the 2021-03 path).
- File: `https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx` (20,993 B, Last-Modified 2026-11-13; same URL is overwritten monthly). Send UA.
- One sheet `Customer Margin Balances`; row 1 header:
  `Year-Month` | `Debit Balances in Customers' Securities Margin Accounts` | `Free Credit Balances in Customers' Cash Accounts` | `Free Credit Balances in Customers' Securities Margin Accounts`
- `Year-Month` is a **string `YYYY-MM`**, rows sorted **newest first**, 358 rows **1997-01 → 2026-10**, no missing months. Units **$ millions**. Col 4 is empty (None) before 2010-02 (NYSE era combined free credits — methodology note: data through Jan-2010 were NYSE-collected).
- Formulas: `MarginYoY(m) = Debit(m)/Debit(m-12) − 1`; `MarginGDP(m) = Debit(m)/1000 / GDP_q(m) × 100` (GDP of the quarter containing m, forward-filled).
- Landmarks (real): YoY peaks **+80.5% (2000-03)**, **+62.6% (2007-07)**, **+71.6% (2021-03)** (2021-10 still +41.9%), troughs −47.1% (2009-02), −40.8% (2008-12), −33.3% (2022-12). 2024-26: max +53.7% (2026-05). Margin/GDP: 2000-03 3.00%, 2007-07 2.86%, 2009-02 1.38%, 2021-10 3.77%, **max 4.61% (2026-06)**, 2026-10 4.39% ($1,448,360M).

### 2.B S&P 500 benchmark

- Yahoo `^GSPC`: `https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?period1=0&period2=9999999999&interval=1d&events=history` (UA required). 14,345 bars 1970-01-02 → 2026-11-20, 0 nulls, `gmtoffset=-18000` (bars stamped 14:30 UTC → apply offset). Use 1990-01-01 onward in the UI.
- Landmarks: 2000-03-24 1,527.46; 2002-10-09 776.76; 2007-10-09 1,565.15; 2009-03-09 676.53; 2020-02-19 3,386.15; 2020-03-23 2,237.40; 2022-01-03 4,796.56; 2022-10-12 3,577.03; ATH 7,818.93 (2026-10-06); 2026-11-20 6,910.39.
- Fallbacks: FRED `SP500` (daily, 2016-11-21 → only 10 years); Shiller `P` monthly (1871→). Stooq excluded (anti-bot).

### 2.R Recession shading (context layer for every chart)

- FRED `USREC` (NBER-based recession indicator, monthly 0/1, 1854-12 → 2026-10). Recession months since 1985: **1990-08→1991-03, 2001-04→2001-11, 2008-01→2009-06, 2020-03→2020-04**. Convert runs of 1 into `[start_month_first_day, last_month_end_day]` bands.

### 2.E Event anchor closes (S&P 500, Yahoo ^GSPC, verified)

2008-09-15 (Lehman) 1,192.70 · 2011-08-08 1,119.46 · 2011-10-03 1,099.23 · 2016-02-11 1,829.08 · 2018-01-26 2,872.87 · 2018-02-05 2,648.94 · 2018-12-24 2,351.10 · 2021-11-19 4,697.96 · 2023-03-10 3,861.59 · 2024-08-05 5,186.33 · 2025-02-19 6,144.15 · 2025-04-08 4,982.77. (Builder must look these up from SQLite, never hard-code.)

---

## 3. Seed snapshot policy (mandatory)

Because two critical inputs are unofficial or shrinking (Yahoo, FRED-ICE), every fetcher writes the raw response to `data/raw/<source>/<series>/<UTC-timestamp>.<ext>` and the normalized series to SQLite. A committed, versioned `data/seed/<series>.csv` (+ `data/seed/SHA256SUMS`, `data/seed/SOURCES.md` stating original URL and capture time) lets `build` run fully offline and lets `fetch` backfill when an upstream window shrinks. Upsert rule: live data overrides seed on overlapping dates **only after** an overlap-consistency check passes (tolerance per series in the implementation spec); dates absent from the live response are **never deleted**.

## 4. Source reliability ranking & fallbacks

| Series | Primary | Fallback 1 | Fallback 2 |
|---|---|---|---|
| W5000 | Yahoo query1 | Yahoo query2 | seed + Z.1-anchored quarterly only |
| GDP | FRED `GDP` | — | seed |
| Z.1 | FRED `NCBEILQ027S` | — | seed |
| CAPE/ECY | shillerdata.com scrape | last good raw xls | seed CSV |
| T10Y2Y/T10Y3M | FRED | Treasury CSV (compute 10Y−2Y, 10Y−3M) | seed |
| HY OAS | FRED (3y) | — | seed (Wayback 1996–2025) |
| VIX / VIX3M | CBOE CSV | FRED `VIXCLS` / `VXVCLS` | seed |
| WALCL/WTREGEN/RRP | FRED | NY Fed API (RRP) / DTS (TGA) | seed |
| FINRA | finra.org xlsx | last good raw xlsx | seed |
| S&P 500 | Yahoo ^GSPC | FRED SP500 (10y) | seed |
