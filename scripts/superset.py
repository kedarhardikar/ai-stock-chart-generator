"""Run dalalbot's Superset (M8) in Docker.

    uv run python scripts/superset.py setup    # once: passwords into .env + build the image
    uv run python scripts/superset.py up       # start Superset (localhost:8088) + MCP (localhost:5008)
    uv run python scripts/superset.py status
    uv run python scripts/superset.py logs     # last lines of each container's log
    uv run python scripts/superset.py down     # stop (your charts are kept)

Needs Docker Desktop running. Everything else in dalalbot works without Superset; only the
Save button needs it.
"""

import argparse
import secrets
import subprocess
import sys

from dalalbot.config import ENV_FILE, PROJECT_ROOT, update_env_file
from dalalbot.superset import SupersetSettings, superset_status

COMPOSE = ["docker", "compose", "-f", str(PROJECT_ROOT / "superset" / "docker-compose.yml"), "--env-file", str(ENV_FILE)]


def compose(*args: str) -> int:
    return subprocess.run([*COMPOSE, *args]).returncode


def ensure_secrets() -> None:
    """Generate Superset's secret key and admin password into .env (only if missing)."""
    settings = SupersetSettings()
    new = {}
    if not settings.superset_secret_key:
        new["SUPERSET_SECRET_KEY"] = secrets.token_urlsafe(42)
    if not settings.superset_admin_password:
        new["SUPERSET_ADMIN_PASSWORD"] = secrets.token_urlsafe(16)
    if new:
        update_env_file(new)
        print(f"Generated and saved to .env: {', '.join(new)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["setup", "up", "down", "status", "logs"])
    command = parser.parse_args().command

    if command in ("setup", "up"):
        ensure_secrets()
    if command == "setup":
        sys.exit(compose("build"))
    if command == "up":
        code = compose("up", "-d", "--build")
        if code == 0:
            print("Starting... Superset: http://localhost:8088 (login: admin, password: SUPERSET_ADMIN_PASSWORD in .env)")
            print("Check with: uv run python scripts/superset.py status")
        sys.exit(code)
    if command == "down":
        sys.exit(compose("down"))
    if command == "logs":
        sys.exit(compose("logs", "--tail", "40"))
    if command == "status":
        compose("ps")
        print(superset_status())


if __name__ == "__main__":
    main()
