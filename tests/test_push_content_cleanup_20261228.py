"""2026-12-28 推送内容、空产出与送达回执的反例。"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import scheduler_triggers as triggers
from app.core.scheduler_triggers import _format_daily_review, _format_weekly_review
from app.playbook.feishu_push import PlaybookPusher
from app.playbook.weekly_report import WeeklyReportGenerator
from app.review.monthly_review import MonthlyReviewGenerator
from ops.hermes import insider_signal_carrier as insider
from ops.hermes import weekly_scorecard_carrier as scorecard
from scripts import da_supply_reconcile_check as supply
from scripts import live_reconcile_check as reconcile
from scripts import shadow_board
from scripts import trigger_gate_report as anchor


def test_daily_unknown_net_and_retired_blocks_do_not_render():
    text = _format_daily_review({
        "report_date": "2026-12-28",
        "summary": {
            "total_trades": 1, "closed_trades": 1, "total_pnl": 50.0,
            "total_pnl_net": None, "total_pnl_gross": 50.0,
            "net_measurable_n": 0, "net_unknown_count": 1,
            "fees_total": 0, "win_rate": 1.0,
        },
        "review_score": {"overall_score": 9, "status": "excellent"},
        "dimensions": {"signal_quality": {"assessment": "good"}},
        "attribution_data": {"five_factor": {"five_factor_available": True}},
        "trade_analyses": [{"symbol": "US.X", "verdict": "good"}],
    })
    assert "全平净：N/A" in text
    assert "毛 $+50.00" not in text
    assert "6维度" not in text and "五因子" not in text
    assert "逐笔交易明细" not in text and "今日评分" not in text


def test_weekly_drops_stale_research_blocks_and_compacts_sources():
    text = _format_weekly_review({
        "period_start": "2026-12-21", "period_end": "2026-12-25",
        "summary": {"total_trades": 1, "closed_trades": 1, "total_pnl": -5.0,
                    "total_pnl_net": -10.0, "net_measurable_n": 1,
                    "net_unknown_count": 0, "fees_total": 5.0,
                    "win_rate": 1.0, "win_rate_net": 0.0},
        "signal_funnel": {"source": "playbook_instructions", "total_decisions": 15,
                          "by_source_direction": {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}},
        "strategy_performance": {"strategy_breakdown": {"unknown": {"trades": 1, "pnl": -5}}},
        "cohort_ab": {"legacy": True},
        "direction_axes": {"stability_exec": {"BUY": {"streak": 2, "verdict": "x"}}},
    })
    assert "RFC-061" not in text and "方向稳定性" not in text
    assert "unknown:" not in text
    assert "A:5, B:4, C:3, 其他:3" in text
    assert "D:2" not in text and "E:1" not in text


def test_monthly_plan_prioritizes_negative_net_over_high_win_rate():
    gen = MonthlyReviewGenerator.__new__(MonthlyReviewGenerator)
    trades = [{"realized_pnl": 100, "pnl_net": -110, "fees_est": 10, "pnl_pct": 0.1}]
    plan = gen._generate_next_month_plan(trades)
    assert any("净收益为负" in line for line in plan)
    assert not any("胜率达标" in line or "目标胜率" in line for line in plan)


def test_reconcile_latest_failed_alert_requires_retry(tmp_path, monkeypatch):
    state = tmp_path / "reconcile.jsonl"
    state.write_text(
        json.dumps({"status": "drift", "alert_delivered": True}) + "\n"
        + json.dumps({"status": "drift", "alert_delivered": False}) + "\n",
        encoding="utf-8")
    monkeypatch.setattr(reconcile, "OUT", state)
    assert reconcile._last_status() == ""

    state.write_text(json.dumps({"status": "drift", "alert_delivered": True}) + "\n",
                     encoding="utf-8")
    assert reconcile._last_status() == "drift"


def test_anchor_delivery_state_is_separate_from_history(tmp_path, monkeypatch):
    monkeypatch.setattr(anchor, "OUT_PUSH_STATE", tmp_path / "delivered.json")
    monkeypatch.setattr(anchor, "_anchor_push_text", lambda _result: ("title", "body"))
    outcomes = iter([False, True])

    class _Hub:
        def push(self, *_args, **_kwargs):
            return next(outcomes)

    monkeypatch.setattr("app.push.get_push_hub", lambda: _Hub())
    result = {"generated_at": "2026-12-28T16:00:00", "fixed_anchor": {"since": "2026-07-01"}}

    first = anchor.push_anchor_verdict(result, prior_anchor_days=set())
    assert first["ok"] is False
    assert json.loads((tmp_path / "delivered.json").read_text())["delivered_days"] == []

    second = anchor.push_anchor_verdict(result, prior_anchor_days={"2026-12-28"})
    assert second["ok"] is True
    assert json.loads((tmp_path / "delivered.json").read_text())["delivered_days"] == ["2026-12-28"]

    third = anchor.push_anchor_verdict(result, prior_anchor_days={"2026-12-28"})
    assert third["pushed"] is False and "已确认送达" in third["reason"]


def test_weekly_scorecard_normal_empty_output_is_silent(tmp_path, monkeypatch, capsys):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "empty.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(scorecard, "REPO", tmp_path)
    monkeypatch.setattr(scorecard, "PYTHON", Path(sys.executable))
    monkeypatch.setattr(scorecard, "JOBS", (("empty.py", tmp_path / "empty.log"),))
    assert scorecard.main() == 0
    assert capsys.readouterr().out == ""


def test_shadow_board_excludes_retired_rth_fade():
    shadow_board._init_table()
    assert all(fn is not shadow_board._sec_rth_fade for fn, _ in shadow_board._SECTION_TABLE)
    assert all(entry[0] != "eth_rth_fade" for _, entries in shadow_board._SECTION_TABLE for entry in entries)


def test_playbook_evening_distinguishes_no_content_from_delivery_failure(monkeypatch):
    pusher = PlaybookPusher.__new__(PlaybookPusher)
    pusher.db = SimpleNamespace(get_instructions_by_date=lambda _date: [])
    assert pusher.push_evening_tracking("2026-12-28") is None

    pusher.db = SimpleNamespace(get_instructions_by_date=lambda _date: [{"id": 1}])
    monkeypatch.setattr(pusher, "_format_evening_message", lambda *_args: "report")
    calls = []
    monkeypatch.setattr(pusher, "_send", lambda *args, **kwargs: calls.append(kwargs) or False)
    assert pusher.push_evening_tracking("2026-12-28") is False
    assert calls == [{"dedup_key": "playbook:evening:2026-12-28",
                      "title": "📊 Playbook 盘后追踪", "sync": True}]


def test_playbook_weekly_push_uses_sync_receipt(monkeypatch):
    generator = WeeklyReportGenerator.__new__(WeeklyReportGenerator)
    calls = []
    generator.pusher = SimpleNamespace(
        _send=lambda *args, **kwargs: calls.append(kwargs) or True)
    monkeypatch.setattr(generator, "format_report", lambda _report: "weekly")
    assert generator.push_report({}) is True
    assert calls == [{"sync": True}]


def test_da_supply_red_failure_does_not_mark_done(monkeypatch):
    marks = []
    monkeypatch.setattr(supply, "_bridge_candidates", lambda _date: (5, []))
    monkeypatch.setattr(supply, "_db_da_rows", lambda _date: 0)
    monkeypatch.setattr(supply, "_snap_da_decisions", lambda _date: 0)
    monkeypatch.setattr(supply, "_is_trading_day", lambda: True)
    monkeypatch.setattr(supply, "_mark_done", lambda date: marks.append(date))
    monkeypatch.setattr("app.push.push_text_safe", lambda *args, **kwargs: False)
    monkeypatch.setattr(sys, "argv", ["da_supply_reconcile_check.py", "--force"])
    with pytest.raises(SystemExit) as exc:
        supply.main()
    assert exc.value.code == 1
    assert marks == []


def test_da_supply_red_success_marks_done(monkeypatch):
    marks = []
    monkeypatch.setattr(supply, "_bridge_candidates", lambda _date: (5, []))
    monkeypatch.setattr(supply, "_db_da_rows", lambda _date: 0)
    monkeypatch.setattr(supply, "_snap_da_decisions", lambda _date: 0)
    monkeypatch.setattr(supply, "_is_trading_day", lambda: True)
    monkeypatch.setattr(supply, "_mark_done", lambda date: marks.append(date))
    monkeypatch.setattr("app.push.push_text_safe", lambda *args, **kwargs: True)
    monkeypatch.setattr(sys, "argv", ["da_supply_reconcile_check.py", "--force"])
    with pytest.raises(SystemExit) as exc:
        supply.main()
    assert exc.value.code == 1
    assert marks == [supply._today_et()]


def test_insider_zero_signal_requires_complete_current_json(tmp_path, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    reports = tmp_path / "data" / "reports"
    reports.mkdir(parents=True)
    path = reports / f"insider_daily_{day}.json"
    path.write_text(json.dumps({
        "date": day, "stats": {"total_signals": 0}, "signals": [],
    }), encoding="utf-8")
    monkeypatch.setattr(insider, "REPO", tmp_path)
    assert insider._confirmed_zero_signal_day() is True
    path.unlink()
    assert insider._confirmed_zero_signal_day() is False, "缺档不能误判成零信号"


def test_monthly_receipt_migrates_legacy_and_tracks_correction(tmp_path, monkeypatch):
    state = tmp_path / "monthly.json"
    legacy = tmp_path / ".last_monthly_review"
    legacy.write_text("2026-11", encoding="utf-8")
    monkeypatch.setattr(triggers, "_MONTHLY_REVIEW_PUSH_STATE", state)
    monkeypatch.setattr(triggers, "_LEGACY_MONTHLY_REVIEW_SENTINEL", legacy)

    assert triggers._monthly_review_receipt("2026-11")["pushed_at"] == "legacy"
    triggers._monthly_review_mark_sent("2026-11", "v1")
    saved = json.loads(state.read_text())
    assert saved["legacy_receipt_adopted"] is True
    assert saved["supersedes_sha256"] is None

    triggers._monthly_review_mark_sent("2026-11", "v2")
    saved = json.loads(state.read_text())
    assert saved["content_sha256"] == "v2"
    assert saved["supersedes_sha256"] == "v1"
