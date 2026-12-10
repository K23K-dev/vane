# Disclosed

A local U.S. market dashboard for monitoring valuation, comparing cash-secured QQQ puts, and browsing insider filings.

## Using Disclosed

**Market** opens with SPY and QQQ closing prices, Nasdaq-100 implied volatility (VXN), the 10-year Treasury yield, the 10-year minus 2-year spread, and monthly Shiller P/E. Select an indicator to explore its history or open its TradingView chart. The sector table updates with completed daily prices for 11 sector ETFs. Select an ETF ticker to chart it. The economic calendar lists upcoming releases and Federal Reserve meetings.

**Earnings** opens a 30-day calendar grouped by report date. Select a company to open its TradingView stock chart. Reports show the trading session when available and identify confirmed and estimated dates.

**Put monitor** compares one standard 100-share cash-secured QQQ put at a time. Select an expiration and strike, pin a contract, or enter a broker quote. The monitor shows gross credit, cash required for assignment, break-even, and expiration outcomes. The IV comparison reprices the same contract at two volatility assumptions. VXN supplies a 30-day index reference. Historical last trades are labeled. Expand **Quote details** for timestamps or **Model and assumptions** for pricing inputs.

**Discover** shows recently reported Form 4 purchases and sales. It groups repeated transactions from the same filing and identifies joint reporting owners. Select a linked disclosure to open the original filing in SEC EDGAR.

Pinned contracts are saved in the current browser.

## QQQ bid, ask and IV

For quotes without an account, download the quote table from [Cboe’s QQQ dashboard](https://www.cboe.com/data/quotes/QQQ/options), then choose **Import CSV** in the put monitor. Disclosed reads the observation date, underlying price, bid, ask and IV from the file. The desktop app keeps the last valid import in `data/qqq-quotes.csv`. In hosted mode an import applies only to the visitor's current view. You can also use **Enter a quote** for an individual broker quote.

For automatic delayed bid, ask and provider IV, you can connect the **Free** API plan from Options Profit Calculator. It requires email and card verification, costs $0 and refuses requests after the free allowance. Save `OPC_API_KEY=your_key` in a file named `.env` beside this README and select **Refresh**. The server reads the key locally. [API registration](https://www.optionsprofitcalculator.com/api-signup.html) · [Free plan terms](https://docs.optionsprofitcalculator.com/pricing)

## Daily refresh on Windows

Run `scripts\install-daily-refresh.ps1` in PowerShell to register **Disclosed Daily Refresh** for the current Windows user. On a PC set to Eastern time, it checks QQQ options at 9:35 a.m. and 3:55 p.m. on weekdays. At 6:30 p.m. it refreshes sectors, market indicators, both calendars, filings and options. The task can run with the browser and web server closed while the user is signed in. It catches up after missed runs when the PC is available. To check its status, use `Get-ScheduledTaskInfo -TaskName 'Disclosed Daily Refresh'`. The full refresh writes `data/cache/daily-refresh.json`, and the options check writes `data/cache/options-refresh.json`.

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

Prerequisites are [uv](https://docs.astral.sh/uv/), Node.js 20.19+ or 22.12+ with npm, and internet access when fetching uncached price or SEC data.

## Hosted dashboard

[Disclosed](https://disclosed.k23k.dev) runs in the `disclosed` project on Vercel Hobby. Vercel serves the React build and runs the Python API on demand. The API requires a dashboard login. Store `DISCLOSED_USERNAME`, `DISCLOSED_PASSWORD`, `CRON_SECRET`, and `SEC_USER_AGENT` in the project's Production environment. To enable the optional options feed, add its free-plan `OPC_API_KEY` there as well. Redeploy after changing environment variables.

The weekday refresh starts in the 23:00–23:59 UTC window, after the US market closes. It writes market data, earnings, economic events, and SEC filings to the project's private Blob store. QQQ option chains load on demand. CSV uploads apply to the current visitor. The hosted schedule runs independently of the Windows task. [Vercel Hobby cron timing](https://vercel.com/docs/cron-jobs/usage-and-pricing)

For future releases, run `npx vercel link --scope kevin-kous-projects --project disclosed --yes` from this directory, verify the project with `npx vercel project inspect`, and deploy with `npx vercel deploy --prod`. Check the registered schedule with `npx vercel crons list`.

## Private deployment with Docker

The image serves the built interface and `/api` from one Python process on the same origin. Use one always-on Linux container with persistent storage mounted at `/data`. The service runs as UID/GID `10001` and needs write access to `/data/cache`. When using a host directory instead of a Docker volume, grant that user access before startup. [Docker volumes](https://docs.docker.com/engine/storage/volumes/)

Build and run a private copy from the project directory. Set `SEC_USER_AGENT` to your app name and contact email first. If using the optional options feed, set `OPC_API_KEY` in your environment or your host's secret settings. Docker passes the two named variables from your environment at startup.

```powershell
$env:SEC_USER_AGENT = "Disclosed/0.1 YourName your@email.com"
docker build -t disclosed:local .
docker run -d --name disclosed --restart unless-stopped -p 127.0.0.1:8766:8765 --mount source=disclosed-data,target=/data -e SEC_USER_AGENT -e OPC_API_KEY disclosed:local
```

Open `http://127.0.0.1:8766`. For a remote host, keep access private through a VPN or an authenticated HTTPS gateway covering the entire site, including `/api`. The application has no built-in user authentication. Review each data provider's display rights before sharing market data with anyone else.

The container listens on `0.0.0.0` internally. It uses the host's `PORT` when supplied, otherwise `QUANTDESK_PORT` or port `8765`. Docker's health check calls `GET /api/health`. Query the same endpoint through your gateway to check external routing. It reports application health independently of upstream data availability.

The image enables `QUANTDESK_HOSTED=1`. Its background scheduler uses America/New_York time for the 9:35 a.m. and 3:55 p.m. weekday options checks and the 6:30 p.m. full update. It catches up after restarts. Keep the process running between requests and reuse the same volume across releases. Check the most recent data refresh results inside the container with these commands.

```powershell
docker exec disclosed cat /data/cache/daily-refresh.json
docker exec disclosed cat /data/cache/options-refresh.json
```

## Identify SEC requests

SEC requests are cached and rate-limited. Before sustained use, set `SEC_USER_AGENT` to a truthful app name and contact address so SEC administrators can identify the traffic.

For the current PowerShell window:

```powershell
$env:SEC_USER_AGENT = "Disclosed/0.1 YourName your@email.com"
uv run quantdesk
```

To save it for future terminal windows, run this once and then open a new terminal:

```powershell
setx SEC_USER_AGENT "Disclosed/0.1 YourName your@email.com"
```

## Data sources

- Market indicators use Yahoo Finance ETF closes, U.S. Treasury daily par yields, Cboe VXN closes, and Robert Shiller's monthly data via DataHub. FRED backs up the Treasury and VXN series.
- The put monitor uses the configured Options Profit Calculator feed, imported Cboe quotes and Yahoo Finance chains. It distinguishes saved quotes, provider IV and historical trade-based IV estimates.
- The economic calendar uses published Bureau of Labor Statistics and Federal Reserve schedules. The St. Louis Fed and New York Fed calendars provide additional published sources for CPI and employment dates.
- The earnings calendar uses EarningsNxt's public schedule with Yahoo Finance date checks. Estimated dates can move. [EarningsNxt calendar API](https://earningsnxt.ai/docs/api#calendar)
- Discover reads the SEC EDGAR Current Filings feed and Form 4 ownership XML for reported purchases (code `P`) and sales (code `S`).

## Development

Install dependencies and build the production interface:

```powershell
uv sync --extra dev
npm --prefix web ci
npm --prefix web run build
```

Run the API in one terminal:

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

- `Port 8765 is already used`: close the other local program or the older Disclosed window, then relaunch.
- SEC requests return `403`: confirm `SEC_USER_AGENT` contains a real contact address, wait briefly if the SEC has throttled the connection, and try again.
- The interface cannot build: confirm `node --version` is 20.19+ or 22.12+ and `npm --version` works.
- The Python environment is damaged or too old: remove only the `.venv` folder inside this project, then repeat the setup commands above.

## Source limitations

- SEC filings may be late, amended, incomplete, or contain values disclosed only in footnotes.
- Discover covers recent disclosures for the SEC's current official filing date.
- Yahoo Finance is an unofficial feed with no service-level guarantee.
