# U.S. stock and ETF directories

`backend/screener/listings.py` builds the two current listing universes from [nasdaqlisted.txt](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) and [otherlisted.txt](https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt). See [Nasdaq Trader's field definitions](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs). No API key, local ticker list or per-symbol request is required for membership.

## Interface

Use `get_listings(cache, now, refresh=False)` for stocks and `get_etf_listings(cache, now, refresh=False)` for funds. Pass a `DiskCache` and timezone-aware datetime. Both functions return a dictionary with `rows`, `as_of`, `stale` and `warnings`. Each row contains `symbol`, `listed_symbol`, `name` and `exchange`. Rows are sorted by normalized symbol. The ISO date `as_of` is the directory creation date in Eastern time. Quote session dates, quote availability and enrichment coverage are independent. Current membership is unsuitable for reconstructing historical constituents.

The default `/api/screener` stock and ETF snapshots preserve every directory listing, including rows with no quote. After validating the snapshot, [useScreener](../../web/src/features/screener/useScreener.ts) keeps only stocks and ETFs with a finite, positive regular-session price for display, search, filters and on-demand scans. This also applies to stock indexes. A listing returns on refresh when its price qualifies. Bonds use separate eligibility rules.

## Membership

- **Stocks.** Include all Nasdaq market tiers and NYSE proper (other-listed code `N`). Keep ordinary and common shares, multiple classes, preferred and depositary shares, ADRs, REITs, closed-end fund shares and ownership units such as partnership interests. Keep listed securities regardless of financial-status flags. Exclude test symbols, ETFs, NextShares, warrants, rights, package units, and identifiable debt or structured products. The two source files lack a complete instrument-type field, so the last classifications use CQS suffixes and the security description. Review unexpected names when the feed changes. An issuer-specific check excludes TVC and TVE, which [TVA identifies as debt](https://www.sec.gov/Archives/edgar/data/1376986/000137698626000041/tve-20260930.htm) despite TVC's directory description.
- **ETFs.** Include non-test rows flagged `ETF=Y` on every covered U.S. listing exchange. The feed includes other exchange-traded products, including commodity trusts such as GLD, so this is a broad directory classification. Exclude names explicitly identifying exchange-traded notes, including [GLDI, SLVO and USOI](https://www.sec.gov/Archives/edgar/data/1053092/000095010322015925/dp180558_ex9901.htm). Retain a fund explicitly labeled ETF even when its name contains ETN, such as [ETNG tracking Eaton](https://leverageshares.com/us/etfs/leverage-shares-2x-long-etn-daily-etf/). Brief or generic exchange descriptions can make some classifications ambiguous.
- **Exchange codes.** The Nasdaq file maps to `NASDAQ`. The other-listed file currently maps `N` to NYSE, `P` to NYSE Arca, `Z` to Cboe BZX, `A` to NYSE American, `V` to IEX, [`M` to NYSE Texas](https://www.nasdaqtrader.com/TraderNews.aspx?id=UTP2025-08) and [`F` to TXSE](https://www.nasdaqtrader.com/TraderNews.aspx?id=UTP2026-13). A new exchange code on an eligible row requires an updated mapping.

## Identity

Preserve the original Nasdaq symbol or ACT symbol as `listed_symbol` for joins. For `symbol`, use Yahoo-style aliases such as `BRK.B → BRK-B`, `BAC$B → BAC-PB` and `TY$ → TY-P`. [CQS conventions](https://nasdaqtrader.com/Trader.aspx?id=CQSSymbolConvention) distinguish voting classes like `MKC.V → MKC-V` from temporary listings like `KBR.V` with CQS `KBRw → KBR-WI`. When-distributed lines use `-WD`. Preserve short, long and numeric symbols. Directory membership is independent of price history. For example, on the December check Yahoo supplied history for BRK-B, BAC-PB, DCOM-P, ETI-P, TFIN-P, TY-P and MKC-V, but returned no history for KBR-WI or TZIC-WI.

## Refresh and failure behavior

One locked refresh downloads both files once, parses each once and atomically stores the stock and ETF pair in the shared `screener-listings-v1` cache. Refresh after an hour, at the next Eastern date, or when requested explicitly. Reject incomplete files, malformed records, unknown flags, duplicate symbols, mixed dates, older replacement timestamps or future dates. Safety floors are 3,000 Nasdaq and 2,200 NYSE stocks, plus 900 Nasdaq, 2,000 Arca and 1,100 BZX ETF listings. A refresh also rejects losses above 10% in either stock venue or a major ETF venue, including any ETF venue with at least 50 prior listings. These thresholds guard against truncated feeds and should be revisited after a verified large transfer between exchanges.

On failure, return a validated cached pair up to seven days old with a warning and `stale=True`. Without a valid fallback, return HTTP 502. A directory predating the latest completed session also reports a warning.

## Verification

Run `python -m pytest tests/screener/test_listings.py -q` offline. For a live check use the two public methods with the same empty temporary cache and compare the two dates and counts by exchange.

Both live file footers read 2026-12-29 03:01 ET. The two files contained 5,886 non-test rows marked ETF, of which 49 were explicit ETNs. The resulting snapshot was as follows. Counts vary with new listings, transfers and delistings.

| Exchange | Stocks | ETF directory |
| --- | ---: | ---: |
| NASDAQ | 3,529 | 1,300 |
| NYSE | 2,527 | 72 |
| NYSE Arca | Outside stock scope | 2,764 |
| Cboe BZX | Outside stock scope | 1,683 |
| TXSE | Outside stock scope | 18 |
| **Total** | **6,056** | **5,837** |
