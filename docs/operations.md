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

## Local intraday prices

Save `TIINGO_API_KEY=your_key` in the repository's private `.env` file, then refresh **Market → Stocks**. The server reads the key on demand. Keep the key out of browser code, version control and public deployments. The [Tiingo Starter plan](https://www.tiingo.com/pricing) is for personal use. Vane enables the feed only on the local machine.

While Stocks is visible, Vane checks every five minutes. A single local server shares two ETF chart requests and one sector batch across tabs in each five-minute interval during trading. Successful final charts stay in memory until the next session. Server restarts, other programs and other running copies can consume additional requests.

## Hosted intraday prices

Every visitor with access to the Vercel deployment automatically gets the five-minute feed. Protect the entire deployment, including API routes and alternate domains, before publishing. Vane itself has no login. [Yahoo Finance restricts redistribution](https://help.yahoo.com/kb/account/SLN2310.html).

While **Market → Stocks** is visible, Vane checks Yahoo Finance for SPY and QQQ candles and a batch of sector quotes. The **1D** button and ET timestamps appear after the first completed bar. Each warm process shares one batch per five-minute interval. Intraday responses bypass browser and CDN caches. No Tiingo key, extra cron or database is required. If the feed fails, Vane warns about delays and uses the last available bars from this session or the daily close.

## GitHub Actions

[CI](https://github.com/K23K-dev/vane/actions/workflows/ci.yml) runs on pull requests, pushes to `main` and manual runs. It runs pytest and Vitest, type-checks and builds the public dashboard, then checks the hosted FastAPI routes with upstream providers offline. The workflow has read-only access to repository contents. Vercel deploys pushes to `main` independently.

[Refresh market data](https://github.com/K23K-dev/vane/actions/workflows/refresh-calendar.yml) builds a single [GitHub Pages site](https://k23k-dev.github.io/vane/) for FRED and BLS. The workflow runs at 15:23 and 21:23 UTC on weekdays, at 10:23 UTC on Saturdays and when changes to the workflow or its data builders land on `main`. Pages replaces the entire site on publication, so keep the feeds together.

Vercel reads the validated macro series, 1986–89 VXO closes, daily yields and volatility backups, and weekly claims schedule from Pages. Local development continues to query FRED directly. A failed download can reuse the previous verified copy with its original timestamp. Macro and claims expire after seven days. The VXO archive is fixed. Missing daily backups or claims fall back to the original publishers or the New York Fed. A missing required file stops publication, leaving the previous site in place.

Set **Settings → Pages** to **GitHub Actions**. To refresh manually, select **Run workflow** on `main`. To test the data build locally, run `uv run --locked python -m scripts.build_pages --output build/pages --refresh-bls` with a new output directory. Refreshes need no new secrets and do not commit files or trigger a Vercel deployment.

If BLS is unreachable or its tables are incomplete, the job keeps the newest verified schedule from Pages or the bundle with its original timestamp. To rebuild the bundle, run `uv run --locked python -m scripts.build_bls_calendar --output data/bls-calendar.json` and check its dates before publishing.

To rebuild the [historical price archive](research.md#backtest), run `uv run --locked python -m scripts.build_price_archive path/to/archive.zip`.

## Vercel deployment

[The Vercel project](https://vercel.com/kevin-kous-projects/vane/deployments) deploys the [repository](https://github.com/K23K-dev/vane) with [vercel.json](../vercel.json). The build sets `VITE_HOSTED_RESEARCH=1` and serves the React bundle alongside `backend.main:app` with `VANE_SERVERLESS=1`.

Set `CRON_SECRET` in production and connect private Vercel Blob storage. Redeploy after changing environment variables. The [weekday cron](https://vercel.com/docs/cron-jobs/usage-and-pricing) runs during the 23:00 UTC hour and saves market, earnings and economic calendar snapshots. Options quotes load on demand. Successful public fund and rate requests can stay in the CDN cache for an hour.

Vane keeps three snapshots per feed. If the latest copy fails decompression or validation, Vane tries the previous verified copy. Check timestamps and `warnings` in the API response. Calendar verification times are recorded separately for each report in `release_fetched_at`.

Each warm server instance reuses the validated market snapshot until the next publication slot. The full response is available at `/api/market`. For older SPX snapshots with missing candles, the full market and SPX history routes fill only bars whose dates and closing values match. An unavailable upstream leaves the original closes usable. Daily chart responses keep the original `X-Market-Snapshot` timestamp. The CDN can cache the fixed VXO archive for seven days. Daily histories stay out of the shared cache.

The browser keeps the opening preview in local storage and other eligible chart histories in IndexedDB. Blocked storage falls back to the network. Requests time out after 20 seconds, or 45 seconds for earnings. Vane retries a connection failure or a 502, 503 or 504 once within that deadline. It skips retries for options, requests with `refresh` or `wait` parameters, and responses with `Retry-After`.

## Private Docker deployment

```sh
docker build -t vane:local .
docker run -d --name vane --restart unless-stopped -p 127.0.0.1:8766:8765 --mount source=vane-data,target=/data -e OPC_API_KEY vane:local
```

Open [localhost:8766](http://127.0.0.1:8766). The local app has no login. For remote access, protect the entire site, including `/api`, with a VPN or authenticated HTTPS gateway. Review provider display rights before sharing any prices.

Keep the [data volume](https://docs.docker.com/engine/storage/volumes/) across releases. Older installs can reuse `disclosed-data`. A bind mount must allow UID/GID 10001 to write to `/data/cache`. The container uses `PORT`, then `VANE_PORT`, then 8765.

## Background refresh

The Docker image enables `VANE_HOSTED=1`. Keep the process running. For a regular Windows installation, run `scripts\install-daily-refresh.ps1` in PowerShell to register **Vane Daily Refresh** for the current user. The task runs while you are signed in, even with Vane closed. It reuses an existing Disclosed task name.

On weekdays the scheduler checks QQQ puts at 9:35 a.m. and 3:55 p.m. and refreshes market data, both calendar feeds and QQQ puts at 6:30 p.m. Docker uses Eastern time. The Windows task uses the PC's local time. Both catch up on missed runs. Covered calls load on demand.

Check `daily-refresh.json` and `options-refresh.json` under `data/cache/` locally or `/data/cache/` inside Docker.

## Troubleshooting

- **Port in use** — stop any older Vane process using port 8765 before restarting.
- **Build fails** — check `node --version` and `npm --version`. If the Python environment is out of sync, run `uv sync --locked --extra dev`.
- **Missing data** — `GET /api/health` checks the app. Check the affected feed's warnings and timestamps separately.
