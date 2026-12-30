# Development and deployment

## Local development

After [installing the app](../README.md#run-locally), stop the combined server and start the API with automatic reload in one terminal.

```sh
uv run --locked uvicorn backend.main:app --reload --host 127.0.0.1 --port 8765
```

In another terminal, run `npm --prefix web run dev` and open the URL Vite prints. Vite forwards `/api` to port 8765. Leave `VANE_SERVERLESS` and `VITE_HOSTED_RESEARCH` unset for local work.

| Path | Contents |
| --- | --- |
| [backend/](../backend/) | FastAPI starts in `main.py`. Feature folders contain their routes and data feeds. |
| [backend/hosted/](../backend/hosted/) | Vercel routes and cloud snapshots |
| [web/src/features/](../web/src/features/) | One folder per dashboard tab |
| [web/src/](../web/src/) | App navigation, shared `charts/`, `components/` and `lib/` |
| [tests/](../tests/) and [web/src/test/](../web/src/test/) | Python and React tests grouped by feature |
| [scripts/](../scripts/) | Data builds, Windows scheduling and deployment checks |
| [web/public/data/](../web/public/data/) | Historical stock and ETF prices |
| [data/](../data/) | Bundled fund prices, Treasury yields, BLS dates and local cache |

Git ignores `data/cache/`, `web/dist/` and local secrets. To enable optional delayed options quotes, put `OPC_API_KEY=your_key` in `.env` at the repository root and select **Refresh** in Options. Check [registration](https://www.optionsprofitcalculator.com/api-signup.html) and [plan limits](https://docs.optionsprofitcalculator.com/pricing) before signing up. Vane shares the local allowance across tickers.

For hosted Options, set `OPC_API_KEY` as a server-side production secret. Calls, puts and analytics reuse one chain per symbol and expiration. Workers in the same Vercel region and environment share expiration lists for the Eastern trading date and chains for up to 30 minutes from the original fetch. Entries over 512 KiB stay local. Automatic checks pause after the final delayed quote until the next market open. Usage counters are per worker, so simultaneous cache misses can still consume separate requests against the same provider quota.

## Refresh the stock and ETF screener

The [GitHub Actions publisher](screener/refresh.md) refreshes Neon from a GitHub runner. The computer running the dashboard can be off. Use the [Neon operations guide](screener/neon.md) for the database schema, SQL checks and local recovery. The separate Vane Daily Refresh task serves other features.

## Refresh the hosted bond screener

Vercel runs `/api/cron/bonds` with `CRON_SECRET` on weekdays. The publisher uses the existing private Blob store and the server's `SEC_USER_AGENT` contact for EDGAR. It publishes each list independently and keeps the last three validated reports per list. A partial refresh returns HTTP 503 and preserves the previous report for each failed source. Visitors can only read published reports. An instance can cache each list for five minutes.

- `/api/screener?asset=bond` reads settled U.S. Treasury issues from [Treasury Fiscal Data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data-updated/). Individual auctions, balances and buybacks have separate dates. TreasuryDirect survey prices stay local.
- Append `&fund=LQD` or `&fund=HYG` for the fund's long USD debt holdings from [SEC Form N-PORT](https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets). The reporting date determines remaining term and valuation. The initial May 31, 2026 reports used the [archived SEC tables](https://huggingface.co/datasets/trader298/sec-nport/tree/a9ace4083d364415e6e558c3514d9e6aa3519519). Scheduled updates read EDGAR directly. The [local screener](screener/corporates.md) has additional workbook fields.

Check `source`, `as_of`, `stale` and `warnings` on each response. The reader flags Treasury reports older than four days and corporate reports older than 155 days. To retry, run the bond cron from the production project on Vercel.

## Refresh ticker suggestions

Options and the local versions of Backtest and Projection search a bundled list of U.S. listings. Typing runs entirely in the browser. The [weekly GitHub workflow](https://github.com/K23K-dev/vane/actions/workflows/refresh-tickers.yml) rebuilds suggestions on Wednesdays at 10:37 AM Eastern. It tests the candidate file and commits only actual changes to `web/src/lib/listings.tsv`. The Neon screener runs on its separate daily schedule. A local build uses the directory in its checkout. To refresh the list locally from [Nasdaq Trader’s symbol directory](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs), run this from the repository root.

```sh
uv run --locked python -m scripts.build_ticker_directory
```

For an offline rebuild, pass the folder containing [nasdaqlisted.txt](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt) and [otherlisted.txt](https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt) from the same day. The script checks both files before replacing [listings.tsv](../web/src/lib/listings.tsv). Review the changes and rebuild the web app. Keep preferred labels in [symbols.json](../web/src/lib/symbols.json) so a refresh preserves them. Hosted Backtest and Projection use the TSP funds and historical archive.

## Local intraday prices

Save `TIINGO_API_KEY=your_key` in the repository's private `.env` file, then refresh **Market → Stocks**. The server reads the key on demand. Keep the key out of browser code, version control and public deployments. The [Tiingo Starter plan](https://www.tiingo.com/pricing) is for personal use. Vane enables the feed only on the local machine.

While Stocks is visible during trading, a single local server shares two ETF chart requests and one sector batch across tabs in each five-minute interval. Two separate Yahoo Finance requests supply delayed VIX and VXN bars without using the Tiingo key. Successful final charts stay in memory until the next session. Server restarts, other programs and other running copies can consume additional requests.

## Hosted intraday prices

Every visitor with access to the Vercel deployment automatically gets the five-minute feed. Protect the entire deployment, including API routes and alternate domains, before publishing. The [hosted screener](screener/neon.md#hosted-screener) also serves public data. Only the backend authenticates to Neon. [Yahoo Finance restricts redistribution](https://help.yahoo.com/kb/account/SLN2310.html).

While **Market overview** is visible, the browser checks the server's `refresh_at` deadlines every five minutes and on return to the tab. Quotes stream during trading and through the delayed volatility close. Once complete, they wait until the next open, including holidays and early closes. Late quotes retry, then back off to hourly checks. The summary has separate deadlines for late closes, overnight publications and monthly updates.

Each Vercel worker checks memory first. Workers in the same region can reuse a validated batch through [Runtime Cache](https://vercel.com/docs/runtime-cache) for the current five-minute interval. A completed session can be reused until the next open. A missing, slow or invalid cache entry falls back to Yahoo. The cache never receives Tiingo data. Intraday responses bypass the browser and CDN caches.

## GitHub Actions

[CI](https://github.com/K23K-dev/vane/actions/workflows/ci.yml) runs on pull requests, pushes to `main` and manual runs. It runs pytest and Vitest, type-checks and builds the public dashboard, then checks the hosted FastAPI routes with upstream providers offline. The workflow has read-only access to repository contents. Vercel deploys pushes to `main` independently.

[Refresh market data](https://github.com/K23K-dev/vane/actions/workflows/refresh-calendar.yml) builds a single [GitHub Pages site](https://k23k-dev.github.io/vane/). It runs at 15:23 and 21:23 UTC on weekdays, 04:23 UTC Tuesday through Saturday for late releases, and 10:23 UTC Saturday for the BLS backup. Changes to the workflow or its data builders on `main` also trigger a run. Pages replaces the entire site on publication, so keep the feeds together.

Backtest uses the validated TSP share price file and three-month Treasury yields on Pages. The workflow downloads the official TSP CSV with PowerShell and checks all 16 funds before publication. Vercel also checks the original providers when the published data trails the latest U.S. session. The separate stock and ETF archive is historical and ends in November 2017.

Vercel reads the monthly Fed funds rates for Cycles, 1986–89 VXO closes, daily yields and volatility backups, and weekly claims schedule from Pages. Local development queries FRED directly. The Fed funds file must contain consecutive monthly averages from July 1954 through at least two months before the current month. The VXO archive is fixed. Missing daily backups or claims fall back to the original publishers or the New York Fed. A missing required file stops publication, leaving the previous site in place.

Each build publishes `freshness.json` with dates and status for seven feeds. Actions warns when a feed is missing, late or using a backup. For daily FRED data, check `lagging` for the individual series affected.

After the Pages job, **Check deployed data** reads [data health](#data-health) on the existing 15:23 UTC weekday and 10:23 UTC Saturday runs, plus manual runs on `main`. A stale or missing primary feed or an unreadable report fails the check. Dated fallbacks and issues with the daily FRED and claims backups produce warnings. Failure notifications follow your GitHub Actions settings.

Set **Settings → Pages** to **GitHub Actions**. To refresh manually, select **Run workflow** on `main`. To test the data build locally, run `uv run --locked python -m scripts.build_pages --output build/pages --refresh-bls` with a new output directory. The refresh workflow does not commit files or trigger a Vercel deployment.

If BLS is unreachable or its tables are incomplete, the job keeps the newest verified schedule from Pages or the bundle with its original timestamp. To rebuild the bundle, run `uv run --locked python -m scripts.build_bls_calendar --output data/bls-calendar.json` and check its dates before publishing.

To rebuild the [historical price archive](research.md), run `uv run --locked python -m scripts.build_price_archive path/to/archive.zip`.

## Vercel deployment

[The Vercel project](https://vercel.com/kevin-kous-projects/vane/deployments) deploys the [repository](https://github.com/K23K-dev/vane) with [vercel.json](../vercel.json). The build sets `VITE_HOSTED_RESEARCH=1` and serves the React bundle alongside `backend.main:app` with `VANE_SERVERLESS=1`.

Set `CRON_SECRET` in production and connect private Vercel Blob storage. Redeploy after changing environment variables. The [Hobby cron jobs](https://vercel.com/docs/cron-jobs/usage-and-pricing) run once per scheduled day, within the specified UTC hour.

| Job | UTC hour | Coverage |
| --- | --- | --- |
| `/api/cron/bonds` | 22, Monday–Friday | Treasury issues and LQD and HYG reports |
| `/api/cron/refresh` | 23, Monday–Friday | Market indicators, sectors, earnings, economic calendar |
| `/api/cron/settle` | 04, daily | Completed Bitcoin candles and daily crypto sentiment. Tuesday–Saturday it also retries missed publications and saves late market readings. |

The summary reports the most recent regular close as `expected_session`. Starting 15 minutes after the close, including short trading days, requests check lagging daily series and share the result across charts. The hosted summary prioritizes SPY, QQQ, SPX, VIX and VXN. Other late readings can finish in the background and appear on the next request. Vane retains the original observation dates during outages. EFFR normally trails by one business day. Monthly and quarterly releases follow their publishers’ calendars.

The evening job checks Shiller P/E and FINRA margin debt. If either release is still pending, the existing overnight job retries it even when all daily closes are current. It bypasses the six-hour cache and only saves a settlement when data advances. A missing monthly feed does not block the other markets. Vane can reuse an observation for up to 70 days during an outage, keeping its original date.

The dashboard and data health report use Eastern dates. From the 8th, Vane expects the current month's provisional [Shiller P/E](https://datahub.io/core/s-and-p-500). From the 22nd, it expects the previous month's [FINRA balance](https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics). These are monitoring thresholds. Older readings show their month on the dashboard and count as stale in the health report.

Signals, Cycles and CTA use the same daily market histories. Cycles loads monthly rates separately from `/api/market/history/fedfunds`. Options requests the chain for the selected ticker on demand. Projection uses the same completed sessions and price sources as Backtest to calculate each ticker’s historical CAGR. The browser keeps projection inputs in memory until the page reloads or closes. Monthly Fed funds rates and hosted Backtest responses have a 15-minute CDN lifetime.

Vane keeps three snapshots per feed. Each successful market publication also saves a small private overview for the same day. If that overview is missing or invalid, Vane builds it from the full snapshot. If the latest full snapshot fails decompression or validation, Vane tries the previous verified copy. Check timestamps and `warnings` in the API response. Calendar verification times are recorded separately for each report in `release_fetched_at`.

The same weekday job saves private SPY, QQQ and SPX histories separately. A cold worker only needs the requested chart. A warm worker can reuse the full snapshot, which also covers missing or damaged chart files. Daily charts retain the original `X-Market-Snapshot` timestamp. The full response is available at `/api/market`. Older SPX snapshots fill missing candles only when dates and closing values match. The CDN can cache the fixed VXO archive for seven days. Daily histories stay out of the shared cache.

Vercel serves `/` from the static `/index.html` and caches files with hashed names in `/assets/` for a year. The stock dashboard requests the summary and intraday prices together. On a first visit, completed five-minute bars can show the **1D** chart and quotes before the summary arrives. A saved overview waits for a fresh summary before showing new prices. Longer ranges and percentiles wait for the full history.

The **1D** SPY and QQQ charts use intraday bars alone. Selecting a longer range loads daily history. If the stream fails or takes longer than 1.2 seconds after the summary arrives, Vane starts loading daily history as a fallback. The small overview preview stays in local storage. Eligible daily histories use IndexedDB and must match the summary timestamp. Blocked storage falls back to the network.

Cycles requests `/api/market/history/spx?years=30` unless a matching full history is already cached. The browser keeps the shorter window separate so Signals and CTA can still use the full series.

Requests time out after 20 seconds, or 45 seconds for earnings. Vane retries a connection failure or a 502, 503 or 504 once within that deadline. It skips retries for options, intraday prices, requests with `refresh` or `wait` parameters, and responses with `Retry-After`.

Cycles, Signals and Backtest run calculations in Web Workers. Leaving a tab or changing inputs cancels obsolete work. Browsers that block workers can run the same calculations on the main thread.

## Data health

`GET /api/health` checks that the app is running. `GET /api/health/data` reports `ok`, `degraded` or `idle`. Check `issues` for affected feeds and compare their `as_of` and `expected` dates. The separate `observed` section describes on-demand requests seen by that process. An unused tab cannot trigger a stale-data alert.

Locally, the report starts idle until the first market snapshot. Set the same random `VANE_HEALTH_TOKEN` in Vercel production and GitHub Actions repository secrets. Redeploy after changing the Vercel value. This bearer token can only read data health. The existing `CRON_SECRET` can also trigger refreshes, so keep it out of the monitoring job. The check reads private snapshots and the Pages report without requesting live prices.

A refresh that saves the market snapshot but fails to write a summary or chart reports `views_partial`. The overnight job checks for those four files and rebuilds missing ones from the saved snapshot. Rerunning the existing refresh endpoint can repair them sooner.

## Optional background refresh

On Windows, run `scripts\install-daily-refresh.ps1` in PowerShell to register **Vane Daily Refresh**. It runs while you are signed in, even with Vane closed, and catches up on missed runs.

On weekdays the task checks QQQ puts at 9:35 a.m. and 3:55 p.m. and refreshes market data, both calendar feeds and QQQ puts at 6:30 p.m. It uses the PC's local time. Covered calls load on demand.

A long-running FastAPI server can run the same schedule in Eastern time with `VANE_HOSTED=1`. Check `daily-refresh.json` and `options-refresh.json` in the cache directory, which defaults to `data/cache/`.

## Troubleshooting

- **Port in use** — stop any older Vane process using port 8765 before restarting.
- **Build fails** — check `node --version` and `npm --version`. If the Python environment is out of sync, run `uv sync --locked --extra dev`.
- **Missing data** — check [data health](#data-health) and the latest refresh run.
