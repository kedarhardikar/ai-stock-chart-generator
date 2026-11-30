"""Regenerate src/dalalbot/agents/data_scope.py: the list of tables and columns the agents are told about.

    uv run python scripts/gen_data_scope.py

init_db.py already does this at the end; run it by hand only if you changed table comments some other way.
"""

from dalalbot.schema_doc import DATA_SCOPE_FILE, write_data_scope

if __name__ == "__main__":
    text = write_data_scope()
    print(f"Wrote {DATA_SCOPE_FILE} ({len(text.splitlines())} lines):\n\n{text}")
