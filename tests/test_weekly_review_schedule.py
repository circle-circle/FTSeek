"""周报按本周最后交易日及实际收盘点触发，节假日可补偿且不重复。"""
import inspect
from datetime import datetime
from types import SimpleNamespace

import app.core.scheduler_triggers as triggers
import app.pipeline.signal_pipeline as signal_pipeline


def at(text):
    return triggers.ET.localize(datetime.fromisoformat(text))


def test_regular_week_schedule():
    assert triggers._weekly_review_due_window(at("2026-12-17T16:00:00")) == (
        "2026-12-07", "2026-12-11")
    assert triggers._weekly_review_due_window(at("2026-12-18T15:59:00")) == (
        "2026-12-07", "2026-12-11")
    assert triggers._weekly_review_due_window(at("2026-12-18T16:00:00")) == (
        "2026-12-14", "2026-12-18")
    assert triggers._weekly_review_due_window(at("2026-12-20T12:00:00")) == (
        "2026-12-14", "2026-12-18")


def test_christmas_halfday_holiday_and_monday_catchup_share_one_marker():
    expected = ("2026-12-21", "2026-12-25")
    assert triggers._weekly_review_due_window(at("2026-12-24T12:59:00")) == (
        "2026-12-14", "2026-12-18")
    assert triggers._weekly_review_due_window(at("2026-12-24T13:00:00")) == expected
    assert triggers._weekly_review_due_window(at("2026-12-25T10:00:00")) == expected
    assert triggers._weekly_review_due_window(at("2026-12-28T09:00:00")) == expected


def test_check_weekly_review_uses_due_window_for_dedup(monkeypatch):
    seen = []
    monkeypatch.setattr(triggers, "_weekly_review_due_window",
                        lambda now: ("2026-12-21", "2026-12-25"))
    monkeypatch.setattr(triggers, "_weekly_review_already_sent",
                        lambda week_end: seen.append(week_end) or True)
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)
    assert seen == ["2026-12-25"]


def test_weekly_check_runs_before_weekend_sleep_branch():
    source = inspect.getsource(signal_pipeline.scan_loop)
    weekly = source.index("scheduler._check_weekly_review()")
    weekend = source.index("if phase in (MarketPhase.WEEKEND, MarketPhase.OVERNIGHT):")
    assert weekly < weekend
