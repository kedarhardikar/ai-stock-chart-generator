"""Create dalalbot's databases, logins and tables. Safe to run again any time.

    uv run python scripts/init_db.py

The server must be running first:  uv run python scripts/db.py start
The steps themselves live in src/dalalbot/db_setup.py.
"""

from dalalbot.db_setup import setup_databases

if __name__ == "__main__":
    setup_databases()
