# Corporate bond holdings in the local screener

The [hosted screener](../operations.md#refresh-the-hosted-bond-screener) uses SEC Form N-PORT reports for LQD and HYG. This page describes the additional fields available locally.

Open [Screener](http://127.0.0.1:8765/?view=screener), open the asset selector and choose **Bonds**. Open the **Treasuries** dropdown and choose **LQD holdings** or **HYG holdings**. Search by issuer name or local holding ID.

- **Holdings** compares maturity, coupon, valuation, yields and modified duration.
- **Ratings** shows [parent credit disclosures](credit.md) for reviewed issuers. Check both the retrieval date and rating basis before comparing grades.
- **Call terms** shows [selected corporate redemption provisions](indentures.md). A par-call date identifies a contractual window. To check an example, select LQD and search for `APPLE INC`.
- **Exposure** and **Risk** show the fund's position sizes and the reported duration and yield measures.

The two sources are the official iShares holdings workbooks for [LQD](https://www.ishares.com/us/products/239566/lqd-ishares-iboxx-investment-grade-corporate-bond-etf) and [HYG](https://www.ishares.com/us/products/239565/ishares-iboxx-usd-high-yield-corporate-bond-etf). Their investment-grade and high-yield mandates describe the portfolios. They do not establish the current rating of any issue.

These universes cover fund holdings only. Prices, yields, duration, location, sector and weights are iShares portfolio observations. The [Treasury dealer survey](treasury-extra.md) supplies no corporate quotes. The same bond can occur in both funds, so adding the two row counts can double-count issues.

## API and identity

Use `GET /api/screener?asset=bond&fund=LQD` or `GET /api/screener?asset=bond&fund=HYG`. Add `&refresh=true` for a fresh download. Omitting `fund` returns the separate [Treasury universe](treasuries.md).

The [adapter](../../backend/screener/corporates.py) returns the shared bond response with `scope` set to the selected fund and `as_of` equal to the issuer's holdings date. The top-level `price` on each row stays null. Read the historical valuation from field B921. `universe_size` counts the source's fixed-income rows before checks. An exclusion notice accounts for rows that fail validation.

**The issuer workbook does not publish line-level CUSIPs.** `symbol` is a local nine-character holding reference. It consists of the first letter of the fund ticker and eight Base32 characters from a digest of the fund, normalized holding name, maturity, reported coupon and effective date. Vane drops all ambiguous references within a portfolio. A reference can change if the issuer revises these fields. Never use it as a CUSIP, trading symbol or identifier for [instrument classification](cfi.md), credit or prospectus matching. The effective date distinguishes positions whose other terms match. It may differ from original issue date.

## Source and validation

The local adapter requests the iShares product page's public SpreadsheetML download for portfolio 239566 or 239565. No API key is required. Treat this as a personal-use data dependency. The workbook format and availability can change. The code does not add these holdings to hosted assets.

- Bound the workbook download to 14 MB and a 21-second streaming budget. Reject unexpected XML, DTDs, duplicate columns, wrong product titles and missing worksheets. The Holdings sheet supplies its own observation date.
- Require a holdings date within ten days of the Eastern retrieval date, excluding future dates. Check the weight total across the entire workbook, including cash and nonbond lines, against a 98–102% tolerance.
- Retain positive-price USD fixed-income positions with valid names, sectors, par, market values, coupons and effective dates on or before the holdings date. Drop matured and non-USD positions. Exclude cash, equities and money market instruments. Reject a snapshot if fewer than 95% of the fixed-income lines survive.
- Treat missing yields and zero placeholder durations as unavailable. Preserve negative yields and issuer-reported extreme values. The high-yield portfolio includes reported 50% yields that may reflect a model limit. The application does not recompute implied corporate yields using Treasury conventions.
- Cache separately by fund for six hours in `screener-corporates-v1`. Failed refreshes and regressing dates can return the prior validated snapshot, marked stale, for up to 14 days after caching. Without a validated cache, a source failure returns HTTP 502.
- Parent disclosures have their own six-hour cache in `screener-issuer-credit-v1`. A parent credit retrieval date can be more recent than the selected fund's holdings date. Local prospectus matching uses the holdings date, even on a cached response.

## Field map

| Keys | Values |
| --- | --- |
| B011, B013, B015, B082, B907 | Remaining term bucket, USD issue currency, maturity, reported coupon and remaining days divided by 365.25. Time to maturity starts at the holdings date. |
| B043–044, B047–055, B934–935 | [Parent credit disclosures](credit.md), Vane's median and grade band, retrieval date and parent rating basis. |
| B060 | iShares sector as a labeled industry proxy. It carries no SEC SIC classification. |
| B086, B088, B093–095, B098–099, B102, B104, B106, B108, B936 | [Selected SEC offering terms](indentures.md) and source URL. Check the specific issue and provision before interpreting a blank. |
| B920–923 | Holdings date, position valuation per $100, yield to maturity and yield to worst in percentage points. |
| B924–925 | Modified duration and the separate issuer duration column in years. |
| B927–930 | Issuer-reported location, portfolio weight in percentage points, USD market value and par amount held by this fund. Par held does not measure issuer debt outstanding. |
| B931–933 | Source fund, name and reported effective date. |

## Verification

The December 29, 2026 test used workbooks dated December 28. LQD returned all 3,214 fixed-income positions. HYG returned 1,326 of 1,328. One reported maturity had passed and one price was zero. Four other HYG observations had unavailable yields and placeholder durations. The retained positions stayed visible with those fields blank. The compressed responses were approximately 280 KB and 117 KB respectively.

Run `uv run --locked --extra dev pytest tests/screener/test_corporates.py tests/screener/test_credit.py tests/screener/test_indentures.py -q` for offline checks of the [holdings adapter](../../tests/screener/test_corporates.py), parent disclosures and issue-specific clauses. These cover identity stability, duplicate handling, missing values, date boundaries, stale fallback and endpoint routing.
