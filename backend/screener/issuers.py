"""Current USD company screens using one batched Yahoo statement request per issuer.

Annual, trailing and point-in-time observations are joined by fiscal period end.
These snapshots use the latest available revisions and are unsuitable for backtests.
"""
from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from math import fsum, isfinite, nan, sqrt

from backend.market.sessions import regular_close
from .listings import common_stock_metrics
from . import issuer_scenarios

log = logging.getLogger(__name__)
SCENARIOS = frozenset(issuer_scenarios.FIELDS)

# Tuples are (unit, method, optional label override). Keep non-equivalent
# measurements explicit, including the basis of per-share and headcount figures.
FIELDS: dict[str, tuple[str, ...]] = {
    **issuer_scenarios.FIELDS,
    "S105": ("price", "TTM common earnings divided by the mean of five quarterly share snapshots. Approximation.", "Basic EPS proxy · TTM"),
    "S108": ("price", "Yahoo trailing earnings per share, using its diluted basis when available.", "Trailing EPS"),
    "S109": ("price", "Mean USD EPS estimate for the next fiscal year-end shown in the forecast column."),
    "S110": ("price", "Latest quarterly EPS in Yahoo earnings releases. May use adjusted figures.", "Reported quarterly EPS"),
    "S111": ("usd", "TTM operating income plus reconciled depreciation and amortization.", "Operating EBITDA · TTM"),
    "S114": ("usd", "TTM gross profit."),
    "S116": ("usd", "TTM net income attributable to the parent."),
    "S118": ("usd", "TTM income from continuing operations net of minority interests."),
    "S119": ("usd", "TTM net interest income plus noninterest income, banks only.", "Bank net revenue"),
    "S120": ("usd", "Bank TTM net revenue plus Yahoo’s signed credit-loss provision. Charges reduce revenue and releases increase it. Provider classifications may differ from filings.", "Bank revenue after provision · Yahoo"),
    "S121": ("usd", "TTM operating income."),
    "S122": ("usd", "TTM reported research and development spending."),
    "S124": ("usd", "Mean USD revenue estimate for the next fiscal year-end shown in the forecast column."),
    "S126": ("usd", "TTM sales from gross profit plus cost of revenue, or reported operating revenue.", "Revenue · TTM"),
    "S127": ("usd", "TTM capital expenditures as positive spending."),
    "S129": ("usd", "Net TTM financing cash flow. Inflows are positive."),
    "S131": ("usd", "Net TTM investing cash flow. Inflows are positive."),
    "S133": ("usd", "Net TTM operating cash flow. Inflows are positive."),
    "S135": ("usd", "TTM operating cash flow less cash capital expenditures."),
    "S137": ("usd", "Latest quarter-end cash and cash equivalents."),
    "S138": ("usd", "Latest quarter-end cash, equivalents and short-term investments."),
    "S140": ("usd", "Quarter-end goodwill after impairment."),
    "S141": ("usd", "Quarter-end noncurrent debt including reported capital leases."),
    "S142": ("usd", "Quarter-end total debt less cash and short-term investments."),
    "S143": ("usd", "Quarter-end current debt including reported capital leases."),
    "S144": ("usd", "Quarter-end consolidated assets."),
    "S146": ("usd", "Quarter-end current assets."),
    "S147": ("usd", "Quarter-end current liabilities."),
    "S148": ("usd", "Quarter-end reported debt, including the provider's lease treatment."),
    "S150": ("usd", "Quarter-end consolidated equity including minority interests."),
    "S151": ("usd", "Quarter-end liabilities excluding minority equity."),
    "S152": ("percent", "100 × trailing EPS divided by closing price."),
    "S153": ("usd", "Equity market cap plus debt, preferred equity and minority interest less liquid assets. Uses market cap at close.", "Enterprise value · market cap basis"),
    "S154": ("ratio", "Market-cap-based enterprise value divided by positive TTM operating EBITDA."),
    "S156": ("ratio", "Market-cap-based enterprise value divided by positive TTM operating income."),
    "S158": ("ratio", "Market-cap-based enterprise value divided by positive TTM free cash flow."),
    "S159": ("ratio", "Market-cap-based enterprise value divided by positive TTM gross profit."),
    "S160": ("ratio", "Market-cap-based enterprise value divided by positive TTM sales."),
    "S161": ("ratio", "Market-cap-based enterprise value divided by positive forecast sales."),
    "S162": ("usd", "Yahoo market capitalization scaled from the regular market price to this close. Class coverage follows Yahoo."),
    "S163": ("percent", "Year-over-year change in quarter-end ordinary shares times monthly close. Single-price proxy for all classes.", "Market cap change proxy · YoY"),
    "S164": ("ratio", "Close divided by positive quarter-end common book value per share."),
    "S166": ("ratio", "Close divided by positive TTM operating cash flow per implied diluted share."),
    "S167": ("ratio", "Close divided by positive liquid assets per implied diluted share."),
    "S168": ("ratio", "Close divided by positive trailing EPS."),
    "S169": ("ratio", "Close divided by positive analyst EPS for the displayed forecast year."),
    "S171": ("ratio", "Trailing P/E divided by positive Yahoo quarterly EPS growth in percentage points.", "PEG · quarterly growth"),
    "S172": ("ratio", "Close divided by positive TTM free cash flow per implied diluted share."),
    "S173": ("ratio", "Close divided by positive working capital per ordinary share."),
    "S174": ("ratio", "Close divided by positive TTM revenue per implied diluted share."),
    "S175": ("ratio", "Market cap at close divided by forecast sales for the displayed fiscal year."),
    "S176": ("percent", "Year-over-year change in fiscal year capital spending.", "CapEx growth · FY"),
    "S177": ("percent", "Yahoo quarterly earnings growth versus a year ago. May differ from filed diluted EPS growth.", "Yahoo EPS growth · quarter"),
    "S178": ("percent", "Year-over-year change in fiscal year operating EBITDA.", "EBITDA growth · FY"),
    "S179": ("percent", "Year-over-year change in fiscal year free cash flow.", "FCF growth · FY"),
    "S180": ("percent", "Year-over-year change in fiscal year gross profit.", "Gross profit growth · FY"),
    "S181": ("percent", "Year-over-year change in fiscal year net income.", "Net income growth · FY"),
    "S182": ("percent", "Year-over-year change in fiscal year revenue.", "Revenue growth · FY"),
    "S183": ("percent", "Quarter-end assets versus the same quarter a year earlier."),
    "S184": ("percent", "Quarter-end debt versus the same quarter a year earlier."),
    "S185": ("number", "Annual Altman Z-score using fiscal month-end ordinary shares times closing price for market capitalization. Excludes financials.", "Altman Z · FY proxy"),
    "S186": ("ratio", "Assets divided by positive parent equity at quarter end."),
    "S187": ("ratio", "TTM sales divided by average assets over the year."),
    "S188": ("price", "Common book equity divided by ordinary shares at quarter end."),
    "S190": ("percent", "TTM common stock payments less issuance proceeds divided by market capitalization. Net cash flow basis.", "Net buyback yield"),
    "S191": ("price", "TTM capital spending per implied diluted share."),
    "S192": ("ratio", "TTM operating cash flow divided by common cash dividends paid."),
    "S193": ("price", "Quarter-end cash and short-term investments per implied diluted share."),
    "S194": ("ratio", "Liquid assets divided by current liabilities."),
    "S195": ("ratio", "Liquid assets divided by total debt."),
    "S196": ("ratio", "Current assets divided by current liabilities."),
    "S197": ("ratio", "Total debt divided by total assets."),
    "S198": ("ratio", "Quarter-end debt divided by positive TTM operating EBITDA."),
    "S199": ("ratio", "Quarter-end debt divided by positive parent equity."),
    "S200": ("ratio", "Quarter-end debt divided by positive TTM revenue."),
    "S201": ("ratio", "TTM operating EBITDA divided by positive gross interest expense."),
    "S202": ("ratio", "TTM operating EBITDA less cash CapEx divided by positive gross interest expense."),
    "S203": ("percent", "TTM operating EBITDA divided by revenue, in percent."),
    "S204": ("usd", "Last fiscal year operating EBITDA divided by current full-time headcount.", "FY EBITDA per current employee"),
    "S205": ("price", "TTM operating EBITDA per implied diluted share."),
    "S206": ("price", "TTM operating income per implied diluted share."),
    "S207": ("percent", "TTM gross interest expense divided by average debt over the year, in percent."),
    "S208": ("ratio", "Parent shareholders’ equity divided by total assets."),
    "S209": ("ratio", "TTM sales divided by average net property, plant and equipment."),
    "S210": ("percent", "TTM free cash flow divided by revenue, in percent."),
    "S211": ("usd", "Last fiscal year free cash flow divided by current full-time headcount.", "FY FCF per current employee"),
    "S212": ("price", "TTM free cash flow per implied diluted share."),
    "S213": ("price", "Square root of 22.5 × trailing EPS × common book value per share. Requires two positive inputs."),
    "S214": ("percent", "TTM gross profit divided by revenue, in percent."),
    "S215": ("ratio", "TTM operating income divided by positive gross interest expense."),
    "S216": ("ratio", "TTM cost of revenue divided by average inventory."),
    "S217": ("price", "Current assets less total liabilities and preferred equity per ordinary share."),
    "S218": ("ratio", "Net debt divided by positive TTM operating EBITDA."),
    "S219": ("usd", "Last fiscal year net income divided by current full-time headcount.", "FY net income per current employee"),
    "S220": ("percent", "TTM net income divided by revenue, in percent."),
    "S221": ("number", "Latest Yahoo company profile headcount. Fiscal year of measurement may differ.", "Current full-time employees"),
    "S222": ("price", "TTM operating cash flow per implied diluted share."),
    "S223": ("usd", "Last fiscal year operating income divided by current full-time headcount.", "FY operating income per current employee"),
    "S224": ("percent", "TTM operating income divided by revenue, in percent."),
    "S225": ("number", "Nine annual Piotroski tests with a common-stock cash issuance test and year-end asset turnover. Requires all nine.", "Piotroski F · cash issuance proxy"),
    "S226": ("percent", "TTM pretax income divided by revenue, in percent."),
    "S227": ("ratio", "Current assets less reported inventory divided by current liabilities."),
    "S228": ("usd", "Last fiscal year research spending divided by current full-time headcount.", "FY R&D per current employee"),
    "S229": ("ratio", "TTM research and development spending divided by revenue."),
    "S230": ("percent", "TTM net income divided by average total assets, in percent."),
    "S231": ("percent", "TTM operating income divided by average assets less current liabilities, in percent."),
    "S232": ("percent", "TTM continuing income less preferred dividends divided by average common equity, in percent."),
    "S233": ("percent", "TTM parent net income divided by average parent equity, in percent."),
    "S234": ("percent", "Return on equity divided by positive price to book."),
    "S235": ("percent", "TTM net income divided by average parent equity plus debt, in percent."),
    "S236": ("percent", "TTM net income divided by average assets excluding goodwill and other intangibles."),
    "S237": ("percent", "TTM common income divided by average tangible book equity, in percent."),
    "S238": ("percent", "TTM operating income divided by average debt plus parent equity and minority interests."),
    "S239": ("usd", "Last fiscal year sales divided by current full-time headcount.", "FY revenue per current employee"),
    "S240": ("price", "TTM revenue per implied diluted share."),
    "S241": ("ratio", "TTM selling, general and administrative expenses divided by revenue."),
    "S242": ("percent", "Year-over-year reduction in quarter-end ordinary shares, positive when the share count falls."),
    "S243": ("percent", "TTM net income less signed operating and investing cash flows divided by ending assets."),
    "S244": ("percent", "TTM return on equity times the retained fraction of trailing EPS, using the published annual dividend rate."),
    "S245": ("price", "Quarter-end tangible common book value per ordinary share."),
    "S246": ("ratio", "Market capitalization plus liabilities, preferred equity and minority interest divided by total assets."),
    "S247": ("usd", "Latest fiscal year-end assets divided by current full-time headcount.", "FY assets per current employee"),
    "S248": ("usd", "Latest fiscal year-end debt divided by current full-time headcount.", "FY debt per current employee"),
    "S249": ("price", "Quarter-end debt per ordinary share."),
    "S250": ("ratio", "Quarter-end debt divided by total debt plus parent equity."),
    "S251": ("ratio", "TTM sales divided by average total receivables."),
    "S252": ("price", "Current assets minus current liabilities per ordinary share."),
    "S253": ("number", "Annual Zmijewski score from net income, assets, liabilities and liquidity. Excludes financials."),
    "S254": ("number", "Consecutive fiscal years of higher cash distributions by ex-date. Limited to observed complete years.", "Observed dividend growth years"),
    "S255": ("number", "Consecutive positive fiscal years by ex-date. Limited to observed complete years.", "Observed dividend payout years"),
    "S256": ("percent", "Published trailing annual dividend rate divided by positive trailing EPS, in percent.", "Trailing payout ratio"),
    "S257": ("price", "Yahoo trailing annual cash dividends per share. May include special distributions.", "Cash DPS · trailing year"),
    "S258": ("percent", "Ex-date cash dividends over the latest complete fiscal year versus the previous fiscal year.", "Cash DPS growth · FY"),
    "S259": ("percent", "Published trailing annual cash dividends per share divided by closing price. May include specials.", "Cash dividend yield · trailing"),
    "S260": ("percent", "Yahoo annualized dividend rate divided by closing price. May differ from actual future payouts.", "Indicated dividend yield"),
    "S261": ("usd", "TTM cash dividends paid on all share classes, expressed as positive spending."),
}

# Several Yahoo series contain isolated years. A missing entry in the latest
# statement must never fall back to an older amount for that concept.
_FLOWS = """
OperatingIncome ReconciledDepreciation NetIncome GrossProfit
NetIncomeFromContinuingOperationNetMinorityInterest NetIncomeCommonStockholders
DilutedNIAvailtoComStockholders ResearchAndDevelopment OperatingRevenue
CapitalExpenditure FinancingCashFlow InvestingCashFlow OperatingCashFlow
CostOfRevenue SellingGeneralAndAdministration InterestExpense PretaxIncome
PreferredStockDividends CommonStockIssuance CommonStockPayments CommonStockDividendPaid
CashDividendsPaid NetCommonStockIssuance NetInterestIncome NonInterestIncome CreditLossesProvision
""".split()
_BALANCES = """
TotalDebt CashAndCashEquivalents CashCashEquivalentsAndShortTermInvestments Goodwill
CurrentDebtAndCapitalLeaseObligation LongTermDebtAndCapitalLeaseObligation
TotalAssets CurrentAssets CurrentLiabilities StockholdersEquity CommonStockEquity
TotalLiabilitiesNetMinorityInterest TotalEquityGrossMinorityInterest OrdinarySharesNumber
Receivables NetPPE GoodwillAndOtherIntangibleAssets TangibleBookValue Inventory
PreferredStockEquity RetainedEarnings MinorityInterest
""".split()
_TYPES = {
    prefix + name: (period, name)
    for prefix, period, names in (
        ("annual", "12M", _FLOWS + _BALANCES), ("trailing", "TTM", _FLOWS), ("quarterly", "3M", _BALANCES),
    )
    for name in names
}

Row = dict[str, float]
Table = dict[date, Row]


def _number(value: object) -> float:
    if isinstance(value, dict):
        value = value.get("raw")
    if type(value) in (int, float) and isfinite(value):
        return float(value)
    return nan


def _day(value: object) -> date | None:
    try:
        if isinstance(value, str):
            return date.fromisoformat(value)
        return datetime.fromtimestamp(_number(value), UTC).date()
    except (OSError, OverflowError, ValueError):
        return None


def _ratio(n: float, d: float) -> float:
    return n / d if d > 0 else nan


def _growth(n: float, prior: float) -> float:
    return 100 * (_ratio(n, prior) - 1)


def _outflow(n: float) -> float:
    # Yahoo presents these cash-flow amounts as negative cash movements.
    return -n if n <= 0 else nan


def _get(path: str, **params: str | int) -> dict:
    from backend.yahoo_client import YfData

    try:
        payload = YfData().get_raw_json("https://query2.finance.yahoo.com/" + path, params=params, timeout=3)
        return payload if isinstance(payload, dict) else {}
    except Exception as exc:
        log.debug("Issuer data unavailable for %s (%s)", path, type(exc).__name__)
        return {}


def _statements(payload: dict, symbol: str, cutoff: date) -> dict[str, Table]:
    tables: dict[str, Table] = {"12M": {}, "TTM": {}, "3M": {}}
    for item in (payload.get("timeseries") or {}).get("result") or []:
        if not isinstance(item, dict):
            continue
        meta = item.get("meta") or {}
        kinds = meta.get("type")
        if meta.get("symbol") != [symbol] or not isinstance(kinds, list) or len(kinds) != 1:
            continue
        key = kinds[0]
        if key not in _TYPES:
            continue
        period, name = _TYPES[key]
        for record in item.get(key) or []:
            if not isinstance(record, dict) or record.get("periodType") != period or record.get("currencyCode") != "USD":
                continue
            end = _day(record.get("asOfDate"))
            amount = _number(record.get("reportedValue"))
            if end and end <= cutoff and isfinite(amount):
                row = tables[period].setdefault(end, {})
                # Ambiguous duplicate observations are unusable.
                row[name] = amount if row.get(name, amount) == amount else nan
    return tables


def _latest(table: Table, cutoff: date, max_age: int, marker: str) -> date | None:
    return max((d for d in table if 0 <= (cutoff - d).days <= max_age and marker in table[d]), default=None)


def _prior(table: Table, end: date | None) -> date | None:
    # Require a comparable year, allowing 52/53-week fiscal calendars.
    if end:
        return max((d for d in table if 350 <= (end - d).days <= 380), default=None)
    return None


def _basis(raw: Row) -> Row:
    """Derive only from inputs belonging to this specific period."""
    row = dict(raw)

    def g(key: str) -> float:
        return raw.get(key, nan)

    row["capex"] = _outflow(g("CapitalExpenditure"))
    row["fcf"] = g("OperatingCashFlow") - row["capex"]
    row["ebitda"] = g("OperatingIncome") + g("ReconciledDepreciation")
    sales = g("GrossProfit") + g("CostOfRevenue")
    row["sales"] = sales if isfinite(sales) else g("OperatingRevenue")
    row["wc"] = g("CurrentAssets") - g("CurrentLiabilities")
    row["liquid"] = g("CashCashEquivalentsAndShortTermInvestments")
    row["preferred"] = raw.get("PreferredStockEquity", g("StockholdersEquity") - g("CommonStockEquity"))
    row["minority"] = raw.get("MinorityInterest", g("TotalEquityGrossMinorityInterest") - g("StockholdersEquity"))
    row["liabilities"] = raw.get("TotalLiabilitiesNetMinorityInterest", g("TotalAssets") - g("TotalEquityGrossMinorityInterest"))
    row["tangible"] = g("TotalAssets") - g("GoodwillAndOtherIntangibleAssets")
    row["tangible_book"] = raw.get("TangibleBookValue", g("CommonStockEquity") - g("GoodwillAndOtherIntangibleAssets"))
    row["invested"] = g("TotalDebt") + g("StockholdersEquity")
    row["employed"] = g("TotalAssets") - g("CurrentLiabilities")
    row["capital"] = row["invested"] + row["minority"]
    return row


def _piotroski(now: Row, prior: Row) -> float:
    def features(row: Row) -> list[float]:
        assets = row.get("TotalAssets", nan)
        return [
            _ratio(row.get("NetIncome", nan), assets),
            _ratio(row.get("LongTermDebtAndCapitalLeaseObligation", nan), assets),
            _ratio(row.get("CurrentAssets", nan), row.get("CurrentLiabilities", nan)),
            _ratio(row.get("GrossProfit", nan), row["sales"]),
            _ratio(row["sales"], assets),
        ]

    curr, prev = features(now), features(prior)
    ni, cfo = now.get("NetIncome", nan), now.get("OperatingCashFlow", nan)
    issued = now.get("CommonStockIssuance", now.get("NetCommonStockIssuance", nan) - now.get("CommonStockPayments", nan))
    if not all(map(isfinite, [*curr, *prev, ni, cfo, issued])) or issued < 0:
        return nan
    return sum((
        ni > 0, cfo > 0, curr[0] > prev[0], cfo > ni, curr[1] < prev[1],
        curr[2] > prev[2], issued == 0, curr[3] > prev[3], curr[4] > prev[4],
    ))


def _forecasts(summary: dict, cutoff: date) -> tuple[date | None, float, float]:
    def estimate(row: dict, kind: str) -> float:
        details = row.get(kind + "Estimate") or {}
        if details.get(kind + "Currency") == "USD" and _number(details.get("numberOfAnalysts")) > 0:
            return _number(details.get("avg"))
        return nan

    years = {}
    for row in (summary.get("earningsTrend") or {}).get("trend") or []:
        if not isinstance(row, dict):
            continue
        end = _day(row.get("endDate"))
        if row.get("period") in ("0y", "+1y") and end and 0 < (end - cutoff).days <= 400:
            years[end] = row
    if not years:
        return None, nan, nan
    target = min(years)
    return target, estimate(years[target], "earnings"), estimate(years[target], "revenue")


def _reported_eps(summary: dict, cutoff: date) -> float:
    earnings = summary.get("earnings") or {}
    if earnings.get("financialCurrency") != "USD":
        return nan
    reported = {}
    for row in (earnings.get("earningsChart") or {}).get("quarterly") or []:
        if not isinstance(row, dict):
            continue
        end = _day(row.get("periodEndDate"))
        timestamp = _number(row.get("reportedDate"))
        release = _day(timestamp)
        if (end and release and end <= release and timestamp <= regular_close(cutoff).timestamp()
                and (cutoff - end).days <= 190):
            reported[end] = _number(row.get("actual"))
    return reported[max(reported)] if reported else nan


def _chart(payload: dict, symbol: str, cutoff: date) -> tuple[dict[tuple[int, int], float], dict[date, float]]:
    results = (payload.get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict):
        return {}, {}
    data = results[0]
    meta = data.get("meta") or {}
    if (meta.get("symbol") != symbol or meta.get("currency") != "USD"
            or meta.get("instrumentType") != "EQUITY" or meta.get("dataGranularity") != "1mo"):
        return {}, {}
    times = data.get("timestamp") or []
    quotes = (data.get("indicators") or {}).get("quote") or [{}]
    closes = (quotes[0] or {}).get("close") or []
    months = {}
    if len(times) == len(closes):
        for timestamp, price in zip(times, closes):
            end, close = _day(timestamp), _number(price)
            if end and (end.year, end.month) < (cutoff.year, cutoff.month) and close > 0:
                months[end.year, end.month] = close
    dividends = {}
    events = (data.get("events") or {}).get("dividends") or {}
    for event in events.values():
        if not isinstance(event, dict):
            continue
        when = _day(event.get("date"))
        amount = _number(event.get("amount"))
        if when and when <= cutoff and amount > 0:
            dividends[when] = amount
    return months, dividends


def _streaks(
    fiscal_year: date | None, months: dict[tuple[int, int], float], dividends: dict[date, float],
) -> tuple[float, float, float]:
    if not fiscal_year or not months or not dividends:
        return nan, nan, nan

    def index(year: int, month: int) -> int:
        return year * 12 + month - 1

    end = index(fiscal_year.year, fiscal_year.month)
    observed = {index(*m) for m in months}
    totals = []
    # Require a prior month to prove the first annual window starts after listing.
    while all(m in observed for m in range(end - 12, end + 1)):
        totals.append(round(fsum(v for d, v in dividends.items() if end - 12 < index(d.year, d.month) <= end), 6))
        end -= 12
    if not totals:
        return nan, nan, nan
    growth, payout = 0, 0
    for current, previous in zip(totals, totals[1:]):
        if current <= previous or previous <= 0:
            break
        growth += 1
    for amount in totals:
        if amount <= 0:
            break
        payout += 1
    if len(totals) < 2:
        return nan, payout, nan
    return growth, payout, _growth(totals[0], totals[1])


def _calculate(
    symbol: str, price: float, summary: dict, cutoff: date, tables: dict[str, Table], chart: dict,
) -> dict[str, float | str]:
    quarters, annuals = tables["3M"], tables["12M"]
    end = _latest(quarters, cutoff, 190, "TotalAssets")
    fiscal = _latest(annuals, cutoff, 550, "TotalAssets")
    # A balance sheet occasionally lags the new income statement. Keep both
    # dates visible. No blended ratios until they agree.
    trailing = _latest(tables["TTM"], cutoff, 190, "NetIncome")
    if fiscal and (cutoff - fiscal).days <= 190 and (not trailing or fiscal > trailing):
        trailing = fiscal
    aligned = end is not None and end == trailing
    year_ago = _prior(quarters, end)
    prior_fiscal = _prior(annuals, fiscal)
    earlier_fiscal = _prior(annuals, prior_fiscal)
    balance, opening = _basis(quarters.get(end, {})), _basis(quarters.get(year_ago, {}))
    fy, fy0 = _basis(annuals.get(fiscal, {})), _basis(annuals.get(prior_fiscal, {}))
    # A twelve-month flow ending on the fiscal year-end has an annual equivalent.
    # Use that as a fallback only with an exact end-date match.
    flows = _basis({**annuals.get(trailing, {}), **tables["TTM"].get(trailing, {})})
    months, distributions = _chart(chart, symbol, cutoff)
    forecast, forecast_eps, forecast_revenue = _forecasts(summary, cutoff)

    def average(name: str) -> float:
        if not aligned:
            return nan
        return (opening.get(name, nan) + balance.get(name, nan)) / 2

    def quarter_market_cap(day: date | None, row: Row) -> float:
        if day is None:
            return nan
        return months.get((day.year, day.month), nan) * row.get("OrdinarySharesNumber", nan)

    def b(name: str) -> float:
        return balance.get(name, nan)

    def t(name: str) -> float:
        return flows.get(name, nan)

    profile = summary.get("assetProfile") or {}
    stats = summary.get("defaultKeyStatistics") or {}
    detail = summary.get("summaryDetail") or {}
    bank = str(profile.get("industryKey", "")).startswith("banks-")
    financial = bank or profile.get("sectorKey") == "financial-services"
    quote = summary.get("price", {})
    market_cap = price * _ratio(_number(quote.get("marketCap")), _number(quote.get("regularMarketPrice")))
    if not market_cap > 0:
        market_cap = nan

    sales, ni, income = t("sales"), t("NetIncome"), t("OperatingIncome")
    cfo, capex, fcf, ebitda = t("OperatingCashFlow"), t("capex"), t("fcf"), t("ebitda")
    interest = t("InterestExpense")
    assets, liabilities, debt = b("TotalAssets"), b("liabilities"), b("TotalDebt")
    ca, cl, cash = b("CurrentAssets"), b("CurrentLiabilities"), b("liquid")
    equity, minority, pref = b("StockholdersEquity"), b("minority"), b("preferred")
    ordinary = b("OrdinarySharesNumber")
    net_debt = debt - cash
    ev = market_cap + net_debt + pref + minority
    book = _ratio(b("CommonStockEquity"), ordinary)
    pb = _ratio(price, book)
    eps = _number(stats.get("trailingEps"))
    pe = _ratio(price, eps)
    earnings_growth = 100 * _number(summary.get("financialData", {}).get("earningsGrowth"))
    headcount = _number(profile.get("fullTimeEmployees"))
    if not headcount > 0:
        headcount = nan
    split = _day(stats.get("lastSplitDate"))
    prior_shares = opening.get("OrdinarySharesNumber", nan)
    # Native quarterly share counts and already split-adjusted share prices
    # can be incompatible. Suppress cross-split reconstructions.
    if split and end and end < split <= cutoff:
        ordinary, book, pb = nan, nan, nan
    if split and year_ago and year_ago < split <= cutoff:
        prior_shares = nan
    share_dates = sorted(d for d in quarters if year_ago and year_ago <= d <= end)
    basic = nan
    if aligned and len(share_dates) == 5 and isfinite(prior_shares) and all(
        75 <= (right - left).days <= 106 for left, right in zip(share_dates, share_dates[1:])
    ):
        counts = [quarters[d].get("OrdinarySharesNumber", nan) for d in share_dates]
        if all(n > 0 for n in counts):
            basic = _ratio(t("NetIncomeCommonStockholders"), fsum(counts) / len(counts))

    # The public feed often omits weighted-average diluted shares. Infer an
    # approximate count only if the corresponding EPS and income reconcile
    # to a plausible share count for this quarter and security.
    diluted = t("DilutedNIAvailtoComStockholders") / eps if isfinite(eps) and abs(eps) >= 0.05 else nan
    latest = _day(stats.get("mostRecentQuarter"))
    if (not aligned or not latest or not end or abs((latest - end).days) > 14
            or not 0.75 <= _ratio(diluted, ordinary) <= 1.25):
        diluted = nan
    pref_dividends = t("PreferredStockDividends")
    if not isfinite(pref_dividends) and pref == 0 and opening["preferred"] == 0 and t("NetIncomeCommonStockholders") == ni:
        pref_dividends = 0.0
    trailing_dividend = _number(detail.get("trailingAnnualDividendRate"))
    payout = _ratio(trailing_dividend, eps)
    growth_streak, payout_streak, dps_growth = _streaks(fiscal, months, distributions)
    roe = 100 * _ratio(ni, average("StockholdersEquity"))
    working_per_share = _ratio(b("wc"), ordinary)
    fcf_per_share = _ratio(fcf, diluted)
    operating_per_share = _ratio(cfo, diluted)
    revenue_per_share = _ratio(sales, diluted)
    cash_per_share = _ratio(cash, diluted)
    cap_growth = _growth(quarter_market_cap(end, balance), quarter_market_cap(year_ago, opening))
    if not isfinite(prior_shares):
        cap_growth = nan

    values = {
        "S105": basic, "S108": eps, "S109": forecast_eps, "S110": _reported_eps(summary, cutoff),
        "S111": ebitda, "S114": t("GrossProfit"), "S116": ni,
        "S118": t("NetIncomeFromContinuingOperationNetMinorityInterest"),
        "S119": t("NetInterestIncome") + t("NonInterestIncome") if bank else nan,
        "S121": income, "S122": t("ResearchAndDevelopment"), "S124": forecast_revenue, "S126": sales,
        "S127": capex, "S129": t("FinancingCashFlow"), "S131": t("InvestingCashFlow"),
        "S133": cfo, "S135": fcf, "S137": b("CashAndCashEquivalents"), "S138": cash,
        "S140": b("Goodwill"), "S141": b("LongTermDebtAndCapitalLeaseObligation"), "S142": net_debt,
        "S143": b("CurrentDebtAndCapitalLeaseObligation"), "S144": assets, "S146": ca, "S147": cl,
        "S148": debt, "S150": b("TotalEquityGrossMinorityInterest"), "S151": liabilities,
        "S152": 100 * _ratio(eps, price), "S153": ev, "S154": _ratio(ev, ebitda), "S156": _ratio(ev, income),
        "S158": _ratio(ev, fcf), "S159": _ratio(ev, t("GrossProfit")), "S160": _ratio(ev, sales),
        "S161": _ratio(ev, forecast_revenue), "S162": market_cap, "S163": cap_growth,
        "S164": pb, "S166": _ratio(price, operating_per_share), "S167": _ratio(price, cash_per_share),
        "S168": pe, "S169": _ratio(price, forecast_eps), "S171": _ratio(pe, earnings_growth),
        "S172": _ratio(price, fcf_per_share), "S173": _ratio(price, working_per_share),
        "S174": _ratio(price, revenue_per_share), "S175": _ratio(market_cap, forecast_revenue),
        "S177": earnings_growth, "S183": _growth(assets, opening.get("TotalAssets", nan)),
        "S184": _growth(debt, opening.get("TotalDebt", nan)),
        "S186": _ratio(assets, equity), "S187": _ratio(sales, average("TotalAssets")), "S188": book,
        "S190": -100 * _ratio(t("NetCommonStockIssuance"), market_cap), "S191": _ratio(capex, diluted),
        "S192": _ratio(cfo, _outflow(t("CommonStockDividendPaid"))), "S193": cash_per_share,
        "S194": _ratio(cash, cl), "S195": _ratio(cash, debt), "S196": _ratio(ca, cl),
        "S197": _ratio(debt, assets), "S198": _ratio(debt, ebitda), "S199": _ratio(debt, equity),
        "S200": _ratio(debt, sales), "S201": _ratio(ebitda, interest), "S202": _ratio(ebitda - capex, interest),
        "S203": 100 * _ratio(ebitda, sales), "S205": _ratio(ebitda, diluted), "S206": _ratio(income, diluted),
        "S207": 100 * _ratio(interest, average("TotalDebt")), "S208": _ratio(equity, assets),
        "S209": _ratio(sales, average("NetPPE")), "S210": 100 * _ratio(fcf, sales), "S212": fcf_per_share,
        "S213": sqrt(22.5 * eps * book) if eps > 0 and book > 0 else nan,
        "S214": 100 * _ratio(t("GrossProfit"), sales), "S215": _ratio(income, interest),
        "S216": _ratio(t("CostOfRevenue"), average("Inventory")), "S217": _ratio(ca - liabilities - pref, ordinary),
        "S218": _ratio(net_debt, ebitda), "S220": 100 * _ratio(ni, sales), "S221": headcount,
        "S222": operating_per_share, "S224": 100 * _ratio(income, sales),
        "S226": 100 * _ratio(t("PretaxIncome"), sales), "S227": _ratio(ca - b("Inventory"), cl),
        "S229": _ratio(t("ResearchAndDevelopment"), sales), "S230": 100 * _ratio(ni, average("TotalAssets")),
        "S231": 100 * _ratio(income, average("employed")),
        "S232": 100 * _ratio(t("NetIncomeFromContinuingOperationNetMinorityInterest") - pref_dividends,
                            average("CommonStockEquity")),
        "S233": roe, "S234": _ratio(roe, pb), "S235": 100 * _ratio(ni, average("invested")),
        "S236": 100 * _ratio(ni, average("tangible")),
        "S237": 100 * _ratio(t("NetIncomeCommonStockholders"), average("tangible_book")),
        "S238": 100 * _ratio(income, average("capital")), "S240": revenue_per_share,
        "S241": _ratio(t("SellingGeneralAndAdministration"), sales), "S242": -_growth(ordinary, prior_shares),
        "S243": 100 * _ratio(ni - cfo - t("InvestingCashFlow"), assets), "S244": roe * (1 - payout),
        "S245": _ratio(b("tangible_book"), ordinary), "S246": _ratio(market_cap + liabilities + pref + minority, assets),
        "S249": _ratio(debt, ordinary), "S250": _ratio(debt, debt + equity),
        "S251": _ratio(sales, average("Receivables")), "S252": working_per_share,
        "S254": growth_streak, "S255": payout_streak, "S256": 100 * payout, "S257": trailing_dividend,
        "S258": dps_growth, "S259": 100 * _ratio(trailing_dividend, price),
        "S260": 100 * _ratio(_number(detail.get("dividendRate")), price), "S261": _outflow(t("CashDividendsPaid")),
    }
    # Yahoo signs charges as negative amounts. Never apply abs() to a release.
    if bank:
        values["S120"] = values["S119"] + t("CreditLossesProvision")
    values.update(issuer_scenarios.project(
        revenue=forecast_revenue, target=forecast, trailing=trailing, financial=financial,
        flows=flows, aligned_balance=balance if aligned else None,
        annuals=(fy, fy0, _basis(annuals.get(earlier_fiscal, {}))),
        shares=ordinary, price=price, enterprise_value=ev,
        dividend_rate=_number(detail.get("dividendRate")), trailing_dividend=trailing_dividend,
    ))
    for key, concept in {
        "S176": "capex", "S178": "ebitda", "S179": "fcf", "S180": "GrossProfit", "S181": "NetIncome", "S182": "sales",
    }.items():
        values[key] = _growth(fy.get(concept, nan), fy0.get(concept, nan))
    for key, concept in {
        "S204": "ebitda", "S211": "fcf", "S219": "NetIncome", "S223": "OperatingIncome",
        "S228": "ResearchAndDevelopment", "S239": "sales", "S247": "TotalAssets", "S248": "TotalDebt",
    }.items():
        values[key] = _ratio(fy.get(concept, nan), headcount)
    if not financial:
        total = fy.get("TotalAssets", nan)
        cap = quarter_market_cap(fiscal, fy)
        if fiscal and split and fiscal < split <= cutoff:
            cap = nan
        values["S185"] = (
            1.2 * _ratio(fy["wc"], total) + 1.4 * _ratio(fy.get("RetainedEarnings", nan), total)
            + 3.3 * _ratio(fy.get("OperatingIncome", nan), total)
            + 0.6 * _ratio(cap, fy["liabilities"]) + _ratio(fy["sales"], total)
        )
        values["S225"] = _piotroski(fy, fy0)
        values["S253"] = (
            -4.336 - 4.513 * _ratio(fy.get("NetIncome", nan), total) + 5.679 * _ratio(fy["liabilities"], total)
            + 0.004 * _ratio(fy.get("CurrentAssets", nan), fy.get("CurrentLiabilities", nan))
        )
    else:
        # Borrowing and lending are operations for banks and financial intermediaries.
        for key in ("S153", "S154", "S156", "S158", "S159", "S160", "S161", "S198", "S201",
                    "S202", "S207", "S215", "S218", "S235", "S238"):
            values.pop(key, None)
    if not aligned:
        for key in ("S154", "S156", "S158", "S159", "S160", "S198", "S200", "S218", "S243"):
            values.pop(key, None)
    result: dict[str, float | str] = {key: value for key, value in values.items() if isfinite(value)}
    for key, when in (("period", trailing), ("annual", fiscal), ("forecast", forecast), ("balance", end)):
        if when:
            result[key] = when.isoformat()
    return result


def issuer_metrics(symbol: str, price: float, summary: dict, as_of: str) -> dict[str, float | str]:
    """Current personal-use snapshot. Isolate optional feed failures by data family."""
    cutoff = _day(as_of)
    quote = summary.get("price") or {}
    if (not common_stock_metrics(symbol) or not cutoff or not _number(price) > 0 or quote.get("symbol") != symbol
            or quote.get("currency") != "USD" or quote.get("quoteType") != "EQUITY"
            or (summary.get("financialData") or {}).get("financialCurrency") != "USD"):
        return {}
    start = datetime.combine(cutoff - timedelta(days=6 * 366), datetime.min.time(), UTC)
    stop = datetime.combine(cutoff + timedelta(days=1), datetime.min.time(), UTC)
    statements = _get(
        f"ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}", symbol=symbol,
        type=",".join(_TYPES), period1=int(start.timestamp()), period2=int(stop.timestamp()),
    )
    tables = _statements(statements, symbol, cutoff)
    monthly = _get(f"v8/finance/chart/{symbol}", range="10y", interval="1mo", events="div,splits")
    return _calculate(symbol, price, summary, cutoff, tables, monthly)
