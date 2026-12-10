"""RFC-225 补丁：收盘前可选 partial intent 释放，恢复普通退出规则。"""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import app.execution.dual_broker as dual_broker
import app.playbook.pipeline as pipeline
from app.playbook.overnight_gap_budget import REASON

ET = ZoneInfo("America/New_York")


class _FakeDual:
    def __init__(self, result, release_result=("/tmp/archive.json", None)):
        self.result = result
        self.release_result = release_result
        self.intent = _intent()
        self.release_calls = []

    def pending_closes(self):
        return [self.intent]

    def resume_close(self, intent_id, allow_submit=True):
        return dict(self.result)

    def release_exit_intent(self, intent_id, *, reason, evidence, kind):
        self.release_calls.append(
            {"intent_id": intent_id, "reason": reason, "evidence": evidence, "kind": kind})
        return self.release_result


def _intent(*, owner_scope="partial", reason=REASON, age_s=31, symbol="US.TEST"):
    return {
        "intent_id": "PARTIAL-1", "target_env": "sim", "symbol": symbol,
        "state": "HELD", "created_at": time.time() - age_s,
        "owner": {"exit_scope": owner_scope, "reduce_quantity": 4},
        "decision": {"reason": reason},
    }


def _result(*, dealt_qty=0, success=False, state="HELD"):
    return {"success": success, "dealt_qty": dealt_qty, "exit_state": state,
            "error": "exit_position_evidence_pending"}


@pytest.fixture
def wired(monkeypatch):
    state = {"now": datetime(2026, 12, 9, 15, 47, tzinfo=ET), "close": 16 * 60}
    monkeypatch.setattr(pipeline, "_book_playbook_exit_result", lambda *a, **k: 0)
    monkeypatch.setattr(pipeline, "_alert_blocked_exit_age", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_alert_close_failure", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_release_eth_held_exit_for_rth_takeover",
                        lambda *a, **k: False)
    monkeypatch.setattr("app.utils.timezone.now_et", lambda: state["now"])
    monkeypatch.setattr("app.utils.holiday_calendar.get_us_close_minutes_et",
                        lambda day: state["close"])
    return state


def _run(monkeypatch, dual):
    monkeypatch.setattr(dual_broker, "get_dual_broker", lambda: dual)
    return pipeline._resume_playbook_exits(allow_submit=True)


def test_preclose_zero_fill_partial_releases_and_unblocks(monkeypatch, wired):
    dual = _FakeDual(_result())
    closed, blocked, ok = _run(monkeypatch, dual)
    assert ok is True and closed == 0
    assert blocked == {}
    assert len(dual.release_calls) == 1
    call = dual.release_calls[0]
    assert call["kind"] == "optional_partial_preclose_release"
    assert call["evidence"]["dealt_qty"] == 0


def test_too_early_keeps_blocked(monkeypatch, wired):
    wired["now"] = datetime(2026, 12, 9, 15, 30, tzinfo=ET)  # 30min to close
    dual = _FakeDual(_result())
    _, blocked, _ = _run(monkeypatch, dual)
    assert ("sim", "US.TEST") in blocked
    assert dual.release_calls == []


def test_filled_partial_never_released(monkeypatch, wired):
    dual = _FakeDual(_result(dealt_qty=1))
    _, blocked, _ = _run(monkeypatch, dual)
    assert ("sim", "US.TEST") in blocked
    assert dual.release_calls == []


def test_missing_dealt_qty_fails_closed(monkeypatch, wired):
    dual = _FakeDual(_result(dealt_qty=None))
    _, blocked, _ = _run(monkeypatch, dual)
    assert ("sim", "US.TEST") in blocked
    assert dual.release_calls == []


def test_successful_receipt_never_released(monkeypatch, wired):
    dual = _FakeDual(_result(dealt_qty=0, success=True, state="FILLED_UNBOOKED"))
    _, blocked, _ = _run(monkeypatch, dual)
    assert ("sim", "US.TEST") in blocked
    assert dual.release_calls == []


def test_active_leg_refusal_keeps_blocked(monkeypatch, wired):
    dual = _FakeDual(_result(), release_result=(None, "exit_release_unsafe_leg"))
    _, blocked, _ = _run(monkeypatch, dual)
    assert ("sim", "US.TEST") in blocked
    assert len(dual.release_calls) == 1  # 调用了既有守卫，但未绕过


def test_non_partial_intent_never_released(monkeypatch, wired):
    dual = _FakeDual(_result())
    dual.intent = _intent(owner_scope="full", reason="SL_INITIAL")
    _, blocked, _ = _run(monkeypatch, dual)
    assert ("sim", "US.TEST") in blocked
    assert dual.release_calls == []