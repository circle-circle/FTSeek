"""FLAT_ALL 全平结果必须基于最终仓位事实，而非 submit 未抛异常。"""
import inspect
from types import SimpleNamespace

import app.pipeline.order_executor as order_executor
import app.pipeline.position_monitor as position_monitor
import app.playbook.pipeline as playbook_pipeline
import app.risk.position_exit_monitor as exit_monitor_module
from app.core.models import ExitReason
from app.pipeline.position_monitor import _close_position_and_verify
from app.risk.position_exit_monitor import ExitMonitor


class FakeStore:
    def __init__(self, position):
        self.position = position
        self.error = None

    def get(self, _symbol):
        if self.error:
            raise self.error
        return self.position

    def remove(self, _symbol):
        self.position = None


def _fixture():
    position = SimpleNamespace(
        symbol="US.NVDA",
        metadata={"_close_fail_count": 1},
        avg_entry_price=148.13,
        size=39,
    )
    store = FakeStore(position)
    scheduler = SimpleNamespace(position_store=store)
    return position, store, scheduler


def test_first_submit_failure_with_position_remaining_is_not_success(monkeypatch):
    position, store, scheduler = _fixture()

    def first_submit_fails(*_args):
        # 复现 12-03 NVDA (1/5)：内部吞错、未 blocked、仓位仍在。
        return None

    monkeypatch.setattr(order_executor, "_close_position", first_submit_fails)
    assert _close_position_and_verify(scheduler, position, 148.0, ExitReason.HARD_STOP) is False
    assert store.position is position


def test_unconfirmed_close_with_position_remaining_is_not_success(monkeypatch):
    position, store, scheduler = _fixture()
    monkeypatch.setattr(order_executor, "_close_position", lambda *_args: None)
    assert _close_position_and_verify(scheduler, position, 148.0, ExitReason.HARD_STOP) is False


def test_close_blocked_is_failure_even_if_store_was_cleaned(monkeypatch):
    position, store, scheduler = _fixture()
    position.metadata["_close_blocked"] = True
    position.metadata["_close_blocked_reason"] = "five rejected submissions"

    def blocked_close(*_args):
        store.remove(position.symbol)

    monkeypatch.setattr(order_executor, "_close_position", blocked_close)
    assert _close_position_and_verify(scheduler, position, 148.0, ExitReason.HARD_STOP) is False


def test_confirmed_close_with_position_removed_is_success(monkeypatch):
    position, store, scheduler = _fixture()

    def confirmed_close(*_args):
        store.remove(position.symbol)

    monkeypatch.setattr(order_executor, "_close_position", confirmed_close)
    assert _close_position_and_verify(scheduler, position, 148.0, ExitReason.HARD_STOP) is True


def test_broker_zero_convergence_is_success(monkeypatch):
    position, store, scheduler = _fixture()

    def broker_zero_close(*_args):
        position.metadata["_ghost_converged"] = True
        store.remove(position.symbol)

    monkeypatch.setattr(order_executor, "_close_position", broker_zero_close)
    assert _close_position_and_verify(scheduler, position, 148.0, ExitReason.HARD_STOP) is True


def test_position_store_read_failure_is_not_success(monkeypatch):
    position, store, scheduler = _fixture()
    store.error = RuntimeError("position store unavailable")
    monkeypatch.setattr(order_executor, "_close_position", lambda *_args: None)
    assert _close_position_and_verify(scheduler, position, 148.0, ExitReason.HARD_STOP) is False


def test_full_close_truth_gate_precedes_cooldown_and_partial_close_is_unchanged():
    source = inspect.getsource(position_monitor._check_positions)
    partial = "_partial_close_position(scheduler, pos, cp, close_qty, er)"
    gate = "if not _close_position_and_verify(scheduler, pos, cp, er):"
    assert partial in source
    assert gate in source
    assert source.index(partial) < source.index(gate) < source.index("scheduler._set_cooldown")


def _flat_all_monitor(monkeypatch):
    monitor = ExitMonitor()
    monkeypatch.setattr(
        exit_monitor_module,
        "get_shared_kernel",
        lambda: SimpleNamespace(
            get_current_session=lambda: "normal",
            get_session_vol_ratio=lambda _session: 1.0,
        ),
    )
    monkeypatch.setattr(playbook_pipeline, "load_playbook_open_symbols", lambda: set())
    monitor._check_portfolio_drawdown = lambda _positions, _get_price: "FLAT_ALL"
    return monitor


def test_flat_all_first_submit_failure_does_not_latch(monkeypatch):
    position, _store, scheduler = _fixture()
    position.direction = "LONG"
    position.metadata.update({"source": "auto_main", "protection": "managed"})
    monkeypatch.setattr(order_executor, "_close_position", lambda *_args: None)
    monitor = _flat_all_monitor(monkeypatch)

    closed = monitor.scan_positions(
        [position],
        get_price_fn=lambda _symbol: 148.0,
        execute_close_fn=lambda pos, _reason: _close_position_and_verify(
            scheduler, pos, 148.0, ExitReason.HARD_STOP),
    )

    assert closed == []
    assert monitor._flat_all_last_triggered_ts == 0.0


def test_flat_all_confirmed_close_can_latch(monkeypatch):
    position, store, scheduler = _fixture()
    position.direction = "LONG"
    position.metadata.update({"source": "auto_main", "protection": "managed"})
    monkeypatch.setattr(
        order_executor,
        "_close_position",
        lambda *_args: store.remove(position.symbol),
    )
    monitor = _flat_all_monitor(monkeypatch)

    closed = monitor.scan_positions(
        [position],
        get_price_fn=lambda _symbol: 148.0,
        execute_close_fn=lambda pos, _reason: _close_position_and_verify(
            scheduler, pos, 148.0, ExitReason.HARD_STOP),
    )

    assert [item["symbol"] for item in closed] == ["US.NVDA"]
    assert monitor._flat_all_last_triggered_ts > 0.0
