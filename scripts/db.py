"""Manage dalalbot's own private PostgreSQL server.

It uses the PostgreSQL programs already installed on this machine, but keeps a
separate data folder, port (5433) and password, so it never touches any other
Postgres server you have.

    uv run python scripts/db.py init     # one time: create the server + set a password, then start it
    uv run python scripts/db.py start    # start it (needed again after a reboot)
    uv run python scripts/db.py stop
    uv run python scripts/db.py status

No admin rights needed. It runs as you, not as a Windows service.
"""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from dalalbot.config import DbSettings, update_env_file


def run(settings: DbSettings, program: str, *args: str, quiet: bool = False) -> int:
    exe = settings.pg_bin_dir / f"{program}.exe"
    if not exe.exists():
        sys.exit(f"Cannot find {exe}. Set PG_BIN_DIR in .env to your PostgreSQL 'bin' folder.")
    # quiet=True: the background server must not hold on to our output, or a script
    # that pipes this command's output would wait for the server to exit.
    out = subprocess.DEVNULL if quiet else None
    return subprocess.run([str(exe), *args], stdin=subprocess.DEVNULL, stdout=out, stderr=out).returncode


def log_file(settings: DbSettings) -> Path:
    # Kept next to (not inside) the data folder.
    return settings.pg_data_dir.parent / "postgres.log"


def is_initialized(settings: DbSettings) -> bool:
    return (settings.pg_data_dir / "PG_VERSION").exists()


def port_in_use(settings: DbSettings) -> bool:
    """Is something already answering on our host:port?"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex((settings.pg_host, settings.pg_port)) == 0


SOMETHING_ON_PORT = """\
Something is already running on {host}:{port}, but there is no server folder at
  {data}
Most likely the server exists in a different folder (an older dalalbot version kept it under
AppData, which some apps redirect). Nothing was changed. Check with:  scripts/db.py status
or stop whatever runs on port {port} first."""


# ---------------------------------------------------------------- commands


def cmd_init(settings: DbSettings) -> int:
    if is_initialized(settings):
        print(f"Already initialized at {settings.pg_data_dir} - nothing to do.")
        return cmd_start(settings)

    if port_in_use(settings):
        print(SOMETHING_ON_PORT.format(host=settings.pg_host, port=settings.pg_port, data=settings.pg_data_dir))
        return 1

    password = secrets.token_urlsafe(24)
    settings.pg_data_dir.parent.mkdir(parents=True, exist_ok=True)

    # initdb reads the password from a file; write it to a temp file and delete it right after.
    fd, pwfile = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(password)
        code = run(
            settings, "initdb",
            "-D", str(settings.pg_data_dir),
            "-U", settings.pg_admin_user,
            f"--pwfile={pwfile}",
            "--auth=scram-sha-256",  # password required for every login
            "--encoding=UTF8",
            "--locale=C",
        )
    finally:
        os.remove(pwfile)
    if code != 0:
        print("initdb failed - see the messages above.")
        return code

    # Our own port, and only accept connections from this computer.
    with open(settings.pg_data_dir / "postgresql.conf", "a", encoding="utf-8") as f:
        f.write(f"\n# --- dalalbot ---\nport = {settings.pg_port}\nlisten_addresses = 'localhost'\n")

    update_env_file({
        "PG_PORT": str(settings.pg_port),
        "PG_ADMIN_USER": settings.pg_admin_user,
        "PG_ADMIN_PASSWORD": password,
    })
    print(f"\nServer created at {settings.pg_data_dir}")
    print("Password generated and saved to .env (PG_ADMIN_PASSWORD).")
    return cmd_start(settings)


def cmd_start(settings: DbSettings) -> int:
    if not is_initialized(settings):
        sys.exit("No server yet - run:  uv run python scripts/db.py init")
    if run(settings, "pg_ctl", "-D", str(settings.pg_data_dir), "status", quiet=True) == 0:
        print(f"Already running on {settings.pg_host}:{settings.pg_port}")
        return 0
    code = run(
        settings, "pg_ctl", "-D", str(settings.pg_data_dir), "-l", str(log_file(settings)), "-w", "start",
        quiet=True,
    )
    if code == 0:
        print(f"Running on {settings.pg_host}:{settings.pg_port}  (log: {log_file(settings)})")
    else:
        print(f"Start failed - see the log: {log_file(settings)}")
    return code


def cmd_stop(settings: DbSettings) -> int:
    return run(settings, "pg_ctl", "-D", str(settings.pg_data_dir), "-m", "fast", "stop")


def cmd_status(settings: DbSettings) -> int:
    if not is_initialized(settings):
        print("No server yet - run:  uv run python scripts/db.py init")
        return 1
    return run(settings, "pg_ctl", "-D", str(settings.pg_data_dir), "status")


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage dalalbot's private PostgreSQL server")
    parser.add_argument("command", choices=["init", "start", "stop", "status"])
    args = parser.parse_args()
    settings = DbSettings()
    commands = {"init": cmd_init, "start": cmd_start, "stop": cmd_stop, "status": cmd_status}
    return commands[args.command](settings)


if __name__ == "__main__":
    sys.exit(main())
