# Guarantees and green bonds in LQD

Open **Bond Screener** → **Treasuries** → **LQD holdings** → **Guarantees**. Use **Add filter** to find Guaranteed at issue or Green bond designation. The links in the final columns open the documents below.

The [reviewed lookup](../../backend/screener/support.py) uses the [same identity checks](indentures.md) as the other prospectuses. Only a unique USD position in the dated LQD report with an exact issuer name, effective date, coupon and maturity receives terms. The December 28 file contained all six matches. The dated iShares file is retrieved automatically. The offering and impact report tables require maintainer review. A later release, tender or amendment may change an obligation.

## T-Mobile USA

The [October 2025 supplement](https://www.sec.gov/Archives/edgar/data/2083984/000114036125037705/ny20056240x3_424b5.htm) and [January 2026 supplement](https://www.sec.gov/Archives/edgar/data/1578084/000119312526009012/d13130d424b5.htm) describe the guarantees, ranking, optional redemption, sinking fund and risk factors for each series.

| Effective | Coupon | Maturity | Par window | Spread over Treasury |
| --- | ---: | --- | --- | ---: |
| 2025-10-09 | 4.95% | 2035-11-15 | 2035-08-15 | 15 bp |
| 2025-10-09 | 5.70% | 2056-01-15 | 2055-07-15 | 15 bp |
| 2026-01-12 | 5.00% | 2036-02-15 | 2035-11-15 | 15 bp |
| 2026-01-12 | 5.85% | 2056-02-15 | 2055-08-15 | 20 bp |

- B059 identifies T-Mobile US, Inc. as the named parent guarantor. B089 and B090 record positive parent and subsidiary guarantees at issue, subject to release conditions.
- B103 records only the exclusion of these new notes from the specified 101% change-of-control repurchase requirement discussed for other series in the risk factors. It says nothing about other remedies.
- B102, B106 and B108 record senior unsecured status and no sinking fund at issue. B936 links the supplement. The [call calculations](indentures.md) also apply. Other series, including a coupon rounded by the holdings file, do not inherit these terms.

## Verizon Communications

The [issuer archive](https://www.verizon.com/about/investors/responsible-business-reporting/transparency-reports/green-bond-reports) identifies the [5.50% notes issued February 23, 2024 and due in 2054](https://www.verizon.com/about/sites/default/files/Verizon-green-bond-impact-report-december-2025.pdf) and [5.05% notes issued May 9, 2023 and due in 2033](https://www.verizon.com/about/sites/default/files/Verizon-green-bond-impact-report-february-2024.pdf). B109 records the issuer's green designation and B937 links its impact report. This check covers the specific issues only. A blank carries no negative judgment.

Regression tests in [test_indentures.py](../../tests/screener/test_indentures.py) also reject duplicated and rounded identities. When adding records, check the final filing and both sides of the join, rerun tests and regenerate the [field counts](coverage.csv).
