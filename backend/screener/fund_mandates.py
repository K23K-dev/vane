"""Reviewed December 2026. Mandates are scoped to a ticker AND a matching family."""
from __future__ import annotations

_FAMILIES = {
    "iShares": "IVV IWM EFA EEM USMV SGOV SHY IEF TLT TIP AGG LQD HYG SLV HEFA",
    "State Street Investment Management": "SPY DIA GLD XLC XLY XLP XLE XLF XLV XLI XLB XLRE XLK XLU",
    "Vanguard": "VTI VOO VEA VWO VXUS VIG VUG VTV BND",
    "Invesco": "QQQ RSP",
    "Schwab ETFs": "SCHD",
    "JPMorgan": "JEPI JEPQ",
    "Global X Funds": "QYLD",
    "Janus Henderson": "JAAA",
    "Direxion Funds": "SOXL",
    "ProShares": "TQQQ SQQQ UPRO SPXU SH",
}
_SECTORS = {
    "XLC": "Communication Services", "XLY": "Consumer Discretionary", "XLP": "Consumer Staples",
    "XLE": "Energy", "XLF": "Financial", "XLV": "Health Care", "XLI": "Industrial",
    "XLB": "Materials", "XLRE": "Real Estate", "XLK": "Technology", "XLU": "Utilities",
}
_SPDJI = "S&P Dow Jones Indices"
_CAP = "Market cap"
_MODIFIED = "Modified market cap"
_FOCUS = {
    "U.S. equity": "SPY IVV VOO QQQ DIA IWM RSP VTI",
    "International equity": "EFA EEM HEFA VWO VEA VXUS",
    "Equity style": "USMV VIG SCHD VTV VUG",
    "Equity income": "JEPI JEPQ QYLD",
    "U.S. Treasury": "SGOV SHY IEF TLT TIP",
    "Credit": "HYG LQD JAAA",
    "Aggregate bonds": "AGG BND",
    "Precious metals": "SLV GLD",
    "Daily return target": "TQQQ SQQQ UPRO SPXU SH SOXL",
}

# (Niche, eligibility, benchmark, provider family, weighting)
_SP500 = ("Large cap", "U.S. large companies", "S&P 500", _SPDJI, _CAP)
_INDEX = {
    "SPY": _SP500, "IVV": _SP500, "VOO": _SP500,
    "VTI": ("Total market", "U.S. all cap", "Morningstar US Total Market", "Morningstar", _CAP),
    "QQQ": ("Nasdaq large cap", "Nasdaq nonfinancials", "Nasdaq-100", "Nasdaq", _MODIFIED),
    "DIA": ("Blue chips", "Dow 30", "Dow Jones Industrial Average", _SPDJI, "Price"),
    "IWM": ("Small cap", "U.S. small companies", "Russell 2000", "FTSE Russell", _CAP),
    "RSP": ("Equal weight", "S&P 500 members", "S&P 500 Equal Weight", _SPDJI, "Equal"),
    "VEA": ("Developed markets", "Developed ex US", "FTSE Developed All Cap ex US", "FTSE Russell", _CAP),
    "VWO": ("Emerging markets", "Emerging markets", "FTSE Emerging Markets All Cap China A Inclusion", "FTSE Russell", _CAP),
    "VXUS": ("Broad ex US", "Global ex US", "FTSE Global All Cap ex US", "FTSE Russell", _CAP),
    "EFA": ("Developed markets", "Developed ex US and Canada", "MSCI EAFE", "MSCI", _CAP),
    "HEFA": ("Hedged developed", "Developed ex US and Canada", "MSCI EAFE 100% Hedged to USD", "MSCI", _CAP),
    "EEM": ("Emerging markets", "Emerging markets", "MSCI Emerging Markets", "MSCI", _CAP),
    "VUG": ("Large growth", "Growth style", "Morningstar US Large Cap Growth", "Morningstar", _CAP),
    "VTV": ("Large value", "Value style", "Morningstar US Large Cap Value", "Morningstar", _CAP),
    "VIG": ("Dividend growth", "Dividend increases", "S&P U.S. Dividend Growers", _SPDJI, _MODIFIED),
    "USMV": ("Low volatility", "Low volatility", "MSCI USA Minimum Volatility", "MSCI", "Optimized"),
    "SCHD": ("Dividend yield", "Dividend and quality", "Dow Jones U.S. Dividend 100", _SPDJI, _MODIFIED),
    "QYLD": ("Buy-write", "Nasdaq-100 plus calls", "Cboe Nasdaq-100 BuyWrite V2", "Cboe", None),
    "SGOV": ("0–3 months", "Treasury maturity", "ICE 0-3 Month US Treasury Securities", "ICE", None),
    "SHY": ("1–3 years", "Treasury maturity", "ICE US Treasury 1-3 Year", "ICE", None),
    "IEF": ("7–10 years", "Treasury maturity", "ICE US Treasury 7-10 Year", "ICE", None),
    "TLT": ("20+ years", "Treasury maturity", "ICE US Treasury 20+ Year", "ICE", None),
    "TIP": ("Inflation protected", "Inflation-linked Treasuries", "ICE US Treasury Inflation Linked Bond", "ICE", None),
    "AGG": ("Investment grade", "U.S. aggregate debt", "Bloomberg US Aggregate Bond", "Bloomberg", None),
    "BND": ("Investment grade", "U.S. aggregate debt", "Bloomberg US Aggregate Float Adjusted", "Bloomberg", None),
    "HYG": ("High yield", "High yield corporates", "iBoxx USD Liquid High Yield", "iBoxx", None),
    "LQD": ("Investment grade", "Investment grade corporates", "iBoxx USD Liquid Investment Grade", "iBoxx", None),
}
_DAILY = {
    "TQQQ": (3, "Nasdaq-100"), "SQQQ": (-3, "Nasdaq-100"), "UPRO": (3, "S&P 500"),
    "SPXU": (-3, "S&P 500"), "SH": (-1, "S&P 500"), "SOXL": (3, "NYSE Semiconductor"),
}
_REGISTRANTS = {
    "SPY": "State Street SPDR S&P 500 ETF Trust", "IVV": "iShares Trust",
    "EEM": "iShares, Inc.", "SLV": "iShares Silver Trust",
    **dict.fromkeys(_SECTORS, "The Select Sector SPDR Trust"),
}


def mandate(symbol: str, family: str) -> dict:
    if symbol not in _FAMILIES.get(family, "").split():
        return {}
    focus = next((key for key, names in _FOCUS.items() if symbol in names.split()), "Sector")
    asset = "Fixed income" if focus in {"U.S. Treasury", "Credit", "Aggregate bonds"} else "Equity"
    result = {"E001": asset, "E008": focus, "E002": "SPDR" if family.startswith("State Street") else family}
    if symbol in _REGISTRANTS:
        result.update(E006="United States", E011=_REGISTRANTS[symbol])
    if symbol in _DAILY:
        target, underlying = _DAILY[symbol]
        result.update(E012=underlying, E014="Inverse" if target < 0 else "Leveraged",
                      E101=int(abs(target) > 1), E102=target, E103="Daily target")
    elif symbol in {"GLD", "SLV"}:
        result.update(E001="Commodities", E012="Gold" if symbol == "GLD" else "Silver",
                      E014="Physical bullion", E103="Physical trust")
    elif symbol in {"JAAA", "JEPI", "JEPQ"}:
        niche = {"JAAA": "AAA CLO", "JEPI": "U.S. equity and calls", "JEPQ": "Nasdaq equity and calls"}
        result.update(E012=niche[symbol], E014="Active credit" if symbol == "JAAA" else "Options income",
                      E103="Active", E105="AAA CLO at purchase" if symbol == "JAAA" else "Active selection")
    else:
        if symbol in _SECTORS:
            sector = _SECTORS[symbol]
            info = (sector, "S&P 500 sector", f"{sector} Select Sector", _SPDJI, _MODIFIED)
        else:
            info = _INDEX[symbol]
        niche, selection, index, provider, weighting = info
        result.update(E010=index, E012=niche, E014="Buy-write" if symbol == "QYLD" else "Index tracking",
                      E100=provider, E103="Index tracking", E105=selection, E106=weighting)
        if symbol in {"HEFA", "EFA"}:
            result["E098"] = int(symbol == "HEFA")
    if symbol not in _DAILY:
        result["E101"] = 0
    return result
