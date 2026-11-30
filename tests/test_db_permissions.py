"""Integration tests: proves the logins can do exactly what they should, on the real server.

Needs the server running and set up:
    uv run python scripts/db.py start
    uv run python scripts/init_db.py
Run:
    uv run pytest -m integration
"""

import psycopg
import pytest
from psycopg import errors

from dalalbot.db import connect
from dalalbot.db_setup import setup_databases

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def server_must_be_up():
    try:
        with connect("reader") as conn:
            conn.execute("SELECT 1")
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database not ready ({e}). Run scripts/db.py start and scripts/init_db.py")


# ---------------------------------------------------------------- the app login (read + write)


def test_app_can_write_prices():
    with connect("app") as conn:
        conn.execute(
            "INSERT INTO raw.symbols (symbol, yahoo_symbol, company_name) VALUES ('ZZTEST', 'ZZTEST.NS', 'Test Co')"
        )
        conn.execute(
            "INSERT INTO raw.daily_prices (symbol, trade_date, close, adj_close) VALUES ('ZZTEST', '2026-01-02', 10, 10)"
        )
        row = conn.execute("SELECT company_name, close FROM analytics.daily_prices WHERE symbol = 'ZZTEST'").fetchone()
        assert row == ("Test Co", 10.0)
        conn.rollback()  # leave no test data behind


def test_duplicate_day_is_rejected():
    with connect("app") as conn:
        conn.execute("INSERT INTO raw.symbols (symbol, yahoo_symbol, company_name) VALUES ('ZZTEST', 'ZZTEST.NS', 'T')")
        insert = "INSERT INTO raw.daily_prices (symbol, trade_date, close, adj_close) VALUES ('ZZTEST', '2026-01-02', 10, 10)"
        conn.execute(insert)
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert)
        conn.rollback()


def test_price_for_unknown_symbol_is_rejected():
    with connect("app") as conn, pytest.raises(errors.ForeignKeyViolation):
        conn.execute(
            "INSERT INTO raw.daily_prices (symbol, trade_date, close, adj_close) VALUES ('NOPE', '2026-01-02', 1, 1)"
        )


# ---------------------------------------------------------------- the reader login (read-only)


def test_reader_can_read():
    with connect("reader") as conn:
        conn.execute("SELECT count(*) FROM raw.symbols").fetchone()
        conn.execute("SELECT count(*) FROM analytics.daily_prices").fetchone()


def test_reader_cannot_write():
    with connect("reader") as conn, pytest.raises(errors.ReadOnlySqlTransaction):
        conn.execute("INSERT INTO raw.symbols (symbol, yahoo_symbol, company_name) VALUES ('X', 'X.NS', 'X')")


def test_reader_cannot_write_even_after_switching_off_read_only():
    # Second layer of protection: even if a query turns read-only mode off, it has no write permission.
    with connect("reader") as conn:
        conn.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("DELETE FROM raw.daily_prices")


def test_reader_cannot_create_or_drop_tables():
    with connect("reader") as conn:
        conn.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE scratch.hack (x int)")
    with connect("reader") as conn:
        conn.execute("SET TRANSACTION READ WRITE")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("DROP TABLE raw.daily_prices")


def test_reader_queries_have_a_time_limit():
    with connect("reader") as conn:
        assert conn.execute("SHOW statement_timeout").fetchone()[0] == "10s"


def test_reader_cannot_open_the_chat_history_database():
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        connect("reader", dbname="agent")


# ---------------------------------------------------------------- setup script


def test_setup_is_safe_to_run_again():
    setup_databases()  # must not raise or duplicate anything
