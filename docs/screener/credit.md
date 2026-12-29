# Credit disclosures for corporate holdings

On the [LQD and HYG screens](corporates.md), Vane can show parent credit grades next to individually dated holdings. **B043 and B044 are Vane proxies for the parent.** A bond’s seniority, guarantees, issuing entity and other terms can lead to a different issue rating. The adapter leaves the issue-level fields B045, B046 and B056–B058 untouched.

## Coverage and live verification

The [credit adapter](../../backend/screener/credit.py) uses a small, reviewed mapping. The exact name must appear in the selected fund. Vane makes no match by substring, holding reference, fund mandate or ticker. An unmatched position remains visible with blank credit fields.

On December 29, 2026 the three public investor-relations pages returned usable tables via the application’s `Vane/0.1.0 market overview` HTTP client. The values below are a retrieval check. They establish neither an effective rating date nor historical coverage.

| Exact holding name | Parent disclosure and long-term basis | Fitch | Moody’s | S&P | B043 |
| --- | --- | --- | --- | --- | --- |
| `JPMORGAN CHASE & CO` | [JPMorgan Chase & Co.](https://www.jpmorganchase.com/ir/fixed-income) · issuer | AA- | A1 | A | A+ |
| `BANK OF AMERICA CORP MTN` | [Bank of America Corporation](https://investor.bankofamerica.com/fixed-income/credit-ratings) · senior | AA- | A1 | A- | A+ |
| `HSBC HOLDINGS PLC` | [HSBC Holdings plc](https://www.hsbc.com/investors/fixed-income-investors/credit-ratings) · long term / senior | A+ | A3 | A- | A- |

Senior credit serves as a parent proxy where the disclosure uses a senior basis. Review B935 when comparing agencies. Issuer pages can change or omit an outlook. A rating opinion conveys credit risk and has limitations described in the [SEC investor bulletin](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/updated-8).

## Reading and filtering

| Keys | Meaning |
| --- | --- |
| B047, B048, B049 | Fitch parent long-term grade, outlook and short-term grade |
| B050, B051, B052 | Moody’s parent long-term grade, outlook and short-term grade |
| B053, B054, B055 | S&P parent long-term grade, outlook and short-term grade |
| B043 | Median of three parent long-term grades mapped by Vane to one letter scale |
| B044 | Vane’s investment or speculative grade band for that median |
| B934 | Eastern date the issuer page was retrieved. The holdings date remains B920. |
| B935 | Source parent and long-term rating basis |

For B043, `MOODYS` and `LETTERS` list matching grade positions from Aaa/AAA through Caa3/CCC-. Convert each recognized long-term grade to its ordinal position, sort the three positions and return the middle one on the letter scale. The conversion is a Vane convention. For B044 the boundary is BBB- or better for investment grade and BB+ or worse for speculative grade, following the broad [investment-grade](https://www.investor.gov/introduction-investing/investing-basics/glossary/investment-grade-bond-or-high-grade-bond) and [high-yield](https://www.investor.gov/introduction-investing/investing-basics/glossary/high-yield-bond-or-junk-bond) categories. The model does not weight an agency, average the letters or derive a probability of default.

Both proxies require three eligible long-term grades. Missing, defaulted, withdrawn, provisional and unrecognized values stay out of the conversion. Each outlook requires the corresponding long-term grade and an exact recognized status. A short-term grade can survive independently if the table has at least one eligible long-term grade. A table without any usable long-term grades produces no fields.

## Implementation and tests

The local bond route calls `add_credit` after obtaining the fund holdings. It requests each matched parent once, in parallel, with a four-second HTTP timeout. The parser checks the named parent, expected agency order and row labels before reading the grades. It recognizes the two U.S. column layouts and HSBC’s paired long-term and short-term rows.

Successful results are cached by issuer for six hours. A cache hit retains the original B934. A manual refresh requests a new disclosure. On a failed refresh Vane preserves the last cache entry, leaves that issuer’s current enrichment blank and adds a partial-data warning. A later normal request can use a still-fresh cache entry. Holdings and successfully resolved issuers remain available. Even a stale holdings snapshot can carry a newer credit retrieval date, so the combined screen cannot reconstruct an earlier credit view.

Run `python -m pytest tests/screener/test_credit.py tests/screener/test_corporates.py -q`. The [offline tests](../../tests/screener/test_credit.py) use synthetic grades and a mock HTTP transport. They check the BBB-/BB+ boundary, entity mismatches, shifted columns, unsupported grades, encoding, missing outlooks, repeated holdings, date separation, refresh failure and recovery. To add an issuer, verify the exact holding name against the parent disclosure, record the basis, and add a fixture with a subsidiary table or another plausible false match.
