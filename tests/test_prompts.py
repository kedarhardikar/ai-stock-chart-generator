"""Unit tests for the system prompts: they fill in cleanly and tell the agents what data exists."""

from datetime import date

from dalalbot.agents.prompts import (
    DATA_SCOPE,
    NO_DATA_REPLY,
    TEAM_ANALYST_PROMPT,
    analyst_prompt,
    with_today,
)


def test_analysts_are_told_exactly_what_data_exists():
    for prompt in (analyst_prompt(date(2026, 11, 27)), with_today(TEAM_ANALYST_PROMPT)()):
        assert DATA_SCOPE in prompt
        assert "analytics.daily_prices" in prompt and "mutual funds" in prompt
        assert f'"{NO_DATA_REPLY}:"' in prompt


def test_prompts_fill_in_today_without_leftover_braces():
    prompt = analyst_prompt(date(2026, 11, 27))
    assert "Today is 2026-11-27" in prompt
    assert "{" not in prompt and "}" not in prompt


def test_viz_and_analyst_know_the_new_tools_and_the_no_data_rule():
    from dalalbot.agents.prompts import SUPERVISOR_PROMPT, VIZ_PROMPT

    viz = with_today(VIZ_PROMPT)()
    assert "make_chart" in viz and "make_sql_chart" in viz and DATA_SCOPE in viz
    assert f'"{NO_DATA_REPLY}:"' in viz and "{" not in viz.split("PostgreSQL database")[0]
    assert "technical_indicators" in with_today(TEAM_ANALYST_PROMPT)()
    assert "technical_indicators" in analyst_prompt(date(2026, 11, 27))
    assert "candlestick" in with_today(SUPERVISOR_PROMPT)()


def test_data_scope_lists_every_schema():
    from dalalbot.agents.data_scope import SCHEMA_TEXT

    for name in ("raw.daily_prices", "raw.symbols", "raw.fetch_log", "analytics.daily_prices", "scratch:"):
        assert name in SCHEMA_TEXT and name in DATA_SCOPE
