# IPO terms, shareholder counts and ETF disclosures

Reviewed on 2026-12-29 for the 2026-12-28 close. `backend/screener/offering.py` contains the reviewed references. Its only runtime request checks splits after this close when needed for S015. Omitted fields indicate unavailable evidence.

## IPO coverage

The table records 17 original IPOs. Links point to 11 final prospectuses and six issuer disclosures. S012 uses the dated final prospectus where available and the company’s own IPO date otherwise. An issuer's IPO date may coincide with its first trading date. S013 is the unadjusted USD price. For the 13 confirmed share counts, S011 multiplies that price by the base issue size, including shares from existing holders. It excludes underwriting options and measures gross deal size before fees.

| Current ticker and source | Date | USD/share | Base shares | Split multiplier through Dec 28 |
| --- | --- | ---: | ---: | ---: |
| [AAPL](https://investor.apple.com/faq/) | 1980-12-12 | 22 | — | 224 |
| [AMZN](https://www.sec.gov/Archives/edgar/data/1018724/000089102097000868/0000891020-97-000868.txt) | 1997-05-15 | 18 | 3,000,000 | 240 |
| [BKNG](https://www.sec.gov/Archives/edgar/data/1075531/000104746999012711/0001047469-99-012711.txt) | 1999-03-29 | 16 | 10,000,000 | 25 / 6 |
| [COST](https://investor.costco.com/resources/investor-faqs/default.aspx) | 1985-12-05 | 10 | — | — |
| [CRM](https://www.sec.gov/Archives/edgar/data/1108524/000119312504107098/d424b1.htm) | 2004-06-22 | 11 | 10,000,000 | 4 |
| [GOOGL](https://www.sec.gov/Archives/edgar/data/1288776/000119312504143377/d424b4.htm) | 2004-08-18 | 85 | 19,605,052 | — |
| [GS](https://www.sec.gov/Archives/edgar/data/886982/000095012399004070/0000950123-99-004070.txt) | 1999-05-03 | 53 | 69,000,000 | 1 |
| [HD](https://corporate.homedepot.com/sites/default/files/THD%20Timeline.pdf#page=1) | 1981-09-22 | 12 | — | 227.8125 |
| [MA](https://www.sec.gov/Archives/edgar/data/1141391/000119312506119247/d424b4.htm) | 2006-05-24 | 39 | 61,520,912 | 10 |
| [META](https://www.sec.gov/Archives/edgar/data/1326801/000119312512240111/d287954d424b4.htm) | 2012-05-17 | 38 | 421,233,615 | 1 |
| [MSFT](https://www.microsoft.com/en-us/investor/faq) | 1986-03-13 | 21 | — | 288 |
| [NFLX](https://www.sec.gov/Archives/edgar/data/1065280/000101287002002475/d424b4.htm) | 2002-05-22 | 15 | 5,500,000 | 140 |
| [NVDA](https://www.sec.gov/Archives/edgar/data/1045810/000101287099000192/0001012870-99-000192.txt) | 1999-01-21 | 12 | 3,500,000 | 480 |
| [ORCL](https://investor.oracle.com/faq/default.aspx) | 1986-03-12 | 15 | 2,100,000 | 324 |
| [TSLA](https://www.sec.gov/Archives/edgar/data/1318605/000119312510149105/d424b4.htm) | 2010-06-28 | 17 | 13,300,000 | 15 |
| [V](https://www.sec.gov/Archives/edgar/data/1403161/000119312508060989/d424b4.htm) | 2008-03-18 | 44 | 406,000,000 | 4 |
| [WMT](https://stock.walmart.com/stock-data/stock-split-history) | 1970-10-01 | 16.50 | 300,000 | 6144 |

Microsoft [also confirms the offer price](https://news.microsoft.com/announcement/microsoft-goes-public/). BKNG is the former priceline.com, META is the former Facebook, and GOOGL follows Google's original Class A. Only use a successor ticker after checking share-class continuity.

### Price return

S015 equals `100 × (current USD close × cumulative split multiplier / original USD price − 1)`. Dividends are excluded. Validate historical splits from the Yahoo chart split events using `/v8/finance/chart/{ticker}?range=max&interval=1mo&events=splits`. Check that the listing history starts at the IPO and review reverse splits and class changes. For WMT the issuer split table supplies the entire multiplier, including splits before Yahoo coverage. Use the Microsoft and Apple issuer records to cross-check the respective factors. The BKNG 1-for-6 reverse split and subsequent 25-for-1 split both matter. Withhold COST due to incomplete chart history and GOOGL due to the Class C distribution.

The reviewed multiplier is valid from the latest included split, or the first trade if unsplit. Earlier returns are unavailable. On subsequent sessions Vane requests daily events from the baseline session through the supplied close, with a two-second timeout and a 128-entry cache keyed by ticker and session. Validate currency, instrument, interval, both date boundaries and split ratios. Failures leave S015 empty. A provider can still omit a corporate action. Review reorganizations manually and update the baseline and all multipliers together.

## S014 and S920

These 40 counts come from the linked SEC annual reports, typically Item 5. S920 is the measurement date. Gate the pair at the filing date to avoid leaking counts into earlier screens. Registered nominees can each represent many beneficial owners. Approximately reported figures carry an ≈ marker here. GOOGL, MA, META and V use Class A. MCD and PG combine owner types, PLD lacked a verified count and XOM's current registrant lacked a reviewed annual count.

| 10-K | Count date | Filed | Holders of record |
| --- | --- | --- | ---: |
| [AAPL](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) | 2026-10-23 | 2026-11-03 | 21,458 |
| [ABBV](https://www.sec.gov/Archives/edgar/data/1551152/000155115226000008/abbv-20251231.htm) | 2026-02-10 | 2026-02-20 | 58,040 |
| [AMD](https://www.sec.gov/Archives/edgar/data/2488/000000248826000018/amd-20251227.htm) | 2026-01-30 | 2026-02-04 | 5,094 |
| [AMT](https://www.sec.gov/Archives/edgar/data/1053507/000105350726000035/amt-20251231.htm) | 2026-02-17 | 2026-02-24 | 121 |
| [AMZN](https://www.sec.gov/Archives/edgar/data/1018724/000101872426000004/amzn-20251231.htm) | 2026-01-28 | 2026-02-06 | 12,165 |
| [AVGO](https://www.sec.gov/Archives/edgar/data/1730168/000173016826000094/avgo-20261101.htm) | 2026-11-27 | 2026-12-16 | 2,323 |
| [BAC](https://www.sec.gov/Archives/edgar/data/70858/000007085826000157/bac-20251231.htm) | 2026-02-24 | 2026-02-25 | 122,167 |
| [BKNG](https://www.sec.gov/Archives/edgar/data/1075531/000107553126000009/bkng-20251231.htm) | 2026-02-10 | 2026-02-18 | ≈99 |
| [CAT](https://www.sec.gov/Archives/edgar/data/18230/000001823026000008/cat-20251231.htm) | 2025-12-31 | 2026-02-13 | 19,227 |
| [COP](https://www.sec.gov/Archives/edgar/data/1163165/000116316526000009/cop-20251231.htm) | 2026-01-31 | 2026-02-17 | 46,054 |
| [COST](https://www.sec.gov/Archives/edgar/data/909832/000090983226000093/cost-20260830.htm) | 2026-09-29 | 2026-10-07 | 10,703 |
| [CRM](https://www.sec.gov/Archives/edgar/data/1108524/000110852426000060/crm-20260131.htm) | 2026-01-31 | 2026-03-02 | 366 |
| [CVX](https://www.sec.gov/Archives/edgar/data/93410/000009341026000078/cvx-20251231.htm) | 2026-02-06 | 2026-02-24 | ≈91,000 |
| [DIS](https://www.sec.gov/Archives/edgar/data/1744489/000174448926000066/dis-20261003.htm) | 2026-10-03 | 2026-11-17 | ≈674,000 |
| [FCX](https://www.sec.gov/Archives/edgar/data/831259/000083125926000012/fcx-20251231.htm) | 2026-01-31 | 2026-02-13 | 8,601 |
| [GE](https://www.sec.gov/Archives/edgar/data/40545/000004054526000008/ge-20251231.htm) | 2026-01-15 | 2026-01-29 | ≈215,000 |
| [GOOGL](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm) | 2025-12-31 | 2026-02-05 | ≈5,861 |
| [GS](https://www.sec.gov/Archives/edgar/data/886982/000088698226000091/gs-20251231.htm) | 2026-02-06 | 2026-02-25 | 5,524 |
| [HD](https://www.sec.gov/Archives/edgar/data/354950/000162828026019436/hd-20260201.htm) | 2026-03-04 | 2026-03-18 | ≈97,000 |
| [HON](https://www.sec.gov/Archives/edgar/data/773840/000077384026000013/hon-20251231.htm) | 2025-12-31 | 2026-02-17 | 30,150 |
| [JNJ](https://www.sec.gov/Archives/edgar/data/200406/000020040626000016/jnj-20251228.htm) | 2026-02-04 | 2026-02-11 | 108,358 |
| [JPM](https://www.sec.gov/Archives/edgar/data/19617/000162828026008131/jpm-20251231.htm) | 2026-01-31 | 2026-02-13 | 202,288 |
| [KO](https://www.sec.gov/Archives/edgar/data/21344/000162828026010047/ko-20251231.htm) | 2026-02-18 | 2026-02-20 | 168,055 |
| [LIN](https://www.sec.gov/Archives/edgar/data/1707925/000162828026011430/lin-20251231.htm) | 2025-12-31 | 2026-02-25 | 5,729 |
| [LLY](https://www.sec.gov/Archives/edgar/data/59478/000005947826000013/lly-20251231.htm) | 2026-02-09 | 2026-02-12 | ≈16,886 |
| [MA](https://www.sec.gov/Archives/edgar/data/1141391/000114139126000013/ma-20251231.htm) | 2026-02-06 | 2026-02-11 | 71 |
| [META](https://www.sec.gov/Archives/edgar/data/1326801/000162828026003942/meta-20251231.htm) | 2025-12-31 | 2026-01-29 | 2,533 |
| [MRK](https://www.sec.gov/Archives/edgar/data/310158/000031015826000063/mrk-20251231.htm) | 2026-01-31 | 2026-02-24 | ≈80,500 |
| [MSFT](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm) | 2026-07-23 | 2026-07-29 | 74,199 |
| [MU](https://www.sec.gov/Archives/edgar/data/723125/000072312526000023/mu-20260903.htm) | 2026-10-02 | 2026-10-09 | ≈1,260 |
| [NEE](https://www.sec.gov/Archives/edgar/data/753308/000075330826000015/nee-20251231.htm) | 2026-01-31 | 2026-02-13 | 12,314 |
| [NFLX](https://www.sec.gov/Archives/edgar/data/1065280/000106528026000034/nflx-20251231.htm) | 2025-12-31 | 2026-01-23 | ≈3,103 |
| [NVDA](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm) | 2026-02-20 | 2026-02-25 | ≈1,226 |
| [ORCL](https://www.sec.gov/Archives/edgar/data/1341439/000119312526277521/orcl-20260531.htm) | 2026-05-31 | 2026-06-22 | 6,219 |
| [RTX](https://www.sec.gov/Archives/edgar/data/101829/000010182926000006/rtx-20251231.htm) | 2025-12-31 | 2026-02-06 | 35,327 |
| [SO](https://www.sec.gov/Archives/edgar/data/92122/000009212226000006/so-20251231.htm) | 2026-01-31 | 2026-02-19 | 87,056 |
| [TSLA](https://www.sec.gov/Archives/edgar/data/1318605/000162828026003952/tsla-20251231.htm) | 2026-01-23 | 2026-01-29 | 9,797 |
| [UNH](https://www.sec.gov/Archives/edgar/data/731766/000073176626000062/unh-20251231.htm) | 2026-02-20 | 2026-03-02 | 8,734 |
| [V](https://www.sec.gov/Archives/edgar/data/1403161/000140316126000134/v-20260930.htm) | 2026-10-29 | 2026-11-05 | 314 |
| [WMT](https://www.sec.gov/Archives/edgar/data/104169/000010416926000055/wmt-20260131.htm) | 2026-03-11 | 2026-03-13 | 185,190 |

Refresh from the latest SEC [submissions metadata](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) per CIK. Read the original 10-K narrative, resolve the exact class and distinguish plans, participants, estimates and street-name accounts. Update both dates and the evidence link on every change. Keep request rates low and use the SEC's published access guidance.

## E016 distribution form

The [iShares 2025 qualifying dividend summary](https://www.ishares.com/us/literature/tax-information/2025-ishares-qdi-summary-stamped.pdf) references Form 1099-DIV and includes IVV, IWM, EFA, EEM, USMV, SGOV, SHY, IEF, TLT, TIP, AGG, LQD, HYG and HEFA. [Global X's 2025 distribution notice](https://assets.globalxetfs.com/funds/tax_supplements/QYLD_Form-19a_07212025.pdf) covers QYLD. For these exact tickers E016 displays the form named in the tax-year 2025 materials. HEFA is outside the starter list. This reference says nothing about an individual's filing obligations. Refresh annually using sponsor documents and update the year label.

## E017 UCITS home-state proxy

[Directive 2009/65/EC Article 1](https://www.esma.europa.eu/publications-and-data/interactive-single-rulebook/ucits/article-1) limits its scope by establishment. [Article 5](https://www.esma.europa.eu/pt-pt/publications-and-data/interactive-single-rulebook/ucits/article-5) requires home-state authorisation. E017 records No only for the reviewed U.S.-established entities below. It provides no positive authorisation result. A similar European fund, an unreviewed product or an unknown ticker remains blank.

Cross-check the [SEC fund-class ticker list](https://www.sec.gov/files/company_tickers_mf.json) by exact class and CIK. Links below use the SEC submission record's `stateOfIncorporation` field or specific trust filings for missing mappings and jurisdictions. US denotes a U.S. entity already reviewed in [the mandate sources](funds.md). Never infer domicile from a listing venue, adviser address or currency. Confirm mergers and ticker changes before refreshing.

| CIK and evidence | Registration | Reviewed funds |
| --- | --- | --- |
| [0000036405](https://data.sec.gov/submissions/CIK0000036405.json) | DE | VOO, VTV, VUG, VTI |
| [0000734383](https://data.sec.gov/submissions/CIK0000734383.json) | DE | VIG |
| [0000736054](https://data.sec.gov/submissions/CIK0000736054.json) | DE | VXUS |
| [0000794105](https://data.sec.gov/submissions/CIK0000794105.json) | DE | BND |
| [0000857489](https://data.sec.gov/submissions/CIK0000857489.json) | DE | VWO |
| [0000923202](https://data.sec.gov/submissions/CIK0000923202.json) | MD | VEA |
| [0000930667](https://data.sec.gov/submissions/CIK0000930667.json) | MD | EEM |
| [0001064641](https://www.sec.gov/Archives/edgar/data/1064641/000119312526486045/d148413dncsr.htm) | US | XLY, XLP, XLE, XLF, XLV, XLI, XLB, XLK, XLU, XLRE, XLC |
| [0001100663](https://data.sec.gov/submissions/CIK0001100663.json) | DE | IVV, IWM, EFA, SHY, IEF, TLT, LQD, AGG, TIP, HYG, USMV, HEFA, SGOV |
| [0001174610](https://data.sec.gov/submissions/CIK0001174610.json) | DE | SH, TQQQ, SQQQ, SPXU, UPRO |
| [0001209466](https://data.sec.gov/submissions/CIK0001209466.json) | MA | RSP |
| [0001424958](https://data.sec.gov/submissions/CIK0001424958.json) | DE | SOXL |
| [0001454889](https://data.sec.gov/submissions/CIK0001454889.json) | DE | SCHD |
| [0001485894](https://data.sec.gov/submissions/CIK0001485894.json) | DE | JEPI, JEPQ |
| [0001500604](https://data.sec.gov/submissions/CIK0001500604.json) | DE | JAAA |
| [0000884394](https://www.sec.gov/Archives/edgar/data/884394/000119312526480231/d149828dn30d.htm) | US | SPY |
| [0001330568](https://www.sec.gov/Archives/edgar/data/1330568/000143774926026005/slv20260630_10q.htm) | US | SLV |
| [0001067839](https://www.sec.gov/Archives/edgar/data/1067839/000110465925123273/tm2529177d1_ex99-xdx1.htm) | NY | QQQ |
| [0001432353](https://www.sec.gov/Archives/edgar/data/1432353/000093041326000369/c115250_ncsr-ixbrl.htm) | DE | QYLD |
| [0001041130](https://www.sec.gov/Archives/edgar/data/1041130/000119312526069448/d98440d497.htm) | NY | DIA |
| [0001222333](https://www.sec.gov/Archives/edgar/data/1222333/000143774926038190/gld20260930_10k.htm) | NY | GLD |

Run `python -m pytest tests/screener/test_offering.py -q` for coverage, metadata guards and split calculations.
