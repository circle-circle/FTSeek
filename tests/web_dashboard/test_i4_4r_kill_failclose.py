"""I4-4R 契约: manual/HK 新仓 kill UNKNOWN/读失败 fail-close；退出不被急停读不确定阻断。

来源: DEB-20261229-layered-architecture-review §10。
只读/替身隔离: 不碰生产 DB、券商、推送；资本/回撤/调度依赖以 fake module 替身封住。
"""
from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest


class FakeService:
    MAX_ORDER_VALUE_USD = 1_000_000
    MAX_DAILY_MANUAL_ORDERS = 1000
    PRICE_DEVIATION_WARN_PCT = 5.0
    PRICE_DEVIATION_HARD_PCT = 10.0

    def get_quote(self, symbol):
        return {"cur_price": 100.0}


def _order(action="BUY", direction="LONG"):
    return SimpleNamespace(
        symbol="US.TEST",
        action=action,
        direction=direction,
        quantity=10,
        order_type="MARKET",
        price=None,
        fill_outside_rth=False,
        acknowledge_price_warning=False,
    )


def _hk_order(action="BUY", quantity=100):
    return SimpleNamespace(symbol="HK.00700", action=action, quantity=quantity)


class FakeHKService:
    def __init__(self, rows=()):
        self._rows = list(rows)

    def get_positions_with_status(self):
        return {"rows": list(self._rows), "error": None}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    from app.web_dashboard.order import validator

    monkeypatch.setattr(validator, "count_today_manual_orders", lambda service: 0)

    def _boom_capital():
        raise RuntimeError("capital safety unavailable in test")

    monkeypatch.setitem(
        sys.modules,
        "app.risk.capital_safety",
        SimpleNamespace(
            get_capital_safety_system=_boom_capital,
            WaterLevel=SimpleNamespace(BLACKOUT="BLACKOUT", RED="RED"),
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "app.core.scheduler_core",
        SimpleNamespace(_scheduler_instance=None),
    )
    monkeypatch.setitem(
        sys.modules,
        "app.core.scheduler_triggers",
        SimpleNamespace(
            get_market_phase=lambda: "PRE",
            MarketPhase=SimpleNamespace(TRADING="TRADING"),
        ),
    )

    from app.push import hub as hub_mod

    monkeypatch.setattr(
        hub_mod.PushHub, "push", lambda self, *a, **k: True, raising=False
    )


def _patch_kill(monkeypatch, value=None, exc=None):
    import app.us_pipeline.emergency_interceptor as ei

    if exc is not None:
        def _raise():
            raise exc
        monkeypatch.setattr(ei, "check_kill_switch", _raise)
    else:
        monkeypatch.setattr(ei, "check_kill_switch", lambda: bool(value))


def test_manual_opening_kill_active_fail_close(monkeypatch):
    from app.web_dashboard.order.validator import validate_order

    _patch_kill(monkeypatch, value=True)
    svc = FakeService()
    svc.get_quote = lambda symbol: pytest.fail("kill 拦截应早于报价查询")
    errors = validate_order(svc, _order())
    assert errors
    assert "紧急停止" in errors[0]


def test_manual_opening_kill_read_error_fail_close(monkeypatch):
    from app.web_dashboard.order.validator import validate_order

    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    errors = validate_order(FakeService(), _order())
    assert errors
    assert "control_state_unknown" in errors[0]


def test_manual_closing_kill_read_error_not_blocked(monkeypatch):
    from app.web_dashboard.order.validator import validate_order

    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    errors = validate_order(FakeService(), _order(action="SELL", direction="LONG"))
    assert not any("紧急停止" in e or "control_state_unknown" in e for e in errors)


def test_manual_closing_kill_active_not_blocked(monkeypatch):
    from app.web_dashboard.order.validator import validate_order

    _patch_kill(monkeypatch, value=True)
    errors = validate_order(FakeService(), _order(action="SELL", direction="LONG"))
    assert not any("紧急停止" in e or "control_state_unknown" in e for e in errors)


def test_hk_kill_active_not_bypassed_by_env_off(monkeypatch):
    from app.web_dashboard.order import write_gates

    monkeypatch.setenv("FTSEEK_DASHBOARD_WRITE_GATES", "off")
    monkeypatch.setenv("FTSEEK_DASHBOARD_GATE_HK_PLACE", "off")
    _patch_kill(monkeypatch, value=True)
    ok, msg = write_gates.precheck_hk_place(FakeHKService(), _hk_order())
    assert ok is False
    assert "紧急停止" in msg


def test_hk_kill_read_error_not_bypassed_by_env_off(monkeypatch):
    from app.web_dashboard.order import write_gates

    monkeypatch.setenv("FTSEEK_DASHBOARD_WRITE_GATES", "off")
    monkeypatch.setenv("FTSEEK_DASHBOARD_GATE_HK_PLACE", "off")
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    ok, msg = write_gates.precheck_hk_place(FakeHKService(), _hk_order())
    assert ok is False
    assert "不可判定" in msg


def test_hk_kill_clear_env_off_still_allows_business_gate_rollback(monkeypatch):
    from app.web_dashboard.order import write_gates

    monkeypatch.setenv("FTSEEK_DASHBOARD_WRITE_GATES", "off")
    monkeypatch.setenv("FTSEEK_DASHBOARD_GATE_HK_PLACE", "off")
    _patch_kill(monkeypatch, value=False)
    ok, _ = write_gates.precheck_hk_place(FakeHKService(), _hk_order())
    assert ok is True


def test_hk_sell_reduce_kill_unknown_not_blocked(monkeypatch):
    from app.web_dashboard.order import write_gates

    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    rows = [{"code": "HK.00700", "qty": 500, "position_side": "LONG"}]
    ok, msg = write_gates.precheck_hk_place(
        FakeHKService(rows), _hk_order(action="SELL", quantity=100)
    )
    assert ok is True, msg


def test_hk_flat_sell_is_opening_and_kill_unknown_fail_closed(monkeypatch):
    from app.web_dashboard.order import write_gates

    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    ok, msg = write_gates.precheck_hk_place(
        FakeHKService(), _hk_order(action="SELL", quantity=100)
    )
    assert ok is False
    assert "control_state_unknown" in msg


def test_hk_oversell_cannot_be_disguised_as_reduce(monkeypatch):
    from app.web_dashboard.order import write_gates

    _patch_kill(monkeypatch, value=False)
    rows = [{"code": "HK.00700", "qty": 100, "position_side": "LONG"}]
    ok, msg = write_gates.precheck_hk_place(
        FakeHKService(rows), _hk_order(action="SELL", quantity=200)
    )
    assert ok is False
    assert "超过" in msg
