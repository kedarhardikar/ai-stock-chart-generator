"""Unit tests for dalalbot.db and the .env updater - offline, no database needed."""

import pytest

from dalalbot.config import DbSettings, update_env_file
from dalalbot.db import conninfo


def make_db_settings(**values) -> DbSettings:
    return DbSettings(_env_file=None, **values)


def test_conninfo_uses_the_right_login_and_market_db_by_default():
    s = make_db_settings(pg_reader_password="pw-reader")
    info = conninfo("reader", settings=s)
    assert "user=dalalbot_reader" in info
    assert "dbname=market" in info
    assert "port=5433" in info


def test_conninfo_can_target_another_database():
    s = make_db_settings(pg_app_password="pw-app")
    assert "dbname=agent" in conninfo("app", dbname="agent", settings=s)


def test_missing_password_tells_you_which_script_to_run():
    s = make_db_settings()
    with pytest.raises(RuntimeError, match="init_db.py"):
        conninfo("reader", settings=s)
    with pytest.raises(RuntimeError, match="db.py init"):
        conninfo("admin", settings=s)


def test_update_env_file_replaces_appends_and_keeps_comments(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# my comment\nPG_PORT=5432\nOTHER=keep\n", encoding="utf-8")

    update_env_file({"PG_PORT": "5433", "NEW_KEY": "abc"}, env_file=env)

    assert env.read_text(encoding="utf-8").splitlines() == [
        "# my comment",
        "PG_PORT=5433",  # replaced in place
        "OTHER=keep",  # untouched
        "NEW_KEY=abc",  # appended
    ]


def test_update_env_file_ignores_commented_out_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text("#PG_PORT=1\n", encoding="utf-8")
    update_env_file({"PG_PORT": "5433"}, env_file=env)
    assert env.read_text(encoding="utf-8").splitlines() == ["#PG_PORT=1", "PG_PORT=5433"]
