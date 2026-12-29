# Selected corporate bond terms from SEC prospectuses

The [curated term table](../../backend/screener/indentures.py) links individual USD fixed-rate notes in [LQD](corporates.md) to final prospectus supplements filed with the SEC. This page describes the Apple, Amazon and Microsoft series. See the [separate support review](support.md) for T-Mobile and Verizon. Coverage changes as the fund trades.

In [Screener](http://127.0.0.1:8765/?view=screener), open the asset selector, choose **Bonds**, open the **Treasuries** dropdown and select **LQD holdings**. Choose **Call terms** and search for `APPLE INC`. The 4.75% notes due May 12, 2035 have a contractual par-call window starting February 12, 2035. An earlier redemption follows the make-whole provision. Vane does not predict a redemption on either date.

## How the join works

`add_terms(snapshot)` runs locally on the dated holdings returned by the corporate adapter. Each match needs a unique combination of exact iShares issuer name, effective date, annual coupon, and maturity. Currency must be USD and both the row and snapshot must identify LQD and the same observation date. Only issued and unmatured series qualify. The row identifier remains a local reference.

No fuzzy matching or coupon rounding is allowed. For example, a filed 4.875% Amazon coupon appeared as 4.88% in the fund. Vane skips that holding. Duplicate identities and mismatched dates also remain blank. Neither a [parent rating](credit.md) nor an [instrument classification](cfi.md) supplies the missing contract terms.

The source table captures **as-issued terms**. Vane neither monitors amendments nor checks for new redemption notices. Use the source link and subsequent issuer filings before relying on a term. Matching and date checks run automatically on the dated holdings, including cache hits. Reviewing additional filings and maintaining the term table are manual steps. This lookup makes no SEC request.

## Reading the fields

| IDs | Interpretation |
| --- | --- |
| B086, B104 | The matched series give the issuer a continuing optional redemption right. Their standard notice period is 10–60 days. Read the filing for notice conditions. |
| B088 | A selected provision. The Apple and Microsoft filings explicitly describe the absence of financial covenants. Amazon's terms permit additional secured borrowing. Other restrictions can still apply. |
| B093–095 | Before the par transition the make-whole formula applies. The spread is in basis points over the document's Treasury Rate. The cutoff is the last calendar date before par pricing begins. No assertion is made that the issuer could settle on that day. The flag becomes zero at the transition and the expired spread and cutoff are omitted. |
| B098, B099 | Proxies for the next call date and price. The opening of the par-call window is a dated contractual boundary. The issuer can call earlier under the make-whole formula. The contract specifies 100% of principal in the par window, plus accrued interest separately. Vane hides the opening date once past and retains the contractual par price. |
| B102, B106 | These supplements explicitly rank the series as senior unsecured obligations of the issuing entity. Structural priority over subsidiaries' debt is a separate question. |
| B108 | The reviewed Amazon and Microsoft series explicitly exclude sinking funds in their supplements. Apple remains unknown. |
| B936 | Direct URL for the final SEC prospectus supplement. |

The register intentionally omits B096. A continuing issuer right subject to advance notice does not establish a specific first exercise date. There is no estimate of an actual future call, notice date, future make-whole strike, put right or investor reaction.

## Reviewed primary documents

| iShares issuer | Effective date | SEC filing and date | Matched series |
| --- | --- | --- | ---: |
| APPLE INC | 2026-11-09 | [2026-11-06 424B2](https://www.sec.gov/Archives/edgar/data/320193/000114036126042505/ny20084621x2_424b2.htm) | 3 |
| APPLE INC | 2025-05-12 | [2025-05-06 424B2](https://www.sec.gov/Archives/edgar/data/320193/000114036125017543/ny20048442x3_424b2.htm) | 3 |
| APPLE INC | 2023-05-10 | [2023-05-09 424B2](https://www.sec.gov/Archives/edgar/data/320193/000114036123023700/ny20007635x3_424b2.htm) | 2 |
| APPLE INC | 2022-08-08 | [2022-08-02 424B2](https://www.sec.gov/Archives/edgar/data/320193/000119312522210056/d358144d424b2.htm) | 3 |
| APPLE INC | 2021-08-05 | [2021-07-30 424B2](https://www.sec.gov/Archives/edgar/data/320193/000119312521231584/d175814d424b2.htm) | 3 |
| APPLE INC | 2021-02-08 | [2021-02-02 424B2](https://www.sec.gov/Archives/edgar/data/320193/000119312521025910/d66851d424b2.htm) | 3 |
| APPLE INC | 2020-08-20 | [2020-08-14 424B2](https://www.sec.gov/Archives/edgar/data/320193/000119312520220410/d23503d424b2.htm) | 3 |
| APPLE INC | 2020-05-11 | [2020-05-05 424B2](https://www.sec.gov/Archives/edgar/data/320193/000119312520133777/d926392d424b2.htm) | 2 |
| AMAZON.COM INC | 2026-07-09 | [2026-07-08 424B5](https://www.sec.gov/Archives/edgar/data/1018724/000110465926081786/tm2619352-2_424b5.htm) | 6 |
| AMAZON.COM INC | 2026-03-13 | [2026-03-12 424B5](https://www.sec.gov/Archives/edgar/data/1018724/000110465926027125/tm266670-4_424b5.htm) | 6 |
| AMAZON.COM INC | 2025-11-20 | [2025-11-19 424B5](https://www.sec.gov/Archives/edgar/data/1018724/000110465925114098/tm2530638-4_424b5.htm) | 5 |
| AMAZON.COM INC | 2022-12-01 | [2022-11-30 424B5](https://www.sec.gov/Archives/edgar/data/1018724/000119312522295511/d423388d424b5.htm) | 2 |
| AMAZON.COM INC | 2022-04-13 | [2022-04-12 424B5](https://www.sec.gov/Archives/edgar/data/1018724/000119312522103074/d318345d424b5.htm) | 3 |
| AMAZON.COM INC | 2021-05-12 | [2021-05-12 424B2](https://www.sec.gov/Archives/edgar/data/1018724/000119312521157863/d123111d424b2.htm) | 3 |
| MICROSOFT CORPORATION | 2026-11-04 | [2026-11-02 424B2](https://www.sec.gov/Archives/edgar/data/789019/000119312526442618/d150456d424b2.htm) | 6 |

Check the final USD cover page, interest and maturity dates, optional redemption provisions, notice terms, rankings, covenants and any explicit sinking fund statement. The source code stores the coupon, maturity, par transition and spread per series. Extend the verified set only where the selected provisions apply to the particular series. Split the shared term logic if an additional filing differs.

Run `.venv\Scripts\python.exe -m pytest tests/screener/test_indentures.py -q` to verify the joins and date transitions without network access. The tests also check stale dates, duplicate identities, rounding mismatches and the absence of unsupported flags.
