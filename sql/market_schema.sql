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

-- ---------------------------------------------------------------- descriptions
-- These comments are the ONE place where tables and columns are described. scripts/gen_data_scope.py
-- reads them from the database and writes src/dalalbot/agents/data_scope.py, which tells the AI
-- agents exactly what data exists. Change a table? Update its comments, then run init_db.py.
COMMENT ON TABLE raw.symbols IS 'every NSE stock and index we know about (the NSE equity list + 4 indices)';
COMMENT ON COLUMN raw.symbols.symbol IS 'NSE symbol, e.g. RELIANCE; indices: NIFTY50, NIFTYBANK, NIFTYIT, SENSEX';
COMMENT ON COLUMN raw.symbols.yahoo_symbol IS 'Yahoo Finance ticker, e.g. RELIANCE.NS, ^NSEI';
COMMENT ON COLUMN raw.symbols.company_name IS 'official company name';
COMMENT ON COLUMN raw.symbols.series IS 'NSE series; EQ = normal equity';
COMMENT ON COLUMN raw.symbols.isin IS 'ISIN code';
COMMENT ON COLUMN raw.symbols.listing_date IS 'date first listed on NSE';
COMMENT ON COLUMN raw.symbols.is_index IS 'true for the indices';
COMMENT ON COLUMN raw.symbols.updated_at IS 'when this row was last refreshed';

COMMENT ON TABLE raw.daily_prices IS 'end-of-day prices, one row per stored symbol per trading day (only stocks loaded so far)';
COMMENT ON COLUMN raw.daily_prices.symbol IS 'NSE symbol (joins raw.symbols.symbol)';
COMMENT ON COLUMN raw.daily_prices.trade_date IS 'trading day';
COMMENT ON COLUMN raw.daily_prices.open IS 'opening price (split-adjusted)';
COMMENT ON COLUMN raw.daily_prices.high IS 'day high (split-adjusted)';
COMMENT ON COLUMN raw.daily_prices.low IS 'day low (split-adjusted)';
COMMENT ON COLUMN raw.daily_prices.close IS 'closing price as traded (split-adjusted): use for price levels and technical indicators';
COMMENT ON COLUMN raw.daily_prices.adj_close IS 'close adjusted for splits AND dividends: use for returns and comparisons over time';
COMMENT ON COLUMN raw.daily_prices.volume IS 'shares traded (0 or NULL for indices)';
COMMENT ON COLUMN raw.daily_prices.source IS 'where the row came from (yfinance)';
COMMENT ON COLUMN raw.daily_prices.fetched_at IS 'when the row was downloaded';

COMMENT ON TABLE raw.fetch_log IS 'when each stored symbol was last checked for new prices';
COMMENT ON COLUMN raw.fetch_log.symbol IS 'NSE symbol';
COMMENT ON COLUMN raw.fetch_log.last_checked_at IS 'time of the last check';
COMMENT ON COLUMN raw.fetch_log.last_status IS 'full / new_days / readjusted / up_to_date';
COMMENT ON COLUMN raw.fetch_log.rows_total IS 'number of price rows stored for the symbol';

COMMENT ON VIEW analytics.daily_prices IS 'raw.daily_prices joined with the company name: the easiest table to query';
COMMENT ON COLUMN analytics.daily_prices.symbol IS 'NSE symbol';
COMMENT ON COLUMN analytics.daily_prices.company_name IS 'company name';
COMMENT ON COLUMN analytics.daily_prices.is_index IS 'true for indices';
COMMENT ON COLUMN analytics.daily_prices.trade_date IS 'trading day';
COMMENT ON COLUMN analytics.daily_prices.open IS 'opening price (split-adjusted)';
COMMENT ON COLUMN analytics.daily_prices.high IS 'day high (split-adjusted)';
COMMENT ON COLUMN analytics.daily_prices.low IS 'day low (split-adjusted)';
COMMENT ON COLUMN analytics.daily_prices.close IS 'closing price as traded (split-adjusted): use for price levels and technical indicators';
COMMENT ON COLUMN analytics.daily_prices.adj_close IS 'close adjusted for splits AND dividends: use for returns and comparisons over time';
COMMENT ON COLUMN analytics.daily_prices.volume IS 'shares traded (0 or NULL for indices)';
