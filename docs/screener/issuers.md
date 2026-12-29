# Stock statements and estimates in Vane

The [issuer engine](../../backend/screener/issuers.py) covers 156 of the 157 stock fields from S105 through S261. This includes 136 provider-based observations and calculations plus 20 explicitly labeled [Vane scenarios](estimates.md). Several measures use disclosed proxies, including implied diluted share counts. Coverage means Vane can compute the stated measure on at least some securities. An individual stock can have substantial gaps.

See the [implementation register](implementation.csv) for the displayed name, method and availability of each entry. [Financials and estimates](financials.md) records the earlier feasibility study. Its SEC and vendor proposals are separate from the running Yahoo integration.

## Reproduce a screen

Choose **Stocks** and let the company details load. Add a positive free cash flow condition and a current ratio above one. Use **Show column** for the balance sheet and trailing-period dates. A row missing a required figure fails the condition. A displayed column alone keeps that row.

The API uses current snapshots for local research. A statement end date identifies the period, not the filing or retrieval time. This feed does not expose historical versions or full filing acceptance timestamps. Avoid using these data in a point-in-time backtest.

## Data flow

1. [details.py](../../backend/screener/details.py) obtains the Yahoo quote summary with the existing Vane client. The issuer calculation checks ticker identity, equity type, USD quote and USD reporting currency before making further requests. Several financial companies lack conventional manufacturing balance-sheet lines.
2. One request to `ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}` asks for annual, quarterly and trailing concepts together. Vane requests a six-year window. Yahoo often returns four annual reports, five balance sheets and a sparse set of trailing periods. The parser checks each series symbol, period type, currency, date and finite raw value. Duplicate conflicting amounts stay unavailable.
3. One request to `v8/finance/chart/{symbol}` asks for ten years of monthly data and distribution events. Vane excludes the open calendar month. These data support historical capitalization and observed fiscal dividend streaks.
4. `issuer_metrics(symbol, price, summary, as_of)` returns a flat dictionary. The caller maps `period`, `annual`, `forecast` and `balance` to S900–S903. Each is an ISO date. Remaining entries use the audited stock IDs. Dollar amounts are unscaled USD. Ratios are decimals, percentage values are points and per-share values are USD per ordinary or implied diluted share as specified. Missing values are omitted.
5. The caller combines these numbers with the daily market snapshot. Filtering and sorting reuse the data already loaded. No paid API, new credential or product dependency is required. Yahoo is an unofficial data source with variable availability.

## Periods and calculations

| Family | Actual convention |
| --- | --- |
| Income and cash flow | Use Yahoo TTM observations. An annual figure can fill an unavailable trailing one only when the period ends coincide. Revenue uses gross profit plus sales cost when available, with operating revenue as fallback. Operating EBITDA is operating income plus reconciled depreciation. Capital spending and dividends paid are expressed as positive outflows. |
| Balance sheet | Latest quarterly assets anchor each balance sheet. Debt includes the provider’s lease treatment. Liquid assets include cash, equivalents and short-term investments. Parent, common and consolidated equity remain separate. Differences between matching totals can supply preferred equity or minority interest. |
| Period alignment | Accept trailing and quarterly ends within 190 days, annual ends within 550 days and year-ago comparators 350–380 days earlier. A late balance sheet retains its own date. Ratios combining current flows and balance sheets require matched periods. Opening and closing averages require both observations. |
| EPS and shares | S108 uses Yahoo trailing EPS. S110 uses the latest quarterly release on or before the session close, including early-close rules. The release can use an adjusted methodology. S105 approximates basic EPS from common net income and five quarter-end share observations. |
| Per-share proxies | Yahoo can omit diluted weighted-average shares. Vane infers a count from TTM diluted earnings available to common shareholders divided by trailing EPS. Require absolute EPS of at least $0.05, a reported quarter within 14 days of the statement date and an implied count within 25% of ordinary shares. This estimate can differ from filed weighted shares. Skip affected reconstructions across splits. |
| Valuation | Rescale Yahoo equity market cap to the screener close using the regular quote price. Enterprise value adds debt, preferred equity and minority interest, then deducts liquid assets. S163 uses end-of-quarter ordinary shares times fiscal month-end close for each comparison. A single price for multiple share classes is an approximation. |
| Growth and returns | Annual growth uses comparable fiscal years. Asset and debt changes use matching quarters one year apart. S177 uses the provider’s quarterly earnings growth. Return measures use TTM flows and average balances. Positive denominators are required for multiples and growth bases. |
| Solvency and quality | The annual Altman calculation uses a fiscal month-end market cap proxy. The Piotroski calculation requires all nine signals, uses year-end assets and tests common share cash issuance. A decline in outstanding shares alone cannot establish this test. Zmijewski uses decimal inputs. Financial companies omit these scores and selected industrial multiples. |
| Employees | The current Yahoo full-time count is the denominator for the last fiscal year’s reported amounts. This is a cross-date proxy. |
| Dividends | Trailing annual cash rates can include specials. The indicated rate is Yahoo’s annualized value. Fiscal streaks use distributions by ex-date in the monthly feed, capped by the complete available history. A missing month breaks the window. The observed count may be shorter than the issuer’s actual streak. |

### Estimates and scenarios

S109 and S124 use the nearest future annual target within 400 days with a positive analyst count and USD for that particular estimate. A quarterly estimate cannot stand in for an annual one. Forward P/E, EV to sales and price to sales require positive denominators and use the same target. The forecast end accompanies the observations. No historical forecast vintage is claimed.

Vane calculates 19 conditional scenarios using forecast revenue and financial statements for nonfinancial companies. S107 independently holds an indicated dividend rate flat for 12 months. See [stock estimates and provision data](estimates.md) for the formulas, assumptions and live checks. S120 uses Yahoo’s signed bank credit-loss provision. The separate [issuer guidance lookup](supplement.md) supplies the 157th field, S170, as a price multiple of dated issuer guidance. It expires at fiscal year-end.

## Verification on December 29, 2026

These checks used Yahoo quote summaries, statement series and monthly charts for the December 28 close. Counts include scenarios and exclude date metadata. All 156 supported fields returned a finite value for at least one company in the sample.

| Symbol | Values | TTM end | Balance date | Check |
| --- | ---: | --- | --- | --- |
| AAPL | 148 | 2026-09-30 | 2026-09-30 | $145.097B operating cash less $9.041B CapEx produced $136.056B free cash flow. No matching interest line was available. |
| MSFT | 153 | 2026-09-30 | 2026-09-30 | Both bank fields and the investing flow scenario were absent. |
| GOOGL | 144 | 2026-09-30 | 2026-09-30 | Inconsistent cash flow patterns suppressed S130 and S132. |
| JPM | 78 | 2026-09-30 | 2026-09-30 | $198.653B bank net revenue less a $12.429B provision produced $186.224B. |
| BAC | 77 | 2026-09-30 | 2026-09-30 | Bank revenue after provision was $114.875B. |
| WFC | 80 | 2026-09-30 | 2026-09-30 | Bank revenue after provision was $83.112B. |
| C | 86 | 2026-09-30 | 2026-09-30 | Bank revenue after provision was $83.119B. |
| PNC | 77 | 2026-09-30 | 2026-09-30 | Bank revenue after provision was $24.501B. |
| NVDA | 105 | 2026-10-31 | 2026-07-31 | TTM and balance dates diverged. Vane withheld ratios and projections requiring matching periods. |
| XOM | 147 | 2026-09-30 | 2026-09-30 | Missing R&D and goodwill fields remained absent. |
| WMT | 102 | 2026-10-31 | 2026-07-31 | The investing flow scenario passed its consistency check. Balance-dependent projections stayed missing. |

Run the [offline issuer tests](../../tests/screener/test_issuers.py) from the repository root.

```sh
uv run --locked --extra dev pytest tests/screener/test_issuers.py -q
```

The tests exercise all supported IDs on synthetic ordinary-company and bank reports. They also cover missing periods, split boundaries, late releases, currency mismatches, forecast provenance, chart gaps, signed spending and invalid denominators. Repeat a live sample when changing Yahoo request fields. A successful sample verifies the calculation path and specific provider response. It cannot establish continuing availability or vendor parity.
