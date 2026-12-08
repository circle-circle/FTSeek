"""批次4d (2026-12-04) 审计 #16: 多腿出场逐订单估费回归.

修前反例 (/tmp/recheck_20261204 repro16): 限价部分成交 6@100.5 + 市价补单
4@100.5 = 两张独立出场订单, 各收一次最低佣金 $1.99。旧口径按总量 10 股
一次 estimate_round_trip → 只收一次最低佣金: 毛利 $5 净 +$0.93;
逐单口径净 −$1.07 (符号翻转)。

契约:
  - estimate_multi_leg_exit: 入场单一次 + 出场逐腿各一次; 零成交撤单不计一腿;
    腿量≠总量 / 有成交缺价 → None (调用方回退单订单口径, 不虚构);
  - close_flow: 有合法逐腿证据 → fee_breakdown.source='est_per_order';
    无证据/证据不足 → 原 'est' 口径; 估费失败绝不阻断平仓 (原 try/except 保留);
  - fees_source 列语义不变 ('est'), 消费方口径不受影响。

全部走内存 SQLite + 密封回调, 不触生产。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.execution.fee_model import estimate_multi_leg_exit, estimate_round_trip
from app.playbook.pipeline import _close_trade_record

DATE = "2026-12-04"  # SEC 费率 2026-04-04 档已生效
LEGS = [{"qty": 6, "price": 100.5}, {"qty": 4, "price": 100.5}]


# ── 纯函数层: repro16 数值钉 ──

def test_single_order_baseline_repro16():
    rt = estimate_round_trip(10, 100.0, 100.5, "LONG", trade_date=DATE, exit_date=DATE)
    assert rt["total"] == pytest.approx(4.0707, abs=1e-4)
    assert round(5.0 - rt["total"], 2) == 0.93  # 旧口径: 假盈利


def test_per_order_fees_repro16_sign_flip():
    ml = estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", LEGS,
                                 trade_date=DATE, exit_date=DATE)
    assert ml is not None
    assert ml["n_legs"] == 2
    assert ml["total"] == pytest.approx(6.0724, abs=1e-4)
    assert round(5.0 - ml["total"], 2) == -1.07  # 逐单口径: 真实净亏
    # 两张出场订单各收一次最低佣金
    assert ml["exit"]["commission"] == pytest.approx(3.98, abs=1e-4)
    assert ml["total"] > estimate_round_trip(
        10, 100.0, 100.5, "LONG", trade_date=DATE, exit_date=DATE)["total"]


def test_zero_fill_cancelled_leg_not_counted():
    legs = [{"qty": 6, "price": 100.5}, {"qty": 0, "price": 0}, {"qty": 4, "price": 100.5}]
    ml = estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", legs,
                                 trade_date=DATE, exit_date=DATE)
    assert ml["n_legs"] == 2
    assert ml["total"] == pytest.approx(6.0724, abs=1e-4)


def test_qty_mismatch_returns_none():
    assert estimate_multi_leg_exit(10, 100.0, 100.5, "LONG",
                                   [{"qty": 6, "price": 100.5}],
                                   trade_date=DATE, exit_date=DATE) is None


def test_filled_leg_missing_price_returns_none():
    legs = [{"qty": 6, "price": 100.5}, {"qty": 4, "price": 0}]
    assert estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", legs,
                                   trade_date=DATE, exit_date=DATE) is None


def test_empty_or_all_zero_legs_returns_none():
    assert estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", [],
                                   trade_date=DATE, exit_date=DATE) is None
    assert estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", [{"qty": 0, "price": 0}],
                                   trade_date=DATE, exit_date=DATE) is None


def test_single_leg_equals_round_trip():
    ml = estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", [{"qty": 10, "price": 100.5}],
                                 trade_date=DATE, exit_date=DATE)
    rt = estimate_round_trip(10, 100.0, 100.5, "LONG", trade_date=DATE, exit_date=DATE)
    assert ml["total"] == pytest.approx(rt["total"], abs=1e-4)


def test_short_direction_sides_symmetric():
    # SHORT: 入场腿=SELL (SEC/TAF 照收), 出场腿=BUY (无 SEC/TAF)
    legs = [{"qty": 6, "price": 99.5}, {"qty": 4, "price": 99.5}]
    ml = estimate_multi_leg_exit(10, 100.0, 99.5, "SHORT", legs,
                                 trade_date=DATE, exit_date=DATE)
    assert ml["entry"]["sec"] > 0 and ml["entry"]["taf"] > 0
    assert ml["exit"]["sec"] == 0 and ml["exit"]["taf"] == 0
    assert ml["exit"]["commission"] == pytest.approx(3.98, abs=1e-4)
    assert ml["total"] == pytest.approx(
        ml["entry"]["total"] + sum(f["total"] for f in ml["legs"]), abs=1e-4)


def test_leg_audit_fields_preserved():
    legs = [{"qty": 6, "price": 100.5, "order_id": "L1", "kind": "LIMIT"},
            {"qty": 4, "price": 100.5, "order_id": "M1", "kind": "MARKET"}]
    ml = estimate_multi_leg_exit(10, 100.0, 100.5, "LONG", legs,
                                 trade_date=DATE, exit_date=DATE)
    assert ml["legs"][0]["order_id"] == "L1" and ml["legs"][0]["kind"] == "LIMIT"
    assert ml["legs"][1]["order_id"] == "M1" and ml["legs"][1]["kind"] == "MARKET"


# ── 落账层: close_flow 集成 (密封回调, 沿用 test_playbook_pipeline 夹具模式) ──

@pytest.fixture(autouse=True)
def sealed_close_callbacks(monkeypatch):
    calls = []

    def module(name, **attributes):
        fake = ModuleType(name)
        fake.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, fake)

    def callback(name, result=None):
        return MagicMock(side_effect=lambda *a, **kw: (calls.append(name), result)[1])

    sync = SimpleNamespace(
        mark_closed_tombstone=callback("tombstone"),
        confirm_tombstone=callback("confirm"),
        request_immediate_sync=callback("sync"),
    )
    module("app.core.position_sync", get_us_position_sync=lambda: sync)
    module("app.playbook.exit_shadow", finalize_exit_shadow=callback("shadow"))
    module("app.playbook.reentry_tp_shadow", settle_on_close=callback("reentry"))
    acb = SimpleNamespace(record_trade_result=callback("acb"))
    pdt = SimpleNamespace(record_close=callback("pdt"))
    module("app.risk.absolute_circuit_breaker",
           get_absolute_circuit_breaker=lambda target_env="sim": acb,
           AbsoluteCircuitBreaker=object)
    module("app.risk.pdt_guard", get_pdt_guard=lambda: pdt)
    module("app.coordinator.manual_hold_registry", manual_hold_registry=SimpleNamespace(
        get_hold_info=lambda symbol: {}, unregister=callback("unregister")))
    module("app.analysis.trade_attribution", compute_attribution=callback(
        "attribution", SimpleNamespace(summary="sealed", improvement="sealed",
                                       to_dict=lambda: {"sealed": True})))
    push = SimpleNamespace(push=callback("push"), push_text=callback("push_text"))
    module("app.push", get_push_hub=lambda: push, trade_exit=lambda **kw: kw)
    monkeypatch.setattr("app.playbook.config.get_playbook_config", lambda: {
        "sl_burst_alert_enabled": False})
    return calls


@pytest.fixture
def conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, entry_price REAL,
            entry_time TEXT, quantity INTEGER, source_type TEXT, metadata_json TEXT,
            exit_price REAL, exit_time TEXT, exit_reason TEXT, realized_pnl REAL,
            pnl_pct REAL, fees_est REAL, pnl_net REAL, fees_source TEXT,
            net_pnl_pct REAL, holding_hours REAL, close_futu_order_id TEXT,
            mfe_pct REAL, mae_pct REAL, max_drawdown REAL)""")
    conn.execute("""
        CREATE TABLE playbook_instructions (
            id INTEGER PRIMARY KEY, outcome TEXT, exit_price REAL, exit_time TEXT,
            exit_reason TEXT, pnl REAL, pnl_pct REAL, holding_period_hours REAL,
            max_favorable_excursion REAL, max_adverse_excursion REAL)""")
    conn.execute("CREATE TABLE open_positions (symbol TEXT PRIMARY KEY, sync_status TEXT)")
    # repro16 仓: LONG 10@100, 出场加权价 100.5, 毛 +$5
    conn.execute(
        "INSERT INTO trade_records (id, symbol, direction, entry_price, quantity, "
        "source_type, metadata_json) VALUES (1, 'US.TEST', 'LONG', 100.0, 10, "
        "'PLAYBOOK_SIM', '{}')")
    conn.execute("INSERT INTO playbook_instructions (id, outcome) VALUES (1, 'holding')")
    conn.commit()
    try:
        yield conn
    finally:
        conn.close()


def _close(conn, **kw):
    return _close_trade_record(conn, trade_id=1, exit_price=100.5, exit_reason="SL_HIT",
                               pnl=5.0, pnl_pct=0.005, holding_hours=1.0, **kw)


def test_close_flow_per_order_with_legs(conn):
    assert _close(conn, exit_fill_legs=LEGS) is True
    row = conn.execute("SELECT fees_est, pnl_net, fees_source, metadata_json "
                       "FROM trade_records WHERE id=1").fetchone()
    assert row["fees_est"] == pytest.approx(6.07, abs=0.01)
    assert row["pnl_net"] == pytest.approx(-1.07, abs=0.01)
    assert row["fees_source"] == "est"  # 列语义不变
    fb = json.loads(row["metadata_json"])["fee_breakdown"]
    assert fb["source"] == "est_per_order"
    assert fb["n_legs"] == 2


def test_close_flow_fallback_without_legs(conn):
    assert _close(conn) is True
    row = conn.execute("SELECT fees_est, pnl_net, metadata_json "
                       "FROM trade_records WHERE id=1").fetchone()
    assert row["fees_est"] == pytest.approx(4.07, abs=0.01)
    assert row["pnl_net"] == pytest.approx(0.93, abs=0.01)
    assert json.loads(row["metadata_json"])["fee_breakdown"]["source"] == "est"


def test_close_flow_fallback_on_invalid_legs(conn):
    # 腿量对不上总量 → 回退单订单口径, 不虚构、不阻断
    assert _close(conn, exit_fill_legs=[{"qty": 6, "price": 100.5}]) is True
    row = conn.execute("SELECT fees_est, metadata_json FROM trade_records WHERE id=1").fetchone()
    assert row["fees_est"] == pytest.approx(4.07, abs=0.01)
    assert json.loads(row["metadata_json"])["fee_breakdown"]["source"] == "est"


def test_close_flow_zero_fill_leg_filtered(conn):
    legs = [{"qty": 6, "price": 100.5}, {"qty": 0, "price": 0}, {"qty": 4, "price": 100.5}]
    assert _close(conn, exit_fill_legs=legs) is True
    row = conn.execute("SELECT fees_est, metadata_json FROM trade_records WHERE id=1").fetchone()
    assert row["fees_est"] == pytest.approx(6.07, abs=0.01)
    fb = json.loads(row["metadata_json"])["fee_breakdown"]
    assert fb["source"] == "est_per_order" and fb["n_legs"] == 2


# ── 收口层: _book_playbook_exit_result 从 exit lifecycle ledger 读逐腿证据 ──

def _book_fixture(tmp_path):
    """文件库 + owner/decision/result + 双肢回执 (LIMIT 6@100.5 + MARKET 4@100.5)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    db_path = tmp_path / "ledger.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT, entry_price REAL,
            entry_time TEXT, quantity INTEGER, source_type TEXT, metadata_json TEXT,
            exit_price REAL, exit_time TEXT, exit_reason TEXT, realized_pnl REAL,
            pnl_pct REAL, fees_est REAL, pnl_net REAL, fees_source TEXT,
            net_pnl_pct REAL, holding_hours REAL, close_futu_order_id TEXT,
            futu_order_id TEXT, mfe_pct REAL, mae_pct REAL, max_drawdown REAL)""")
    conn.execute("""
        CREATE TABLE playbook_instructions (
            id INTEGER PRIMARY KEY, outcome TEXT, exit_price REAL, exit_time TEXT,
            exit_reason TEXT, pnl REAL, pnl_pct REAL, holding_period_hours REAL,
            max_favorable_excursion REAL, max_adverse_excursion REAL)""")
    conn.execute("CREATE TABLE open_positions (symbol TEXT PRIMARY KEY, sync_status TEXT)")
    entry_time = "2026-12-04T09:35:00-05:00"
    conn.execute(
        "INSERT INTO trade_records (id, symbol, direction, entry_price, entry_time, "
        "quantity, source_type, metadata_json, futu_order_id) "
        "VALUES (1, 'US.TEST', 'LONG', 100.0, ?, 10, 'PLAYBOOK_SIM', '{}', 'E1')",
        (entry_time,))
    conn.execute("INSERT INTO playbook_instructions (id, outcome) VALUES (1, 'holding')")
    conn.commit()
    owner = {"kind": "trade", "db_path": str(db_path), "trade_id": 1,
             "entry_time": entry_time, "entry_price": 100.0, "quantity": 10,
             "source_type": "PLAYBOOK_SIM", "symbol": "US.TEST", "direction": "LONG",
             "entry_order_id": "E1", "instruction_id": 1}
    decision = {"metadata": {}, "reason": "SL_HIT", "reference_price": 100.6,
                "holding_hours": 1.0}
    confirmed = datetime(2026, 12, 4, 10, 30, tzinfo=ZoneInfo("America/New_York"))
    result = {"success": True, "order_filled": True, "exit_state": "FILLED_UNBOOKED",
              "owner": owner, "decision": decision, "exit_intent_id": "IX-1",
              "filled_price": 100.5, "dealt_qty": 10,
              "price_source": "broker_weighted_deal", "futu_order_id": "M1",
              "confirmed_at": confirmed.timestamp(),
              "broker_qty_before": 10, "broker_qty_after": 0}
    return conn, result


def _dual_with_legs(leg_rows):
    ledger = SimpleNamespace(legs=lambda intent_id: leg_rows)
    lifecycle = SimpleNamespace(ledger=ledger)
    return SimpleNamespace(_exit_lifecycle=lambda: lifecycle,
                           acknowledge_close=lambda intent_id, receipt: True)


def test_book_exit_result_reads_ledger_legs(tmp_path):
    from app.playbook.pipeline import _book_playbook_exit_result
    conn, result = _book_fixture(tmp_path)
    legs = [
        {"sequence": 1, "kind": "LIMIT", "order_id": "L1", "state": "TERMINAL",
         "dealt_qty": 6, "dealt_amount": 603.0},
        {"sequence": 2, "kind": "MARKET", "order_id": "M1", "state": "TERMINAL",
         "dealt_qty": 4, "dealt_amount": 402.0},
    ]
    try:
        assert _book_playbook_exit_result(_dual_with_legs(legs), result, conn=conn) == 1
        row = conn.execute("SELECT fees_est, pnl_net, metadata_json "
                           "FROM trade_records WHERE id=1").fetchone()
        assert row["fees_est"] == pytest.approx(6.07, abs=0.01)
        assert row["pnl_net"] == pytest.approx(-1.07, abs=0.01)
        fb = json.loads(row["metadata_json"])["fee_breakdown"]
        assert fb["source"] == "est_per_order" and fb["n_legs"] == 2
        assert fb["legs"][0]["order_id"] == "L1" and fb["legs"][1]["order_id"] == "M1"
    finally:
        conn.close()


def test_book_exit_result_zero_fill_leg_excluded(tmp_path):
    from app.playbook.pipeline import _book_playbook_exit_result
    conn, result = _book_fixture(tmp_path)
    legs = [
        {"sequence": 1, "kind": "LIMIT", "order_id": "L1", "state": "TERMINAL",
         "dealt_qty": 6, "dealt_amount": 603.0},
        {"sequence": 2, "kind": "LIMIT", "order_id": "C1", "state": "TERMINAL",
         "dealt_qty": 0, "dealt_amount": 0.0},  # 零成交撤单不计一腿
        {"sequence": 3, "kind": "MARKET", "order_id": "M1", "state": "TERMINAL",
         "dealt_qty": 4, "dealt_amount": 402.0},
    ]
    try:
        assert _book_playbook_exit_result(_dual_with_legs(legs), result, conn=conn) == 1
        row = conn.execute("SELECT fees_est, metadata_json "
                           "FROM trade_records WHERE id=1").fetchone()
        assert row["fees_est"] == pytest.approx(6.07, abs=0.01)
        fb = json.loads(row["metadata_json"])["fee_breakdown"]
        assert fb["n_legs"] == 2
    finally:
        conn.close()


def test_book_exit_result_no_lifecycle_falls_back_open(tmp_path):
    """读不到腿证据 (旧 stub/异常) → 回退单订单口径, 落账不受阻."""
    from app.playbook.pipeline import _book_playbook_exit_result
    conn, result = _book_fixture(tmp_path)
    dual = SimpleNamespace(acknowledge_close=lambda intent_id, receipt: True)  # 无 _exit_lifecycle
    try:
        assert _book_playbook_exit_result(dual, result, conn=conn) == 1
        row = conn.execute("SELECT fees_est, pnl_net, metadata_json "
                           "FROM trade_records WHERE id=1").fetchone()
        assert row["fees_est"] == pytest.approx(4.07, abs=0.01)
        assert row["pnl_net"] == pytest.approx(0.93, abs=0.01)
        assert json.loads(row["metadata_json"])["fee_breakdown"]["source"] == "est"
    finally:
        conn.close()
