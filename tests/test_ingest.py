"""Unit tests for the ingestion decision helpers - no database, no network."""

from datetime import date, datetime, timedelta, timezone

from dalalbot.data.ingest import IngestResult, adjustments_changed, needs_check

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)


def test_needs_check_when_never_checked_or_stale():
    assert needs_check(None, NOW)
    assert needs_check(NOW - timedelta(hours=7), NOW)
    assert not needs_check(NOW - timedelta(hours=1), NOW)


def test_adjustments_unchanged_when_overlap_matches():
    stored = {date(2026, 11, 18): 100.0, date(2026, 11, 19): 101.0}
    fresh = [{"date": "2026-11-18", "adj_close": 100.0}, {"date": "2026-11-19", "adj_close": 101.000001},
             {"date": "2026-11-20", "adj_close": 102.0}]  # a brand-new day is fine
    assert not adjustments_changed(stored, fresh)


def test_adjustments_changed_after_a_split_or_dividend():
    # After a 1:2 split Yahoo re-scales old adjusted prices, e.g. 100 -> 50.
    stored = {date(2026, 11, 18): 100.0}
    assert adjustments_changed(stored, [{"date": "2026-11-18", "adj_close": 50.0}])


def test_summary_is_one_short_line():
    r = IngestResult("TCS", "new_days", 3, 6025, date(2002, 8, 12), date(2026, 11, 20))
    assert r.summary() == "TCS: 6025 trading days stored (2002-08-12 to 2026-11-20); this run: new_days, 3 rows written"
    assert "\n" not in r.summary()


def test_summary_with_no_data():
    assert IngestResult("X", "full", 0, 0, None, None).summary() == "X: no price data available"
