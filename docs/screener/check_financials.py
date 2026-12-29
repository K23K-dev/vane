"""Replay the statement example against three local Alpha Vantage demo responses."""
from decimal import Decimal
import json
import sys
from pathlib import Path


def get_year(path, end):
    response = json.loads(Path(path).read_bytes())
    if response.get("symbol") != "IBM":
        raise ValueError(f"Missing IBM earnings data in {path}. Check the endpoint and quota.")
    matches = [row for row in response["annualReports"] if row["fiscalDateEnding"] == end]
    if len(matches) != 1 or matches[0]["reportedCurrency"] != "USD":
        raise ValueError(f"Need one USD annual statement ending {end} in {path}")
    return {k: Decimal(v) for k, v in matches[0].items()
            if k not in ("fiscalDateEnding", "reportedCurrency") and v not in (None, "None", "")}


def calculate(income, balance, flows):
    revenue = income["totalRevenue"]
    if abs(revenue - income["costOfRevenue"] - income["grossProfit"]) > 1_000_000:
        raise ValueError("Gross profit does not reconcile to sales less costs")
    if flows["capitalExpenditures"] < 0:
        raise ValueError("Expected positive CapEx spending")
    liabilities = balance["totalCurrentLiabilities"]
    assets = balance["totalCurrentAssets"]
    if min(liabilities, revenue) <= 0:
        raise ValueError("Unusable denominator")
    fcf = flows["operatingCashflow"] - flows["capitalExpenditures"]
    return {
        "Gross margin (%)": income["grossProfit"] * 100 / revenue,
        "Current ratio": assets / liabilities,
        "Quick ratio": (assets - balance["inventory"]) / liabilities,
        "Free cash flow (USD millions)": fcf / 1_000_000,
        "Free cash flow margin (%)": fcf * 100 / revenue,
    }


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Supply INCOME_STATEMENT, BALANCE_SHEET, CASH_FLOW files in order.")
    income, balance, flows = [get_year(p, "2025-12-31") for p in sys.argv[1:]]
    for name, result in calculate(income, balance, flows).items():
        print(f"{name} = {result:,.4f}")
    if flows.get("netIncome") != income.get("netIncome"):
        print("Review net income. The statements differ, so keep the source labels.")
