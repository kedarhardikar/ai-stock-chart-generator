"""One-time (and safe-to-repeat) setup of dalalbot's databases, logins and tables.

Run it with:   uv run python scripts/init_db.py

What it does, in order:
  1. Makes sure the app and reader logins have passwords (generates them into .env if missing).
  2. Creates/updates the two logins and the `market` and `agent` databases.
  3. Creates the tables in `market` (sql/market_schema.sql) as the app login.
  4. Applies the read-only permissions (sql/market_grants.sql).

Every step checks "does it exist already?", so running it twice changes nothing.
"""

import secrets

from psycopg import sql

from dalalbot.config import PROJECT_ROOT, DbSettings, has_value, update_env_file
from dalalbot.db import connect

SQL_DIR = PROJECT_ROOT / "sql"

# Limits for the read-only login, so a bad AI-written query can't hang or hurt anything.
READER_STATEMENT_TIMEOUT = "10s"


def ensure_passwords(settings: DbSettings) -> DbSettings:
    """Generate passwords for the app/reader logins if .env doesn't have them yet."""
    new_values = {}
    if not has_value(settings.pg_app_password):
        new_values["PG_APP_PASSWORD"] = secrets.token_urlsafe(24)
    if not has_value(settings.pg_reader_password):
        new_values["PG_READER_PASSWORD"] = secrets.token_urlsafe(24)
    if new_values:
        update_env_file(new_values)
        print(f"Generated and saved to .env: {', '.join(new_values)}")
    return DbSettings()  # re-read .env so the new passwords are picked up


def create_login(cur, name: str, password: str) -> None:
    """Create the login, or update its password if it already exists."""
    exists = cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    verb = "ALTER" if exists else "CREATE"
    cur.execute(
        sql.SQL(verb + " ROLE {} WITH LOGIN PASSWORD {}").format(sql.Identifier(name), sql.Literal(password))
    )
    print(f"  login {name}: {'updated' if exists else 'created'}")


def create_database(cur, name: str, owner: str) -> None:
    exists = cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
    if exists:
        print(f"  database {name}: already exists")
        return
    cur.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(name), sql.Identifier(owner)))
    print(f"  database {name}: created (owner {owner})")


def setup_cluster(s: DbSettings) -> None:
    """Logins + databases. Needs autocommit: CREATE DATABASE can't run inside a transaction."""
    reader = sql.Identifier(s.pg_reader_user)
    with connect("admin", dbname="postgres", settings=s, autocommit=True) as conn, conn.cursor() as cur:
        create_login(cur, s.pg_app_user, s.pg_app_password.get_secret_value())
        create_login(cur, s.pg_reader_user, s.pg_reader_password.get_secret_value())

        # The reader is read-only even if a query tries to write, and every query is time-limited.
        cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(reader))
        cur.execute(
            sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                reader, sql.Literal(READER_STATEMENT_TIMEOUT)
            )
        )

        create_database(cur, s.pg_market_db, s.pg_app_user)
        create_database(cur, s.pg_agent_db, s.pg_app_user)

        # Only the logins we choose may connect to each database.
        for db in (s.pg_market_db, s.pg_agent_db):
            cur.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(db)))
        # The app owns both databases, so it can always connect; the reader only gets `market`.
        cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(s.pg_market_db), reader))


def setup_market_tables(s: DbSettings) -> None:
    """Tables/views as the app login (so the app owns them), then permissions as admin."""
    with connect("app", dbname=s.pg_market_db, settings=s) as conn:
        conn.execute((SQL_DIR / "market_schema.sql").read_text(encoding="utf-8"))
    print("  market tables: up to date")

    grants = sql.SQL((SQL_DIR / "market_grants.sql").read_text(encoding="utf-8")).format(
        app=sql.Identifier(s.pg_app_user), reader=sql.Identifier(s.pg_reader_user)
    )
    with connect("admin", dbname=s.pg_market_db, settings=s) as conn:
        conn.execute(grants)
    print("  market permissions: applied")


def setup_databases() -> None:
    s = ensure_passwords(DbSettings())
    print(f"Setting up databases on {s.pg_host}:{s.pg_port}")
    setup_cluster(s)
    setup_market_tables(s)
    # The agents' description of the data comes from the tables' COMMENTs: keep it in step.
    from dalalbot.schema_doc import DATA_SCOPE_FILE, write_data_scope

    write_data_scope()
    print(f"  data scope for the agents: {DATA_SCOPE_FILE.name} regenerated")
    print("Done.")
