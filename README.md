# Vane

A local U.S. market dashboard for monitoring valuation, checking upcoming earnings, and comparing cash-secured puts and covered calls on U.S. stocks and ETFs.

## Using Vane

**Market** shows SPY and QQQ closes, S&P 500 and Nasdaq-100 implied volatility (VIX and VXN), the effective federal funds rate, the 10-year Treasury yield, the 10-year minus 2-year spread, monthly Shiller P/E, and sector breadth. Select an indicator to explore its history and observation date. Each series updates on its own publication schedule.

- **CNN Fear & Greed** shows the daily score on a 0–100 scale and the published sentiment rating. Select it to compare any day with the previous close, a week earlier and 30 days earlier. The [free community archive](https://github.com/whit3rabbit/fear-greed-data) updates after the US market close. Vane uses the CNN data beginning February 1, 2021. A delayed reading shows its date, and a reading older than seven calendar days drops out. The other indicators refresh independently if the archive is unavailable.
- **SPY and QQQ drawdown** show how far each ETF closed below its highest closing price over the trailing 52 weeks. A reading of 0% means the close reached or matched that high. Select a tracker and explore the chart to see each day's close, rolling high and most recent high date. The calculation uses the existing Yahoo Finance ETF closes and requires at least 240 valid sessions with coverage back to the start of the window. Changing the chart range keeps the same 52-week lookback.
- **Volatility percentiles** on VIX and VXN compare the selected close with earlier closes in the prior year, prior five years and all available history. A percentile of 80% means 80% of those earlier closes were lower. Hover or use the arrow keys to move through history. Changing the chart range keeps the same comparison windows. A dash means there is too little history.
- **Valuation percentiles** show the share of earlier monthly Shiller P/E readings below the selected reading over the prior 10 years, 30 years, and all available history. Move across the chart or use the arrow keys to see the comparison as of another month. A dash means the period has insufficient history.
- **Candlesticks** are the default for SPY, QQQ, VIX and VXN when the source supplies open, high, low and close prices. Select **1M** for daily candles. Wider ranges group sessions to fit the chart. Hover, tap or use the arrow keys to read each candle’s prices, dates and percentage change from open to close. Gaps mark periods with incomplete prices. The area chart shows all available closes. The browser remembers your chart type.
- **Chart ranges** start at five years for daily indicators when available. Select **All** for the full history from the current source. Shiller P/E opens with its full monthly history.
- **Sector breadth** counts how many of the 11 sector ETFs closed above their own 50-session moving average. It requires all 11 ETFs to have matching closes. The sector table also counts gains and losses for the selected period. Select an ETF ticker to chart it.
- **Economic calendar** previews the next five events. Open **Full schedule** to filter up to six months of CPI, jobs, PPI, advance retail sales, initial jobless claims, GDP, PCE inflation, and FOMC decisions. Times are Eastern. Unpublished times show as **Time TBD**. Each event links to its source.

**Earnings** shows the next 30 days of reports. Select a date to see reports from that day onward, or search by ticker or company across the full period. The S&P 500 and Nasdaq-100 filters also apply to search. Reports are grouped by day and sorted by market cap, largest first. Unknown market caps sort last. Each row shows expected earnings per share, the options-implied move in either direction, trading session, and date status. A dash means data is unavailable, including when an implied move belongs to a different report date. Select a company to open its TradingView chart.

**Options** starts with a cash-secured put on QQQ. Enter a U.S. stock or ETF symbol such as AAPL, SPY or BRK.B, then choose a strategy, expiration and strike. The monitor uses standard USD contracts for 100 shares. It shows VXN for QQQ and VIX for SPY.

- **Cash-secured put** models selling one put with cash reserved to buy 100 shares at the strike. It shows the gross credit, cash required and break-even price.
- **Covered call** models owning 100 shares and selling one call. The cost basis defaults to the displayed share price. Enter your own cost per share or select **Use spot** to follow the share price again. Custom costs stay in memory by ticker until you leave Options or reload. The chart includes the shares and the call premium. Gains stop increasing at the strike. If the share cost exceeds the strike plus the premium, even the best outcome is a loss and there is no break-even price. [Covered call mechanics](https://www.optionseducation.org/strategies/all-strategies/covered-call-buy-write)

The initial selection favors a two-sided quote near 5% below spot for puts or 5% above spot for calls. The interactive chart shows profit or loss at expiration for one contract, excluding commissions, taxes, dividends, interest and early assignment. Bid and midpoint are fill assumptions. Historical last trades are labeled as scenarios.

The browser remembers the last ticker with available contracts and one pinned contract per ticker and strategy. Quotes load on demand for the selected strategy. Yahoo Finance via yfinance is available without a key. Some chains have historical trades only.

## Loading and refreshing

Market loads a small overview first and requests full history for the chart you open. The SPY and QQQ drawdown charts reuse their ETF history. On reopening the app, the browser can show the last public overview and matching Shiller P/E chart for up to 24 hours. The **Saved overview** label stays visible until the server responds successfully. The full snapshot remains available at `/api/market`.

Switching tabs reuses recent charts, the economic calendar and up to eight option chains in memory. A repeat visit within one minute skips duplicate requests. Older results stay visible during a refresh. Use **Refresh** to check again immediately. The server still applies its provider limits.

When an option request is slow, Vane checks for a matching saved chain from the same session fetched within the last 15 minutes. Saved results keep their original timestamps. If Yahoo supplies no quote time, the saved bid and ask show when Vane fetched the chain. Historical IV estimation runs only for eligible puts missing usable provider IV.

## Bid, ask and IV

**View Cboe chain** opens the selected ticker’s option chain on Cboe.

For automatic delayed bid, ask and provider IV, you can connect the **Free** API plan from Options Profit Calculator. It requires email and card verification, costs $0 and refuses requests after the free allowance. Save `OPC_API_KEY=your_key` in a file named `.env` beside this README and select **Refresh**. The server reads the key locally and shares its request allowance across tickers. [API registration](https://www.optionsprofitcalculator.com/api-signup.html) · [Free plan terms](https://docs.optionsprofitcalculator.com/pricing)

## Daily refresh on Windows

Run `scripts\install-daily-refresh.ps1` in PowerShell to register **Vane Daily Refresh** for the current Windows user. On a PC set to Eastern time, it checks QQQ puts at 9:35 a.m. and 3:55 p.m. on weekdays. At 6:30 p.m. it refreshes sectors, market indicators, both calendars, and QQQ puts. Covered calls load on demand. The task can run with the browser and web server closed while the user is signed in. It catches up after missed runs when the PC is available. The installer prints the task name and next run time. It keeps the original task name when updating an existing Disclosed installation to avoid scheduling the refresh twice. The full refresh writes `data/cache/daily-refresh.json`, and the options check writes `data/cache/options-refresh.json`.

## Run

Install the dependencies and build the interface once:

```powershell
uv sync --extra dev
npm --prefix web ci
npm --prefix web run build
```

Then start the app with:

```powershell
uv run quantdesk
```

Open `http://127.0.0.1:8765` in a browser. Keep the terminal open while using the app and press `Ctrl+C` to stop it.

Prerequisites are [uv](https://docs.astral.sh/uv/), Node.js 20.19+ or 22.12+ with npm, and internet access when fetching uncached market data.

## Hosted dashboard

The [public dashboard](https://vane.k23k.dev) runs on Vercel Hobby, which serves the React build and runs the Python API on demand. The scheduled refresh uses `CRON_SECRET`. Set it in the project's Production environment. To enable the optional options feed, add its free-plan `OPC_API_KEY` there as well. Redeploy after changing environment variables.

The weekday refresh starts in the 23:00–23:59 UTC window, after the US market closes. It writes market data, earnings, and economic events to the project's private Blob store. Option chains load on demand. The hosted schedule runs independently of the Windows task. [Vercel Hobby cron timing](https://vercel.com/docs/cron-jobs/usage-and-pricing)

Pushing to `main` in [the GitHub repository](https://github.com/K23K-dev/vane) triggers a production deployment. Check the release in the [Vercel project](https://vercel.com/kevin-kous-projects/disclosed/deployments).

## Private deployment with Docker

The image serves the built interface and `/api` from one Python process on the same origin. Use one always-on Linux container with persistent storage mounted at `/data`. The service runs as UID/GID `10001` and needs write access to `/data/cache`. When using a host directory instead of a Docker volume, grant that user access before startup. [Docker volumes](https://docs.docker.com/engine/storage/volumes/)

Build and run a private copy from the project directory. If using the optional options feed, set `OPC_API_KEY` in your environment or your host's secret settings.

```powershell
docker build -t vane:local .
docker run -d --name vane --restart unless-stopped -p 127.0.0.1:8766:8765 --mount source=vane-data,target=/data -e OPC_API_KEY vane:local
```

If you already have a `disclosed-data` volume, keep that name in the mount to reuse its cache.

Open `http://127.0.0.1:8766`. For a remote host, keep access private through a VPN or an authenticated HTTPS gateway covering the entire site, including `/api`. The application has no built-in user authentication. Review each data provider's display rights before sharing market data with anyone else.

The container listens on `0.0.0.0` internally. It uses the host's `PORT` when supplied, otherwise `QUANTDESK_PORT` or port `8765`. Docker's health check calls `GET /api/health`. Query the same endpoint through your gateway to check external routing. It reports application health independently of upstream data availability.

The image enables `QUANTDESK_HOSTED=1`. Its background scheduler uses America/New_York time for the 9:35 a.m. and 3:55 p.m. weekday options checks and the 6:30 p.m. full update. It catches up after restarts. Keep the process running between requests and reuse the same volume across releases. Check the most recent data refresh results inside the container with these commands.

```powershell
docker exec vane cat /data/cache/daily-refresh.json
docker exec vane cat /data/cache/options-refresh.json
```

## Data sources

- Market indicators use Yahoo Finance ETF closes, U.S. Treasury daily par yields, [Cboe volatility histories](https://www.cboe.com/tradable_products/vix/vix_historical_data), the [New York Fed effective federal funds rate](https://www.newyorkfed.org/markets/reference-rates/effr), and Robert Shiller's monthly data via DataHub. FRED backs up yields, volatility and the effective rate. Hover over the EFFR source link to read the rate notice. See the [New York Fed terms](https://www.newyorkfed.org/privacy/termsofuse).
- Options uses Yahoo Finance and an optional Options Profit Calculator feed. Both strategies show provider IV where available. Only puts include historical trade-based IV estimates.
- The economic calendar uses [BLS](https://www.bls.gov/schedule/), [BEA](https://www.bea.gov/news/schedule), [Census Bureau](https://www.census.gov/retail/release_schedule.html), [Federal Reserve](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm), [FRED](https://fred.stlouisfed.org/releases/calendar?rid=180), and New York Fed schedules. Weekly claims dates are limited to the published schedule.
- The earnings calendar uses the [EarningsNxt calendar API](https://earningsnxt.ai/docs/api#calendar) with Yahoo Finance date checks, market caps, and date-matched EPS estimates. Estimated dates can move. Index filters use Wikipedia's [S&P 500](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) and [Nasdaq-100](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies) constituent tables. [LogoAPI](https://logoapi.sh/docs) serves ticker logos directly to the browser. Missing logos fall back to ticker initials.

## Development

After [setup](#run), run the API in one terminal:

```powershell
uv run uvicorn quantdesk.api:app --reload --host 127.0.0.1 --port 8765
```

Run the Vite interface in a second terminal:

```powershell
npm --prefix web run dev
```

The Vite development server proxies `/api` to `http://127.0.0.1:8765`.

## Verify

```powershell
uv run --extra dev pytest
npm --prefix web test
npm --prefix web run build
```

## Troubleshooting

- `Port 8765 is already used`: close the other local program or the older Vane window, then relaunch.
- The interface cannot build: confirm `node --version` is 20.19+ or 22.12+ and `npm --version` works.
- The Python environment is damaged or too old: remove only the `.venv` folder inside this project, then repeat the setup commands above.

## Source limitations

- Yahoo Finance is an unofficial feed with no service-level guarantee.
