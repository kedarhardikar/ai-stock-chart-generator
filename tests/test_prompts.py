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
