"""US venue codes used by Yahoo quote and chart responses."""

VENUES = {
    "NYSE": {"NYQ"}, "NASDAQ": {"NMS", "NGM", "NCM"}, "NYSE Arca": {"PCX"},
    "Cboe BZX": {"BTS", "BATS", "CBOE"}, "NYSE American": {"ASE"},
    "IEX": {"IEX"}, "NYSE Texas": {"CXI"}, "TXSE": {"TXS", "TEX"},
}
US_EXCHANGES = {code: venue for venue, codes in VENUES.items() for code in codes}
