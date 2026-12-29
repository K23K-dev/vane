BEGIN;

-- Each publication covers both asset classes. Retain the original feed row
-- separately so advanced fields can be refreshed without changing the close.
ALTER TABLE vane.screener_daily
    ADD COLUMN IF NOT EXISTS listing jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS history_patch jsonb,
    ADD COLUMN IF NOT EXISTS details_patch jsonb;

CREATE TABLE IF NOT EXISTS vane.screener_sessions (
    as_of date NOT NULL,
    asset text NOT NULL CHECK (asset IN ('stock', 'etf')),
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata) = 'object'),
    unpriced jsonb NOT NULL CHECK (jsonb_typeof(unpriced) = 'array'),
    published_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (as_of, asset)
);

-- Preserve directory membership without inventing a price for any security.
CREATE OR REPLACE VIEW vane.screener_listings AS
    SELECT as_of, asset, symbol, name, exchange, price FROM vane.screener_daily
    UNION ALL
    SELECT as_of, asset, item->>'symbol', item->>'name', item->>'exchange', NULL::numeric
    FROM vane.screener_sessions CROSS JOIN LATERAL jsonb_array_elements(unpriced) AS item;

COMMIT;
