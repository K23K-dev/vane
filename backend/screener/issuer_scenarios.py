"""Independent, deterministic issuer scenarios for the stock screener.

Outputs describe assumptions about a fiscal year or annual dividend run rate.
Only inputs can be vendor forecasts. Never identify the outputs as consensus.
"""
from __future__ import annotations

from datetime import date
from math import isfinite, nan
from statistics import median

Row = dict[str, float]

_FIELDS = {
    "S106": ("usd", "Cost of sales", "Forecast sales × TTM cost of sales / TTM sales."),
    "S107": ("price", "Annual DPS · flat rate", "Yahoo’s indicated annual dividend per share held flat for 12 months. Requires a positive trailing payout. Independent of the fiscal target."),
    "S112": ("usd", "EBITDA · flat margin", "Forecast sales × TTM operating EBITDA margin."),
    "S113": ("usd", "EBIT · flat margin", "Forecast sales × TTM operating margin."),
    "S115": ("usd", "Gross profit", "Forecast sales × TTM gross margin."),
    "S117": ("usd", "Net income", "Forecast sales × TTM parent net income margin."),
    "S123": ("usd", "R&D", "Forecast sales × TTM research expense / TTM sales."),
    "S125": ("usd", "SG&A · flat expense ratio", "Forecast sales × TTM SG&A / TTM sales."),
    "S128": ("usd", "Capital spending", "Forecast sales × TTM cash capital spending / TTM sales."),
    "S130": ("usd", "Financing cash flow", "Forecast sales × three-year median signed financing flow / sales ratio. Each fiscal year and TTM must be within 30% of the median."),
    "S132": ("usd", "Investing cash flow", "Forecast sales × three-year median signed investing flow / sales ratio. Each fiscal year and TTM must be within 30% of the median."),
    "S134": ("usd", "Operating cash flow", "Forecast sales × TTM operating cash flow / TTM sales."),
    "S136": ("usd", "Free cash flow", "Modeled operating cash flow less modeled capital spending, at constant percentages of sales."),
    "S139": ("usd", "Cash and investments", "Modeled assets × quarter-end cash and short-term investments / assets. Independent of the cash flow scenarios."),
    "S145": ("usd", "Total assets", "Forecast sales divided by TTM sales per dollar of ending assets."),
    "S149": ("usd", "Total debt", "Modeled assets × quarter-end debt / assets. Independent of the financing scenario."),
    "S155": ("ratio", "EV / EBITDA", "Enterprise value divided by positive modeled EBITDA at unchanged margin."),
    "S157": ("ratio", "EV / EBIT", "Enterprise value divided by positive modeled EBIT at unchanged margin."),
    "S165": ("ratio", "Forward P/B", "Closing price divided by positive modeled common book value per share. Assumes unchanged shares and no other equity movements."),
    "S189": ("price", "Book value per share", "Latest book value plus remaining quarters of modeled common earnings less indicated dividends per share. Flat shares, no other equity movements."),
}
FIELDS = {
    key: (unit, "Vane scenario. " + method + " No analyst consensus implied.", "Model " + name)
    for key, (unit, name, method) in _FIELDS.items()
}


def _recurring_ratio(name: str, annuals: tuple[Row, Row, Row], trailing: Row) -> float:
    """Omit irregular capital decisions instead of annualizing a single event."""
    ratios = []
    for row in (*annuals, trailing):
        sales = row.get("sales", nan)
        flow = row.get(name, nan)
        if not sales > 0 or not isfinite(flow):
            return nan
        ratios.append(flow / sales)
    typical = median(ratios[:3])
    if typical and all(abs(r - typical) <= 0.30 * abs(typical) for r in ratios):
        return typical
    return nan


def project(
    *, revenue: float, target: date | None, trailing: date | None, financial: bool,
    flows: Row, aligned_balance: Row | None, annuals: tuple[Row, Row, Row],
    shares: float, price: float, enterprise_value: float,
    dividend_rate: float, trailing_dividend: float,
) -> Row:
    """Only the caller's same-date balance may be used with the trailing flows."""
    values = {}
    if dividend_rate > 0 and trailing_dividend > 0:
        values["S107"] = dividend_rate
    sales = flows.get("sales", nan)
    if financial or not (target and trailing and target > trailing and revenue > 0 and sales > 0):
        return values
    scale = revenue / sales
    for key, name in {
        "S106": "CostOfRevenue", "S112": "ebitda", "S113": "OperatingIncome",
        "S115": "GrossProfit", "S117": "NetIncome", "S123": "ResearchAndDevelopment",
        "S125": "SellingGeneralAndAdministration", "S128": "capex", "S134": "OperatingCashFlow",
    }.items():
        actual = flows.get(name, nan)
        if key in {"S106", "S123", "S125", "S128"} and actual < 0:
            continue
        values[key] = scale * actual
    values["S136"] = values["S134"] - values.get("S128", nan)
    for key, name in (("S130", "FinancingCashFlow"), ("S132", "InvestingCashFlow")):
        values[key] = revenue * _recurring_ratio(name, annuals, flows)

    if aligned_balance:
        for key, denominator in (("S155", "S112"), ("S157", "S113")):
            if values[denominator] > 0:
                values[key] = enterprise_value / values[denominator]
        assets = aligned_balance.get("TotalAssets", nan)
        cash = aligned_balance.get("liquid", nan)
        debt = aligned_balance.get("TotalDebt", nan)
        if assets > 0:
            values["S145"] = scale * assets
            if 0 <= cash <= assets:
                values["S139"] = scale * cash
            if debt >= 0:
                values["S149"] = scale * debt

        # Roll common equity forward only for whole remaining reporting quarters.
        # Do not add a full forecast year to a balance already partway through it.
        months = (target.year - trailing.year) * 12 + target.month - trailing.month
        quarters = round(months / 3)
        gap = (target - trailing).days
        if (shares > 0 and "S107" in values and 1 <= quarters <= 5
                and abs(gap - quarters * 365.25 / 4) <= 15):
            book = aligned_balance.get("CommonStockEquity", nan) / shares
            common = scale * flows.get("NetIncomeCommonStockholders", nan) / shares
            projected = book + (common - dividend_rate) * quarters / 4
            values["S189"] = projected
            if projected > 0:
                values["S165"] = price / projected
    return {key: value for key, value in values.items() if isfinite(value)}
