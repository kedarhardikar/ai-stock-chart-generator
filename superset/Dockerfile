# The official Superset 6.1 image is the "lean" build: it has neither the MCP server's
# library (fastmcp) nor a PostgreSQL driver. Add exactly the versions Superset 6.1 declares
# (pyproject extras "fastmcp" and "postgres"), pinned.
FROM apache/superset:6.1.0

USER root
RUN uv pip install --python /app/.venv/bin/python --no-cache "fastmcp==3.4.11" "psycopg2-binary==2.9.9"
USER superset
