"""RFC-225 SIM 隔夜跳空预算 canary：执行、恢复与合并簿记契约。"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app.execution.dual_broker import DualBrokerAdapter
from app.core.position_sync import merge_trade_attribution as _merge_attribution
from app.core.position_sync import upsert_external_close_trade_record as _external_close
from app.playbook import overnight_gap_budget as og
from app.playbook.pipeline import _book_playbook_exit_result

ET = ZoneInfo("America/New_York")


@pytest.fixture(autouse=True)
def sealed_close_callbacks(monkeypatch):
    """最终平仓的 post-commit 副作用全部密封，不触生产文件/推送/券商。"""
    def module(name, **attributes):
        fake = ModuleType(name)
        fake.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, fake)

    callback = lambda *a, **kw: None
    sync = SimpleNamespace(mark_closed_tombstone=callback, confirm_tombstone=callback,
                           request_immediate_sync=callback)
    module("app.core.position_sync", get_us_position_sync=lambda: sync)
    module("app.playbook.exit_shadow", finalize_exit_shadow=callback)
    module("app.playbook.reentry_tp_shadow", settle_on_close=callback)
    acb = SimpleNamespace(record_trade_result=callback)
    module("app.risk.absolute_circuit_breaker",
           get_absolute_circuit_breaker=lambda target_env="sim": acb,
           AbsoluteCircuitBreaker=object)
    module("app.risk.pdt_guard", get_pdt_guard=lambda: SimpleNamespace(record_close=callback))
    module("app.coordinator.manual_hold_registry", manual_hold_registry=SimpleNamespace(
        get_hold_info=lambda symbol: {}, unregister=callback))
    module("app.analysis.trade_attribution", compute_attribution=lambda **kw: SimpleNamespace(
        summary="sealed", improvement="sealed", to_dict=lambda: {"sealed": True}))
    push = SimpleNamespace(push=callback, push_text=callback)
    module("app.push", get_push_hub=lambda: push, trade_exit=lambda **kw: kw)
    monkeypatch.setattr("app.playbook.config.get_playbook_config", lambda: {
        "sl_burst_alert_enabled": False})


def _schema(db_path: Path, direction="LONG"):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, entry_price REAL,
            entry_time TEXT, quantity REAL, source_type TEXT, metadata_json TEXT,
            exit_price REAL, exit_time TEXT, exit_reason TEXT, realized_pnl REAL,
            pnl_pct REAL, fees_est REAL, pnl_net REAL, fees_source TEXT,
            net_pnl_pct REAL, holding_hours REAL, close_futu_order_id TEXT,
            futu_order_id TEXT, trade_date TEXT, decision_id TEXT,
            trace_id TEXT, signal_id TEXT, mode TEXT, trade_mode TEXT, created_at TEXT,
            mfe_pct REAL, mae_pct REAL, max_drawdown REAL)""")
    conn.execute("""
        CREATE TABLE playbook_instructions (
            id INTEGER PRIMARY KEY, outcome TEXT, exit_price REAL, exit_time TEXT,
            exit_reason TEXT, pnl REAL, pnl_pct REAL, holding_period_hours REAL,
            max_favorable_excursion REAL, max_adverse_excursion REAL)""")
    conn.execute("""
        CREATE TABLE open_positions (
            symbol TEXT PRIMARY KEY, direction TEXT, size REAL, avg_entry_price REAL,
            entry_time TEXT, sync_status TEXT, updated_at TEXT, is_partially_reduced INTEGER,
            entry_broker_order_id TEXT, owner_strategy TEXT)""")
    conn.execute("CREATE TABLE capital_state (id INTEGER PRIMARY KEY, trade_env INTEGER, current_equity REAL)")
    entry_time = "2026-12-08T09:35:00-05:00"
    conn.execute(
        "INSERT INTO trade_records (id,symbol,direction,entry_price,entry_time,quantity,"
        "source_type,metadata_json,futu_order_id,trade_date,decision_id) VALUES "
        "(1,'US.TEST',?,100.0,?,10,'PLAYBOOK_SIM','{}','E1','2026-12-08','DA-test')",
        (direction, entry_time))
    conn.execute("INSERT INTO playbook_instructions (id,outcome) VALUES (1,'holding')")
    conn.execute("INSERT INTO open_positions (symbol,direction,size,avg_entry_price,entry_time,"
                 "sync_status,is_partially_reduced) VALUES ('US.TEST',?,10,100.0,?,'synced',0)",
                 (direction, entry_time))
    conn.execute("INSERT INTO capital_state VALUES (1,1,10000.0)")
    conn.commit()
    return conn


def _row(conn):
    return dict(conn.execute("SELECT * FROM trade_records WHERE id=1").fetchone())


def _partial_request(conn, direction="LONG", trim=4, fill=90.0,
                     night="2026-12-08", intent_id="PARTIAL-1"):
    row = _row(conn)
    meta = json.loads(row["metadata_json"])
    owner = og.build_partial_owner(str(Path(conn.execute(
        "PRAGMA database_list").fetchone()[2]).resolve()), row, meta, trim, night)
    plan = {"rule_version": og.RULE_VERSION, "date_et": night,
            "qty_before": row["quantity"], "allowed_qty": row["quantity"] - trim,
            "trim_qty": trim, "budget_fraction": 0.0015, "reference_price": fill}
    decision = {"reason": og.REASON, "reference_price": fill,
                "metadata": {"overnight_gap_budget_canary": plan}, "holding_hours": 0.0}
    confirmed = datetime.fromisoformat(night).replace(hour=15, minute=40, tzinfo=ET).timestamp()
    result = {"success": True, "order_filled": True, "exit_state": "FILLED_UNBOOKED",
              "owner": owner, "decision": decision, "exit_intent_id": intent_id,
              "filled_price": fill, "dealt_qty": trim, "price_source": "broker_deal",
              "futu_order_id": "M1", "confirmed_at": confirmed,
              "broker_qty_before": 10, "broker_qty_after": 10 - trim}
    return result


def _dual(ack=True):
    lifecycle = SimpleNamespace(ledger=SimpleNamespace(legs=lambda intent_id: []))
    return SimpleNamespace(_exit_lifecycle=lambda: lifecycle,
                           acknowledge_close=MagicMock(return_value=ack))


def test_partial_book_preserves_open_trade_and_remaining_position(tmp_path):
    conn = _schema(tmp_path / "book.db")
    result = _partial_request(conn)
    dual = _dual()
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    row = _row(conn)
    assert row["quantity"] == 6 and row["exit_time"] is None and row["exit_price"] is None
    pos = dict(conn.execute("SELECT * FROM open_positions").fetchone())
    assert pos["size"] == 6 and pos["is_partially_reduced"] == 1
    assert conn.execute("SELECT outcome FROM playbook_instructions").fetchone()[0] == "holding"
    state = json.loads(row["metadata_json"])["overnight_gap_budget_canary"]
    assert state["completed_totals"]["qty"] == 4
    assert state["completed_totals"]["gross"] == -40
    assert state["completed_totals"]["fees_complete"] is True
    assert state["events"][0]["net_pnl"] < -40
    dual.acknowledge_close.assert_called_once()
    conn.close()


def test_partial_ack_retry_is_idempotent_after_quantity_changed(tmp_path):
    conn = _schema(tmp_path / "ack.db")
    result = _partial_request(conn)
    dual = _dual(ack=False)
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    before = json.dumps(_row(conn), sort_keys=True, default=str)
    # 第一次簿记已提交、ACK 失败；恢复时 owner.quantity=10 而 DB remaining=6。
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    assert json.dumps(_row(conn), sort_keys=True, default=str) == before
    assert dual.acknowledge_close.call_count == 2
    conn.close()


def test_final_close_combines_partial_pnl_fees_and_original_quantity(tmp_path):
    conn = _schema(tmp_path / "combined.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    full_owner = {
        "close_key": "entry:E1", "kind": "trade", "db_path": db_path,
        "trade_id": 1, "instruction_id": 1, "entry_order_id": "E1",
        "entry_time": row["entry_time"], "entry_price": 100.0, "quantity": 6,
        "source_type": "PLAYBOOK_SIM", "symbol": "US.TEST", "direction": "LONG",
    }
    decision = {"reason": "SL_INITIAL", "reference_price": 95.0,
                "metadata": json.loads(row["metadata_json"]), "holding_hours": 1.0}
    confirmed = datetime(2026, 12, 9, 10, 0, tzinfo=ET).timestamp()
    final = {"success": True, "order_filled": True, "exit_state": "FILLED_UNBOOKED",
             "owner": full_owner, "decision": decision, "exit_intent_id": "FULL-1",
             "filled_price": 95.0, "dealt_qty": 6, "price_source": "broker_deal",
             "futu_order_id": "M2", "confirmed_at": confirmed,
             "broker_qty_before": 6, "broker_qty_after": 0}
    dual = _dual()
    assert _book_playbook_exit_result(dual, final, conn=conn) == 1
    final_row = _row(conn)
    # 4@90 + 6@95: gross=-40-30=-70；加权 exit=93，quantity 恢复原始 10。
    assert final_row["quantity"] == 10
    assert final_row["exit_price"] == pytest.approx(93.0)
    assert final_row["realized_pnl"] == pytest.approx(-70.0)
    assert final_row["pnl_pct"] == pytest.approx(-0.07)
    assert final_row["pnl_net"] == pytest.approx(round(-70.0 - final_row["fees_est"], 2))
    from app.execution.fee_model import estimate_fee, estimate_round_trip
    expected_fees = (
        estimate_fee(10, 100.0, "BUY", trade_date="2026-12-08")["total"]
        + estimate_round_trip(4, 100.0, 90.0, "LONG", trade_date="2026-12-08",
                              exit_date="2026-12-08")["exit"]["total"]
        + estimate_round_trip(6, 100.0, 95.0, "LONG", trade_date="2026-12-08",
                              exit_date="2026-12-09")["exit"]["total"])
    naive_double_entry = (
        estimate_round_trip(4, 100.0, 90.0, "LONG")["total"]
        + estimate_round_trip(6, 100.0, 95.0, "LONG")["total"])
    assert final_row["fees_est"] == pytest.approx(expected_fees, abs=0.01)
    assert final_row["fees_est"] < naive_double_entry  # 同一入场最低佣金不得重复计
    inst = conn.execute("SELECT outcome,pnl,pnl_pct FROM playbook_instructions").fetchone()
    assert inst["outcome"] == "loss" and inst["pnl"] == final_row["pnl_net"]
    assert conn.execute("SELECT COUNT(*) FROM open_positions").fetchone()[0] == 0
    assert json.loads(final_row["metadata_json"])["exit_telemetry"]["partial_reductions_combined"] is True
    conn.close()


def test_short_partial_gross_sign(tmp_path):
    conn = _schema(tmp_path / "short.db", direction="SHORT")
    result = _partial_request(conn, direction="SHORT", fill=110.0)
    assert _book_playbook_exit_result(_dual(), result, conn=conn) == 0
    state = json.loads(_row(conn)["metadata_json"])["overnight_gap_budget_canary"]
    assert state["completed_totals"]["gross"] == -40
    assert _row(conn)["quantity"] == 6
    conn.close()


def test_two_partials_combine_with_one_original_entry_fee(tmp_path):
    from app.execution.fee_model import estimate_fee, estimate_round_trip
    conn = _schema(tmp_path / "two-partials.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    second = _partial_request(conn, trim=2, fill=92.0, night="2026-12-09",
                              intent_id="PARTIAL-2")
    assert _book_playbook_exit_result(_dual(), second, conn=conn) == 0
    row = _row(conn)
    assert row["quantity"] == 4
    current_fee = estimate_round_trip(4, 100.0, 94.0, "LONG", trade_date="2026-12-08",
                                      exit_date="2026-12-10")
    combined = og.combine_close_values(
        json.loads(row["metadata_json"]), 4, 94.0, -24.0, current_fee["total"],
        entry_price=100.0, direction="LONG", trade_date="2026-12-08",
        current_fee_breakdown=current_fee)
    assert combined["gross"] == -80  # -40 -16 -24
    expected = estimate_fee(10, 100.0, "BUY", trade_date="2026-12-08")["total"]
    for qty, price, day in ((4, 90.0, "2026-12-08"), (2, 92.0, "2026-12-09"),
                            (4, 94.0, "2026-12-10")):
        expected += estimate_round_trip(qty, 100.0, price, "LONG",
                                        trade_date="2026-12-08", exit_date=day)["exit"]["total"]
    assert combined["fees"] == pytest.approx(expected)
    assert combined["fee_totals"]["partial_exit_fees"] > 0
    conn.close()


def _kline(path: Path):
    bars = []
    end = date(2026, 12, 7)
    for i in range(61):
        day = (end - timedelta(days=60 - i)).isoformat()
        bars.append({"time": f"{day} 00:00:00", "open": 105.0 if i else 100.0,
                     "close": 100.0})
    path.write_text(json.dumps({"symbols": {"US.TEST": {"bars": bars}}}), encoding="utf-8")


def test_request_trim_window_budget_and_sim_scope(tmp_path, monkeypatch):
    conn = _schema(tmp_path / "request.db")
    row = _row(conn)
    kline = tmp_path / "k.json"
    _kline(kline)
    monkeypatch.setenv(og.ENV_FLAG, "1")
    dual = SimpleNamespace(close_position=MagicMock(return_value={
        "success": False, "order_filled": False, "exit_intent_id": "PENDING-1"}))
    now = datetime(2026, 12, 8, 15, 40, tzinfo=ET)
    result = og.request_trim(dual=dual, db_path=conn.execute(
        "PRAGMA database_list").fetchone()[2], row=row, meta={}, current_price=100.0,
        now_et=now, minutes_to_close=20, kline_path=kline)
    assert result["exit_intent_id"] == "PENDING-1"
    kwargs = dual.close_position.call_args.kwargs
    assert kwargs["target_env"] == "sim" and kwargs["session"] == "RTH"
    assert dual.close_position.call_args.args[1] == 7  # $15 / (100×5%) = 3，减 7
    assert kwargs["exit_owner"]["quantity"] == 10
    assert kwargs["exit_owner"]["reduce_quantity"] == 7
    assert kwargs["exit_decision"]["reason"] == og.REASON
    # 窗口外无第二次券商调用。
    assert og.request_trim(dual=dual, db_path=conn.execute(
        "PRAGMA database_list").fetchone()[2], row=row, meta={}, current_price=100.0,
        now_et=now, minutes_to_close=9, kline_path=kline) is None
    assert dual.close_position.call_count == 1
    conn.close()


def test_request_flag_off_and_non_sim_never_touch_db_or_broker(tmp_path, monkeypatch):
    monkeypatch.setenv(og.ENV_FLAG, "0")
    dual = SimpleNamespace(close_position=MagicMock())
    base = {"source_type": "PLAYBOOK_SIM", "decision_id": "DA-test"}
    for source, flag in (("PLAYBOOK_SIM", "0"), ("PLAYBOOK_LIVE", "1")):
        monkeypatch.setenv(og.ENV_FLAG, flag)
        row = dict(base, source_type=source)
        assert og.request_trim(dual=dual, db_path=str(tmp_path / "missing.db"), row=row,
                               meta={}, current_price=100, now_et=datetime.now(ET),
                               minutes_to_close=15) is None
    dual.close_position.assert_not_called()


class _Context:
    def __init__(self, direction="LONG", fill=90.0):
        self.direction = direction
        self.position_qty = 10 if direction == "LONG" else -10
        self.fill = fill
        self.orders = []
        self.rows = {}

    def position_list_query(self, **kwargs):
        return 0, pd.DataFrame([{"code": "US.TEST", "qty": self.position_qty,
                                 "position_side": self.direction}])

    def place_order(self, **kwargs):
        self.orders.append(kwargs)
        oid = str(len(self.orders))
        row = dict(kwargs, order_id=oid, order_status="FILLED_ALL",
                   dealt_qty=kwargs["qty"], dealt_avg_price=self.fill)
        self.rows[oid] = row
        return 0, pd.DataFrame([row])

    def order_list_query(self, order_id=None, **kwargs):
        return 0, pd.DataFrame([r for k, r in self.rows.items() if not order_id or k == order_id])

    def history_order_list_query(self, **kwargs):
        return 0, pd.DataFrame()


class _Clock:
    def __init__(self): self.now = 1800000000.0
    def time(self): return self.now
    def sleep(self, seconds): self.now += seconds


def _broker(tmp_path, ctx):
    broker = DualBrokerAdapter.__new__(DualBrokerAdapter)
    broker._exit_ledger_path = tmp_path / "exits.db"
    broker._sim_ctx = ctx
    broker._real_ctx = None
    broker.sim_account_id = "42"
    broker.real_account_id = "99"
    broker._sim_lock = threading.Lock()
    broker._real_lock = threading.Lock()
    broker._exit_clock = _Clock()
    return broker


@pytest.mark.parametrize("direction", ["LONG", "SHORT"])
def test_durable_partial_lifecycle_submits_only_trim_qty(tmp_path, direction):
    conn = _schema(tmp_path / f"life-{direction}.db", direction=direction)
    ctx = _Context(direction=direction, fill=90.0 if direction == "LONG" else 110.0)
    broker = _broker(tmp_path, ctx)
    result = _partial_request(conn, direction=direction,
                              fill=ctx.fill)
    row = _row(conn)
    owner = result["owner"]
    decision = result["decision"]
    response = broker.close_position("US.TEST", 4, direction, target_env="sim",
                                     exit_owner=owner, exit_decision=decision)
    assert response["success"] and response["dealt_qty"] == 4
    assert len(ctx.orders) == 1 and ctx.orders[0]["qty"] == 4
    persisted = broker._exit_lifecycle().ledger.get(response["exit_intent_id"])
    assert persisted["quantity"] == 4
    assert persisted["owner"]["quantity"] == 10
    assert persisted["owner"]["reduce_quantity"] == 4
    again = broker.close_position("US.TEST", 4, direction, target_env="sim",
                                  exit_owner=owner, exit_decision=decision)
    assert again["exit_intent_id"] == response["exit_intent_id"]
    assert len(ctx.orders) == 1
    conn.close()


def test_partial_lifecycle_hard_rejects_real_and_other_reason(tmp_path):
    conn = _schema(tmp_path / "reject.db")
    result = _partial_request(conn)
    broker = _broker(tmp_path, _Context())
    real = broker.close_position("US.TEST", 4, "LONG", target_env="real",
                                 exit_owner=result["owner"], exit_decision=result["decision"])
    assert not real["success"] and real["error"] == "exit_partial_scope_invalid"
    bad_decision = dict(result["decision"], reason="SL_INITIAL")
    bad = broker.close_position("US.TEST", 4, "LONG", target_env="sim",
                                exit_owner=result["owner"], exit_decision=bad_decision)
    assert not bad["success"] and bad["error"] == "exit_partial_scope_invalid"
    eth = broker.close_position("US.TEST", 4, "LONG", target_env="sim", session="ETH",
                                limit_price=100.0, exit_owner=result["owner"],
                                exit_decision=result["decision"])
    assert not eth["success"] and eth["error"] == "exit_partial_scope_invalid"
    assert broker._sim_ctx.orders == []
    conn.close()


def test_full_trim_is_not_relabelled_as_partial(tmp_path, monkeypatch):
    conn = _schema(tmp_path / "full-trim.db")
    conn.execute("UPDATE capital_state SET current_equity=100.0")
    conn.commit()
    kline = tmp_path / "k.json"
    _kline(kline)
    monkeypatch.setenv(og.ENV_FLAG, "1")
    dual = SimpleNamespace(close_position=MagicMock())
    with pytest.raises(ValueError, match="auto-full-close"):
        og.request_trim(dual=dual, db_path=conn.execute("PRAGMA database_list").fetchone()[2],
                        row=_row(conn), meta={}, current_price=100.0,
                        now_et=datetime(2026, 12, 8, 15, 40, tzinfo=ET),
                        minutes_to_close=15, kline_path=kline)
    dual.close_position.assert_not_called()
    conn.close()


def test_partial_ack_replay_after_later_full_close_is_idempotent(tmp_path):
    conn = _schema(tmp_path / "ack-after-close.db")
    result = _partial_request(conn)
    dual = _dual(ack=False)
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    # 模拟 ACK 丢失后另一已确认全平落账；恢复旧 partial 不得重写或报错。
    meta = json.loads(_row(conn)["metadata_json"])
    conn.execute("UPDATE trade_records SET exit_time='2026-12-09T10:00:00-05:00',"
                 "exit_price=95.0,metadata_json=? WHERE id=1", (json.dumps(meta),))
    conn.commit()
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    assert dual.acknowledge_close.call_count == 2
    conn.close()


def test_position_sync_may_advance_open_position_before_booking(tmp_path):
    conn = _schema(tmp_path / "sync-first.db")
    result = _partial_request(conn)
    conn.execute("UPDATE open_positions SET size=6 WHERE symbol='US.TEST'")
    conn.commit()
    assert _book_playbook_exit_result(_dual(), result, conn=conn) == 0
    assert _row(conn)["quantity"] == 6
    assert conn.execute("SELECT size FROM open_positions").fetchone()[0] == 6
    conn.close()


def test_null_entry_order_and_fractional_quantity_do_not_wedge_booking(tmp_path):
    conn = _schema(tmp_path / "normalized.db")
    conn.execute("UPDATE trade_records SET futu_order_id=NULL,quantity=10.5")
    conn.execute("UPDATE open_positions SET size=10.5")
    conn.commit()
    result = _partial_request(conn)
    assert _book_playbook_exit_result(_dual(), result, conn=conn) == 0
    assert _row(conn)["quantity"] == pytest.approx(6.5)
    assert conn.execute("SELECT size FROM open_positions").fetchone()[0] == pytest.approx(6.5)
    conn.close()


def test_position_sync_adoption_identity_is_repaired_atomically(tmp_path):
    conn = _schema(tmp_path / "adopted-recovery.db")
    conn.execute(
        "UPDATE trade_records SET direction='SHORT',entry_price=49.67,quantity=80,"
        "entry_time='2026-12-17T09:50:21-05:00',futu_order_id='8474418' WHERE id=1")
    meta = json.loads(_row(conn)["metadata_json"])
    meta.update({"adopted": True, "adopt_origin": "position_sync", "playbook_instruction_id": 1})
    conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=1", (json.dumps(meta),))
    conn.execute(
        "UPDATE open_positions SET direction='SHORT',size=34,avg_entry_price=48.601,"
        "entry_time='2026-12-17T22:50:39.054627',entry_broker_order_id=NULL,"
        "owner_strategy='auto_main' WHERE symbol='US.TEST'")
    conn.commit()
    result = _partial_request(conn, direction="SHORT", trim=46, fill=50.46)
    dual = _dual()
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    row = _row(conn)
    assert row["quantity"] == 34
    pos = dict(conn.execute("SELECT * FROM open_positions").fetchone())
    assert pos["size"] == 34 and pos["is_partially_reduced"] == 1
    assert pos["entry_time"] == "2026-12-17T09:50:21-05:00"
    assert pos["avg_entry_price"] == 49.67
    assert pos["entry_broker_order_id"] == "8474418"
    assert pos["owner_strategy"] == "auto_main"
    # ACK 重放幂等：身份已修复且 intent 已入账，不重复费用或事件。
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    assert len(json.loads(_row(conn)["metadata_json"])["overnight_gap_budget_canary"]["events"]) == 1
    conn.close()


def test_matching_entry_order_allows_stale_projection_repair(tmp_path):
    conn = _schema(tmp_path / "order-anchored.db")
    conn.execute("UPDATE open_positions SET entry_broker_order_id='E1',avg_entry_price=90.0,"
                 "entry_time='2026-12-17T22:50:39' WHERE symbol='US.TEST'")
    conn.commit()
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    pos = dict(conn.execute("SELECT * FROM open_positions").fetchone())
    assert pos["entry_broker_order_id"] == "E1"
    assert pos["avg_entry_price"] == 100.0
    assert pos["entry_time"] == "2026-12-08T09:35:00-05:00"
    conn.close()


def test_conflicting_entry_order_rolls_back_identity_repair(tmp_path):
    conn = _schema(tmp_path / "order-conflict.db")
    conn.execute("UPDATE open_positions SET entry_broker_order_id='OTHER',avg_entry_price=90.0,"
                 "entry_time='2026-12-17T22:50:39' WHERE symbol='US.TEST'")
    conn.commit()
    with pytest.raises(ValueError, match="open_positions identity mismatch"):
        _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn)
    assert _row(conn)["quantity"] == 10
    assert dict(conn.execute("SELECT * FROM open_positions").fetchone())["entry_broker_order_id"] == "OTHER"
    conn.close()


def test_unproven_legacy_time_mismatch_still_fails_closed(tmp_path):
    conn = _schema(tmp_path / "legacy-mismatch.db")
    conn.execute("UPDATE open_positions SET entry_time='2026-12-17T22:50:39',"
                 "entry_broker_order_id=NULL WHERE symbol='US.TEST'")
    conn.commit()
    with pytest.raises(ValueError, match="open_positions identity mismatch"):
        _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn)
    assert _row(conn)["quantity"] == 10
    conn.close()


def test_adopted_row_with_wrong_instruction_link_still_fails_closed(tmp_path):
    conn = _schema(tmp_path / "wrong-adoption-link.db")
    conn.execute("UPDATE open_positions SET entry_time='2026-12-17T22:50:39',"
                 "entry_broker_order_id=NULL,owner_strategy='auto_main' WHERE symbol='US.TEST'")
    meta = json.loads(_row(conn)["metadata_json"])
    meta.update({"adopted": True, "adopt_origin": "position_sync", "playbook_instruction_id": 999})
    conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=1", (json.dumps(meta),))
    conn.commit()
    result = _partial_request(conn)
    result["owner"]["instruction_id"] = 1  # owner=1, metadata=999，禁止错链恢复
    with pytest.raises(ValueError, match="open_positions identity mismatch"):
        _book_playbook_exit_result(_dual(), result, conn=conn)
    assert _row(conn)["quantity"] == 10
    conn.close()


def test_adopted_row_with_empty_instruction_link_fails_closed(tmp_path):
    conn = _schema(tmp_path / "empty-adoption-link.db")
    conn.execute("UPDATE open_positions SET entry_time='2026-12-17T22:50:39',"
                 "entry_broker_order_id=NULL,owner_strategy='auto_main' WHERE symbol='US.TEST'")
    meta = json.loads(_row(conn)["metadata_json"])
    meta.update({"adopted": True, "adopt_origin": "position_sync"})
    meta.pop("playbook_instruction_id", None)
    conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=1", (json.dumps(meta),))
    conn.commit()
    result = _partial_request(conn)
    result["owner"]["instruction_id"] = None
    with pytest.raises(ValueError, match="open_positions identity mismatch"):
        _book_playbook_exit_result(_dual(), result, conn=conn)
    assert _row(conn)["quantity"] == 10
    conn.close()


def test_normal_partial_reduction_preserves_broker_weighted_cost(tmp_path):
    conn = _schema(tmp_path / "weighted-cost.db")
    conn.execute("UPDATE open_positions SET avg_entry_price=99.25 WHERE symbol='US.TEST'")
    conn.commit()
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    pos = dict(conn.execute("SELECT * FROM open_positions").fetchone())
    assert pos["avg_entry_price"] == 99.25
    assert pos["entry_time"] == "2026-12-08T09:35:00-05:00"
    conn.close()


def test_final_close_after_identity_repair_cleans_remaining_position(tmp_path):
    conn = _schema(tmp_path / "final-after-repair.db")
    conn.execute(
        "UPDATE trade_records SET direction='SHORT',entry_price=49.67,quantity=80,"
        "entry_time='2026-12-17T09:50:21-05:00',futu_order_id='8474418' WHERE id=1")
    meta = json.loads(_row(conn)["metadata_json"])
    meta.update({"adopted": True, "adopt_origin": "position_sync", "playbook_instruction_id": 1})
    conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=1", (json.dumps(meta),))
    conn.execute(
        "UPDATE open_positions SET direction='SHORT',size=34,avg_entry_price=48.601,"
        "entry_time='2026-12-17T22:50:39',entry_broker_order_id=NULL,"
        "owner_strategy='auto_main' WHERE symbol='US.TEST'")
    conn.commit()
    assert _book_playbook_exit_result(_dual(), _partial_request(
        conn, direction="SHORT", trim=46, fill=50.46), conn=conn) == 0
    row = _row(conn)
    full_owner = {
        "close_key": "entry:E1", "kind": "trade",
        "db_path": conn.execute("PRAGMA database_list").fetchone()[2],
        "trade_id": 1, "instruction_id": 1, "entry_order_id": "8474418",
        "entry_time": row["entry_time"], "entry_price": 49.67, "quantity": 34,
        "source_type": "PLAYBOOK_SIM", "symbol": "US.TEST", "direction": "SHORT",
    }
    final = {"success": True, "order_filled": True, "exit_state": "FILLED_UNBOOKED",
             "owner": full_owner, "decision": {"reason": "SL_INITIAL", "reference_price": 50.0,
             "metadata": json.loads(row["metadata_json"]), "holding_hours": 1.0},
             "exit_intent_id": "FULL-REPAIR", "filled_price": 50.0, "dealt_qty": 34,
             "price_source": "broker_deal", "futu_order_id": "M2",
             "confirmed_at": datetime(2026, 12, 17, 16, 0, tzinfo=ET).timestamp(),
             "broker_qty_before": 34, "broker_qty_after": 0}
    assert _book_playbook_exit_result(_dual(), final, conn=conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM open_positions").fetchone()[0] == 0
    conn.close()


def test_final_close_ack_replay_after_partial_combine(tmp_path):
    conn = _schema(tmp_path / "full-replay.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    owner = {"close_key": "entry:E1", "kind": "trade",
             "db_path": conn.execute("PRAGMA database_list").fetchone()[2],
             "trade_id": 1, "instruction_id": 1, "entry_order_id": "E1",
             "entry_time": row["entry_time"], "entry_price": 100.0, "quantity": 6,
             "source_type": "PLAYBOOK_SIM", "symbol": "US.TEST", "direction": "LONG"}
    decision = {"reason": "SL_INITIAL", "reference_price": 95.0,
                "metadata": json.loads(row["metadata_json"]), "holding_hours": 1.0}
    result = {"success": True, "order_filled": True, "exit_state": "FILLED_UNBOOKED",
              "owner": owner, "decision": decision, "exit_intent_id": "FULL-REPLAY",
              "filled_price": 95.0, "dealt_qty": 6, "price_source": "broker_deal",
              "futu_order_id": "M2", "confirmed_at": datetime(2026, 12, 9, 10, tzinfo=ET).timestamp()}
    dual = _dual(ack=False)
    assert _book_playbook_exit_result(dual, result, conn=conn) == 1
    before = json.dumps(_row(conn), sort_keys=True, default=str)
    assert _book_playbook_exit_result(dual, result, conn=conn) == 0
    assert json.dumps(_row(conn), sort_keys=True, default=str) == before
    assert dual.acknowledge_close.call_count == 2
    conn.close()


def test_external_close_after_partial_combines_gross_and_quantity(tmp_path):
    conn = _schema(tmp_path / "external.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    out = _external_close(
        conn, symbol="US.TEST", direction="LONG", entry_time="2026-12-08T09:35:00-05:00",
        entry_price=100.0, exit_price=95.0, quantity=6, realized_pnl=-30.0, pnl_pct=-0.05,
        trade_mode="simulate", created_at="2026-12-09T10:00:00-05:00",
        trace_id="trace", signal_id="signal", futu_order_id="E1", close_order_id="X1")
    assert out["action"] == "updated_open_trade"
    row = _row(conn)
    assert row["quantity"] == 10 and row["realized_pnl"] == -70
    assert row["exit_price"] == pytest.approx(93.0)
    conn.close()


def test_attribution_merge_preserves_partial_events(tmp_path):
    conn = _schema(tmp_path / "attribution-merge.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    db_path = conn.execute("PRAGMA database_list").fetchone()[2]
    result = _external_close(
        conn, symbol="US.TEST", direction="LONG", entry_time=row["entry_time"],
        entry_price=100.0, exit_price=95.0, quantity=10, actual_quantity=6,
        realized_pnl=-30.0, pnl_pct=-0.05, trade_mode="simulate",
        created_at="2026-12-10T10:00:00-05:00")
    assert result["action"] == "updated_open_trade"
    assert _merge_attribution(db_path, 1, {"summary": "test"}) is True
    final = _row(conn)
    meta = json.loads(final["metadata_json"])
    assert meta["attribution"] == {"summary": "test"}
    assert len(meta["overnight_gap_budget_canary"]["events"]) == 1
    assert final["quantity"] == 10 and final["realized_pnl"] == -70
    conn.close()


def test_external_close_replay_without_order_id_dedupes_after_partial(tmp_path):
    conn = _schema(tmp_path / "external-replay-no-order.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    kwargs = dict(
        symbol="US.TEST", direction="LONG", entry_time=row["entry_time"],
        entry_price=100.0, exit_price=95.0, quantity=6, actual_quantity=6,
        realized_pnl=-30.0, pnl_pct=-0.05, trade_mode="simulate",
        created_at="2026-12-10T10:00:00-05:00", close_order_id="X1")
    assert _external_close(conn, **kwargs)["action"] == "updated_open_trade"
    kwargs["close_order_id"] = None
    replay = _external_close(conn, **kwargs)
    assert replay["action"] == "duplicate_skip"
    assert conn.execute("SELECT COUNT(*) FROM trade_records").fetchone()[0] == 1
    assert _row(conn)["quantity"] == 10
    conn.close()


def test_kline_cache_reuses_same_file_version(tmp_path, monkeypatch):
    path = tmp_path / "cache.json"
    _kline(path)
    og._KLINE_CACHE.clear()
    real = og.load_kline
    calls = []
    monkeypatch.setattr(og, "load_kline", lambda p: calls.append(p) or real(p))
    og.cached_kline(path)
    og.cached_kline(path)
    assert len(calls) == 1
    og._KLINE_CACHE.clear()


def test_remaining_trade_without_intent_event_fails_closed(tmp_path):
    conn = _schema(tmp_path / "metadata-loss.db")
    result = _partial_request(conn)
    assert _book_playbook_exit_result(_dual(ack=False), result, conn=conn) == 0
    # 模拟 qty 已改但事件元数据被外部覆盖：不得把同一减仓 gross/fees 再加一次。
    conn.execute("UPDATE trade_records SET metadata_json='{}' WHERE id=1")
    conn.commit()
    with pytest.raises(ValueError, match="trade quantity conflict"):
        _book_playbook_exit_result(_dual(), result, conn=conn)
    conn.close()


def test_booked_position_never_trims_again_on_later_day(tmp_path, monkeypatch):
    conn = _schema(tmp_path / "lifetime-once.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    meta = json.loads(row["metadata_json"])
    monkeypatch.setenv(og.ENV_FLAG, "1")
    dual = SimpleNamespace(close_position=MagicMock())
    # 日期、行情和权益即使变化，已有 BOOKED/events 的原仓也不得再次进入计算/下单。
    result = og.request_trim(
        dual=dual, db_path=conn.execute("PRAGMA database_list").fetchone()[2],
        row=row, meta=meta, current_price=80.0,
        now_et=datetime(2026, 12, 10, 15, 40, tzinfo=ET), minutes_to_close=15,
        kline_path=tmp_path / "not-needed.json")
    assert result is None
    dual.close_position.assert_not_called()
    conn.close()


def _close_externally(conn, *, quantity=6, exit_price=95.0, realized=-30.0,
                      exit_time="2026-12-10T10:00:00-05:00"):
    conn.execute(
        "UPDATE trade_records SET quantity=?,exit_price=?,exit_time=?,realized_pnl=?,"
        "pnl_pct=?,exit_reason='external_close',fees_est=NULL,pnl_net=NULL WHERE id=1",
        (quantity, exit_price, exit_time, realized, realized / (100.0 * quantity)))
    conn.execute("DELETE FROM open_positions")
    conn.commit()


def test_external_close_uses_actual_qty_not_stale_memory(tmp_path):
    conn = _schema(tmp_path / "actual-qty.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    # 调用方仍可能带着 stale memory quantity=10；actual_quantity=6 才是剩余腿。
    result = _external_close(
        conn, symbol="US.TEST", direction="LONG", entry_time=row["entry_time"],
        entry_price=100.0, exit_price=95.0, quantity=10, actual_quantity=6,
        realized_pnl=-30.0, pnl_pct=-0.05, trade_mode="simulate",
        created_at="2026-12-10T10:00:00-05:00")
    assert result["action"] == "updated_open_trade"
    final = _row(conn)
    assert final["quantity"] == 10
    assert final["exit_price"] == pytest.approx(93.0)
    assert final["realized_pnl"] == pytest.approx(-70.0)
    assert final["pnl_pct"] == pytest.approx(-0.07)
    conn.close()


def test_external_close_partial_missing_actual_qty_fails_closed(tmp_path):
    conn = _schema(tmp_path / "missing-actual.db")
    assert _book_playbook_exit_result(_dual(), _partial_request(conn), conn=conn) == 0
    row = _row(conn)
    result = _external_close(
        conn, symbol="US.TEST", direction="LONG", entry_time=row["entry_time"],
        entry_price=100.0, exit_price=95.0, quantity=10, actual_quantity=None,
        realized_pnl=-30.0, pnl_pct=-0.05, trade_mode="simulate",
        created_at="2026-12-10T10:00:00-05:00")
    assert result["action"] == "blocked_missing_exit_qty"
    unchanged = _row(conn)
    assert unchanged["quantity"] == 6 and unchanged["exit_time"] is None
    assert unchanged["exit_reason"] == "external_close_reconcile_blocked"
    conn.close()


def test_external_close_uses_savepoint_inside_caller_transaction(tmp_path):
    conn = _schema(tmp_path / "savepoint.db")
    conn.execute("BEGIN")
    result = _external_close(
        conn, symbol="US.TEST", direction="LONG",
        entry_time="2026-12-08T09:35:00-05:00", entry_price=100.0,
        exit_price=95.0, quantity=10, realized_pnl=-50.0, pnl_pct=-0.05,
        trade_mode="simulate", created_at="2026-12-10T10:00:00-05:00")
    assert result["action"] == "updated_open_trade"
    conn.rollback()
    assert _row(conn)["exit_time"] is None  # 内层 savepoint 不得提交调用方事务
    conn.close()


def test_partial_after_external_close_recovers_closed_trade(tmp_path):
    conn = _schema(tmp_path / "late-partial.db")
    result = _partial_request(conn)  # owner quantity=10，成交发生在外部平仓之前
    _close_externally(conn)
    assert _book_playbook_exit_result(_dual(), result, conn=conn) == 0
    final = _row(conn)
    assert final["quantity"] == 10
    assert final["exit_price"] == pytest.approx(93.0)
    assert final["realized_pnl"] == pytest.approx(-70.0)
    assert final["pnl_pct"] == pytest.approx(-0.07)
    assert final["exit_reason"] == "external_close"
    assert final["fees_est"] is None and final["pnl_net"] is None  # 不伪造费用/净额
    state = json.loads(final["metadata_json"])["overnight_gap_budget_canary"]
    assert state["status"] == "BOOKED" and len(state["events"]) == 1
    before = json.dumps(final, sort_keys=True, default=str)
    assert _book_playbook_exit_result(_dual(), result, conn=conn) == 0
    assert json.dumps(_row(conn), sort_keys=True, default=str) == before
    conn.close()


def test_partial_after_external_close_quantity_mismatch_fails_closed(tmp_path):
    conn = _schema(tmp_path / "late-partial-bad-qty.db")
    result = _partial_request(conn)
    _close_externally(conn, quantity=7)  # 外部平掉的不是 remaining=6
    with pytest.raises(ValueError, match="closed trade quantity conflict"):
        _book_playbook_exit_result(_dual(), result, conn=conn)
    final = _row(conn)
    assert final["quantity"] == 7 and final["exit_price"] == pytest.approx(95.0)
    assert json.loads(final["metadata_json"]).get("overnight_gap_budget_canary") is None
    conn.close()
