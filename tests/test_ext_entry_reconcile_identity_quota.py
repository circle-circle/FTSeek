"""EXT 补录的决策身份、券商时间与崩溃后日配额恢复。"""
import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import scripts.extended_hours_entry_executor as executor
from tests.test_extended_hours_order_execution import FakeTradeContext, _create_db


def _row(symbol="US.RVV", order_id="R1", session="premarket", side="BUY"):
    return {
        "order_id": order_id, "code": symbol, "order_status": "FILLED_ALL",
        "qty": 50, "dealt_qty": 50, "dealt_avg_price": 100.0, "price": 100.0,
        "remark": "ext_entry", "create_time": "2026-12-18 08:52:00",
        "updated_time": "2026-12-18 08:52:00", "trd_side": side,
    }


def _setup(tmp_path, monkeypatch):
    path = tmp_path / "ext.db"
    _create_db(path)
    monkeypatch.setattr(executor, "DB", path)
    monkeypatch.setattr(executor, "SHADOW_DIR", tmp_path / "shadow")
    monkeypatch.setattr(executor, "_now_et", lambda: datetime(
        2026, 12, 18, 8, 57, tzinfo=ZoneInfo("America/New_York")))
    return path


def _trade_meta(path, order_id="R1"):
    conn = sqlite3.connect(path)
    row = conn.execute(
        "SELECT entry_time,decision_id,metadata_json FROM trade_records WHERE futu_order_id=?",
        (order_id,),
    ).fetchone()
    conn.close()
    return row[0], row[1], json.loads(row[2])


def test_backfill_restores_research_identity_broker_time_and_quota(tmp_path, monkeypatch):
    path = _setup(tmp_path, monkeypatch)
    state = {"version": 2, "opened_today": {}, "attempts": {
        "2026-12-18:US.RVV": {
            "status": "reserved",
            "decision_snapshot": {
                "decision_id": "EXT-2026-12-18-US.RVV-premarket",
                "decision_time": "2026-12-18T08:50:00-05:00",
                "session": "premarket", "symbol": "US.RVV", "side": "LONG",
                "qty": 50, "decision_price": 100.0, "order_price": 100.0,
                "grade": "A", "structure": "momentum",
                "gate_mode": "research_momentum", "research_source": "rank",
            },
        }
    }}
    context = FakeTradeContext(rows=[_row()])

    active, conflicts = executor._reconcile_broker_entry_orders(
        context, "SIMULATE", 1, "premarket", state=state, today="2026-12-18")

    assert active == [] and conflicts == []
    entry_time, decision_id, meta = _trade_meta(path)
    assert entry_time.startswith("2026-12-18T08:52:00-05:00")
    assert not entry_time.startswith("2026-12-18T08:57")
    assert meta["entry_time_source"] == "broker_create_time"
    assert meta["entry_grade"] == "A"
    assert meta["gate_mode"] == "research_momentum"
    assert meta["research_source"] == "rank"
    assert decision_id == "EXT-2026-12-18-US.RVV-premarket"

    # 模拟 trade_records 已 commit、JSON 未保存后崩溃：从账本而非 JSON 恢复计数。
    state["opened_today"] = {}
    executor._rebuild_opened_today_from_ledger(state, "2026-12-18")
    assert state["opened_today"] == {"2026-12-18:premarket": 1}
    executor._reconcile_broker_entry_orders(
        context, "SIMULATE", 1, "premarket", state=state, today="2026-12-18")
    executor._rebuild_opened_today_from_ledger(state, "2026-12-18")
    assert state["opened_today"] == {"2026-12-18:premarket": 1}


def test_backfill_without_snapshot_is_unattributed_not_fake_strict_b(tmp_path, monkeypatch):
    path = _setup(tmp_path, monkeypatch)
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    context = FakeTradeContext(rows=[_row(symbol="US.OTH", order_id="R2")])

    executor._reconcile_broker_entry_orders(
        context, "SIMULATE", 1, "premarket", state=state, today="2026-12-18")

    _, decision_id, meta = _trade_meta(path, "R2")
    assert meta["entry_grade"] == "recovered_unattributed"
    assert meta["gate_mode"] == "recovered_unattributed"
    assert decision_id is None


def test_backfill_snapshot_side_conflict_fails_closed(tmp_path, monkeypatch):
    path = _setup(tmp_path, monkeypatch)
    state = {"version": 2, "opened_today": {}, "attempts": {
        "2026-12-18:US.RVV": {"decision_snapshot": {
            "symbol": "US.RVV", "side": "SHORT", "session": "premarket",
            "grade": "A", "gate_mode": "research_momentum",
        }}
    }}
    context = FakeTradeContext(rows=[_row()])

    _, conflicts = executor._reconcile_broker_entry_orders(
        context, "SIMULATE", 1, "premarket", state=state, today="2026-12-18")

    assert conflicts[0]["error"] == "decision_snapshot_broker_identity_conflict"
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM trade_records").fetchone()[0] == 0
    conn.close()


def test_quota_rebuild_deduplicates_order_ids(tmp_path, monkeypatch):
    path = _setup(tmp_path, monkeypatch)
    conn = sqlite3.connect(path)
    for trade_id, order_id in ((1, "DUP"), (2, "DUP"), (3, None)):
        conn.execute(
            "INSERT INTO trade_records (trade_date,symbol,direction,entry_time,entry_price,"
            "quantity,source_type,trade_mode,owner_strategy,futu_order_id,entry_session) "
            "VALUES ('2026-12-18','US.RVV','LONG','2026-12-18T08:52:00-05:00',100,50,"
            "'PLAYBOOK_SIM','simulate','extended_hours_entry',?,'premarket')",
            (order_id,),
        )
    conn.commit()
    conn.close()
    state = {"opened_today": {"2026-12-18:premarket": 0}}

    executor._rebuild_opened_today_from_ledger(state, "2026-12-18")

    assert state["opened_today"] == {"2026-12-18:premarket": 2}


def test_quota_rebuild_uses_trade_date_when_broker_time_is_unknown(tmp_path, monkeypatch):
    path = _setup(tmp_path, monkeypatch)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO trade_records (trade_date,symbol,direction,entry_time,entry_price,"
        "quantity,source_type,trade_mode,owner_strategy,futu_order_id,entry_session) "
        "VALUES ('2026-12-18','US.RVV','LONG','',100,50,"
        "'PLAYBOOK_SIM','simulate','extended_hours_entry','UNKNOWN-TIME','premarket')")
    conn.commit()
    conn.close()
    state = {"opened_today": {}}

    executor._rebuild_opened_today_from_ledger(state, "2026-12-18")

    assert state["opened_today"] == {"2026-12-18:premarket": 1}


def test_quota_rebuild_ignores_ext_instruction_projection_rows(tmp_path, monkeypatch):
    path = _setup(tmp_path, monkeypatch)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO trade_records (trade_date,symbol,direction,entry_time,entry_price,"
        "quantity,source_type,trade_mode,owner_strategy,futu_order_id,entry_session) "
        "VALUES ('2026-12-18','US.RVV','LONG','2026-12-18T08:52:00-05:00',100,50,"
        "'PLAYBOOK_SIM','simulate','extended_hours_entry','REAL-FILL','premarket')")
    conn.execute(
        "CREATE TABLE playbook_instructions (id INTEGER PRIMARY KEY, decision_id TEXT, "
        "symbol TEXT, execution_state TEXT, executed INTEGER)")
    conn.executemany(
        "INSERT INTO playbook_instructions VALUES (?,?,?,?,?)",
        [
            (index, f"EXT-2026-12-18-US.RVV-premarket-{index}", "US.RVV", "BOOKED", 1)
            for index in range(1, 6)
        ],
    )
    conn.commit()
    conn.close()
    state = {"opened_today": {}}

    executor._rebuild_opened_today_from_ledger(state, "2026-12-18")

    # Five projected instructions still represent only the one real trade ledger fill.
    assert state["opened_today"] == {"2026-12-18:premarket": 1}
