"""Database connections. Every part of dalalbot connects to Postgres through here.

Three logins, three levels of power:

    connect("admin")   superuser, used only by setup scripts
    connect("app")     read + write on dalalbot's databases (ingestion, chat history)
    connect("reader")  read-only on `market`; the SQL the AI writes runs as this user

Example:
    with connect("reader") as conn:
        rows = conn.execute("SELECT symbol FROM raw.symbols LIMIT 5").fetchall()
"""

from typing import Literal

import psycopg

from dalalbot.config import DbSettings, has_value

Login = Literal["admin", "app", "reader"]


def conninfo(login: Login, dbname: str | None = None, settings: DbSettings | None = None) -> str:
    """Build a connection string for the given login. `dbname` defaults to the market DB."""
    s = settings or DbSettings()
    user, password = {
        "admin": (s.pg_admin_user, s.pg_admin_password),
        "app": (s.pg_app_user, s.pg_app_password),
        "reader": (s.pg_reader_user, s.pg_reader_password),
    }[login]
    if not has_value(password):
        hint = "scripts/db.py init" if login == "admin" else "scripts/init_db.py"
        raise RuntimeError(f"No password for the '{login}' login in .env - run: uv run python {hint}")
    return psycopg.conninfo.make_conninfo(
        host=s.pg_host,
        port=s.pg_port,
        user=user,
        password=password.get_secret_value(),
        dbname=dbname or s.pg_market_db,
        connect_timeout=5,
    )


def connect(
    login: Login, dbname: str | None = None, settings: DbSettings | None = None, autocommit: bool = False
) -> psycopg.Connection:
    """Open a connection. Use it in a `with` block so it is always closed."""
    return psycopg.connect(conninfo(login, dbname, settings), autocommit=autocommit)
