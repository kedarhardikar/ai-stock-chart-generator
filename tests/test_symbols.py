"""Unit tests for the symbol master: parsing NSE files and matching what users type."""

from datetime import date

from dalalbot.data.symbols import Symbol, find_symbols, parse_equity_list, parse_index_members

# Same shape as NSE's real file, including the stray spaces in the header.
EQUITY_CSV = """SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE
TCS,Tata Consultancy Services Limited,EQ,25-AUG-2004,1,1,INE467B01029,1
INFY,Infosys Limited,EQ,08-FEB-1995,5,1,INE009A01021,5
"""

NIFTY_CSV = """Company Name,Industry,Symbol,Series,ISIN Code
Infosys Ltd.,Information Technology,INFY,EQ,INE009A01021
Tata Consultancy Services Ltd.,Information Technology,TCS,EQ,INE467B01029
"""

SYMBOLS = [
    Symbol("TCS", "TCS.NS", "Tata Consultancy Services Limited", "EQ"),
    Symbol("INFY", "INFY.NS", "Infosys Limited", "EQ"),
    Symbol("RELIANCE", "RELIANCE.NS", "Reliance Industries Limited", "EQ"),
    Symbol("RPOWER", "RPOWER.NS", "Reliance Power Limited", "EQ"),
    Symbol("TATASTEEL", "TATASTEEL.NS", "Tata Steel Limited", "EQ"),
    Symbol("TATACOFFEE", "TATACOFFEE.NS", "Tata Coffee Limited", "BE"),  # not normal equity
    Symbol("HDFCBANK", "HDFCBANK.NS", "HDFC Bank Limited", "EQ"),
    Symbol("NIFTY50", "^NSEI", "NIFTY 50 Index", is_index=True),
]


def test_parse_equity_list():
    rows = parse_equity_list(EQUITY_CSV)
    assert rows[0] == Symbol(
        "TCS", "TCS.NS", "Tata Consultancy Services Limited", "EQ", "INE467B01029", date(2004, 8, 25)
    )
    assert [r.symbol for r in rows] == ["TCS", "INFY"]


def test_parse_index_members():
    assert parse_index_members(NIFTY_CSV) == ["INFY", "TCS"]


def test_exact_symbol_any_case_or_yahoo_form():
    for typed in ["TCS", "tcs", " tcs ", "TCS.NS"]:
        assert [s.symbol for s in find_symbols(typed, SYMBOLS)] == ["TCS"]


def test_index_by_symbol_or_yahoo_ticker():
    assert find_symbols("^NSEI", SYMBOLS)[0].symbol == "NIFTY50"


def test_company_name_words():
    assert find_symbols("infosys", SYMBOLS)[0].symbol == "INFY"
    assert find_symbols("HDFC bank", SYMBOLS)[0].symbol == "HDFCBANK"
    assert find_symbols("Infosys Ltd", SYMBOLS)[0].symbol == "INFY"  # "Ltd" is ignored


def test_exact_symbol_beats_name_matches():
    # "reliance" is also the NSE symbol RELIANCE, which is what people almost always mean,
    # so Reliance Power is NOT offered.
    assert [s.symbol for s in find_symbols("reliance", SYMBOLS)] == ["RELIANCE"]


def test_ambiguous_name_returns_all_candidates_normal_equity_first():
    found = [s.symbol for s in find_symbols("tata", SYMBOLS)]
    assert found == ["TATASTEEL", "TCS", "TATACOFFEE"]  # EQ first (shorter name first), non-EQ last


def test_typo_still_found():
    assert find_symbols("infosis", SYMBOLS)[0].symbol == "INFY"


def test_no_match_and_empty_input():
    assert find_symbols("zzzz nothing", SYMBOLS) == []
    assert find_symbols("   ", SYMBOLS) == []
