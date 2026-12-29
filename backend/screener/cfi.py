"""Reviewed ESMA FIRDS instrument classifications. See docs/screener/cfi.md."""
from datetime import date

FIELDS = {
    key: ("text", "ESMA FIRDS CFI for a reviewed U.S. instrument, December 28, 2026. Limited coverage.")
    for key in ("S002", "E004", "B007")
}

# ISIN, U.S. venue observed by Vane, FIRDS gnr_cfi_code.
STOCK = {
    "AAPL": ("US0378331005", "NASDAQ", "ESVUFR"),
    "NVDA": ("US67066G1040", "NASDAQ", "ESVUFR"),
    "GOOGL": ("US02079K3059", "NASDAQ", "ESVUFR"),
    "AMZN": ("US0231351067", "NASDAQ", "ESVUFR"),
    "META": ("US30303M1027", "NASDAQ", "ESVUFR"),
    "TSLA": ("US88160R1014", "NASDAQ", "ESVUFR"),
    "BAC": ("US0605051046", "NYSE", "ESVUFR"),
    "JPM": ("US46625H1005", "NYSE", "ESVUFR"),
}
ETF = {
    "SPY": ("US78462F1030", "NYSEArca", "CEOGEU"),
    "IVV": ("US4642872000", "NYSEArca", "CEOJLS"),
    "VOO": ("US9229083632", "NYSEArca", "CEOJMS"),
    "QQQ": ("US46090E1038", "NasdaqGM", "CEOJLU"),
    "IWM": ("US4642876555", "NYSEArca", "CEOJLS"),
    "LQD": ("US4642872422", "NYSEArca", "CEOJLS"),
    "HYG": ("US4642885135", "NYSEArca", "CEOJLS"),
    "TLT": ("US4642874329", "NasdaqGM", "CEOJLS"),
    "IEF": ("US4642874402", "NasdaqGM", "CEOJLS"),
    "SHY": ("US4642874576", "NasdaqGM", "CEOJLS"),
    "DIA": ("US78467X1090", "NYSEArca", "CEOILU"),
}
TREASURIES = {
    "US912810QB70": ("Bond", "2039-05-15", 4.25, "DBFTFR"),
    "US912810RM27": ("Bond", "2045-05-15", 3.0, "DBFTFR"),
    "US912810TX63": ("Bond", "2054-02-15", 4.25, "DBFTFR"),
    "US91282CAU53": ("Note", "2027-10-31", 0.5, "DBFTFR"),
    "US91282CQV62": ("Note", "2029-06-15", 4.125, "DBFTFR"),
}


def cfi_values(asset: str, symbol: str, metrics: dict, as_of: str) -> dict:
    """Fail closed outside the reviewed quarter or if listing identity has changed."""
    try:
        day = date.fromisoformat(as_of)
    except (TypeError, ValueError):
        return {}
    if not date(2026, 12, 28) <= day <= date(2027, 3, 31):
        return {}
    if asset == "stock" and symbol in STOCK:
        _, venue, code = STOCK[symbol]
        if (metrics.get("S005"), metrics.get("S020"), metrics.get("S021")) == (venue, "USD", "Equity"):
            return {"S002": code}
    if asset == "etf" and symbol in ETF:
        _, venue, code = ETF[symbol]
        if (metrics.get("E007"), metrics.get("E015")) == (venue, "USD"):
            return {"E004": code}
    if asset == "bond" and metrics.get("B013") == "USD":
        for isin, (kind, maturity, coupon, code) in TREASURIES.items():
            if isin[2:-1] == symbol and (metrics.get("B009"), metrics.get("B015"), metrics.get("B082")) == (
                kind, maturity, coupon
            ):
                return {"B007": code}
    return {}
