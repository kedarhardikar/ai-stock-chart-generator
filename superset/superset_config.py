"""Superset settings for dalalbot (mounted into the containers; see docker-compose.yml).

Single user, on this computer only: both ports are published on 127.0.0.1, so nothing
outside this machine can reach Superset or its MCP server.
Secrets come from environment variables that docker compose fills in from dalalbot's .env.
"""

import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

# Superset's own records (users, charts, dashboards). SQLite is enough for one user and keeps
# this to one volume; the market data itself stays in dalalbot's Postgres.
SQLALCHEMY_DATABASE_URI = "sqlite:////app/superset_home/superset.db?check_same_thread=false"

# MCP server (superset mcp run). Without JWT auth it acts as this Superset user; that is the
# documented local-development setup, safe here only because port 5008 is bound to 127.0.0.1.
MCP_AUTH_ENABLED = False
MCP_DEV_USERNAME = "admin"

# Links the MCP tools return must open in YOUR browser, so they use the published address.
SUPERSET_WEBSERVER_ADDRESS = "http://localhost:8088"
WEBDRIVER_BASEURL = "http://superset:8088/"
WEBDRIVER_BASEURL_USER_FRIENDLY = "http://localhost:8088/"
