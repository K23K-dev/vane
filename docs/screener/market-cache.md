# Stock and ETF market cache

The local backend indexes results from `/api/screener/market-page` in `screener-market-v1.sqlite3` under the configured cache root (normally `data/cache`). The directory response advertises support with `directory.indexed: true`. The [Neon publisher](neon.md) includes matching local history and detail results when it publishes a session. New pages also upload in the background. A normal directory read checks the published version without scanning individual page files.

## Read cached results

```http
GET /api/screener/market-cache?asset=stock&as_of=YYYY-MM-DD&kind=history
```

Use the directory's `as_of` session, `stock` or `etf`, and `history` or `details`. One local query reads matching patches. When configured, Neon fills gaps for the same session and inputs. Neither read calls market data providers. The JSON object contains `asset`, `as_of` and `items`, keyed by symbol. History items contain `history`, `metrics` and `previous`. Details include `metrics`, `retrieved`, `missing` and optional `eps_growth`.

For a daily screen, pass up to 48 comma-separated daily field IDs. For example, `kind=history&fields=S027,S027.63,S027.126` returns all three Beta periods. Use `previous=true` for crossovers. A compact response echoes `fields` and `previous` at the top level and omits full price arrays. Both SQLite and Neon return checked symbols even when the requested values are null. An absent symbol still needs a check. Performance calculations retain the full series path.

The backend requires the latest completed market session and a cached directory less than seven days old. On HTTP 409, refresh the directory. Invalid parameters return HTTP 422. An empty or unavailable index returns HTTP 200 with `items: {}`. The regular page endpoint still uses its file cache and providers. It reuses complete indexed details and retries partial ones.

## Validity and storage

The browser rechecks the index after 90 seconds when a scan still needs rows. A provider rate limit stops further downloads until you retry or refresh the snapshot. Sorting preserves a manual pause. A retry replaces earlier detail fields for the same listing while preserving its directory quote. ETF distribution failures appear in `missing` as `distributions` so yield filters can retry independently of unrelated screens.

The `patches` table uses `(session, asset, kind, symbol)` as its primary key. It stores the file key in `basis`, the source modification time in `saved` and validated JSON in `payload`. Reads skip expired entries, delisted symbols and rows whose inputs differ from the current directory.

| Kind | Additional inputs that must match | Maximum source file age |
| --- | --- | --- |
| History | Venue, listing close and SPY close | 24 hours |
| Details | Venue, close, sector and prior close | 15 minutes on the session date in Eastern time, otherwise 24 hours |

These age limits apply to the local files. Neon can reuse a fixed session’s history beyond 24 hours when the listing and closing price still match. Remote details keep their source expiry. Before serving cached details from files, SQLite or Neon, the backend strips all pre-market and post-market fields, including the shared keys (S049–S065) and their ETF aliases (E042–E058).

The index duplicates JSON from the file cache. A local seed used about 28 MB of SQLite storage. Returning 2,084 stock histories took about 21 MB of uncompressed JSON in one response. Both sizes vary with coverage. Writes delete older sessions. SQLite can retain the freed space for reuse.

## Rolling history

The [daily loader](../../backend/screener/rolling.py) stores raw OHLCV and adjusted closes separately in `screener-bars-v1.sqlite3`. A new symbol starts with a two-year request. For the same listing within ten sessions the loader requests one month, verifies at least three matching overlapping closes and replaces the overlapping bars. It reloads two years on splits, dividends, capital gains, basis mismatches or unusable overlap. A full refresh at least every 30 days picks up older revisions. Each updated series must pass the directory's venue and closing price checks.

The loader uses at least 254 consecutive bars to seed a rolling update. Shorter histories still supply today's available metrics, including legitimate null Betas for recent listings. The next session requests two years again to recover from a truncated download.

Both markets share a benchmark bound to the session and SPY close. A new SPY close invalidates dependent history in the file cache, SQLite and Neon. Older records without a benchmark binding are skipped. The browser receives at most 127 adjusted prices for performance charts. The server calculates 252-session Beta and its previous value from the longer series.

If adjusted prices are missing, `market-page` returns the usable metrics and lists affected fields in `missing`. The key `history` refers to chart and return data. Beta keys identify affected windows and a `:prior` suffix marks a missing previous observation for crossovers. An interrupted benchmark request can still supply moving averages. Partial history results remain retryable and never enter the shared index or count toward completed background coverage.

## Seed and test

From the repository root, run the optional offline seed after a current directory has been cached. It prints counts per asset and kind, preserves file ages, checks legacy venues and removes retired fields. New pages populate the index automatically.

```powershell
.\.venv\Scripts\python.exe -m backend.screener.market_cache
.\.venv\Scripts\python.exe -m pytest tests/screener/test_directory_api.py tests/screener/test_details.py -q
```
