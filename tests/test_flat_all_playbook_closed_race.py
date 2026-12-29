"""MU FLAT_ALL 竞态：已平 Playbook 仓不得按旧内存重新进入组合止损。"""
from types import SimpleNamespace

import pytest

import app.playbook.pipeline as playbook_pipeline
import app.risk.position_exit_monitor as exit_monitor_module
from app.risk.position_exit_monitor import ExitMonitor


def _position(owner, source_type):
    return SimpleNamespace(
        symbol="US.MU", owner_strategy=owner,
        metadata={"source": "auto_main", "source_type": source_type, "protection": "managed"},
        direction="SHORT", avg_entry_price=741.398, size=7,
    )


def _monitor(monkeypatch):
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


@pytest.mark.parametrize("owner,source_type", [
    ("playbook_sim", "PLAYBOOK_SIM"),
    ("playbook_live", "PLAYBOOK_LIVE"),
    ("extended_hours_entry", "PLAYBOOK_SIM"),
    ("other", "ORB_ENGINE"),
])
def test_closed_playbook_position_never_reenters_flat_all(monkeypatch, owner, source_type):
    monitor = _monitor(monkeypatch)
    calls = []
    closed = monitor.scan_positions(
        [_position(owner, source_type)],
        get_price_fn=lambda _symbol: 739.4381,
        execute_close_fn=lambda position, _reason: calls.append(position.symbol) or True,
    )
    assert closed == []
    assert calls == [], "已平/自管仓不得再触发组合层平仓"


def test_regular_managed_position_still_closes(monkeypatch):
    monitor = _monitor(monkeypatch)
    position = _position("main_pipeline", "MAIN_PIPELINE")
    closed = monitor.scan_positions(
        [position], get_price_fn=lambda _symbol: 739.4381,
        execute_close_fn=lambda _position, _reason: True,
    )
    assert [item["symbol"] for item in closed] == ["US.MU"]
