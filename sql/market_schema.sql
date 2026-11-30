-- Tables and views of the `market` database.
-- Runs as the app login, so the app owns everything it creates.
-- Safe to run again and again ("IF NOT EXISTS" / "OR REPLACE").

-- ---------------------------------------------------------------- schemas
CREATE SCHEMA IF NOT EXISTS raw;        -- data written by our ingestion code (M2)
CREATE SCHEMA IF NOT EXISTS analytics;  -- hand-written views that are nice to query
CREATE SCHEMA IF NOT EXISTS scratch;    -- views the AI proposes and you approve (M9)

-- ---------------------------------------------------------------- symbol master
-- Every stock/index we know about. Lets "Reliance" resolve to RELIANCE / RELIANCE.NS.
CREATE TABLE IF NOT EXISTS raw.symbols (
    symbol        text PRIMARY KEY,             -- NSE symbol, e.g. 'RELIANCE' (index: 'NIFTY50')
    yahoo_symbol  text NOT NULL UNIQUE,         -- what yfinance wants, e.g. 'RELIANCE.NS', '^NSEI'
    company_name  text NOT NULL,
    series        text,                         -- NSE series, 'EQ' = normal equity
    isin          text,
    listing_date  date,
    is_index      boolean NOT NULL DEFAULT false,
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- daily prices
-- One row per stock per trading day (end-of-day data).
CREATE TABLE IF NOT EXISTS raw.daily_prices (
    symbol      text NOT NULL REFERENCES raw.symbols (symbol),
    trade_date  date NOT NULL,
    open        double precision,
    high        double precision,
    low         double precision,
    close       double precision NOT NULL,      -- actual traded close
    adj_close   double precision NOT NULL,      -- adjusted for splits/bonuses/dividends: use for returns
    volume      bigint,
    source      text NOT NULL DEFAULT 'yfinance',
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, trade_date),           -- no duplicate days; also makes "one stock over time" fast
    CHECK (close > 0 AND adj_close > 0)
);

-- Speeds up "all stocks on one day" queries.
CREATE INDEX IF NOT EXISTS daily_prices_trade_date_idx ON raw.daily_prices (trade_date);

-- ---------------------------------------------------------------- fetch log
-- When did we last ask Yahoo about each symbol? Stops us re-fetching the same stock
-- every time it's mentioned in a chat.
CREATE TABLE IF NOT EXISTS raw.fetch_log (
    symbol           text PRIMARY KEY REFERENCES raw.symbols (symbol),
    last_checked_at  timestamptz NOT NULL,
    last_status      text NOT NULL,              -- full / new_days / readjusted / up_to_date
    rows_total       integer NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------- friendly view
-- Prices with the company name attached: what the AI and Superset will mostly read.
CREATE OR REPLACE VIEW analytics.daily_prices AS
SELECT
    p.symbol,
    s.company_name,
    s.is_index,
    p.trade_date,
    p.open, p.high, p.low, p.close, p.adj_close, p.volume
FROM raw.daily_prices AS p
JOIN raw.symbols AS s USING (symbol);
