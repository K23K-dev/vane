# Stock registration and U.S. venue review

**Checked December 29, 2026.** The [reviewed map](../../backend/screener/jurisdiction.py) covers all 44 starter stock classes. The SEC's incorporation jurisdiction maps 43 issuers to the United States and Linde plc to Ireland. Each of the 44 classes had one matching U.S. listing venue across the two directory sources, comprising 16 Nasdaq and 28 NYSE listings. These are current reference data, independent of the market price date. Avoid using them as historical classifications in a backtest.

- **S004 · Country or region of registration** uses the jurisdiction in which the legal issuer is incorporated. Principal office, trading currency and exchange location do not establish it. For example, LIN trades on Nasdaq and has SEC incorporation code L2, Ireland.
- **S016 · Single U.S. venue** is a limited proxy. A positive flag means that the SEC and Nasdaq Trader directories agreed on one U.S. listing for the exact ticker and matching issuer at review time. The directories cannot establish global primacy or the full set of secondary trading venues. Every starter class passed this check, so it does not narrow that basket. Unknown tickers and ambiguous matches stay unavailable.

## How to reproduce the review

1. Use the SEC's [company ticker directory](https://www.sec.gov/files/company_tickers.json) to identify each ticker's CIK. Keep the class suffix. A matching issuer alone cannot determine the listing. Check for CIK changes on reorganizations.
2. Follow the [SEC submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) using each ten-digit CIK linked below. Verify the returned CIK, current ticker list and issuer name. Read `stateOfIncorporation` and its accompanying description. Preserve the original code and consult [EDGAR's code references](https://www.sec.gov/submit-filings/filer-support-resources/edgar-state-country-codes) when extending the list.
3. Forty-two issuers supplied the code directly. The AVGO and ORCL fields were blank. Their linked filings instead identify Delaware in the cover-page inline XBRL fact `dei:EntityIncorporationStateCountryCode`. Normalize Delaware to DE. For other blanks leave the value missing until the current registrant's filing resolves it.
4. Find the exact ticker in the [SEC ticker and exchange file](https://www.sec.gov/files/company_tickers_exchange.json). Require an unambiguous ticker row whose CIK matches the submission. Independently check [Nasdaq-listed symbols](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) by `Symbol` and [other listed symbols](https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt) by `ACT Symbol`. The union must have one row with `Test Issue=N` and `ETF=N`. Nasdaq-listed rows identify Nasdaq and the other-listings code N identifies NYSE. See [Nasdaq Trader's definitions](https://www.nasdaqtrader.com/Trader.aspx?id=SymbolDirDefs). Keep a blank venue on any mismatch.
5. Refresh the static records and evidence table together, then run `uv run --locked --extra dev pytest tests/screener/test_jurisdiction.py`. Recheck after a transfer, ticker change, acquisition or reincorporation. New tickers get neither label automatically. The screener makes no runtime calls to EDGAR for these fields.

The review used public files, serial submissions requests and two individual filing documents. Respect the [SEC fair access guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) when refreshing. Do not infer availability from the earlier audit's failed probes or assume a later refresh will succeed. Keep the verified snapshot on a feed outage.

## Evidence by share class

The CIK column links to the live SEC submission, which can change after the review date. The source column distinguishes direct metadata from the two filing fallbacks.

| Ticker | Issuer | SEC CIK | Code | Country | U.S. venue | Incorporation source |
| --- | --- | --- | --- | --- | --- | --- |
| AAPL | Apple Inc. | [0000320193](https://data.sec.gov/submissions/CIK0000320193.json) | CA | United States | Nasdaq | Submissions |
| ABBV | AbbVie Inc. | [0001551152](https://data.sec.gov/submissions/CIK0001551152.json) | DE | United States | NYSE | Submissions |
| AMD | ADVANCED MICRO DEVICES INC | [0000002488](https://data.sec.gov/submissions/CIK0000002488.json) | DE | United States | Nasdaq | Submissions |
| AMT | AMERICAN TOWER CORP /MA/ | [0001053507](https://data.sec.gov/submissions/CIK0001053507.json) | DE | United States | NYSE | Submissions |
| AMZN | AMAZON COM INC | [0001018724](https://data.sec.gov/submissions/CIK0001018724.json) | DE | United States | Nasdaq | Submissions |
| AVGO | Broadcom Inc. | [0001730168](https://data.sec.gov/submissions/CIK0001730168.json) | DE | United States | Nasdaq | [10-K · 2026-12-16](https://www.sec.gov/Archives/edgar/data/1730168/000173016826000094/avgo-20261101.htm) |
| BAC | BANK OF AMERICA CORP /DE/ | [0000070858](https://data.sec.gov/submissions/CIK0000070858.json) | DE | United States | NYSE | Submissions |
| BKNG | Booking Holdings Inc. | [0001075531](https://data.sec.gov/submissions/CIK0001075531.json) | DE | United States | Nasdaq | Submissions |
| CAT | CATERPILLAR INC | [0000018230](https://data.sec.gov/submissions/CIK0000018230.json) | DE | United States | NYSE | Submissions |
| COP | CONOCOPHILLIPS | [0001163165](https://data.sec.gov/submissions/CIK0001163165.json) | DE | United States | NYSE | Submissions |
| COST | COSTCO WHOLESALE CORP /NEW | [0000909832](https://data.sec.gov/submissions/CIK0000909832.json) | WA | United States | Nasdaq | Submissions |
| CRM | Salesforce, Inc. | [0001108524](https://data.sec.gov/submissions/CIK0001108524.json) | DE | United States | NYSE | Submissions |
| CVX | CHEVRON CORP | [0000093410](https://data.sec.gov/submissions/CIK0000093410.json) | DE | United States | NYSE | Submissions |
| DIS | Walt Disney Co | [0001744489](https://data.sec.gov/submissions/CIK0001744489.json) | DE | United States | NYSE | Submissions |
| FCX | FREEPORT-MCMORAN INC | [0000831259](https://data.sec.gov/submissions/CIK0000831259.json) | DE | United States | NYSE | Submissions |
| GE | GENERAL ELECTRIC CO | [0000040545](https://data.sec.gov/submissions/CIK0000040545.json) | NY | United States | NYSE | Submissions |
| GOOGL | Alphabet Inc. | [0001652044](https://data.sec.gov/submissions/CIK0001652044.json) | DE | United States | Nasdaq | Submissions |
| GS | GOLDMAN SACHS GROUP INC | [0000886982](https://data.sec.gov/submissions/CIK0000886982.json) | DE | United States | NYSE | Submissions |
| HD | HOME DEPOT, INC. | [0000354950](https://data.sec.gov/submissions/CIK0000354950.json) | DE | United States | NYSE | Submissions |
| HON | HONEYWELL INTERNATIONAL INC | [0000773840](https://data.sec.gov/submissions/CIK0000773840.json) | DE | United States | Nasdaq | Submissions |
| JNJ | JOHNSON & JOHNSON | [0000200406](https://data.sec.gov/submissions/CIK0000200406.json) | NJ | United States | NYSE | Submissions |
| JPM | JPMORGAN CHASE & CO | [0000019617](https://data.sec.gov/submissions/CIK0000019617.json) | DE | United States | NYSE | Submissions |
| KO | COCA COLA CO | [0000021344](https://data.sec.gov/submissions/CIK0000021344.json) | DE | United States | NYSE | Submissions |
| LIN | LINDE PLC | [0001707925](https://data.sec.gov/submissions/CIK0001707925.json) | L2 | Ireland | Nasdaq | Submissions |
| LLY | ELI LILLY & Co | [0000059478](https://data.sec.gov/submissions/CIK0000059478.json) | IN | United States | NYSE | Submissions |
| MA | Mastercard Inc | [0001141391](https://data.sec.gov/submissions/CIK0001141391.json) | DE | United States | NYSE | Submissions |
| MCD | MCDONALDS CORP | [0000063908](https://data.sec.gov/submissions/CIK0000063908.json) | DE | United States | NYSE | Submissions |
| META | Meta Platforms, Inc. | [0001326801](https://data.sec.gov/submissions/CIK0001326801.json) | DE | United States | Nasdaq | Submissions |
| MRK | Merck & Co., Inc. | [0000310158](https://data.sec.gov/submissions/CIK0000310158.json) | NJ | United States | NYSE | Submissions |
| MSFT | MICROSOFT CORP | [0000789019](https://data.sec.gov/submissions/CIK0000789019.json) | WA | United States | Nasdaq | Submissions |
| MU | MICRON TECHNOLOGY INC | [0000723125](https://data.sec.gov/submissions/CIK0000723125.json) | DE | United States | Nasdaq | Submissions |
| NEE | NEXTERA ENERGY INC | [0000753308](https://data.sec.gov/submissions/CIK0000753308.json) | FL | United States | NYSE | Submissions |
| NFLX | NETFLIX INC | [0001065280](https://data.sec.gov/submissions/CIK0001065280.json) | DE | United States | Nasdaq | Submissions |
| NVDA | NVIDIA CORP | [0001045810](https://data.sec.gov/submissions/CIK0001045810.json) | DE | United States | Nasdaq | Submissions |
| ORCL | ORACLE CORP | [0001341439](https://data.sec.gov/submissions/CIK0001341439.json) | DE | United States | NYSE | [10-Q · 2026-12-15](https://www.sec.gov/Archives/edgar/data/1341439/000119312526497485/orcl-20261130.htm) |
| PG | PROCTER & GAMBLE Co | [0000080424](https://data.sec.gov/submissions/CIK0000080424.json) | OH | United States | NYSE | Submissions |
| PLD | Prologis, Inc. | [0001045609](https://data.sec.gov/submissions/CIK0001045609.json) | MD | United States | NYSE | Submissions |
| RTX | RTX Corp | [0000101829](https://data.sec.gov/submissions/CIK0000101829.json) | DE | United States | NYSE | Submissions |
| SO | SOUTHERN CO | [0000092122](https://data.sec.gov/submissions/CIK0000092122.json) | DE | United States | NYSE | Submissions |
| TSLA | Tesla, Inc. | [0001318605](https://data.sec.gov/submissions/CIK0001318605.json) | TX | United States | Nasdaq | Submissions |
| UNH | UNITEDHEALTH GROUP INC | [0000731766](https://data.sec.gov/submissions/CIK0000731766.json) | DE | United States | NYSE | Submissions |
| V | VISA INC. | [0001403161](https://data.sec.gov/submissions/CIK0001403161.json) | DE | United States | NYSE | Submissions |
| WMT | Walmart Inc. | [0000104169](https://data.sec.gov/submissions/CIK0000104169.json) | DE | United States | Nasdaq | Submissions |
| XOM | ExxonMobil Holdings Corp | [0002115436](https://data.sec.gov/submissions/CIK0002115436.json) | TX | United States | NYSE | Submissions |
