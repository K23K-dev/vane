# Disclosed

A focused local research tool for discovering recent SEC Form 4 activity and viewing it in a stock's market context.

## Current checkpoint

This checkpoint contains two connected workflows:

1. **Discover** shows the latest public Form 4 purchases and sales across supported U.S. issuers. Repeated rows from one filing are grouped into a single disclosure, joint reporting owners are identified, and the tape can be filtered to purchases or sales.
2. **Research** loads a selected ticker's candlestick history, places purchases and sales on the first market session when each filing was public, and keeps the chart, disclosure list, and filing details synchronized.

Use the global search from either view, or select a Discover row to open that issuer directly in Research.

The interface does not score insiders or recommend trades. A marker records a public disclosure, not an investment conclusion.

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

- Recent market activity: the SEC EDGAR Current Filings feed plus each filing's Form 4 ownership XML.
- Ticker research: SEC EDGAR Form 4 XML. Only transaction codes `P` and `S` are included.
- Price history: adjusted daily OHLCV from Yahoo Finance through a replaceable provider adapter.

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
- Discover is a bounded latest-disclosure tape for the SEC's current official filing date, not an exhaustive historical market screener.
- When one SEC issuer maps to multiple traded share classes, Disclosed withholds insider overlays instead of guessing which class a transaction belongs to; the price chart remains available with a data note.
- Daily chart markers use public filing timing and do not imply the transaction was actionable at the insider's execution price.
- Yahoo Finance is an unofficial convenience feed with no service-level guarantee. It is isolated behind a provider interface so it can be replaced.
