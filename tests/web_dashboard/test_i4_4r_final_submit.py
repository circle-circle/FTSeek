"""I4-4R 最终提交口回归：真实调用 submit_order，fake broker 断言零/一次下单。"""
from __future__ import annotations

import sys
import threading
import types

import pandas as pd
import pytest

from app.web_dashboard.hk_order_service import HKOrder, HKOrderService
from app.web_dashboard.manual_order_service import ManualOrder
from app.web_dashboard.order import executor as order_executor


class FakeBroker:
    def __init__(self, positions=()):
        rows = list(positions)
        self.positions = pd.DataFrame(
            rows, columns=["code", "qty", "position_side"]
        )
        self.place_calls = []
        self.position_queries = []

    def position_list_query(self, **kwargs):
        self.position_queries.append(kwargs)
        return 0, self.positions

    def accinfo_query(self, **kwargs):
        return 0, pd.DataFrame([{"power": [1_000_000]}])

    def place_order(self, **kwargs):
        self.place_calls.append(kwargs)
        return 0, pd.DataFrame([{"order_id": ["BROKER-1"]}])


class FakeManualService:
    def __init__(self, broker):
        self._broker_ctx = broker
        self._connected = True
        self._order_lock = threading.Lock()
        self._recent_keys = {}
        self._idempotency_ttl = 60
        self.audit = []

    def validate_order(self, order):
        return []

    def connect(self):
        return True

    def _is_live(self):
        return True

    def _trd_env(self):
        return "REAL"

    def _acc_id(self):
        return 1

    def _read_env(self, key, default=""):
        return "1"

    def _get_mode_label(self):
        return "live"

    def _db(self):
        raise RuntimeError("synthetic DB unavailable")

    def _write_audit(self, order):
        self.audit.append(order)

    def _mark_position_manual(self, symbol, direction):
        return None

    def _auto_generate_thesis(self, order):
        return {}

    def _save_thesis_to_db(self, order, thesis):
        return None

    def _record_manual_open(self, order):
        return None


def _manual_order(action, direction, quantity=1):
    return ManualOrder(
        symbol="US.TEST",
        action=action,
        direction=direction,
        quantity=quantity,
        order_type="MARKET",
        price=None,
        reason="test",
        mode="live",
    )


def _hk_order(action, quantity=100):
    return HKOrder(
        symbol="HK.00700",
        action=action,
        quantity=quantity,
        order_type="LIMIT",
        price=100.0,
    )


def _patch_kill(monkeypatch, *, value=None, exc=None):
    import app.us_pipeline.emergency_interceptor as interceptor

    if exc is not None:
        def _raise():
            raise exc
        monkeypatch.setattr(interceptor, "check_kill_switch", _raise)
    else:
        monkeypatch.setattr(interceptor, "check_kill_switch", lambda: bool(value))


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setenv("FTSEEK_DASHBOARD_WRITE_GATES", "off")
    monkeypatch.setattr(order_executor, "check_idempotency", lambda *a, **k: False)
    monkeypatch.setattr(order_executor, "record_idempotency", lambda *a, **k: None)
    monkeypatch.setattr(order_executor, "_is_rapid_repeat", lambda *a, **k: False)
    monkeypatch.setattr(
        order_executor.manual_hold_registry, "register", lambda *a, **k: None
    )
    monkeypatch.setitem(
        sys.modules,
        "app.web_dashboard.routes.ws",
        types.SimpleNamespace(publish_event_sync=lambda *a, **k: None),
    )
    from app.push import hub as hub_mod

    monkeypatch.setattr(hub_mod.PushHub, "push", lambda self, *a, **k: True, raising=False)
    monkeypatch.setattr(
        "app.web_dashboard.order.write_gates._notify_denial", lambda *a, **k: None
    )


def _submit_manual(broker, order):
    service = FakeManualService(broker)
    return order_executor.submit_order(service, order, "test-key"), broker


def test_manual_flat_sell_long_cannot_open_short(monkeypatch):
    _patch_kill(monkeypatch, value=True)
    broker = FakeBroker()
    result, broker = _submit_manual(broker, _manual_order("SELL", "LONG", 1))
    assert result["success"] is False
    assert "名义开空" in result["error"]
    assert broker.place_calls == []


def test_manual_true_reduce_is_allowed_when_kill_unknown(monkeypatch):
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    broker = FakeBroker([{"code": "US.TEST", "qty": 10, "position_side": "LONG"}])
    result, broker = _submit_manual(broker, _manual_order("SELL", "LONG", 4))
    assert result["success"] is True, result
    assert len(broker.place_calls) == 1
    assert broker.place_calls[0]["qty"] == 4


def test_manual_positive_short_qty_can_reduce_when_kill_unknown(monkeypatch):
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    broker = FakeBroker([{"code": "US.TEST", "qty": 10, "position_side": "SHORT"}])
    result, broker = _submit_manual(broker, _manual_order("BUY", "SHORT", 4))
    assert result["success"] is True, result
    assert len(broker.place_calls) == 1
    assert broker.place_calls[0]["qty"] == 4


def test_manual_opening_kill_unknown_blocks_final_place(monkeypatch):
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    broker = FakeBroker()
    result, broker = _submit_manual(broker, _manual_order("BUY", "LONG", 1))
    assert result["success"] is False
    assert "control_state_unknown" in result["error"]
    assert broker.place_calls == []


def test_manual_oversell_is_not_treated_as_reduce(monkeypatch):
    _patch_kill(monkeypatch, value=False)
    broker = FakeBroker([{"code": "US.TEST", "qty": 5, "position_side": "LONG"}])
    result, broker = _submit_manual(broker, _manual_order("SELL", "LONG", 6))
    assert result["success"] is False
    assert "超过" in result["error"]
    assert broker.place_calls == []


def test_manual_opposite_direction_label_cannot_flip_position(monkeypatch):
    _patch_kill(monkeypatch, value=False)
    broker = FakeBroker([{"code": "US.TEST", "qty": 5, "position_side": "LONG"}])
    result, broker = _submit_manual(broker, _manual_order("SELL", "SHORT", 1))
    assert result["success"] is False
    assert "方向" in result["error"]
    assert broker.place_calls == []


def _hk_service(monkeypatch, broker):
    service = HKOrderService()
    service._broker_ctx = broker
    service._connected = True
    monkeypatch.setattr(service, "validate", lambda order: [])
    monkeypatch.setattr(service, "connect", lambda: True)
    monkeypatch.setattr(service, "_acc_id", lambda: 1)
    monkeypatch.setattr(service, "_append_audit", lambda *a, **k: None)
    return service


def test_hk_true_sell_reduce_is_allowed_when_kill_unknown(monkeypatch):
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    broker = FakeBroker([{"code": "HK.00700", "qty": 500, "position_side": "LONG"}])
    service = _hk_service(monkeypatch, broker)
    result = service.submit_order(_hk_order("SELL", 100), "hk-reduce")
    assert result["success"] is True, result
    assert len(broker.place_calls) == 1
    assert broker.place_calls[0]["qty"] == 100
    assert broker.position_queries
    assert all(q.get("refresh_cache") is True for q in broker.position_queries)


def test_hk_positive_short_qty_can_reduce_when_kill_unknown(monkeypatch):
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    broker = FakeBroker([{"code": "HK.00700", "qty": 500, "position_side": "SHORT"}])
    service = _hk_service(monkeypatch, broker)
    result = service.submit_order(_hk_order("BUY", 100), "hk-cover")
    assert result["success"] is True, result
    assert len(broker.place_calls) == 1
    assert broker.place_calls[0]["qty"] == 100


def test_hk_flat_sell_kill_unknown_blocks_final_place(monkeypatch):
    _patch_kill(monkeypatch, exc=RuntimeError("kill read failed"))
    broker = FakeBroker()
    service = _hk_service(monkeypatch, broker)
    result = service.submit_order(_hk_order("SELL", 100), "hk-open")
    assert result["success"] is False
    assert "control_state_unknown" in result["error"]
    assert broker.place_calls == []
