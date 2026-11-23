# Seed Data Sources

Exported at (UTC): `2026-11-23T02:54:40Z`

All seed CSV files are exported strictly from real public data downloads and verified via `SHA256SUMS`.
Composite series (`HY_OAS`, `VIX3M`) are intentionally omitted from CSV seeds and deterministically rebuilt by `tracker/fetchers/stitcher.py`.

| Series ID | Source | Units | Freq | Rows | First | Last | Source URL |
|---|---|---|---|---:|---|---|---|
| `FRED.GDP` | fred | USD bn SAAR | Q | 319 | 1947-01-01 | 2026-07-01 | https://fred.stlouisfed.org/series/GDP |
| `FRED.NCBEILQ027S` | fred | USD mn | Q | 305 | 1945-10-01 | 2026-04-01 | https://fred.stlouisfed.org/series/NCBEILQ027S |
| `YAHOO.W5000` | yahoo | index pts | D | 9444 | 1989-01-03 | 2026-11-20 | https://finance.yahoo.com/quote/%5EW5000/history |
| `YAHOO.GSPC` | yahoo | index pts | D | 10554 | 1985-01-02 | 2026-11-20 | https://finance.yahoo.com/quote/%5EGSPC/history |
| `SHILLER.P` | shiller | USD | M | 1871 | 1871-01-01 | 2026-11-01 | https://shillerdata.com/ |
| `SHILLER.D` | shiller | USD | M | 1869 | 1871-01-01 | 2026-09-01 | https://shillerdata.com/ |
| `SHILLER.E` | shiller | USD | M | 1869 | 1871-01-01 | 2026-09-01 | https://shillerdata.com/ |
| `SHILLER.CPI` | shiller | index | M | 1871 | 1871-01-01 | 2026-11-01 | https://shillerdata.com/ |
| `SHILLER.GS10` | shiller | % | M | 1871 | 1871-01-01 | 2026-11-01 | https://shillerdata.com/ |
| `SHILLER.CAPE` | shiller | x | M | 1751 | 1881-01-01 | 2026-11-01 | https://shillerdata.com/ |
| `SHILLER.ECY` | shiller | decimal | M | 1751 | 1881-01-01 | 2026-11-01 | https://shillerdata.com/ |
| `SHILLER.RET10` | shiller | decimal | M | 1751 | 1871-01-01 | 2016-11-01 | https://shillerdata.com/ |
| `FRED.T10Y2Y` | fred | % | D | 12615 | 1976-06-01 | 2026-11-20 | https://fred.stlouisfed.org/series/T10Y2Y |
| `FRED.T10Y3M` | fred | % | D | 11224 | 1982-01-04 | 2026-11-20 | https://fred.stlouisfed.org/series/T10Y3M |
| `FRED.DGS10` | fred | % | D | 16206 | 1962-01-02 | 2026-11-19 | https://fred.stlouisfed.org/series/DGS10 |
| `FRED.DGS2` | fred | % | D | 12614 | 1976-06-01 | 2026-11-19 | https://fred.stlouisfed.org/series/DGS2 |
| `FRED.DGS3MO` | fred | % | D | 11304 | 1981-09-01 | 2026-11-19 | https://fred.stlouisfed.org/series/DGS3MO |
| `FRED.DFII10` | fred | % | D | 5975 | 2003-01-02 | 2026-11-19 | https://fred.stlouisfed.org/series/DFII10 |
| `FRED.BAMLH0A0HYM2` | fred | % | D | 786 | 2023-11-21 | 2026-11-19 | https://fred.stlouisfed.org/series/BAMLH0A0HYM2 |
| `ARCHIVE.BAMLH0A0HYM2` | wayback | % | D | 7530 | 1996-12-31 | 2025-11-03 | https://web.archive.org/web/20251104204105id_/https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2 |
| `CBOE.VIX` | cboe | index | D | 9321 | 1990-01-02 | 2026-11-20 | https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv |
| `CBOE.VIX3M` | cboe | index | D | 4321 | 2009-09-18 | 2026-11-20 | https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv |
| `FRED.VIXCLS` | fred | index | D | 9321 | 1990-01-02 | 2026-11-19 | https://fred.stlouisfed.org/series/VIXCLS |
| `FRED.VXVCLS` | fred | index | D | 4771 | 2007-12-04 | 2026-11-19 | https://fred.stlouisfed.org/series/VXVCLS |
| `FRED.WALCL` | fred | USD mn | W | 1249 | 2002-12-18 | 2026-11-18 | https://fred.stlouisfed.org/series/WALCL |
| `FRED.WTREGEN` | fred | USD mn | W | 1249 | 2002-12-18 | 2026-11-18 | https://fred.stlouisfed.org/series/WTREGEN |
| `FRED.RRPONTSYD` | fred | USD bn | D | 3372 | 2003-02-07 | 2026-11-20 | https://fred.stlouisfed.org/series/RRPONTSYD |
| `FINRA.DEBIT` | finra | USD mn | M | 358 | 1997-01-01 | 2026-10-01 | https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics |
| `FINRA.FREE_CASH` | finra | USD mn | M | 358 | 1997-01-01 | 2026-10-01 | https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics |
| `FINRA.FREE_MARGIN` | finra | USD mn | M | 201 | 2010-02-01 | 2026-10-01 | https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics |
| `FRED.USREC` | fred | 0/1 | M | 502 | 1985-01-01 | 2026-10-01 | https://fred.stlouisfed.org/series/USREC |
