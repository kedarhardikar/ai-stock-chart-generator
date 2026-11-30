# 10. `analyze.py`: say what was actually adjusted

**Milestone:** M3 follow-up   **Date:** 2026-11-27   **Status:** Done

## Goal
`analyze.py` ended every report with the same fixed line, "Prices are adjusted for splits, bonuses
and dividends", even for an index where nothing is adjusted. Now the footer says, per stock, what
really happened in the period analysed.

## What was built
- `src/dalalbot/analytics/prices.py`: `dividend_dates(adj_close, close)` finds ex-dividend days from
  the prices we already store.
- `scripts/analyze.py`: `adjustment_note()` prints one footer line per stock.
- `tests/test_dividends.py`: 4 unit tests.
- Also fixed: asking for `NIFTY50` as a stock crashed, because it is also the benchmark and ended up
  in the price table twice.

## How to run / verify
```bash
uv run python scripts/analyze.py TCS infosys NIFTY50
```
```
Adjustments in this period (prices are corrected so they don't distort returns):
  TCS: 12 dividends (latest ex-date 14 Oct 2026); any splits/bonuses are already built into Yahoo's prices
  INFY: 6 dividends (latest ex-date 03 Nov 2026); any splits/bonuses are already built into Yahoo's prices
  NIFTY50: index, nothing to adjust
```
`uv run pytest` gives 130 unit tests passing.

## Key concepts
- Yahoo gives two prices per day. `close` is **already corrected for splits and bonuses**;
  `adj_close` is corrected for those **and dividends**.
- So `adj_close / close` is a flat line that **steps up on each ex-dividend day** (by roughly the
  dividend as a % of price). Counting the steps counts the dividends.
- Splits and bonuses leave no step, because both columns already include them, so they can't be
  counted from our data. The footer says so honestly.

## Decisions and why
| Decision | Why | Alternatives considered |
|---|---|---|
| Count dividends from stored prices | No new download, no new MCP tool, works offline | Ask Yahoo for its list of corporate actions (more code, a network call each time) |
| Don't list splits/bonuses | Not visible in our data; better to say so than guess | Fetch them from Yahoo (possible later) |
| Ignore steps under 0.01% | Float rounding noise | No threshold (false dividends) |

Checked on real data: RELIANCE 5 dividends in 5 years (one each August), INFY 2 a year, TCS about 4 a year, NIFTY 50 none.

## Next
Back to M6 (FastAPI backend).
