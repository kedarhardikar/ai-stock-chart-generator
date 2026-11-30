"""The symbol master: every NSE stock we know about, so "Reliance" can become RELIANCE.NS.

Source: NSE's official, free equity list (a CSV of ~2,600 listed securities).

    download(NSE_EQUITY_LIST_URL) -> parse_equity_list() -> upsert_symbols()   loading
    resolve_symbol(conn, "infosys")                                             lookup
"""

import csv
import difflib
import io
from dataclasses import dataclass
from datetime import date, datetime

import httpx
import psycopg

NSE_EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_NIFTY50_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"
# NSE rejects requests that don't look like they come from a browser.
NSE_HEADERS = {"User-Agent": "Mozilla/5.0"}


@dataclass(frozen=True)
class Symbol:
    symbol: str  # NSE symbol, e.g. "RELIANCE"
    yahoo_symbol: str  # what yfinance wants, e.g. "RELIANCE.NS"
    company_name: str
    series: str | None = None  # "EQ" = normal equity
    isin: str | None = None
    listing_date: date | None = None
    is_index: bool = False


# Indices aren't in NSE's equity list, so we add the useful ones by hand.
INDICES = [
    Symbol("NIFTY50", "^NSEI", "NIFTY 50 Index", is_index=True),
    Symbol("NIFTYBANK", "^NSEBANK", "NIFTY Bank Index", is_index=True),
    Symbol("NIFTYIT", "^CNXIT", "NIFTY IT Index", is_index=True),
    Symbol("SENSEX", "^BSESN", "BSE SENSEX Index", is_index=True),
]


# ---------------------------------------------------------------- downloading + parsing


def download(url: str) -> str:
    resp = httpx.get(url, headers=NSE_HEADERS, timeout=30, follow_redirects=True)
    resp.raise_for_status()
    return resp.text


def _clean_row(row: dict) -> dict:
    # NSE's header has stray spaces (" SERIES"), so normalise keys and values.
    return {(k or "").strip().upper(): (v or "").strip() for k, v in row.items()}


def parse_equity_list(csv_text: str) -> list[Symbol]:
    """Parse NSE's EQUITY_L.csv into Symbol objects."""
    symbols = []
    for raw in csv.DictReader(io.StringIO(csv_text)):
        row = _clean_row(raw)
        sym = row.get("SYMBOL")
        if not sym:
            continue
        listing = row.get("DATE OF LISTING")
        symbols.append(
            Symbol(
                symbol=sym,
                yahoo_symbol=f"{sym}.NS",
                company_name=row.get("NAME OF COMPANY") or sym,
                series=row.get("SERIES") or None,
                isin=row.get("ISIN NUMBER") or None,
                listing_date=datetime.strptime(listing, "%d-%b-%Y").date() if listing else None,
            )
        )
    return symbols


def parse_index_members(csv_text: str) -> list[str]:
    """Parse an NSE index constituents CSV (e.g. NIFTY 50) into a list of symbols."""
    return [row["SYMBOL"] for row in map(_clean_row, csv.DictReader(io.StringIO(csv_text))) if row.get("SYMBOL")]


# ---------------------------------------------------------------- database


def upsert_symbols(conn: psycopg.Connection, symbols: list[Symbol]) -> int:
    """Insert new symbols and refresh existing ones. Returns how many were written."""
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO raw.symbols (symbol, yahoo_symbol, company_name, series, isin, listing_date, is_index)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (symbol) DO UPDATE SET
                yahoo_symbol = EXCLUDED.yahoo_symbol,
                company_name = EXCLUDED.company_name,
                series       = EXCLUDED.series,
                isin         = EXCLUDED.isin,
                listing_date = EXCLUDED.listing_date,
                is_index     = EXCLUDED.is_index,
                updated_at   = now()
            """,
            [(s.symbol, s.yahoo_symbol, s.company_name, s.series, s.isin, s.listing_date, s.is_index) for s in symbols],
        )
    return len(symbols)


def load_all_symbols(conn: psycopg.Connection) -> list[Symbol]:
    rows = conn.execute(
        "SELECT symbol, yahoo_symbol, company_name, series, isin, listing_date, is_index FROM raw.symbols"
    ).fetchall()
    return [Symbol(*r) for r in rows]


# ---------------------------------------------------------------- lookup ("Reliance" -> RELIANCE)

_NOISE_WORDS = {"ltd", "ltd.", "limited", "the", "india", "co", "company", "share", "shares", "stock"}


def _normalise(text: str) -> str:
    words = [w for w in text.lower().replace("&", " and ").split() if w not in _NOISE_WORDS]
    return " ".join(words)


def find_symbols(query: str, symbols: list[Symbol], limit: int = 5) -> list[Symbol]:
    """Best matches for what a user typed, best first. Pure function (no database), easy to test.

    1. exact symbol ("TCS", "tcs", "TCS.NS")         -> just that one
    2. company name contains the words ("infosys")   -> EQ series first, shorter names first
    3. close spelling ("infosis", "relaince")        -> fuzzy match
    """
    q = query.strip()
    if not q:
        return []

    upper = q.upper()
    for s in symbols:
        if upper in (s.symbol, s.yahoo_symbol.upper()):
            return [s]

    nq = _normalise(q)
    if nq:
        contains = [s for s in symbols if nq in _normalise(s.company_name)]
        if contains:
            contains.sort(key=lambda s: (s.series != "EQ" and not s.is_index, len(s.company_name)))
            return contains[:limit]

    by_name = {_normalise(s.company_name): s for s in symbols}
    by_symbol = {s.symbol.lower(): s for s in symbols}
    close = difflib.get_close_matches(nq or q.lower(), list(by_name) + list(by_symbol), n=limit, cutoff=0.75)
    found: list[Symbol] = []
    for key in close:
        s = by_name.get(key) or by_symbol[key]
        if s not in found:
            found.append(s)
    return found


def resolve_symbol(conn: psycopg.Connection, query: str, limit: int = 5) -> list[Symbol]:
    """Look up what a user typed against the symbol master in the database."""
    return find_symbols(query, load_all_symbols(conn), limit)
