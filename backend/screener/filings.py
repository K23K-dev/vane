"""Convert one issuer's SEC Company Facts into original annual and quarterly results.

Inputs are flattened US-GAAP facts in the same format as the offline replay.
The live screen accepts FY and Q4 year-end designations. The historical
replay keeps its original tag order and more restrictive debt inputs.
"""

from __future__ import annotations

import math
from datetime import date

# Prefer consolidated revenues. The contract-only fact can be gross of rebates
# and incentives even when both facts appear in the same income statement.
_REVENUE = ("Revenues", "SalesRevenueNet", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax")
_REPLAY_REVENUE = (_REVENUE[2], _REVENUE[0], _REVENUE[1], _REVENUE[3])


def _within(end: str, start: str, first: int, last: int) -> bool:
    try:
        return first <= (date.fromisoformat(end) - date.fromisoformat(start)).days <= last
    except (TypeError, ValueError):
        return False


def _report_end(rows: list[dict]) -> str | None:
    filed = rows[0]["filed"]
    end = max((r["end"] for r in rows if r["item"] == "Assets" and r["end"] < filed), default=None)
    return end if end and _within(filed, end, 1, 150) else None


def _facts(rows, end, first, last, *, instant=False):
    data = {}
    for r in rows:
        if r["end"] != end:
            continue
        if r.get("start"):
            if not _within(end, r["start"], first, last):
                continue
        elif not instant:
            continue
        try:
            value = float(r["val_text"])
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            data.setdefault((r["item"], r["unit_type"]), set()).add(value)

    def get(*tags, unit="USD"):
        for tag in tags:
            values = data.get((tag, unit))
            if values and len(values) == 1:
                return next(iter(values))
        return None

    return get


def _combine(a, b, sign=1):
    return a + sign * b if a is not None and b is not None else None


def _revenue(get):
    total = get(*_REVENUE)
    if total is not None:
        return total
    # A goods or services line alone could be one segment. Use it only if
    # an independent income-statement identity confirms the consolidated total.
    gross = _combine(get("GrossProfit"), get("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"))
    operating = _combine(get("OperatingIncomeLoss"), get("CostsAndExpenses"))
    for tag in ("SalesRevenueGoodsNet", "SalesRevenueServicesNet"):
        sales = get(tag)
        if sales is not None and sales in (gross, operating):
            return sales
    return None


def _debt(get, live):
    debt = get("DebtLongtermAndShorttermCombinedAmount")
    if debt is not None:
        return debt
    long = get("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations")
    current = get("DebtCurrent")
    due = get("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent")
    borrowings = get("ShortTermBorrowings", "CommercialPaper")
    if long is not None:
        if current is not None:
            return long + current
        if due is not None:
            return long + due + (borrowings or 0)
        if live:
            # A disclosed zero coming due is different from missing information.
            maturities = get("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths")
            # Total equal to the noncurrent balance corroborates no current
            # portion unless the debt schedule reports a conflicting amount.
            corroborated = maturities is None and get("LongTermDebt") == long
            if maturities == 0 or corroborated or get("LongTermDebtAndCapitalLeaseObligations") == long:
                return long + (borrowings or 0)
    elif live:
        # The aggregate LongTermDebt can already include current maturities.
        total = get("LongTermDebt")
        if total is not None:
            return total + (current if current is not None and due is None else (borrowings or 0))
    return None


def _annual(rows: list[dict], end: str, *, live: bool) -> dict:
    filed = rows[0]["filed"]
    get = _facts(rows, end, 330, 400, instant=True)
    shares = get("CommonStockSharesOutstanding", unit="shares")
    if shares is None:
        issued = get("CommonStockSharesIssued", unit="shares")
        treasury = get("TreasuryStockCommonShares", unit="shares")
        if live and treasury is None and issued is not None:
            other = get("TreasuryStockShares", unit="shares")
            if other is not None and 0 <= other < issued:
                treasury = other
        shares = _combine(issued, treasury, -1)
    average = get("WeightedAverageNumberOfSharesOutstandingBasic", unit="shares")
    earnings = get("NetIncomeLoss", "ProfitLoss")
    eps = get("EarningsPerShareBasic", unit="USD/shares")
    if live and average is None:
        average = get("WeightedAverageNumberOfShareOutstandingBasicAndDiluted", unit="shares")
        eps = get("EarningsPerShareBasicAndDiluted", unit="USD/shares")
    # Reject obvious scale errors (e.g. shares reported in thousands).
    if eps and earnings and average and not .1 < abs(eps * average / earnings) < 10:
        average = None
    if average and average > 0 and (not shares or not .8 < shares / average < 1.2):
        shares = average
        share_basis = "annual average"
    else:
        share_basis = "year end"

    debt = _debt(get, live)
    equity = get("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")
    op = get("OperatingIncomeLoss")
    da = get("DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
             "DepreciationAmortizationAndAccretionNet")
    if da is None:
        da = _combine(get("Depreciation"), get("AmortizationOfIntangibleAssets"))
    tax = get("EffectiveIncomeTaxRateContinuingOperations", unit="pure")
    if tax is None:
        taxes = get("IncomeTaxExpenseBenefit")
        pretax = get("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest")
        if live and pretax is None:
            pretax = get("IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterest"
                         "AndIncomeLossFromEquityMethodInvestments")
        if taxes is not None and pretax and pretax > 0:
            tax = taxes / pretax

    return dict(end=end, year=int(end[:4]), filed=filed, accession=rows[0]["accn"],
                tax_rate=tax, operating_income=op, equity=equity, debt=debt,
                invested_capital=_combine(equity, debt), cash=get("CashAndCashEquivalentsAtCarryingValue"),
                net_income=earnings, ebitda=_combine(op, da), shares=shares, share_basis=share_basis,
                revenue=_revenue(get) if live else get(*_REPLAY_REVENUE),
                fcf=_combine(get("NetCashProvidedByUsedInOperatingActivities",
                                "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
                            get("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"), -1))


def _reports(groups):
    # An accession can contain several comparative years. Keep the original
    # report for each period, anchored by its balance sheet.
    reports = {}
    for rows in sorted(groups.values(), key=lambda group: group[0]["filed"]):
        end = _report_end(rows)
        if end:
            reports.setdefault(end, rows)
    return dict(sorted(reports.items()))


def history(rows) -> list[dict]:
    """Reproduce original replay assumptions for previously generated panels."""
    groups = {}
    for row in rows:
        if row["form"] == "10-K" and row["fp"] == "FY":
            groups.setdefault(row["accn"], []).append(row)
    return [_annual(rows, end, live=False) for end, rows in _reports(groups).items()]


def _quarter_values(reports, end: str) -> tuple[float | None, float | None]:
    rows = reports[end]
    standalone = _facts(rows, end, 75, 120)
    revenue, income = _revenue(standalone), standalone("OperatingIncomeLoss")
    if rows[0]["form"] == "10-K" and (revenue is None or income is None):
        # A fiscal fourth quarter is often implicit in the full-year report.
        # Only subtract nine-month totals that have exactly the same fiscal start.
        sales_tags = (*_REVENUE, "SalesRevenueGoodsNet", "SalesRevenueServicesNet")
        starts = {r["start"] for r in rows if r["item"] in sales_tags and r["end"] == end
                  and r.get("start") and _within(end, r["start"], 330, 400)}
        q3 = [d for d, group in reports.items() if group[0]["fp"] == "Q3" and _within(end, d, 75, 120)]
        if len(starts) == len(q3) == 1:
            annual = _facts([r for r in rows if r.get("start") in starts], end, 330, 400)
            ytd = _facts([r for r in reports[q3[0]] if r.get("start") in starts], q3[0], 240, 300)
            if revenue is None:
                revenue = _combine(_revenue(annual), _revenue(ytd), -1)
            if income is None:
                income = _combine(annual("OperatingIncomeLoss"), ytd("OperatingIncomeLoss"), -1)
    margin = 100 * income / revenue if revenue and revenue > 0 and income is not None else None
    return revenue, margin


def _latest_quarter(reports: dict) -> dict | None:
    if not reports:
        return None
    latest = next(reversed(reports))
    # A 52- or 53-week company's fiscal year can end in the next calendar year.
    # Match the same fiscal period by elapsed time, never by calendar quarter.
    fp = reports[latest][0]["fp"]
    periods = ("FY", "Q4") if fp in ("FY", "Q4") else (fp,)
    comparable = [d for d in reversed(reports) if reports[d][0]["fp"] in periods]
    if len(comparable) < 2 or not _within(latest, comparable[1], 350, 380):
        return None
    sales, margin = _quarter_values(reports, latest)
    prior, prior_margin = _quarter_values(reports, comparable[1])
    if sales is None or sales <= 0 or prior is None or prior <= 0:
        return None
    prior_growth = None
    if len(comparable) >= 3 and _within(comparable[1], comparable[2], 350, 380):
        base, _ = _quarter_values(reports, comparable[2])
        if base and base > 0:
            prior_growth = 100 * (prior / base - 1)
    return dict(end=latest, growth=100 * (sales / prior - 1), prior_growth=prior_growth,
                margin=margin, prior_margin=prior_margin)


def parse_filings(rows, as_of: str) -> dict:
    """Only use original reports filed before the observation day. Rates are percentages."""
    groups = {}
    for r in rows:
        if not r.get("filed") or r["filed"] >= as_of or not r.get("end") or not r.get("accn"):
            continue
        if ((r["form"] == "10-K" and r["fp"] in ("FY", "Q4"))
                or (r["form"] == "10-Q" and r["fp"] in ("Q1", "Q2", "Q3"))):
            groups.setdefault(r["accn"], []).append(r)
    reports = _reports(groups)
    years = [end for end, group in reports.items() if group[0]["form"] == "10-K"][-12:]
    return {"annual": [_annual(reports[end], end, live=True) for end in years],
            "quarter": _latest_quarter(reports)}
