# Vane screener publisher

[Refresh screener in Neon](https://github.com/K23K-dev/vane/actions/workflows/refresh-screener.yml) runs on a standard GitHub-hosted Linux runner. The local dashboard can be closed. The only credential the Python step needs is the Actions secret `VANE_SCREENER_DATABASE_URL`, a pooled connection for the existing restricted screener role. Keep it out of source files, frontend variables and logs.

## Schedule

All triggers use `America/New_York`. On weekdays the workflow checks at 1:20 PM for an early close and at 4:20 PM for a regular close. The calendar skips holidays, open markets and the first 20 minutes after close. Checks at 6:20 PM, 8:20 PM and 10:47 PM catch missed publications and resume technical history. A 2:47 AM Tuesday through Saturday run resumes outstanding work from the previous evening without republishing. GitHub can delay scheduled runs. [GitHub's scheduling rules](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) also cover automatic suspension after 60 days of inactivity in a public repository.

The backend validates and publishes both directories in one transaction. Each scheduled pass can spend up to 45 minutes calculating indicators even if an earlier run already published the directory. Jobs alternate stocks and ETFs, skip histories already in Neon and stop early when the queue is empty. Unseen listings precede retries. A provider rate limit or repeated widespread failures can end a pass early.

The Actions cache carries forward only `screener-bars-v1.sqlite3` and `screener-warm-history.sqlite3`. These hold public price bars and retry counts for missing listings. A missing archive requires a full download when a new session needs those histories.

## Recovery

1. Inspect the latest workflow log for the session and priced stock and ETF counts. A skipped early check on a regular day is expected.
2. To catch up after close, choose **Run workflow** on **main** with the checkbox cleared. To fetch both feeds again and replace a completed session, select **republish** outside trading hours. A manual republication allows 45 seconds for history enrichment.
3. If the job fails, check the upstream quote and listing feeds, the restricted role's access to the existing schema, and the Actions secret. Retry after the issue clears. A failed publication leaves the previous snapshot in place.
4. Verify directory and price coverage in the Neon SQL editor.

```sql
SELECT as_of, asset, count(*) AS listed, count(price) AS priced
FROM vane.screener_listings
WHERE as_of = (SELECT max(as_of) FROM vane.screener_sessions)
GROUP BY as_of, asset ORDER BY asset;

SELECT as_of, asset, count(*) AS priced, count(history_patch) AS checked,
       count(beta_252) AS beta_available, count(*) - count(history_patch) AS unchecked
FROM vane.screener_daily
WHERE as_of = (SELECT max(as_of) FROM vane.screener_sessions)
GROUP BY as_of, asset ORDER BY asset;
```

For development, run `uv sync --locked --extra dev` and `uv run --locked pytest tests/screener -q`. These tests use temporary caches and simulated services. No database credential is needed.

## Weekly ticker search updates

[Refresh ticker search](https://github.com/K23K-dev/vane/actions/workflows/refresh-tickers.yml) rebuilds the bundled autocomplete list from Nasdaq Trader on Wednesdays at 10:37 AM Eastern. It also supports **Run workflow** on **main**. It runs the importer tests, validates both files, rejects a loss of more than 5% of symbols and checks search behavior against any new directory. Only the separate publishing job has write access. It commits only `web/src/lib/listings.tsv` and skips unchanged results. It has no Neon connection.

These pushes provide repository activity when listings change. The [GitHub repository activity API](https://docs.github.com/en/rest/repos/repos#list-repository-activities) reports pushes. GitHub does not explicitly promise that automated pushes reset the scheduled workflow inactivity timer. Both schedules remain subject to the public repository policy.
