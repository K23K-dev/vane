# Holdings and management guidance proxies

Reviewed 2026-12-29. `backend/screener/supplement.py` supplies two narrowly defined alternatives to broad commercial fields. Run `python -m pytest tests/screener/test_supplement.py -q` offline.

## S019 and S921

The [SP Funds SPUS product page](https://www.sp-funds.com/SPUS/) links a [daily holdings CSV](https://www.sp-funds.com/wp-content/uploads/data/TidalFG_Holdings_SPUS.csv). S019 displays only a positive position in that exact portfolio, with the file's date in S921. The fund's holdings provide no certification of any individual security. A missing symbol is unknown and must never be treated as a negative compliance finding.

Require the exact session date and SPUS account throughout the file. Accept simple equity tickers with positive finite shares and market value. Never conflate share classes. A lock and process cache share a single download across tickers per session and hourly window, including failed requests. A two-second request timeout and 512,000-byte limit bound the fetch. The sponsor replaces its CSV, so an unmatched date yields no new observation. A fallback for the exact 2026-12-28 session preserves 21 reviewed starter tickers, checked against the live file's 217 rows. No fallback is carried forward.

Refresh the fallback by validating the sponsor page and comparing the CSV with the current starter list. Record the matching date, positive ticker set and coverage test together. Avoid classifying withdrawn or zero-value positions.

## S170 and S922 through S924

Each linked exhibit is a dated issuer earnings release filed with the SEC. Use its updated full-year adjusted, core or non-GAAP EPS range in USD. S922 is the arithmetic midpoint, S923 the fiscal year end and S924 the filing date. S170 divides a positive finite close by S922. Only show values from the filing date through the fiscal year end. The fiscal year may be nearly complete. No analyst consensus or rolling twelve-month calculation is implied. Each issuer defines its own adjustments.

| Issuer and SEC exhibit | Filed | Fiscal year end | Low | High |
| --- | --- | --- | ---: | ---: |
| [ABBV](https://www.sec.gov/Archives/edgar/data/1551152/000155115226000033/abbv-20260930xexhibit991.htm) | 2026-10-30 | 2026-12-31 | 13.95 | 13.99 |
| [CRM](https://www.sec.gov/Archives/edgar/data/1108524/000110852426000258/crm-q3fy27xexhibit991.htm) | 2026-12-02 | 2027-01-31 | 17.31 | 17.33 |
| [GE](https://www.sec.gov/Archives/edgar/data/40545/000004054526000063/ge3q2026earningsrelease.htm) | 2026-10-20 | 2026-12-31 | 8.00 | 8.10 |
| [HON](https://www.sec.gov/Archives/edgar/data/773840/000077384026000141/exhibit99-q32026earningsre.htm) | 2026-10-22 | 2026-12-31 | 8.40 | 8.45 |
| [JNJ](https://www.sec.gov/Archives/edgar/data/200406/000020040626000189/a2026q3exhibit991.htm) | 2026-10-13 | 2026-12-31 | 11.05 | 11.15 |
| [LIN](https://www.sec.gov/Archives/edgar/data/1707925/000165495426009199/lin_ex991.htm) | 2026-10-29 | 2026-12-31 | 17.82 | 17.92 |
| [LLY](https://www.sec.gov/Archives/edgar/data/59478/000005947826000104/q326lillysalesandearningsp.htm) | 2026-10-29 | 2026-12-31 | 35.00 | 36.00 |
| [MRK](https://www.sec.gov/Archives/edgar/data/310158/000110465926119825/tm2628203d1_ex99-1.htm) | 2026-10-29 | 2026-12-31 | 2.77 | 2.82 |
| [NEE](https://www.sec.gov/Archives/edgar/data/753308/000075330826000077/neeq32026exhibit99.htm) | 2026-10-21 | 2026-12-31 | 3.92 | 4.02 |
| [PG](https://www.sec.gov/Archives/edgar/data/80424/000008042426000250/fy2627q1jas8-kexhibit991.htm) | 2026-10-22 | 2027-06-30 | 6.89 | 7.11 |
| [RTX](https://www.sec.gov/Archives/edgar/data/101829/000010182926000030/a2026-10x208xkerexhibit99.htm) | 2026-10-20 | 2026-12-31 | 7.65 | 7.75 |
| [WMT](https://www.sec.gov/Archives/edgar/data/104169/000010416926000168/earningsreleasefy27q3.htm) | 2026-11-19 | 2027-01-31 | 2.84 | 2.89 |

Choose the adjusted column for CRM, the current range for MRK and the adjusted diluted EPS range for JNJ. For PG use core EPS. For NEE retain the midpoint even when management mentions targeting the upper end. Exclude [UNH's one-sided floor](https://www.sec.gov/Archives/edgar/data/731766/000073176626000255/earningsrelease3q26unh.htm), growth-only targets and quarterly ranges.

The references are reviewed snapshots. A later release may supersede a range before expiry. Refresh on earnings, revised outlooks, share splits and reorganizations by locating the latest [SEC submissions](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) and reading the original exhibit. Verify the fiscal year, price basis, USD units, share class, adjusted label, updated column and both endpoints. Remove withdrawn or ambiguous figures. Nine of these initial ranges expire after December 31, 2026. CRM and WMT run through January 31, 2027 and PG through June 30, 2027.
