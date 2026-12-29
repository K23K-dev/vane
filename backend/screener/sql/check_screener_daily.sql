BEGIN;
CREATE TEMP TABLE vane_probe (LIKE vane.screener_daily INCLUDING ALL) ON COMMIT DROP;
INSERT INTO vane_probe (as_of, asset, symbol, name, exchange, price, metrics) VALUES
(CURRENT_DATE, 'stock', 'TEST_A', 'Synthetic A', 'TEST', 1, '{"S027":0.75}'),
(CURRENT_DATE, 'stock', 'TEST_B', 'Synthetic B', 'TEST', 1, '{"S027":1.5}'),
(CURRENT_DATE, 'stock', 'TEST_C', 'Synthetic C', 'TEST', 1, '{}');
SELECT current_database() AS db, current_setting('server_version') AS version,
(SELECT count(*) FROM pg_indexes WHERE schemaname='vane' AND tablename='screener_daily') AS indexes,
(SELECT count(*) FROM vane.screener_daily) AS live_rows,
(SELECT string_agg(symbol, ',' ORDER BY beta_252 DESC, symbol) FROM vane_probe WHERE beta_252 IS NOT NULL) AS test_order;
COMMIT;
