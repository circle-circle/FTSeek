"""周报按本周最后交易日及实际收盘点触发，节假日可补偿且不重复。"""
import inspect
from datetime import datetime, timedelta
from pathlib import Path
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


def test_check_weekly_review_uses_due_window_for_dedup(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(triggers, "_weekly_review_due_window",
                        lambda now: ("2026-12-21", "2026-12-25"))
    monkeypatch.setattr(triggers, "_WEEKLY_REVIEW_PUSH_STATE", tmp_path / "weekly.json")
    monkeypatch.setattr("app.review.weekly_review.generate_weekly_review",
                        lambda start, end: {"period_start": start, "period_end": end, "summary": {}})
    monkeypatch.setattr(triggers, "_format_weekly_review", lambda report: "weekly")
    monkeypatch.setattr(triggers, "_weekly_review_already_sent",
                        lambda week_end, content_sha256=None: seen.append(
                            (week_end, content_sha256 is not None)) or True)
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)
    assert seen == [("2026-12-25", True)]


def test_weekly_check_runs_before_weekend_sleep_branch():
    source = inspect.getsource(signal_pipeline.scan_loop)
    weekly = source.index("scheduler._check_weekly_review()")
    weekend = source.index("if phase in (MarketPhase.WEEKEND, MarketPhase.OVERNIGHT):")
    assert weekly < weekend


def test_weekly_review_mark_sent_counts_corrections_only(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(triggers, "_WEEKLY_REVIEW_PUSH_STATE", tmp_path / "weekly.json")
    triggers._weekly_review_mark_sent("2026-11-13", "v1")
    assert json.loads((tmp_path / "weekly.json").read_text())["correction_count"] == 0
    triggers._weekly_review_mark_sent("2026-11-13", "v2")
    assert json.loads((tmp_path / "weekly.json").read_text())["correction_count"] == 1
    triggers._weekly_review_mark_sent("2026-11-13", "v2")
    assert json.loads((tmp_path / "weekly.json").read_text())["correction_count"] == 1


def test_weekly_review_correction_block_reason():
    now = at("2027-01-01T10:00:00")
    base = {"pushed_at": now.isoformat(timespec="seconds"), "correction_count": 0}
    assert triggers._weekly_review_correction_block_reason(
        base, now=now + timedelta(minutes=29)) == "cooldown"
    assert triggers._weekly_review_correction_block_reason(
        base, now=now + timedelta(minutes=30)) is None
    capped = {"pushed_at": now.isoformat(timespec="seconds"),
              "correction_count": triggers._WEEKLY_REVIEW_MAX_CORRECTIONS}
    assert triggers._weekly_review_correction_block_reason(
        capped, now=now + timedelta(days=3)) == "cap"


def _wire_weekly_check(monkeypatch, tmp_path, current, pushes):
    monkeypatch.setattr(triggers, "_weekly_review_due_window",
                        lambda now: ("2026-12-28", "2027-01-01"))
    monkeypatch.setattr(triggers, "_WEEKLY_REVIEW_PUSH_STATE", tmp_path / "weekly.json")
    monkeypatch.setattr(triggers, "_weekly_review_input_version",
                        lambda start, end: str(current.setdefault("input", 1)))
    monkeypatch.setattr("app.review.weekly_review.generate_weekly_review",
                        lambda start, end: {"x": current["text"]})
    monkeypatch.setattr(triggers, "_format_weekly_review", lambda report: report["x"])
    monkeypatch.setattr(triggers, "_push_review_text",
                        lambda scheduler, text, label, **kw: pushes.append(text) or True)


def _count_weekly_generations(monkeypatch, current):
    generated = []
    monkeypatch.setattr(
        "app.review.weekly_review.generate_weekly_review",
        lambda start, end: generated.append(current["text"]) or {"x": current["text"]})
    return generated


def test_weekly_review_sent_unchanged_skips_before_generation(monkeypatch, tmp_path):
    current = {"text": "v1", "input": 1}
    pushes = []
    _wire_weekly_check(monkeypatch, tmp_path, current, pushes)
    generated = _count_weekly_generations(monkeypatch, current)
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)
    triggers.check_weekly_review(scheduler)
    triggers.check_weekly_review(SimpleNamespace())  # 新进程只能依赖回执+输入版本
    assert generated == ["v1"]
    assert pushes == ["v1"]


def test_weekly_review_sent_with_new_input_generates_correction(monkeypatch, tmp_path):
    current = {"text": "v1", "input": 1}
    pushes = []
    _wire_weekly_check(monkeypatch, tmp_path, current, pushes)
    generated = _count_weekly_generations(monkeypatch, current)
    monkeypatch.setattr(triggers, "_WEEKLY_REVIEW_CORRECTION_COOLDOWN", timedelta(0))
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)
    current.update(text="v2", input=2)
    triggers.check_weekly_review(scheduler)
    assert generated == ["v1", "v2"]
    assert pushes == ["v1", "v2"]


def test_weekly_review_unsent_generates_and_pushes(monkeypatch, tmp_path):
    current = {"text": "v1", "input": 1}
    pushes = []
    _wire_weekly_check(monkeypatch, tmp_path, current, pushes)
    generated = _count_weekly_generations(monkeypatch, current)
    triggers.check_weekly_review(SimpleNamespace())
    assert generated == ["v1"]
    assert pushes == ["v1"]
    assert (tmp_path / "weekly.json").exists()


def test_weekly_review_delivery_failure_retries_generation(monkeypatch, tmp_path):
    current = {"text": "v1", "input": 1}
    pushes = []
    _wire_weekly_check(monkeypatch, tmp_path, current, pushes)
    generated = _count_weekly_generations(monkeypatch, current)
    attempts = []
    monkeypatch.setattr(triggers, "_push_review_text",
                        lambda scheduler, text, label, **kw: attempts.append(text) or False)
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)
    triggers.check_weekly_review(scheduler)
    assert generated == ["v1", "v1"]
    assert attempts == ["v1", "v1"]
    assert pushes == []
    assert not (tmp_path / "weekly.json").exists()


def test_weekly_review_input_version_tracks_db_wal_and_daily_files(monkeypatch, tmp_path):
    import app.core.paths as paths

    db = tmp_path / "trades.db"
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    monkeypatch.setattr(paths, "get_trade_records_db", lambda: db)
    monkeypatch.setattr(paths, "get_reviews_dir", lambda: reviews)
    start, end = "2026-12-28", "2027-01-01"
    v0 = triggers._weekly_review_input_version(start, end)
    db.write_text("a", encoding="utf-8")
    v1 = triggers._weekly_review_input_version(start, end)
    Path(f"{db}-wal").write_text("wal", encoding="utf-8")
    v2 = triggers._weekly_review_input_version(start, end)
    (reviews / "daily_review_2026-12-28.json").write_text("{}", encoding="utf-8")
    v3 = triggers._weekly_review_input_version(start, end)
    assert len({v0, v1, v2, v3}) == 4


def test_weekly_review_corrections_wait_for_cooldown(monkeypatch, tmp_path):
    current = {"text": "v1"}
    pushes = []
    _wire_weekly_check(monkeypatch, tmp_path, current, pushes)
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)
    current.update(text="v2", input=2)
    triggers.check_weekly_review(scheduler)
    assert pushes == ["v1"], "冷却期内不得立刻推订正版"
    # 冷却时间归零 (等价于 30 分钟后) → 订正版补推
    monkeypatch.setattr(triggers, "_WEEKLY_REVIEW_CORRECTION_COOLDOWN", timedelta(0))
    triggers.check_weekly_review(scheduler)
    assert pushes == ["v1", "v2"]


def test_weekly_review_corrections_are_capped(monkeypatch, tmp_path):
    import json
    from app.push.reporting import report_content_sha256

    current = {"text": "v1"}
    pushes = []
    _wire_weekly_check(monkeypatch, tmp_path, current, pushes)
    monkeypatch.setattr(triggers, "_WEEKLY_REVIEW_CORRECTION_COOLDOWN", timedelta(0))
    scheduler = SimpleNamespace()
    triggers.check_weekly_review(scheduler)          # 首次投递
    for version, text in enumerate(("v2", "v3", "v4", "v5", "v6"), start=2):
        current.update(text=text, input=version)
        triggers.check_weekly_review(scheduler)
    assert pushes == ["v1", "v2", "v3", "v4"], "最多 3 次订正版, 之后只告警不推送"
    receipt = json.loads((tmp_path / "weekly.json").read_text())
    assert receipt["correction_count"] == triggers._WEEKLY_REVIEW_MAX_CORRECTIONS
    assert receipt["content_sha256"] == report_content_sha256("v4")

