"""`uv run python -m dalalbot.api [--port 8000]` starts the API server (no auto-reload: see main.py)."""

import argparse

import uvicorn

parser = argparse.ArgumentParser(description="Start the dalalbot API")
parser.add_argument("--host", default="127.0.0.1", help="127.0.0.1 = only this computer can connect")
parser.add_argument("--port", type=int, default=8000)
args = parser.parse_args()
uvicorn.run("dalalbot.api.main:app", host=args.host, port=args.port)
