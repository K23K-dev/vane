BEGIN;
CREATE SCHEMA IF NOT EXISTS vane;
CREATE TABLE IF NOT EXISTS vane.screener_daily (
    as_of date NOT NULL,
    asset text NOT NULL CHECK (asset IN ('stock', 'etf')),
    symbol text NOT NULL CHECK (length(btrim(symbol)) > 0),
    name text NOT NULL,
    exchange text NOT NULL,
    sector text,
    price numeric NOT NULL CHECK (price > 0 AND price < 'Infinity'::numeric),
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metrics) = 'object'),
    history_checked_at timestamptz,
    details_checked_at timestamptz,
    beta_63 double precision GENERATED ALWAYS AS ((metrics->>'S027.63')::double precision) STORED,
    beta_126 double precision GENERATED ALWAYS AS ((metrics->>'S027.126')::double precision) STORED,
    beta_252 double precision GENERATED ALWAYS AS ((metrics->>'S027')::double precision) STORED,
    rsi_14 double precision GENERATED ALWAYS AS ((metrics->>'S096')::double precision) STORED,
    market_cap numeric GENERATED ALWAYS AS ((metrics->>'S162')::numeric) STORED,
    fund_assets numeric GENERATED ALWAYS AS ((metrics->>'E107')::numeric) STORED,
    PRIMARY KEY (as_of, asset, symbol)
);
CREATE INDEX IF NOT EXISTS screener_beta_252 ON vane.screener_daily (as_of, asset, beta_252 DESC, symbol) WHERE beta_252 IS NOT NULL;
CREATE INDEX IF NOT EXISTS screener_market_cap ON vane.screener_daily (as_of, market_cap DESC, symbol) WHERE asset = 'stock' AND market_cap IS NOT NULL;
CREATE INDEX IF NOT EXISTS screener_fund_assets ON vane.screener_daily (as_of, fund_assets DESC, symbol) WHERE asset = 'etf' AND fund_assets IS NOT NULL;
COMMIT;
