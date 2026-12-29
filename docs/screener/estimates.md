# Stock estimates and bank provisions

Of the 17 issuer fields previously limited to CSV, S120 now uses reported data and 15 have conditional Vane scenarios. S170 uses an [issuer-guidance alternative](supplement.md) with its own fiscal year-end. The five earlier scenarios follow the same disclosure rules. A model output answers a question about stated assumptions. Only the sales and EPS inputs have analyst coverage from the current provider.

## After-provision bank revenue

[issuers.py](../../backend/screener/issuers.py) requests `trailingCreditLossesProvision` and `annualCreditLossesProvision` in the existing Yahoo statement call. S120 requires a bank industry, USD reporting and all three inputs for the same trailing period. An annual observation is eligible only if the end dates coincide.

- S119 = Yahoo net interest income + noninterest income.
- S120 = S119 + Yahoo’s signed credit-loss provision. A negative charge reduces revenue. A positive release increases it. Missing amounts stay missing.

The annual 2025 vendor lines agreed with the income statements for [Bank of America](https://www.sec.gov/Archives/edgar/data/70858/000007085826000209/bofaannualreport2025.pdf#page=132) and [Wells Fargo](https://www.sec.gov/Archives/edgar/data/72971/000007297126000202/wfc2025annualreport-arsfil.pdf#page=17). Their after-provision amounts were $107.422B and $80.041B. For [JPMorgan](https://www.sec.gov/Archives/edgar/data/19617/000162828026023927/annualreport-2025.pdf#page=197), Yahoo combined $181.847B of revenue with a $14.240B charge. The filing reported $182.447B and $14.212B. Vane labels this measure with the Yahoo basis and keeps both revenue and provision on that basis.

## Model contract

[issuer_scenarios.py](../../backend/screener/issuer_scenarios.py) defines the model metadata and pure calculations. The issuer registry exposes their IDs in `SCENARIOS`. Labels start with **Model**. The API continues returning the S-series keys in the per-symbol metrics map. Calculations add no network calls. The [statement engine](issuers.md) supplies matched periods, currency and split checks.

S107 carries the indicated annual USD dividend per share forward for 12 months when both the indicated rate and trailing payout are positive. It can also apply to financial companies. This assumption ignores cuts, raises and any future specials. It has a rolling horizon independent of the fiscal target.

The other models require a nonfinancial company, positive TTM sales and a positive USD annual sales estimate S124 with at least one analyst. Use S902 for the target fiscal end and S900 for the TTM end. The nearest future annual target may be a fiscal year already in progress. Let **scale** equal target sales divided by TTM sales.

| ID | Model calculation |
| --- | --- |
| S106, S115 | Multiply TTM cost of sales and gross profit by scale. |
| S112, S113 | Multiply TTM operating EBITDA and operating income by scale. |
| S117 | Multiply TTM parent net income by scale. Losses keep their sign. |
| S123, S125 | Multiply TTM R&D and SG&A expense by scale. |
| S128, S134, S136 | Scale positive cash capital spending and signed operating cash flow. Subtract spending from modeled operating cash flow for free cash flow. |
| S130, S132 | Multiply forecast sales by the median of three consecutive fiscal years of signed financing or investing flow divided by sales. Apply the stability check below separately to each flow. |
| S145 | Multiply closing assets by scale to hold sales per dollar of ending assets constant. |
| S139, S149 | Hold liquid assets and total debt at the latest percentages of modeled total assets. |
| S155, S157 | Divide enterprise value by positive modeled EBITDA or EBIT. |
| S189 | Start with quarter-end common equity per ordinary share. Add the fraction of a year remaining times the difference between scaled TTM common income per share and S107. |
| S165 | Divide closing price by positive S189. |

A financing or investing ratio must have a nonzero median. Each historical ratio and the current TTM ratio must fall within 30% of its magnitude around that signed median. A median of −10% allows −13% to −7%. The threshold is a Vane rule to suppress large changes and sign reversals. It has no statistical confidence interpretation. A recurring pattern can still break with a transaction, acquisition or refinancing.

Balance-dependent models require the quarter-end and TTM dates to match. S189 requires positive ordinary shares, no subsequent split and a horizon within 15 days of one through five whole quarters. It assumes unchanged shares, constant dividend rates, uniform earnings over the remaining period and no other equity movements. Issuance, buybacks and other comprehensive income can materially change book value. These scenarios are independent sensitivities. Combining them does not produce a reconciled projected balance sheet or cash flow statement.

The approach draws on [CFA Institute’s forecasting overview](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/company-analysis-forecasting) and the [book equity roll-forward](https://rpc.cfainstitute.org/sites/default/files/-/media/documents/book/rf-publication/2004/rf-v2004-n3-3927-pdf.pdf#page=17). The assumptions, thresholds and projections are Vane’s own.

## Remaining source limitations

[TradingView’s analyst fields](https://www.tradingview.com/support/solutions/43000785292-what-are-analyst-estimates/) aggregate outside analyst projections. Vane has no verified equivalent free feed for the model outputs. [FMP Basic](https://site.financialmodelingprep.com/pricing-plans) limits [annual estimates](https://site.financialmodelingprep.com/developer/docs/stable/financial-estimates) to selected symbols and [requires a key](https://site.financialmodelingprep.com/developer/docs/quickstart). That route remains unconnected. [Forward non-GAAP P/E](https://www.tradingview.com/support/solutions/43000734827-what-is-the-forward-non-gaap-price-to-earnings-ratio/) requires a forecast explicitly identified as adjusted EPS for the next fiscal year. Yahoo’s generic EPS estimate lacks that qualification. Never copy S169 into S170.

## Verification

On December 29, 2026 the [11-company check](issuers.md) used the previous close. All 20 scenarios populated for at least one security. AAPL’s $528.663B fiscal 2027 sales estimate produced $160.196B of modeled operating cash flow and $9.982B of capital spending, giving $150.214B of modeled free cash flow. AAPL failed the investing stability test. WMT passed it and returned −$24.770B. NVDA’s balance sheet lagged its income statement, so S145 and S189 stayed missing. All five banks returned S120. Only the dividend assumption applied to them.

Run `python -m pytest tests/screener/test_issuers.py -q` in the project environment. The offline tests cover signed provisions, currency and date guards, label separation, unstable cash flows, timing of remaining earnings, missing inputs and splits.
