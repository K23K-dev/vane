# Neon PostgreSQL for the Vane screener

[Open the local screener](http://127.0.0.1:8765/?view=screener) · [Open the production branch in Neon](https://console.neon.tech/app/projects/royal-resonance-42140052/branches/br-soft-smoke-bm2bpqog)

## What is running

The local FastAPI backend and the hosted screener use the **vane** database on the **production** branch of the Neon **vane** project. The project is on the Free plan in AWS US East 1. [GitHub Actions](https://github.com/K23K-dev/vane/actions/workflows/refresh-screener.yml) runs the publisher on a hosted Linux runner. The local PC can be off. The web app never receives the connection string.

## Hosted screener

Anyone can use the [Vercel screener](https://vane.k23k.dev/?view=screener) without signing in. Only the FastAPI backend authenticates to Neon. Keep the production secret `VANE_SCREENER_READONLY_URL` out of Vite, source control and browser requests.

Use a pooled Neon URI for the dedicated `vane_screener_reader` login. Grant only database CONNECT, schema USAGE and SELECT on `vane.screener_sessions` and `vane.screener_daily`. Set `default_transaction_read_only` to `on`. The reader verifies the grants in each read-only transaction. Keep the publisher login in Actions and the local app.

Neon serves daily directories and matching published indicator pages for stocks and ETFs. A changed publication requires a new directory read. Missing values remain blank as scheduled jobs populate them. On-demand enrichment and direct symbol batches stay local. The [hosted bond screener](../operations.md#refresh-the-hosted-bond-screener) reads separate reports from private Vercel Blob storage.

## Initial publication

The first publication paired the December 29, 2026 exchange files with the December 28 completed session. These counts are a record of that check. They will change after future updates.

| Asset | Directory listings | Visible with a price | Waiting for a price | Histories after the trial | 252-session betas |
| --- | ---: | ---: | ---: | ---: | ---: |
| NYSE and Nasdaq stocks | 6,056 | 5,897 | 159 | 2,286 | 2,217 |
| US ETFs | 5,837 | 5,295 | 542 | 213 | 210 |

The two asset directories contained 11,893 unique asset and symbol pairs. The original seed included 11,192 positive regular-session prices. Unpriced listings remain in the database for reconciliation. A missing quote does not establish that a security is illiquid. The first publication included 5,377 stock market caps and 5,203 ETF asset values. An additional three-minute run added 202 stock histories and 209 ETF histories. All 11,192 base prices matched their S038 values in PostgreSQL.

## GitHub Actions verification

On December 29, 2026, a [manual GitHub run](https://github.com/K23K-dev/vane/actions/runs/52511032150) fetched fresh data for the December 28 close. PostgreSQL and both live endpoints confirmed 5,897 priced stocks and 5,298 priced ETFs across 11,893 listings. The [second run](https://github.com/K23K-dev/vane/actions/runs/52511230370) confirmed the same session without changing either publication timestamp. The Windows screener task was removed after the first successful cloud publication. The first scheduled after-close run is still to come as of this check.

## Weekly ticker directory

The [ticker workflow](https://github.com/K23K-dev/vane/actions/workflows/refresh-tickers.yml) refreshes the public autocomplete list every Wednesday at 10:37 AM Eastern. The first [hosted run](https://github.com/K23K-dev/vane/actions/runs/52512797966) added 11 symbols, removed 11 and changed three display names. The [resulting commit](https://github.com/K23K-dev/vane/commit/2efaa956e0d41c411490998ea91675fe83ef7c73) appeared as a push in GitHub's repository activity. An [immediate rerun](https://github.com/K23K-dev/vane/actions/runs/52512938257) found no changes and skipped publication. This supplies real repository activity when the list changes. GitHub does not explicitly guarantee that bot commits reset the 60-day timer. The weekly job does not use Neon or alter its after-close schedule.

## Publication and recovery

1. `backend/screener/refresh_neon.py` checks the US market calendar in Eastern time. The workflow is scheduled for **4:20 PM ET** on regular sessions and **1:20 PM ET** on early closes. Both checks run weekdays. The Python guard skips holidays and unsettled sessions. The [remaining passes](refresh.md#schedule) resume unfinished histories and recover missed publications.
2. The workflow runs only on the Vane repository's main branch. It receives `VANE_SCREENER_DATABASE_URL` through GitHub Actions Secrets only during publication. There is no Windows scheduling dependency. GitHub can delay runs and may disable scheduled workflows in public repositories after 60 days of inactivity. See [GitHub's schedule documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). Opening a stock or ETF directory also checks for a missing session.
3. `backend/screener/neon_store.py` checks both published totals. For a missing session it reads the exchange directories and free bulk quotes via `market.py`. The existing listing checks guard venue counts. Publication also rejects duplicate symbols, stale dates, failed bulk batches, invalid prices and coverage below 70% per asset. Rejected cached data gets a fresh provider attempt. A failure leaves the prior publication intact.
4. PostgreSQL stages both assets with COPY and publishes them in one transaction under an advisory lock. A same-date correction preserves matching history and detail data. A changed listing, price or prior close invalidates the corresponding cached results. The rolling cache retains two completed sessions. This limits database use and does not provide a historical data archive.
5. Each scheduled pass gives `warm_history.py` up to 45 minutes to fill technical history after publication. It alternates stocks and ETFs in groups of ten, processes larger listings first, skips completed symbols and defers misses for one retry per session and quote. Rate limits and repeated widespread omissions stop the pass. An in-flight batch can finish after the budget if the session is unchanged. [Rolling prices](market-cache.md#rolling-history) reduce repeated downloads. A failed pass leaves the daily directory available.
6. A visible screener checks again 23 minutes after the next regular or early close. A hidden tab catches up on focus. The UI preserves filters and does not require a page reload for subsequent sessions. If Neon is unreachable, the backend first attempts its validated local copy for that session, then the local feed path. A fallback response requests a new check in five minutes.

## Read and write paths

- `GET /api/screener` and `GET /api/screener?asset=etf` check the session in Neon. On a new publication they read the ranked listing rows and unpriced entries together. A matching publication timestamp permits reuse of the local copy. Check `directory.source` for `neon` or `local` and `directory.next_check` for the next deadline. The UI applies the positive-price rule after validating the full directory.
- `GET /api/screener/market-cache` reads the SQLite index, then fills gaps with matching Neon patches. History requires the same session, listing and SPY close. The daily publisher drops histories with an older or absent benchmark binding when replacing a session. The history job retries incomplete entries. Legacy detail rows lose any pre-market and post-market fields on read. Detail data expires after 15 minutes on the session date or 24 hours otherwise. Missing fields remain missing. For a daily indicator screen, `fields` selects only the requested metrics. The database supplies the current Beta and RSI values from stored columns.
- `GET /api/screener/market-page` retrieves up to 15 symbols on demand. The original directory values accompany each background upload. A corrected price or venue blocks an older calculation from attaching to a different quote. Cached local results stay usable when an upload fails.
- React ranks and filters loaded data locally. Opening a new advanced filter can still require free-provider requests for missing values. The SQL ranking example below measures stored values only. A database query time excludes loading the app, transferring data and calculating missing fields.

## Database and credentials

Apply [001_screener_daily.sql](../../backend/screener/sql/001_screener_daily.sql) and [002_market_sync.sql](../../backend/screener/sql/002_market_sync.sql) as the schema owner in that order. Both migrations are installed. [check_screener_daily.sql](../../backend/screener/sql/check_screener_daily.sql) tests generated columns and ordering with temporary rows.

- `vane.screener_daily` has one priced row per session, asset and normalized symbol. It stores the original listing, history and detail patches, source timestamps and merged JSONB metrics. Base observations take precedence.
- `vane.screener_sessions` stores the publication timestamp, metadata and unpriced listings for each asset and date. `vane.screener_listings` exposes all listings, including those with a null price.
- Generated columns include `beta_252` (S027), `beta_126` (S027.126), `beta_63` (S027.63), `rsi_14` (S096), `market_cap` (S162) and `fund_assets` (E107). The default beta, stock market cap and ETF assets have partial ranking indexes.

The backend uses a dedicated `vane_screener` login. Store its pooled URI only as `VANE_SCREENER_DATABASE_URL` in the backend environment or the ignored repository-root `.env`. The client verifies the server certificate and requires channel binding. Use an owner session for schema migrations. The runtime role has no schema creation or table truncation permission. On a replacement database, provision the login with a private password and apply these grants.

```sql
GRANT CONNECT, TEMPORARY ON DATABASE vane TO vane_screener;
GRANT USAGE ON SCHEMA vane TO vane_screener;
GRANT SELECT, INSERT, UPDATE, DELETE ON vane.screener_sessions, vane.screener_daily TO vane_screener;
GRANT SELECT ON vane.screener_listings TO vane_screener;
```

## Operations

Open [Refresh screener in Neon](https://github.com/K23K-dev/vane/actions/workflows/refresh-screener.yml) and choose **Run workflow** on **main**. Leave **republish** off to check or catch up after close. Turn it on outside trading hours to fetch both feeds and republish a completed session. This manual mode allows 45 seconds for history. A same-day update that loses more than 2% of the previous priced rows in either asset is rejected. The connection in GitHub must be updated separately from the local backend if the role password changes.

For local troubleshooting, run the following from the Vane repository.

```powershell
uv sync --locked --extra dev
.\.venv\Scripts\python.exe -m backend.screener.refresh_neon
.\.venv\Scripts\python.exe -m pytest tests/screener -q
```

The normal command skips already confirmed sessions. Add `--force` to reload both directories and quotes for the latest completed session. Run `.\.venv\Scripts\python.exe -m backend.screener.warm_history --seconds 600` to resume technical enrichment independently. A successful job can mean an intentional skip. Check the published session in SQL to confirm freshness.

```sql
SELECT as_of, asset, count(*) AS listed, count(price) AS priced,
       count(DISTINCT symbol) AS unique_symbols
FROM vane.screener_listings
GROUP BY as_of, asset ORDER BY as_of DESC, asset;

SELECT as_of, asset, published_at FROM vane.screener_sessions
ORDER BY as_of DESC, asset;

SELECT symbol, name, price, beta_252
FROM vane.screener_daily
WHERE as_of = (SELECT max(as_of) FROM vane.screener_sessions WHERE asset = 'stock')
  AND asset = 'stock' AND beta_252 IS NOT NULL
ORDER BY beta_252 DESC, symbol LIMIT 50;
```

To stop scheduled updates, disable **Refresh screener in Neon** in GitHub Actions. Removing the local connection alone has no effect on that schedule. To return the local app to the provider and SQLite path, unset the backend variable and remove its entry from the private environment file. The database contents remain intact.
