"""Fill the market database with a starter set.

    uv run python scripts/seed.py               # symbol master + NIFTY 50 stocks + 4 indices (~2-4 min)
    uv run python scripts/seed.py --symbols-only

1. Downloads NSE's official equity list (~2,600 securities) into raw.symbols, plus the indices.
2. Downloads the NIFTY 50 member list and loads full price history for those 50 stocks and the
   indices, so demos and tests are instant. Everything else loads on demand in chat.

Safe to run again: symbols are refreshed, and prices only top up the missing days.
"""

import argparse
import asyncio


from dalalbot.data.ingest import ensure_data
from dalalbot.data.symbols import (
    INDICES,
    NSE_EQUITY_LIST_URL,
    NSE_NIFTY50_URL,
    download,
    parse_equity_list,
    parse_index_members,
    upsert_symbols,
)
from dalalbot.db import connect
from dalalbot.mcp_clients import market_session

PAUSE_BETWEEN_STOCKS = 0.5  # seconds - be gentle with Yahoo


def seed_symbols() -> None:
    print("Downloading NSE equity list ...")
    equities = parse_equity_list(download(NSE_EQUITY_LIST_URL))
    with connect("app") as conn:
        upsert_symbols(conn, equities + INDICES)
    print(f"  raw.symbols: {len(equities)} equities + {len(INDICES)} indices")


async def seed_prices() -> None:
    members = parse_index_members(download(NSE_NIFTY50_URL))
    targets = [i.symbol for i in INDICES] + members
    print(f"Loading prices for {len(targets)} symbols (4 indices + NIFTY 50) ...")
    failed = []
    async with market_session() as session:
        for n, sym in enumerate(targets, 1):
            try:
                result = await ensure_data(sym, session=session)
                print(f"  [{n:2}/{len(targets)}] {result.summary()}")
            except Exception as e:  # keep going; report at the end
                failed.append(sym)
                print(f"  [{n:2}/{len(targets)}] {sym}: FAILED - {e}")
            await asyncio.sleep(PAUSE_BETWEEN_STOCKS)
    if failed:
        print(f"\n{len(failed)} failed (run again later to retry): {', '.join(failed)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the market database")
    parser.add_argument("--symbols-only", action="store_true", help="only load the symbol master")
    args = parser.parse_args()
    seed_symbols()
    if not args.symbols_only:
        asyncio.run(seed_prices())
    print("Done.")


if __name__ == "__main__":
    main()
