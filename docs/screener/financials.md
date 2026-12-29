# Stock financial statements and forecasts

## Build a dated fact table once

The 157 entries in Financials, Valuation, Growth, Margins and Dividends reuse the same company statements. Start with U.S. domestic, USD, consolidated common stocks. Exclude bank-specific rows outside banking and omit industrial ratios on banks when the inputs have no comparable meaning.

1. Join symbols to a ten-digit SEC issuer identifier (CIK), keeping separate rows for share classes. Fetch [Company Facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) under `/api/xbrl/companyfacts/CIK##########.json`, or ingest the nightly `companyfacts.zip`. Respect the [SEC access policy](https://www.sec.gov/about/developer-resources). Use a declared operator contact, stay below the combined ten requests/second ceiling, and stop on a denial. The [quarterly statement files](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets) offer a slower route to face statements.
2. Extract `facts[taxonomy][concept].units[unit][]`. Preserve the CIK, concept, accession, form, unit, period start/end, value and filing date. Join accession to SEC submissions for the acceptance time. Exclude filings accepted after the screen cutoff. If only a filing date is available, become eligible the next trading session. Keep amendments as new versions. Joining historical screens to the latest revision introduces look-ahead.
3. Match fiscal windows by dates and issuer calendar. Use four consecutive discrete quarters for trailing twelve months (TTM). Compute stand-alone cash flows from fiscal year-to-date differences. Q4 equals annual less nine months. Require consistent accounting scope. Never difference EPS, share counts, ratios or balance-sheet snapshots. If discrete EPS is unavailable, use a matching reported annual EPS at year-end or leave it missing. Reconcile changes in share basis before any per-share comparison.
4. Use opening and ending balances for averages. Use current balances for point-in-time ratios. Use fiscal-year flows for scores, employee ratios and dividend streaks. Use TTM for trailing multiples. For growth compare a fiscal quarter with its year-ago quarter or TTM with prior TTM. Return null for incomparable periods, missing required components or a zero denominator. A reported zero and an absent concept are different states.

## Resolve inputs before computing ratios

Company Facts includes standard entity-wide tags only. These are candidate U.S. GAAP tags to validate against each issuer’s filing. Preserve source tags and flag unfamiliar classifications. The SEC probes received HTTP 403, so this mapping still needs a successful end-to-end SEC sample.

| Input | Mapping and checks |
| --- | --- |
| Common shares | Prefer `CommonStockSharesOutstanding` for an aligned fiscal end. A dated `dei:EntityCommonStockSharesOutstanding` can use a different cover date. Match class, date and split basis. |
| Flow per diluted share | Use `WeightedAverageNumberOfDilutedSharesOutstanding` for the exact period. If an annual count is absent, day-weight four comparable quarterly averages and flag the approximation. Handle antidilution explicitly. |
| Equity | `StockholdersEquity` is the parent basis. Deduct preferred carrying value for common equity. A combined `StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest` already includes outside interests. |
| Debt and liquidity | Prefer mutually exclusive current and noncurrent lines. Include finance leases once. The debt convention excludes operating leases. Liquid assets mean unrestricted cash equivalents including cash plus available short-term investments. [Net debt](https://www.tradingview.com/support/solutions/43000665310-what-is-net-debt/) deducts those liquid assets. |
| Operating profit and interest | Use `OperatingIncomeLoss` as operating EBIT. Match expensed operating depreciation and amortization (D&A) for EBITDA. Validate `InterestExpenseNonOperating` or an isolated borrowing-cost tag against the notes. |
| Insolvency scores | WC = current assets − current liabilities. Use `RetainedEarningsAccumulatedDeficit` with its original sign. For [Altman](https://www.tradingview.com/support/solutions/43000597092-what-is-the-altman-z-score/) use period-end market value and liabilities. The [Zmijewski](https://www.tradingview.com/support/solutions/43000597850-what-is-the-zmijewski-score/) coefficients apply to decimal ratios. |
| Piotroski | Each [test](https://www.tradingview.com/support/solutions/43000597734-what-is-the-piotroski-f-score/) contributes one or zero. Compare annual values using long-term debt / assets for leverage. Require explicit issuance evidence. Falling shares alone do not rule out offsetting issuance. NI = net income. CFO = cash flow from operations. |
| Multiples and quality | [Enterprise value](https://www.tradingview.com/support/solutions/43000597077-what-is-enterprise-value/) uses a diluted equity value. Use the latest reported diluted average with a date label. [ROIC](https://www.tradingview.com/support/solutions/43000597056-what-is-return-on-invested-capital/) here uses net income. [Sloan](https://www.tradingview.com/support/solutions/43000597058-what-is-the-sloan-ratio/) subtracts signed investing and operating cash flows. |
| Dividends | Keep [declared primary-class DPS](https://www.tradingview.com/support/solutions/43000670334-what-are-dividends-per-share/), paid cash and market distributions separate. A regular dividend yield needs special-event identification. Label the annualized last-payment proxy explicitly. |

## Keep forecasts separate from reported earnings

[Alpha Vantage](https://www.alphavantage.co/documentation/#earnings-estimates) returns IBM estimate rows with a fiscal horizon, date, mean, and analyst count. Select the requested period by date and horizon. Store the time first seen and retain the vintage. Never substitute a generic EPS estimate for [explicit non-GAAP consensus](https://www.tradingview.com/support/solutions/43000734827-what-is-the-forward-non-gaap-price-to-earnings-ratio/).

[FMP Basic](https://site.financialmodelingprep.com/pricing-plans) lists a restricted set of 87 symbols for [annual estimates](https://site.financialmodelingprep.com/developer/docs/stable/financial-estimates) and [employee history](https://site.financialmodelingprep.com/developer/docs/stable/historical-employee-count). Verify each symbol with a free account before scheduling downloads. Its [range methodology](https://site.financialmodelingprep.com/insights/enterprise/analyst-estimate-ranges-by-sector-and-fiscal-horizon-a-reproducible) includes mean net income. FMP [models forward EBIT and EBITDA](https://site.financialmodelingprep.com/de/insights/platform/fmp-updates-how-forward-ebit-and-ebitda-estimates-are-calculated) from projected net income. Their multiples inherit that approximation. These are documentation findings. No FMP credentials were used.

The [provider FAQ](https://site.financialmodelingprep.com/developer/docs/stable/tipranks-pit-by-analyst) also describes adjusted historical-ratio projections for SG&A and net income. Use the explicit model label on `sgaExpenseAvg`. FMP’s later EBIT methodology calls the net income input consensus. Retain `netIncomeAvg` as a vendor estimate and avoid asserting that the vendor made no adjustments.

## Reproduce a small financial check

The official [Alpha Vantage demonstration calls](https://www.alphavantage.co/documentation/) for IBM returned 20 annual and 81 quarterly rows **per endpoint**. Select the single USD `annualReports` row dated 2025-12-31 in each response. All raw values below are divided by one million USD. These checks exercise the arithmetic independently of EDGAR.

| Endpoint | Inputs | Result |
| --- | --- | --- |
| `INCOME_STATEMENT` | Revenue 67,536 less sales costs 28,239 equals gross profit 39,297 | Gross margin 58.1867% |
| `BALANCE_SHEET` | Current assets 35,860, inventory 1,220, current liabilities 38,658 | Current ratio 0.9276 and quick ratio 0.8961 |
| `CASH_FLOW` | Operating cash 13,193 less capital spending 1,091 | Free cash flow 12,102 and margin 17.9193% |

One reconciliation failed. The cash flow response’s `netIncome` was 10,571, versus 10,593 on the income statement. The former matched the continuing operations line in this sample. Retain the original fields and inspect the filing before resolving the difference. Do not silently join the two values under a single key. The [free quota](https://www.alphavantage.co/support/api-key/) makes this three-request check suitable for sampling.

[Back to the audit](README.md)
