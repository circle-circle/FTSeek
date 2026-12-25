"""DEB-20261217 复盘准确性与投递可靠性回归。"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.review.bundle_builder import build, build_plan_vs_actual
from app.review.bundle_render import render_md
from app.review.stage_stats import load_trades
from tests.review.test_bundle_builder import _create_db, _insert_trade as _insert


def _insert_trade(connection, **kwargs):
    defaults = {
        "direction": "LONG",
        "entry_time": "2026-09-18T10:00:00-04:00",
        "exit_time": "2026-09-18T11:00:00-04:00",
        "session": "regular",
        "net": 0.0,
    }
    defaults.update(kwargs)
    return _insert(connection, **defaults)


ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"deb20261217_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bundle_counts_closed_and_measurable_net_separately():
    connection = _create_db()
    _insert_trade(connection, symbol="US.KNOWN", net=-2.0, gross=-1.0, fees=1.0)
    # 已知净额缺失、毛费齐全：应回算净额，不再从复盘中消失。
    _insert_trade(connection, symbol="US.DERIVED", net=None, gross=10.0, fees=1.0)
    # 净额与费用均未知：计入已平仓，但不得按 0 或毛收益计入净额/胜率。
    _insert_trade(connection, symbol="US.UNKNOWN", net=None, gross=10.0, fees=None)

    bundle = build(connection, "2026-09-18")
    headline = bundle.headline
    assert headline["trade_count"].value == 3
    assert headline["net_measurable_count"].value == 2
    assert headline["net_unknown_count"].value == 1
    assert headline["net_pnl"].value == 7.0
    assert headline["win_rate"].value == 0.5

    _full, push_text = render_md(bundle)
    assert "已平仓 3" in push_text
    assert "可核 2" in push_text
    assert "待核 1" in push_text
    assert "+$7.00" in push_text


def test_stage_loader_derives_net_and_preserves_unknown():
    connection = _create_db()
    _insert_trade(connection, symbol="US.DERIVED", net=None, gross=10.0, fees=2.0)
    _insert_trade(connection, symbol="US.UNKNOWN", net=None, gross=99.0, fees=None)
    rows = load_trades(connection, "2026-09-18", "2026-09-18")
    by_symbol = {row["symbol"]: row for row in rows}
    assert by_symbol["US.DERIVED"]["net"] == 8.0
    assert by_symbol["US.UNKNOWN"]["net"] is None


def test_ext_is_separate_from_pending_attribution_and_plan_adds_up():
    connection = _create_db()
    connection.executemany(
        "INSERT INTO playbook_instructions "
        "(id,date,symbol,direction,decision_id,skip_reason) VALUES (?,?,?,?,?,?)",
        [
            (100, "2026-09-18", "US.DA", "BUY", "DA-EXEC", None),
            (101, "2026-09-18", "US.ABANDON", "SKIP", "DA-ABANDON", "entry_confirm_reversed"),
            (102, "2026-09-18", "US.MISS", "BUY", "DA-MISS", None),
        ],
    )
    _insert_trade(connection, symbol="US.DA", decision_id="DA-EXEC", net=3.0)
    _insert_trade(connection, symbol="US.EXT", decision_id="EXT-RESEARCH-1", net=1.0)
    _insert_trade(connection, symbol="US.PENDING", decision_id=None, net=2.0)

    plan = build_plan_vs_actual(connection, "2026-09-18")
    assert plan["planned_count"].value == 3  # fixture 原有 DA 指令 + 新增放弃指令
    assert plan["executed_count"].value == 1
    assert plan["abandoned_count"].value == 1
    assert plan["missed_count"].value == 1
    assert plan["ext_independent_count"].value == 1
    assert plan["attribution_pending_count"].value == 1

    bundle = build(connection, "2026-09-18")
    _full, push_text = render_md(bundle)
    assert "确认后放弃 1" in push_text
    assert "其他未成交 1" in push_text
    assert "EXT 独立成交 1" in push_text
    assert "归属待核 1" in push_text
    assert "越权" not in push_text


def test_post_market_headline_uses_same_net_contract():
    pma = _load_script("post_market_audit")
    connection = _create_db()
    _insert_trade(connection, symbol="US.KNOWN", net=-2.0, gross=-1.0, fees=1.0)
    _insert_trade(connection, symbol="US.UNKNOWN", net=None, gross=10.0, fees=None)
    result = pma.attribution_fee_net(connection, "2026-09-18")["today"]
    assert result["cnt"] == 2
    assert result["net_measurable_n"] == 1
    assert result["net_unknown_count"] == 1
    assert result["net"] == -2.0
    assert result["net_win_rate"] == 0.0


def test_feishu_failed_request_does_not_consume_dedup(monkeypatch):
    from app.notifier.feishu import FeishuNotifier

    notifier = FeishuNotifier()
    notifier.webhook_url = "https://example.invalid/webhook"
    notifier._dedup_cache.clear()
    notifier._send_window.clear()
    notifier._backoff_until = 0.0
    calls = []

    class _Response:
        def __init__(self, code):
            self.code = code

        def json(self):
            return {"code": self.code, "msg": "failure" if self.code else "success"}

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _Response(500 if len(calls) == 1 else 0)

    monkeypatch.setattr("app.notifier.feishu.requests.post", fake_post)
    monkeypatch.setattr("app.notifier.feishu.time.time", lambda: 1000.0)
    payload = {"content": {"text": "retry-body"}}
    assert notifier._send(payload) is False
    assert notifier._send(payload) is True
    assert len(calls) == 2
    assert notifier._send(payload) is False  # 成功后才进入内容去重
    assert len(calls) == 2


def test_review_push_fallback_returns_actual_failure(monkeypatch):
    from app.core import scheduler_triggers as triggers

    class _Hub:
        def push(self, *_args, **_kwargs):
            raise RuntimeError("hub unavailable")

    class _Notifier:
        @staticmethod
        def send_text(_text):
            return False

    monkeypatch.setattr("app.push.get_push_hub", lambda: _Hub())
    scheduler = SimpleNamespace(notifier=_Notifier())
    assert triggers._push_review_text(scheduler, "标题\n正文", "日报") is False


def test_review_push_uses_sync_delivery_confirmation(monkeypatch):
    from app.core import scheduler_triggers as triggers

    calls = []

    class _Hub:
        def push(self, message, sync=False):
            calls.append(sync)
            return True

    monkeypatch.setattr("app.push.get_push_hub", lambda: _Hub())
    scheduler = SimpleNamespace(notifier=None)
    assert triggers._push_review_text(scheduler, "标题\n正文", "日报") is True
    assert calls == [True]


def test_delivery_retry_loads_saved_report_without_regeneration(monkeypatch):
    from datetime import datetime as _RealDatetime
    from app.core import scheduler_triggers as triggers

    class _Datetime(_RealDatetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, 17, 0, tzinfo=tz)

    class _Generator:
        def get_report(self, report_date):
            assert report_date == "2026-12-17"
            return {"report_date": report_date, "summary": {}}

        def generate(self, _report_date):
            raise AssertionError("补发不得重新生成报告")

    pushes, receipts = [], []
    monkeypatch.setattr(triggers, "datetime", _Datetime)
    monkeypatch.setattr(triggers, "_check_recommendation_accuracy", lambda _scheduler: None)
    monkeypatch.setattr(triggers, "_daily_review_already_sent", lambda *_args: False)
    monkeypatch.setattr(triggers, "_daily_review_mark_sent",
                        lambda _date, *_args, **_kwargs: receipts.append(_date))
    monkeypatch.setattr("app.review.daily_review.DailyReviewGenerator", _Generator)
    monkeypatch.setattr(triggers, "_format_daily_review", lambda report: "saved-report")
    monkeypatch.setattr(
        triggers, "_push_review_text",
        lambda _scheduler, text, _label, **_kwargs: pushes.append(text) or len(pushes) > 1,
    )
    scheduler = SimpleNamespace(_last_review_date=None, notifier=None)
    triggers.check_daily_review(scheduler)
    assert pushes == ["saved-report"] and receipts == []
    triggers.check_daily_review(scheduler)
    assert pushes == ["saved-report", "saved-report"]
    assert receipts == ["2026-12-17"]
    assert scheduler._last_review_date == _Datetime(2026, 12, 17).date()


def test_generation_failure_does_not_mark_delivery(monkeypatch):
    from datetime import datetime as _RealDatetime
    from app.core import scheduler_triggers as triggers

    class _Datetime(_RealDatetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, 17, 0, tzinfo=tz)

    class _Generator:
        def get_report(self, _report_date):
            return None

        def generate(self, _report_date):
            raise RuntimeError("generation failed")

    monkeypatch.setattr(triggers, "datetime", _Datetime)
    monkeypatch.setattr(triggers, "_check_recommendation_accuracy", lambda _scheduler: None)
    monkeypatch.setattr(triggers, "_daily_review_already_sent", lambda *_args: False)
    monkeypatch.setattr("app.review.daily_review.DailyReviewGenerator", _Generator)
    monkeypatch.setattr(
        triggers, "_push_review_text",
        lambda *_args: (_ for _ in ()).throw(AssertionError("失败生成不得推送")),
    )
    monkeypatch.setattr(
        triggers, "_daily_review_mark_sent",
        lambda _date, *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("失败生成不得记送达")),
    )
    scheduler = SimpleNamespace(_last_review_date=None, notifier=None)
    triggers.check_daily_review(scheduler)
    assert scheduler._last_review_date is None


def test_post_market_no_push_cli_does_not_send(monkeypatch):
    pma = _load_script("post_market_audit")
    calls = []
    monkeypatch.setattr(pma, "run_audit", lambda send=True: calls.append(send))
    assert pma.main(["--no-push"]) == 0
    assert calls == [False]


def test_post_market_notify_is_normal_and_sync(monkeypatch):
    pma = _load_script("post_market_audit")
    calls = []

    class _Hub:
        def push(self, message, sync=False):
            calls.append((message.level.value, sync, message.render_text()))
            return True

    monkeypatch.setattr("app.push.get_push_hub", lambda: _Hub())
    body = "复盘标题\n" + ("正文" * 50)
    assert pma.notify(body) == (True, True)
    assert calls[0][0] == "normal" and calls[0][1] is True
    assert "正文正文" in calls[0][2]


def test_failed_bundle_push_keeps_reminder_for_retry(tmp_path, monkeypatch):
    module = _load_script("review_bundle")
    from app.review import criteria_status as criteria

    monkeypatch.setattr(criteria, "refresh_counts", lambda: [])
    row = {
        "id": "old-shadow", "ready": True, "needs_adjudication": True,
        "progress": "30/30", "criteria": "criteria", "ready_since": "2026-09-01",
        "days_ready": 23,
    }
    monkeypatch.setattr(module, "pending_adjudications", lambda: [dict(row)])
    monkeypatch.setattr(
        module, "update_ready_state",
        lambda *_args: {"old-shadow": {"ready_since": "2026-09-01"}},
    )
    monkeypatch.setattr(module, "escalation_candidates", lambda *_args: [dict(row)])
    from tests.review.test_bundle_cli import FakeHub, _db_with_trade

    hub = FakeHub(ok=False)
    output = tmp_path / "reviews"
    first = module.run(
        "2026-09-18", _db_with_trade(), output,
        push=True, hub_factory=lambda: hub, print_push=True,
    )
    assert first["pushed"] is False
    assert "⏰ 逾期催办" in first["push_text"]
    assert not (output / "criteria_escalation_state.json").exists()

    hub.ok = True
    second = module.run(
        "2026-09-18", _db_with_trade(), output,
        push=True, hub_factory=lambda: hub, print_push=True,
    )
    third = module.run(
        "2026-09-18", _db_with_trade(), output,
        push=True, hub_factory=lambda: hub, print_push=True,
    )
    assert second["pushed"] is True and third["pushed"] == "already"
    assert len(hub.messages) == 2  # 首次失败 + 第二次补发；已确认后的第三次不再调用
    assert "⏰ 逾期催办" in second["push_text"]
    state = json.loads((output / "criteria_escalation_state.json").read_text())
    assert state["last_escalated_id"] == "old-shadow"


def test_generate_only_does_not_consume_escalation(tmp_path):
    from app.review.criteria_status import guard_escalation, read_escalation_state

    state = tmp_path / "escalation.json"
    lock = tmp_path / "escalation.lock"
    candidate = {"id": "old", "ready_since": "2026-09-01", "days_ready": 20}
    picked = guard_escalation([candidate], state, lock, "2026-09-24", mark_sent=False)
    assert picked == candidate
    assert read_escalation_state(state) == {}
    picked_again = guard_escalation([candidate], state, lock, "2026-09-24", mark_sent=False)
    assert picked_again == candidate
