"""Recent annual USD statements, quarterly sales and margins, and fiscal multiples from Yahoo."""

from __future__ import annotations

import math
import re
import time
from datetime import date
from pathlib import Path

from quantdesk.cache import DiskCache
from quantdesk.screener import yahoo

_ENDPOINT = "https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/"
_FIELDS = {
    "annualOperatingRevenue": "revenue",
    "annualNetIncome": "net_income",
    "annualStockholdersEquity": "equity",
    "annualTotalDebt": "debt",
    "annualFreeCashFlow": "fcf",
    "annualOperatingIncome": "operating_income",
    "annualTaxRateForCalcs": "tax_rate",
    "annualInvestedCapital": "invested_capital",
    "annualCashAndCashEquivalents": "cash",
    "annualOrdinarySharesNumber": "shares",
    "annualEBIT": "ebit",
    "annualDepreciationAndAmortization": "da",
    "annualEnterprisesValueEBITDARatio": "ev_multiple",
}
_PE = "annualPeRatio"
_QUARTERLY = {"quarterlyOperatingRevenue": "revenue", "quarterlyOperatingIncome": "operating_income"}
_NAMESPACE = "screener-fundamentals-v3"


def _download(symbol: str) -> dict:
    end = int(time.time())
    return yahoo.get_json(_ENDPOINT + symbol, params={
        "symbol": symbol, "type": ",".join([*_FIELDS, *_QUARTERLY, _PE]),
        "period1": end - 6 * 366 * 86400, "period2": end,
    }, timeout=8)


def _parse(symbol: str, payload: dict) -> dict:
    data = payload.get("timeseries") if isinstance(payload, dict) else None
    if (not isinstance(data, dict) or data.get("error")
            or not isinstance(data.get("result"), list) or not data["result"]):
        raise ValueError("Invalid Yahoo fundamentals response")
    annual: dict[str, dict] = {}
    quarters: dict[str, dict] = {}
    ratios: dict[str, float] = {}
    for series in data["result"]:
        meta = series.get("meta") if isinstance(series, dict) else None
        if not isinstance(meta, dict) or meta.get("symbol") != [symbol]:
            raise ValueError("Unexpected Yahoo fundamentals symbol")
        kinds = meta.get("type")
        if not isinstance(kinds, list) or len(kinds) != 1 or not isinstance(kinds[0], str):
            continue
        kind = kinds[0]
        if kind not in _FIELDS and kind not in _QUARTERLY and kind != _PE:
            continue
        for point in series.get(kind) or ():
            period = "3M" if kind in _QUARTERLY else "12M"
            if not isinstance(point, dict) or point.get("periodType") != period:
                continue
            report = point.get("reportedValue")
            value = report.get("raw") if isinstance(report, dict) else None
            if type(value) not in (int, float) or not math.isfinite(value):
                continue
            try:
                end = date.fromisoformat(point["asOfDate"])
            except (ValueError, TypeError, KeyError):
                continue
            if end > date.today():
                continue
            day = end.isoformat()
            if kind == _PE:
                if value > 0:
                    ratios[day] = value
            elif kind in _QUARTERLY:
                if point.get("currencyCode") == "USD":
                    quarters.setdefault(day, {"end": day})[_QUARTERLY[kind]] = value
            elif point.get("currencyCode") == "USD":
                if day not in annual:
                    annual[day] = dict.fromkeys(_FIELDS.values(), None)
                    annual[day].update(year=end.year, end=day)
                annual[day][_FIELDS[kind]] = value
    return {
        **({"quarters": [quarters[k] for k in sorted(quarters)]} if quarters else {}),
        "annual": [annual[key] for key in sorted(annual)],
        "pe_history": [{"end": key, "pe": value} for key, value in sorted(ratios.items())],
    }


def fundamentals(symbol: str, cache_dir: Path) -> dict:
    """Fetch one issuer at a time. Keep missing fields distinct from zero."""
    symbol = symbol.upper().replace(".", "-")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,15}", symbol):
        raise ValueError("Invalid fundamentals symbol")
    cache = DiskCache(cache_dir)
    cached = cache.get_json(_NAMESPACE, symbol, max_age_seconds=20 * 3600)
    if not (isinstance(cached, dict) and isinstance(cached.get("annual"), list)
            and isinstance(cached.get("pe_history"), list)):
        cached = _parse(symbol, _download(symbol))
        cache.put_json(_NAMESPACE, symbol, cached)
    # Yahoo limits each metric separately. An older, isolated debt figure
    # must not extend a four-statement comparison to a fifth fiscal year.
    return {**cached, "annual": cached["annual"][-4:], "pe_history": cached["pe_history"][-4:]}
