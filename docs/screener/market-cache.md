# Stock and ETF market cache

The local backend indexes results from `/api/screener/market-page` in `screener-market-v1.sqlite3` under the configured cache root (normally `data/cache`). The directory response advertises support with `directory.indexed: true`. The [Neon publisher](neon.md) includes matching local history and detail results when it publishes a session. New pages also upload in the background. A normal directory read checks the published version without scanning individual page files.

## Read cached results

```http
GET /api/screener/market-cache?asset=stock&as_of=YYYY-MM-DD&kind=history
```

Use the directory's `as_of` session, `stock` or `etf`, and `history` or `details`. One local query reads matching patches. When configured, Neon fills gaps for the same session and inputs. Neither read calls market data providers. The JSON object contains `asset`, `as_of` and `items`, keyed by symbol. History items contain `history`, `metrics` and `previous`. Details include `metrics`, `retrieved`, `missing` and optional `eps_growth`.

The backend requires the latest completed market session and a cached directory less than seven days old. On HTTP 409, refresh the directory. Invalid parameters return HTTP 422. An empty or unavailable index returns HTTP 200 with `items: {}`. The regular page endpoint still uses its file cache and providers. It reuses complete indexed details and retries partial ones.

## Validity and storage

The `patches` table uses `(session, asset, kind, symbol)` as its primary key. It stores the file key in `basis`, the source modification time in `saved` and validated JSON in `payload`. Reads skip expired entries, delisted symbols and rows whose inputs differ from the current directory.

| Kind | Additional inputs that must match | Maximum source file age |
| --- | --- | --- |
| History | Venue and close | 24 hours |
| Details | Venue, close, sector and prior close | 15 minutes on the session date in Eastern time, otherwise 24 hours |

These age limits apply to the local files. Neon can reuse a fixed session’s history beyond 24 hours when the listing and closing price still match. Remote details keep their source expiry. Before serving cached details from files, SQLite or Neon, the backend strips all pre-market and post-market fields, including the shared keys (S049–S065) and their ETF aliases (E042–E058).

The index duplicates JSON from the file cache. A local seed used about 28 MB of SQLite storage. Returning 2,084 stock histories took about 21 MB of uncompressed JSON in one response. Both sizes vary with coverage. Writes delete older sessions. SQLite can retain the freed space for reuse.

## Seed and test

From the repository root, run the optional offline seed after a current directory has been cached. It prints counts per asset and kind, preserves file ages, checks legacy venues and removes retired fields. New pages populate the index automatically.

```powershell
.\.venv\Scripts\python.exe -m backend.screener.market_cache
.\.venv\Scripts\python.exe -m pytest tests/screener/test_directory_api.py tests/screener/test_details.py -q
```
