"""UBER 31秒往返事件修复批契约 (2026-12-12, 用户批准; DEB-20261212-uber-roundtrip).

A: MARKET 兜底单注册 OrderTracker (原只注册 LIMIT → 成交无人追踪不入账无推送)
B: 外部平仓成交价取 dealt_avg_price (MARKET price=0) + 真幽灵判据认今日未平 trade
C: FLAT_ALL 触发经 hub 推送 RISK_ALERT
D: 入场时组合回撤态 record-only 仪器 (默认关)
E: 组合止损原因映射 HARD_STOP/RISK_CUT, 不冒 TRAILING_STOP
"""
import json
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
from tests.helpers.prod_db_seal import prod_db_seal  # noqa: F401
import pytest

from app.core.models import Direction, ExitReason


# ── E: 原因映射 ──────────────────────────────────────────────────────────────

def test_e_portfolio_reasons_not_trailing_stop():
    from app.pipeline.position_monitor import _EXIT_REASON_MAP
    assert _EXIT_REASON_MAP["PORTFOLIO_DRAWDOWN_HARD_STOP"] == ExitReason.HARD_STOP
    assert _EXIT_REASON_MAP["PORTFOLIO_DRAWDOWN_REDUCE"] == ExitReason.RISK_CUT
    # 既有映射不回归
    assert _EXIT_REASON_MAP["BREAKEVEN"] == ExitReason.BREAKEVEN_STOP
    assert _EXIT_REASON_MAP["TIME_EXIT"] == ExitReason.TIME_EXIT


# ── B①: 成交价取 dealt_avg_price ─────────────────────────────────────────────

def test_b_market_order_price_uses_dealt_avg():
    from app.core.position_sync import USPositionSync
    sync = USPositionSync.__new__(USPositionSync)
    df = pd.DataFrame([{
        "code": "US.UBER", "dealt_qty": 64.0, "dealt_avg_price": 60.58,
        "price": 0.0, "trd_side": "BUY", "order_id": "8459448",
        "create_time": "2026-12-11 09:54:46", "order_type": "MARKET", "remark": "",
    }])
    sync._futu_ctx = MagicMock()
    sync._futu_ctx.history_order_list_query.return_value = (0, df)
    out = sync._query_today_futu_orders()
    assert out["US.UBER"]["price"] == 60.58  # 原取 price=0 → 外部平仓检测恒假


def test_b_ghost_guard_predicate_recognizes_open_trade_today(tmp_path):
    """B② 判据 SQL: 今日补录未平 trade 存在 → 不得判真幽灵."""
    db = tmp_path / "t.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE trade_records (symbol TEXT, entry_time TEXT, exit_time TEXT)""")
    c.execute("INSERT INTO trade_records VALUES ('US.UBER','2026-12-11T09:54:06-05:00',NULL)")
    c.execute("INSERT INTO trade_records VALUES ('US.OLD','2026-12-11T09:00:00-05:00','2026-12-11T10:00:00-05:00')")
    c.commit(); c.close()
    q = ("SELECT 1 FROM trade_records WHERE symbol=? AND (exit_time IS NULL OR exit_time='') "
         "AND substr(entry_time,1,10)=? LIMIT 1")
    c = sqlite3.connect(db)
    assert c.execute(q, ("US.UBER", "2026-12-11")).fetchone() is not None
    assert c.execute(q, ("US.OLD", "2026-12-11")).fetchone() is None
    assert c.execute(q, ("US.UBER", "2026-12-10")).fetchone() is None
    c.close()


# ── C: FLAT_ALL 推送 ─────────────────────────────────────────────────────────

def test_c_flat_all_pushes_risk_alert():
    from app.risk.position_exit_monitor import ExitMonitor
    mon = ExitMonitor.__new__(ExitMonitor)
    mon._flat_all_last_triggered_ts = 0.0
    mon._reduce_50_last_triggered_ts = 0.0
    mon._flat_all_empty_episode_notified = False
    pos = SimpleNamespace(symbol="US.TEST", avg_entry_price=100.0, size=10,
                          direction=Direction.LONG)
    cs = MagicMock()
    cs._state.current_equity = 95.0
    cs._state.peak_equity = 100.0
    hub = MagicMock()
    with patch("app.risk.capital_safety.get_capital_safety_system", return_value=cs), \
         patch("app.push.get_push_hub", return_value=hub):
        action = mon._check_portfolio_drawdown([pos], lambda s: 96.0)
        assert action == "FLAT_ALL"
        assert hub.push.called
        msg = hub.push.call_args[0][0]
        assert "FLAT_ALL" in msg.title
        from app.push import Category, Level
        assert msg.category == Category.RISK_ALERT and msg.level == Level.HIGH
        # kimi 修复钉死: 实例级 30min 节流 — 冷却锁存未设时重复触发不得重复推送
        mon._flat_all_last_triggered_ts = 0.0
        mon._check_portfolio_drawdown([pos], lambda s: 96.0)
        assert hub.push.call_count == 1


def test_c_no_push_when_no_trigger():
    from app.risk.position_exit_monitor import ExitMonitor
    mon = ExitMonitor.__new__(ExitMonitor)
    mon._flat_all_last_triggered_ts = 0.0
    mon._reduce_50_last_triggered_ts = 0.0
    mon._flat_all_empty_episode_notified = False
    pos = SimpleNamespace(symbol="US.TEST", avg_entry_price=100.0, size=10,
                          direction=Direction.LONG)
    cs = MagicMock()
    cs._state.current_equity = 100.0
    cs._state.peak_equity = 100.0
    hub = MagicMock()
    with patch("app.risk.capital_safety.get_capital_safety_system", return_value=cs), \
         patch("app.push.get_push_hub", return_value=hub):
        action = mon._check_portfolio_drawdown([pos], lambda s: 100.5)
    assert action is None
    hub.push.assert_not_called()


# ── D: 入场组合态仪器 ────────────────────────────────────────────────────────

def test_d_flag_off_zero_side_effects(tmp_path, monkeypatch):
    monkeypatch.delenv("ENTRY_PORTFOLIO_STATE_SHADOW", raising=False)
    from app.playbook import playbook_service as ps
    with patch("app.core.paths.get_data_dir", return_value=tmp_path):
        ps._entry_portfolio_state_shadow("US.TEST", "sim")
    assert not (tmp_path / "shadow").exists()


def test_d_flag_on_records_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_PORTFOLIO_STATE_SHADOW", "1")
    db = tmp_path / "ftseek_us.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE capital_state (id INTEGER, drawdown_pct REAL,
        max_drawdown_pct REAL, current_equity REAL, peak_equity REAL,
        water_level TEXT, is_locked INTEGER, trade_env INTEGER)""")
    c.execute("INSERT INTO capital_state VALUES (1,-0.0429,-0.046,95712,99999,'green',0,1)")
    c.commit(); c.close()
    from app.playbook import playbook_service as ps
    with patch("app.core.paths.get_data_dir", return_value=tmp_path), \
         patch("app.core.paths.get_trade_records_db_for_arm", return_value=db):
        ps._entry_portfolio_state_shadow("US.UBER", "sim")
    lines = (tmp_path / "shadow" / "entry_portfolio_state_shadow.jsonl").read_text().splitlines()
    rec = json.loads(lines[0])
    assert rec["symbol"] == "US.UBER"
    assert rec["drawdown_pct"] == pytest.approx(-0.0429)
    assert rec["peak_equity"] == 99999 and rec["status"] == "OK"
    assert rec["db_path"] == str(db)


def test_d_real_uses_live_database(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_PORTFOLIO_STATE_SHADOW", "1")
    live_db = tmp_path / "ftseek_us_live.db"
    c = sqlite3.connect(live_db)
    c.execute("""CREATE TABLE capital_state (id INTEGER, drawdown_pct REAL,
        max_drawdown_pct REAL, current_equity REAL, peak_equity REAL,
        water_level TEXT, is_locked INTEGER, trade_env INTEGER)""")
    c.execute("INSERT INTO capital_state VALUES (1,-0.02,-0.03,98000,100000,'red',1,0)")
    c.commit(); c.close()
    from app.playbook import playbook_service as ps
    with patch("app.core.paths.get_data_dir", return_value=tmp_path), \
         patch("app.core.paths.get_trade_records_db_for_arm", return_value=live_db) as route:
        ps._entry_portfolio_state_shadow("US.UBER", "real")
    route.assert_called_once_with("real")
    rec = json.loads((tmp_path / "shadow" / "entry_portfolio_state_shadow.jsonl").read_text())
    assert rec["status"] == "OK" and rec["current_equity"] == 98000
    assert rec["db_path"].endswith("ftseek_us_live.db")


def test_d_exception_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_PORTFOLIO_STATE_SHADOW", "1")
    from app.playbook import playbook_service as ps
    with patch("app.core.paths.get_data_dir", side_effect=RuntimeError("boom")):
        ps._entry_portfolio_state_shadow("US.TEST", "sim")  # 不得抛出
    # 解析缝本身失败时允许零文件；数据库失败由下一用例钉 ERROR 行。
    db = tmp_path / "ftseek_us.db"
    sqlite3.connect(db).execute("CREATE TABLE capital_state (id INTEGER)").close()
    with patch("app.core.paths.get_data_dir", return_value=tmp_path), \
         patch("app.core.paths.get_trade_records_db_for_arm", return_value=db):
        ps._entry_portfolio_state_shadow("US.TEST", "sim")
    rec = json.loads((tmp_path / "shadow" / "entry_portfolio_state_shadow.jsonl").read_text())
    assert rec["status"] == "ERROR" and "error" in rec


# ── A: MARKET 兜底单注册 OrderTracker ────────────────────────────────────────

def test_a_market_fallback_registered_in_tracker(monkeypatch):
    import app.pipeline.order_executor as oe
    from app.core.models import Position

    tracker = MagicMock()
    scheduler = MagicMock()
    limit_res = SimpleNamespace(futu_order_id="L1", success=True)
    mkt_res = SimpleNamespace(futu_order_id="M1", success=True)
    scheduler.execution_engine.submit_order.side_effect = [limit_res, mkt_res]
    scheduler.execution_engine.broker_adapter.get_positions.return_value = [
        {"symbol": "US.TEST", "qty": 10, "position_side": "LONG"}]
    unconfirmed = pd.DataFrame([{"order_status": "SUBMITTED", "dealt_avg_price": 0}])
    empty = pd.DataFrame()

    def _order_query(*a, **kw):
        # 无 order_id = 未结订单清算检查 → 空; 有 order_id = 确认轮询 → 未确认
        if kw.get("order_id"):
            return (0, unconfirmed)
        return (0, empty)
    scheduler.execution_engine.broker_adapter.trade_ctx.order_list_query.side_effect = _order_query

    pos = SimpleNamespace(symbol="US.TEST", direction=Direction.LONG, size=10,
                          signal_id="s1", metadata={}, avg_entry_price=100.0,
                          entry_price=100.0, current_sl=95.0, initial_sl=95.0)
    scheduler.position_store.has.return_value = True
    scheduler.position_store.get.return_value = pos

    monkeypatch.setattr("app.playbook.pipeline.is_playbook_open_position", lambda s: False)
    monkeypatch.setattr(oe, "_verify_position_still_held", lambda s, p: True)
    monkeypatch.setattr("app.risk.order_tracker.get_order_tracker", lambda: tracker)
    monkeypatch.setattr("app.core.scheduler_triggers.get_market_phase",
                        lambda: __import__("app.core.scheduler_triggers", fromlist=["MarketPhase"]).MarketPhase.TRADING)
    monkeypatch.setattr(oe, "_resolve_trd_env", lambda s: "SIMULATE")
    monkeypatch.setattr(time, "sleep", lambda s: None)

    oe._close_position(scheduler, pos, 99.0, ExitReason.TRAILING_STOP)

    registered = [c.kwargs.get("futu_order_id") for c in tracker.register_order.call_args_list]
    assert "L1" in registered and "M1" in registered, registered  # 兜底单必须注册

@pytest.mark.usefixtures("prod_db_seal")
def test_a_market_confirmed_syncs_ledger_and_tracker(monkeypatch):
    """kimi 修复钉死: MARKET 快速确认成功 → 账本 close id 与 tracker FILLED 同步到 M1."""
    import app.pipeline.order_executor as oe

    tracker = MagicMock()
    scheduler = MagicMock()
    scheduler.execution_engine.submit_order.side_effect = [
        SimpleNamespace(futu_order_id="L1", success=True),
        SimpleNamespace(futu_order_id="M1", success=True)]
    scheduler.execution_engine.broker_adapter.get_positions.return_value = [
        {"symbol": "US.TEST", "qty": 10, "position_side": "LONG"}]
    unconfirmed = pd.DataFrame([{"order_status": "SUBMITTED", "dealt_avg_price": 0}])
    filled = pd.DataFrame([{"order_status": "FILLED_ALL", "dealt_avg_price": 60.58}])
    empty = pd.DataFrame()

    def _order_query(*a, **kw):
        oid = kw.get("order_id")
        if oid == "M1":
            return (0, filled)
        if oid:
            return (0, unconfirmed)
        return (0, empty)
    scheduler.execution_engine.broker_adapter.trade_ctx.order_list_query.side_effect = _order_query

    pos = SimpleNamespace(symbol="US.TEST", direction=Direction.LONG, size=10,
                          signal_id="s1", metadata={}, avg_entry_price=100.0,
                          entry_price=100.0, current_sl=95.0, initial_sl=95.0,
                          position_id=None, holding_hours=0.0, entry_time=None,
                          strategy_id="main_pipeline", futu_order_id="E1",
                          max_adverse_excursion=0.0, max_favorable_excursion=0.0)
    scheduler.position_store.has.return_value = True
    scheduler.position_store.get.return_value = pos

    monkeypatch.setattr("app.playbook.pipeline.is_playbook_open_position", lambda s: False)
    monkeypatch.setattr(oe, "_verify_position_still_held", lambda s, p: True)
    monkeypatch.setattr("app.risk.order_tracker.get_order_tracker", lambda: tracker)
    monkeypatch.setattr("app.core.scheduler_triggers.get_market_phase",
                        lambda: __import__("app.core.scheduler_triggers", fromlist=["MarketPhase"]).MarketPhase.TRADING)
    monkeypatch.setattr(oe, "_resolve_trd_env", lambda s: "SIMULATE")
    monkeypatch.setattr(time, "sleep", lambda s: None)

    oe._close_position(scheduler, pos, 99.0, ExitReason.TRAILING_STOP)

    assert pos.metadata.get("close_futu_order_id") == "M1"
    from app.risk.order_tracker import OrderState
    assert any(c.args[:2] == ("M1", OrderState.FILLED)
               for c in tracker.update_order_state.call_args_list)
