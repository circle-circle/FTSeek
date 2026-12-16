"""DEB-20261216 批次1：紧急控制回执真实性跨层契约。"""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.us_pipeline import emergency_interceptor as emergency
from app.web_dashboard.data_service import DataService
from app.web_dashboard.routes import risk as risk_routes


class _Request:
    def __init__(self, include_playbook=False):
        self.body = {"confirm": "CONFIRM", "token": "test-token",
                     "include_playbook": include_playbook}

    async def json(self):
        return self.body


class _FakeDS:
    def __init__(self, snapshots):
        self.snapshots = list(snapshots)
        self.invalidated = []

    async def get_positions_snapshot_uncached(self):
        if len(self.snapshots) > 1:
            return self.snapshots.pop(0)
        return self.snapshots[0]

    def invalidate_cache(self, key=None):
        self.invalidated.append(key)


class _FakeManualService:
    def __init__(self, results, orders):
        self.results = results
        self.orders = orders
        self.close_calls = []

    def close_position(self, symbol, reason, close_qty):
        self.close_calls.append((symbol, close_qty))
        result = self.results[symbol]
        if isinstance(result, Exception):
            raise result
        return result

    def get_open_orders_with_status(self):
        return self.orders


def _positions(rows, authoritative=True, env="REAL", error=None):
    return {
        "positions": rows, "authoritative": authoritative, "trd_env": env,
        "source": "broker" if authoritative else "db_fallback",
        "as_of": "2026-12-16T10:00:00-05:00" if authoritative else None,
        "queried_at": "2026-12-16T10:00:01-05:00", "error": error,
    }


def _orders(rows=None, broker_ok=True, env="REAL", error=None):
    return {
        "orders": rows or [], "broker_ok": broker_ok, "trd_env": env,
        "source": "broker" if broker_ok else "unknown",
        "as_of": "2026-12-16T10:00:02-05:00" if broker_ok else None,
        "error": error, "history_window_days": 90,
        "coverage": "today_all_orders_plus_active_history_last_90d",
    }


def _result(filled, requested=10, remaining=None, outcome=None, accepted=True,
            order_id="OID-1", residual="cancel_accepted"):
    if remaining is None:
        remaining = requested - filled
    if outcome is None:
        outcome = "filled" if filled == requested else ("partial" if filled else "no_fill")
    return {
        # 旧语义保持：已受理不等于全平；零成交分支可 success=False 但 accepted=True。
        "success": filled > 0,
        "error": None if filled else "no fill",
        "order": {"order_id": order_id, "status": "submitted" if accepted else "error"},
        "execution": {
            "accepted": accepted, "outcome": outcome,
            "requested_qty": requested, "position_qty_before": requested,
            "filled_qty": filled, "unfilled_qty": requested - filled,
            "remaining_qty": remaining, "order_id": order_id,
            "order_status": "FILLED_PART" if filled < requested else "FILLED_ALL",
            "residual_order_status": residual,
            "protection_rebuild_status": "attempted_unverified" if remaining else "not_applicable",
        },
    }


def _order(status="FILLED_ALL", order_id="OID-1", symbol="US.TEST"):
    return {"order_id": order_id, "code": symbol, "qty": 10,
            "filled_qty": 10 if status == "FILLED_ALL" else 3,
            "order_status": status, "trd_side": "SELL"}


def _endpoint(path):
    existing = {getattr(route, "path", None) for route in risk_routes.router.routes}
    if path not in existing:
        risk_routes.register(MagicMock(), MagicMock())
    for route in reversed(risk_routes.router.routes):
        if getattr(route, "path", None) == path:
            return route.endpoint
    raise AssertionError(path)


def _decode(response):
    return response.status_code, json.loads(response.body.decode())


@pytest.fixture(autouse=True)
def _control_fakes(monkeypatch):
    from app.web_dashboard import auth
    from app.playbook import pipeline
    monkeypatch.setattr(auth, "_read_env", lambda key, default="": "test-token")
    monkeypatch.setattr(pipeline, "load_playbook_open_symbols", lambda: set())
    monkeypatch.setattr(pipeline, "playbook_open_check", lambda symbol, pre: symbol in pre)


def _invoke_close(monkeypatch, snapshots, results, orders, include_playbook=False):
    ds = _FakeDS(snapshots)
    svc = _FakeManualService(results, orders)
    monkeypatch.setattr(risk_routes, "get_data_service", lambda: ds)
    import app.web_dashboard.manual_order_service as manual
    monkeypatch.setattr(manual, "get_manual_order_service", lambda: svc)
    response = asyncio.run(_endpoint("/api/risk/emergency-close")(_Request(include_playbook)))
    return _decode(response) + (svc,)


def test_partial_3_of_10_is_not_closed_or_flat(monkeypatch):
    status, body, svc = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]),
         _positions([{"code": "US.TEST", "qty": 7}])],
        {"US.TEST": _result(3, residual="cancel_accepted")},
        _orders([_order("CANCELLED_PART")]),
    )
    assert status == 200 and body["ok"] is True
    data = body["data"]
    assert svc.close_calls == [("US.TEST", 10)]
    assert data["accepted"] == 1 and data["closed"] == 0
    assert data["fully_flat"] is False and data["flat_verified"] is False
    assert data["outcomes"][0]["outcome"] == "partial"
    assert data["outcomes"][0]["filled_qty"] == 3
    assert data["outcomes"][0]["verified_remaining_qty"] == 7
    assert data["remaining_positions"] == [{"symbol": "US.TEST", "qty": 7, "status": "remaining"}]


def test_full_10_of_10_requires_flat_positions_and_terminal_orders(monkeypatch):
    status, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]), _positions([])],
        {"US.TEST": _result(10)}, _orders([_order("FILLED_ALL")]),
    )
    data = body["data"]
    assert status == 200 and data["closed"] == 1
    assert data["fully_flat"] is True and data["verification_status"] == "verified"
    assert data["outcomes"][0]["outcome"] == "closed"
    assert data["target_env"] == "REAL"
    assert data["order_verification"]["history_window_days"] == 90


def test_nonterminal_order_blocks_flat_even_when_position_is_zero(monkeypatch):
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]), _positions([])],
        {"US.TEST": _result(10)}, _orders([_order("SUBMITTED")]),
    )
    assert body["data"]["fully_flat"] is False
    assert body["data"]["unresolved_orders"][0]["order_status"] == "SUBMITTED"


def test_nonauthoritative_empty_positions_reject_before_any_close(monkeypatch):
    status, body, svc = _invoke_close(
        monkeypatch, [_positions([], authoritative=False, error="timeout")], {}, _orders(),
    )
    assert status == 503 and body["ok"] is False
    assert body["error"]["code"] == "POSITIONS_NOT_AUTHORITATIVE"
    assert body["data"]["fully_flat"] is False
    assert svc.close_calls == []


def test_final_position_query_timeout_is_unknown_not_success(monkeypatch):
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]),
         _positions([], authoritative=False, error="timeout")],
        {"US.TEST": _result(10)}, _orders([_order("FILLED_ALL")]),
    )
    data = body["data"]
    assert data["fully_flat"] is False and data["verification_status"] == "unknown"
    assert data["position_verification"]["authoritative"] is False


def test_final_order_query_timeout_blocks_flat(monkeypatch):
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]), _positions([])],
        {"US.TEST": _result(10)}, _orders(broker_ok=False, error="timeout"),
    )
    assert body["data"]["fully_flat"] is False
    assert body["data"]["order_verification"]["authoritative"] is False


def test_zero_fill_cancel_unconfirmed_is_explicit(monkeypatch):
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]),
         _positions([{"code": "US.TEST", "qty": 10}])],
        {"US.TEST": _result(0, residual="cancel_unconfirmed")},
        _orders([_order("SUBMITTED")]),
    )
    outcome = body["data"]["outcomes"][0]
    assert outcome["outcome"] == "unknown"  # 最终仍有仓，不能沿用 no_fill 猜状态
    assert outcome["residual_order_status"] == "cancel_unconfirmed"
    assert body["data"]["fully_flat"] is False


def test_same_symbol_playbook_skip_cannot_claim_real_account_flat(monkeypatch):
    from app.playbook import pipeline
    monkeypatch.setattr(pipeline, "load_playbook_open_symbols", lambda: {"US.TEST"})
    _, body, svc = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]),
         _positions([{"code": "US.TEST", "qty": 10}])], {}, _orders(),
    )
    assert svc.close_calls == []
    assert body["data"]["skipped_playbook"] == ["US.TEST"]
    assert body["data"]["fully_flat"] is False


def test_include_playbook_aborts_when_kill_switch_not_persisted(monkeypatch):
    from app.playbook import pipeline
    monkeypatch.setattr(pipeline, "load_playbook_open_symbols", lambda: {"US.TEST"})
    monkeypatch.setattr(emergency, "activate_kill_switch_result",
                        lambda reason: {"persisted": False, "error": "read failed"})
    status, body, svc = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}])],
        {"US.TEST": _result(10)}, _orders(), include_playbook=True,
    )
    assert status == 502 and body["error"]["code"] == "KILL_SWITCH_PERSIST_ERROR"
    assert body["data"]["fully_flat"] is False and svc.close_calls == []


def test_notification_failure_is_warning_not_false_delivery(monkeypatch):
    from app.playbook import pipeline
    monkeypatch.setattr(pipeline, "load_playbook_open_symbols", lambda: {"US.TEST"})
    monkeypatch.setattr(emergency, "activate_kill_switch_result", lambda reason: {
        "persisted": True, "notification_status": "request_failed", "ok": False,
    })
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]), _positions([])],
        {"US.TEST": _result(10)}, _orders([_order()]), include_playbook=True,
    )
    assert body["data"]["fully_flat"] is True
    assert body["data"]["kill_switch"]["notification_status"] == "request_failed"
    assert body["data"]["warnings"]


def test_rejected_outcome_cannot_be_washed_flat_by_external_position_change(monkeypatch):
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]), _positions([])],
        {"US.TEST": {"success": False, "error": "broker rejected"}}, _orders(),
    )
    data = body["data"]
    assert data["errors"] and data["outcomes"][0]["outcome"] == "rejected"
    assert data["fully_flat"] is False and data["flat_verified"] is False


def test_unparsable_final_position_qty_is_unknown_not_closed(monkeypatch):
    _, body, _ = _invoke_close(
        monkeypatch,
        [_positions([{"code": "US.TEST", "qty": 10}]),
         _positions([{"code": "US.TEST", "qty": "abc"}])],
        {"US.TEST": _result(10)}, _orders([_order()]),
    )
    outcome = body["data"]["outcomes"][0]
    assert outcome["outcome"] == "unknown"
    assert outcome["verified_remaining_qty"] is None
    assert body["data"]["fully_flat"] is False


def test_prior_day_active_order_blocks_flat_verification():
    prior = _order("SUBMITTED", order_id="GTC-OLD")
    prior["create_time"] = "2026-12-01 10:00:00"
    verified = risk_routes._apply_emergency_verification(
        [], [], [], _positions([]), _orders([prior]),
    )
    assert verified["fully_flat"] is False
    assert verified["unresolved_orders"][0]["order_id"] == "GTC-OLD"


def test_interleaved_requests_with_residual_cannot_pass_verification():
    outcomes = [
        risk_routes._close_execution_receipt("US.TEST", 10, _result(10, order_id="A")),
        risk_routes._close_execution_receipt("US.TEST", 10, _result(3, order_id="B")),
    ]
    verified = risk_routes._apply_emergency_verification(
        outcomes, [], ["US.TEST"], _positions([{"code": "US.TEST", "qty": 7}]),
        _orders([_order("FILLED_ALL", "A"), _order("CANCELLED_PART", "B")]),
    )
    assert verified["fully_flat"] is False
    assert verified["remaining_positions"][0]["qty"] == 7


def test_pause_persistence_failure_is_not_ok(monkeypatch):
    monkeypatch.setattr(emergency, "activate_kill_switch_result",
                        lambda reason: {"persisted": False, "notification_status": "not_requested"})
    status, body = _decode(asyncio.run(_endpoint("/api/risk/pause-trading")()))
    assert status == 502 and body["ok"] is False
    assert body["error"]["code"] == "KILL_SWITCH_PERSIST_ERROR"


def test_pause_persisted_with_notification_failure_is_explicit_partial(monkeypatch):
    monkeypatch.setattr(emergency, "activate_kill_switch_result", lambda reason: {
        "persisted": True, "notification_status": "request_failed", "ok": False,
    })
    monkeypatch.setattr(risk_routes, "get_data_service", lambda: _FakeDS([_positions([])]))
    status, body = _decode(asyncio.run(_endpoint("/api/risk/pause-trading")()))
    assert status == 200 and body["ok"] is True
    assert body["data"]["persisted"] is True and body["data"]["warning"]
    assert body["data"]["notification_status"] == "request_failed"


def test_pause_happy_path_has_no_warning(monkeypatch):
    monkeypatch.setattr(emergency, "activate_kill_switch_result", lambda reason: {
        "persisted": True, "notification_status": "requested_async", "ok": True,
    })
    monkeypatch.setattr(risk_routes, "get_data_service", lambda: _FakeDS([_positions([])]))
    status, body = _decode(asyncio.run(_endpoint("/api/risk/pause-trading")()))
    assert status == 200 and body["data"]["persisted"] is True
    assert body["data"]["warning"] is None


def test_resume_delete_failure_is_not_ok(monkeypatch):
    monkeypatch.setattr(emergency, "deactivate_kill_switch_result",
                        lambda: {"persisted": False, "error": "permission denied"})
    status, body = _decode(asyncio.run(_endpoint("/api/risk/resume-trading")()))
    assert status == 502 and body["ok"] is False


def test_structured_kill_switch_preserves_legacy_bool_and_distinguishes_notification(
        tmp_path, monkeypatch):
    flag = tmp_path / "KILL_SWITCH.flag"
    monkeypatch.setattr(emergency, "_KILL_SWITCH_FLAG", str(flag))
    import app.utils.critical_alerts as alerts
    monkeypatch.setattr(alerts, "send_critical", lambda *a, **kw: (_ for _ in ()).throw(
        RuntimeError("notification failed")))

    result = emergency.activate_kill_switch_result("test")
    assert result["persisted"] is True and result["ok"] is False
    assert result["notification_status"] == "request_failed" and flag.exists()
    # 旧布尔调用仍兼容；通知失败不会抹掉已经持久化的事实。
    assert emergency.activate_kill_switch("legacy") is False
    assert flag.exists()
    resumed = emergency.deactivate_kill_switch_result()
    assert resumed["ok"] is True and resumed["persisted"] is True and not flag.exists()


def test_resume_when_flag_is_already_absent_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(emergency, "_KILL_SWITCH_FLAG", str(tmp_path / "absent.flag"))
    result = emergency.deactivate_kill_switch_result()
    assert result["ok"] is True and result["persisted"] is True


def test_uncached_position_snapshot_preserves_authority_and_env(monkeypatch):
    ds = DataService()

    def broker_empty():
        return {"positions": [], "authoritative": True, "trd_env": "REAL",
                "as_of": "2026-12-16T10:00:00-05:00", "source": "broker", "error": None}

    monkeypatch.setattr(ds, "_fetch_positions_emergency", broker_empty)
    snapshot = asyncio.run(ds.get_positions_snapshot_uncached())
    assert snapshot["positions"] == [] and snapshot["authoritative"] is True
    assert snapshot["trd_env"] == "REAL" and snapshot["source"] == "broker"


def test_emergency_snapshot_does_not_combine_db_rows_with_another_requests_authority():
    ds = DataService()
    # 模拟另一个普通看板请求刚写入的全局闩；紧急快照不得读取它。
    ds._last_positions_authoritative = True
    ds._last_positions_env = "REAL"
    ds._last_positions_data_at = "2026-12-16T10:00:00-05:00"
    ds._get_env_ctx = lambda: (None, None, None)
    snapshot = ds._fetch_positions_emergency()
    assert snapshot["positions"] == [] and snapshot["authoritative"] is False
    assert snapshot["error"] == "broker_not_connected"


def test_emergency_snapshot_rejects_none_instead_of_calling_it_empty_broker_positions():
    import pandas as pd
    ds = DataService()
    broker = SimpleNamespace(position_list_query=lambda **kw: (0, None))
    svc = SimpleNamespace(_broker_ctx=broker)
    ds._get_env_ctx = lambda: (svc, "REAL", 0)
    assert ds._fetch_positions_emergency()["authoritative"] is False

    broker.position_list_query = lambda **kw: (0, pd.DataFrame())
    snapshot = ds._fetch_positions_emergency()
    assert snapshot["authoritative"] is True and snapshot["positions"] == []


def test_frontend_checks_http_and_business_ok():
    source = (Path(__file__).resolve().parents[2] /
              "app/web_dashboard/static/js/dashboard.js").read_text(encoding="utf-8")
    assert "if (!res.ok || !payload.ok)" in source
    assert "操作未确认成功" in source


@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
def test_frontend_rejects_business_error_without_real_network():
    source = (Path(__file__).resolve().parents[2] /
              "app/web_dashboard/static/js/dashboard.js").read_text(encoding="utf-8")
    import re
    match = re.search(r"(async function riskCmdPost\(action\) \{.*?\n    \})", source, re.DOTALL)
    assert match
    script = r"""
const vm = require('vm');
const fnSource = %s;
const context = {
  alert: () => {},
  fetch: async () => ({
    ok: true, status: 200,
    json: async () => ({ok: false, error: {message: 'persistence failed'}}),
  }),
};
vm.createContext(context);
vm.runInContext(fnSource, context);
(async () => {
  let rejected = false;
  try { await context.riskCmdPost('/fake'); } catch (error) {
    rejected = error.message === 'persistence failed';
  }
  if (!rejected) throw new Error('business error was not rejected');
})();
""" % json.dumps(match.group(1))
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
