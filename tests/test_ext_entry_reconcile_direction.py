"""首批A 回归 (2026-12-04 审计, DEB-20261204-ext-short-backfill-and-da-zero-bp-failclose §1 执行反例):
EXT 空头成交补录方向.

修前病灶 (隔离复现 /tmp/recheck_20261204/repro01_ext_short_backfill.py):
  卖空委托 7 股、成交 3 股 @101 后撤余量 (CANCELLED_PART, trd_side=SELL),
  `_reconcile_broker_entry_orders` 调 `_write_open_position` 不传 side ⇒ 默认 LONG,
  两表写多头、SL 95.95 (空头应 106.05); 既有记录只查 id 不比对方向, 重放不纠错也不报冲突.

修后契约 (本文件):
  1. SELL/SELL_SHORT 回执 → SHORT, SL 在上方; BUY → LONG, SL 在下方 (STOP_PCT=-5).
  2. 只按确认成交量入账 (3/7 ⇒ 3 股); 零成交不建仓.
  3. 同一回执重放幂等 (不重复入账).
  4. 未知/空方向、BUY_BACK (平空回执) ⇒ 显式对账冲突, 不写库.
  5. 既有记录方向与回执不符 ⇒ 显式冲突, 不自动改旧账.
  6. `_write_open_position` 拒绝非法方向 (写库前 ValueError).

全程桩回执 + 临时 SQLite, 零生产接触. 夹具自包含 (不依赖其他测试文件的 fixture).
"""
import json
import sqlite3
from datetime import datetime, timezone

import pytest

import scripts.extended_hours_entry_executor as ex


TODAY = "2026-12-04"
CREATE_TIME = f"{TODAY} 08:05:00"


class FakeFrame:
    def __init__(self, rows):
        self.rows = rows
        self.empty = not rows

    def iterrows(self):
        return iter(enumerate(self.rows))


class FakeTradeContext:
    def __init__(self, rows=None):
        self.rows = rows or []

    def order_list_query(self, **kwargs):
        return 0, FakeFrame(self.rows)

    def close(self):
        pass


def _create_db(path):
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE open_positions (
            symbol TEXT PRIMARY KEY, position_id TEXT, direction TEXT, size REAL,
            avg_entry_price REAL, entry_time TEXT, strategy_id TEXT, source TEXT,
            owner_strategy TEXT, owner TEXT, mode TEXT, account_type TEXT,
            trader_type TEXT, is_filled INTEGER, version INTEGER, updated_at TEXT,
            metadata_json TEXT, sync_status TEXT, initial_sl REAL, current_sl REAL,
            stop_loss_price REAL
        );
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT, symbol TEXT,
            direction TEXT, entry_time TEXT, exit_time TEXT, entry_price REAL,
            exit_price REAL, quantity REAL, realized_pnl REAL, pnl_pct REAL,
            exit_reason TEXT, holding_hours REAL, source_type TEXT,
            trade_mode TEXT, mode TEXT, owner_strategy TEXT, strategy_id TEXT,
            futu_order_id TEXT, close_futu_order_id TEXT, metadata_json TEXT,
            mfe_pct REAL, mae_pct REAL, max_drawdown REAL, created_at TEXT,
            config_version TEXT, entry_session TEXT, decision_id TEXT
        );
        """
    )
    connection.commit()
    connection.close()


def _receipt(order_id, symbol, trd_side, status="CANCELLED_PART", qty=7.0,
             dealt_qty=3.0, dealt_px=101.0, price=101.0):
    """券商原始回执行 (broker 键名, 经 lifecycle._order_row 归一)."""
    return {
        "order_id": order_id, "code": symbol, "trd_side": trd_side,
        "order_status": status, "qty": qty, "dealt_qty": dealt_qty,
        "dealt_avg_price": dealt_px if dealt_qty else 0.0, "price": price,
        "order_type": "NORMAL", "remark": "ext_entry",
        "create_time": CREATE_TIME, "update_time": CREATE_TIME,
    }


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    db_path = tmp_path / "entry.db"
    _create_db(db_path)
    monkeypatch.setattr(ex, "DB", db_path)
    # .env.us 漂移钉 (同 test_extended_hours_order_execution.py 的 hermetic 钉).
    monkeypatch.setattr(ex, "RESEARCH_ARM_ON", False)
    monkeypatch.setattr(ex, "SHORT_ALLOW", False)
    monkeypatch.setattr(ex, "ALLOW_SIM_ENTRY", True)
    monkeypatch.setattr(ex, "_now_et",
                        lambda: datetime(2026, 12, 4, 8, 5, tzinfo=timezone.utc))
    monkeypatch.setattr(ex, "_today_et", lambda: TODAY)
    monkeypatch.setattr(ex, "_prior_move_context", lambda *a, **k: {})
    monkeypatch.setattr(ex, "_ext_entry_risk_shadow", lambda *a, **k: None)
    return db_path


def _reconcile(rows, state=None):
    return ex._reconcile_broker_entry_orders(
        FakeTradeContext(rows), "SIMULATE", 19930823, "premarket",
        state=state if state is not None else {"version": 2, "opened_today": {}, "attempts": {}},
        today=TODAY,
    )


def _rows(db, sql, args=()):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _meta(db, order_id):
    raw = _rows(db, "SELECT metadata_json FROM trade_records WHERE futu_order_id=?",
                (order_id,))
    return json.loads(raw[0][0]) if raw else None


# ── 1. 核心反例: 卖空部分成交 3/7 @101 → 只补 3 股 SHORT, SL 在上方 ──

def test_short_partial_fill_backfills_short_with_sl_above(_hermetic):
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    active, conflicts = _reconcile(
        [_receipt("R1", "US.SHTCO", "SELL")], state=state)

    assert active == [] and conflicts == []
    pos = _rows(_hermetic,
                "SELECT direction, size, initial_sl, current_sl, stop_loss_price "
                "FROM open_positions WHERE symbol='US.SHTCO'")
    assert pos == [("SHORT", 3.0, 106.05, 106.05, 106.05)]
    tr = _rows(_hermetic,
               "SELECT direction, quantity, entry_price FROM trade_records "
               "WHERE futu_order_id='R1'")
    assert tr == [("SHORT", 3.0, 101.0)]
    meta = _meta(_hermetic, "R1")
    assert meta["direction"] == "SHORT"
    assert meta["stop_loss"] == 106.05
    pos_meta = json.loads(_rows(
        _hermetic, "SELECT metadata_json FROM open_positions WHERE symbol='US.SHTCO'")[0][0])
    assert pos_meta["direction"] == "SHORT" and pos_meta["stop_loss"] == 106.05
    attempt = state["attempts"][f"{TODAY}:US.SHTCO"]
    assert attempt["status"] == "opened"
    assert attempt["filled_qty"] == 3.0
    assert state["opened_today"][f"{TODAY}:premarket"] == 1


def test_long_fill_backfills_long_with_sl_below(_hermetic):
    active, conflicts = _reconcile([_receipt("R2", "US.LNGCO", "BUY")])
    assert active == [] and conflicts == []
    pos = _rows(_hermetic,
                "SELECT direction, size, initial_sl FROM open_positions "
                "WHERE symbol='US.LNGCO'")
    assert pos == [("LONG", 3.0, 95.95)]
    assert _meta(_hermetic, "R2")["stop_loss"] == 95.95


def test_sell_short_query_side_normalizes_to_short(_hermetic):
    """查询侧可能回 SELL_SHORT 表示 (DEB-20260923 §4.3): 同样归一为 SHORT."""
    _, conflicts = _reconcile([_receipt("R3", "US.SSQ", "SELL_SHORT")])
    assert conflicts == []
    pos = _rows(_hermetic,
                "SELECT direction, initial_sl FROM open_positions WHERE symbol='US.SSQ'")
    assert pos == [("SHORT", 106.05)]


# ── 2. 零成交不建仓 ──

def test_zero_fill_creates_no_position(_hermetic):
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    active, conflicts = _reconcile(
        [_receipt("R4", "US.ZEROF", "SELL", status="CANCELLED_ALL", dealt_qty=0.0)],
        state=state)
    assert active == [] and conflicts == []
    assert _rows(_hermetic, "SELECT COUNT(*) FROM open_positions") == [(0,)]
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(0,)]
    assert state["attempts"][f"{TODAY}:US.ZEROF"]["status"] == "failed"


# ── 3. 同一回执重放幂等 ──

def test_same_receipt_replay_is_idempotent(_hermetic):
    rows = [_receipt("R5", "US.REPLAY", "SELL")]
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    _, c1 = _reconcile(rows, state=state)
    _, c2 = _reconcile(rows, state=state)
    assert c1 == [] and c2 == []
    assert _rows(_hermetic, "SELECT COUNT(*) FROM open_positions") == [(1,)]
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(1,)]
    assert state["opened_today"][f"{TODAY}:premarket"] == 1
    assert state["attempts"][f"{TODAY}:US.REPLAY"]["status"] == "opened"


# ── 4. 未知方向 / 非开仓回执 ⇒ 显式冲突, 不写库 ──

@pytest.mark.parametrize("bad_side", ["", "WEIRD"])
def test_unknown_side_reports_conflict_without_write(_hermetic, bad_side):
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    active, conflicts = _reconcile(
        [_receipt("R6", "US.UNKNO", bad_side)], state=state)
    assert active == []
    assert len(conflicts) == 1
    assert conflicts[0]["error"] == f"reconcile_side_unknown:{bad_side or 'empty'}"
    assert _rows(_hermetic, "SELECT COUNT(*) FROM open_positions") == [(0,)]
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(0,)]
    attempt = state["attempts"][f"{TODAY}:US.UNKNO"]
    assert attempt["status"] == "reconcile_conflict"
    assert attempt["error"] == conflicts[0]["error"]


def test_buy_back_receipt_is_not_entry_conflict(_hermetic):
    """BUY_BACK = 平空回执, 不是开仓; 不得当成开多/开空入账."""
    _, conflicts = _reconcile([_receipt("R7", "US.BBACK", "BUY_BACK")])
    assert len(conflicts) == 1
    assert conflicts[0]["error"] == "reconcile_side_not_entry:BUY_BACK"
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(0,)]


# ── 5. 既有记录方向不符 ⇒ 冲突, 不自动改旧账 ──

def _seed_existing(db, order_id, symbol, direction, sl):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO trade_records (trade_date, symbol, direction, entry_time, "
        " entry_price, quantity, source_type, owner_strategy, futu_order_id, metadata_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (TODAY, symbol, direction, CREATE_TIME, 101.0, 3.0, "PLAYBOOK_SIM",
         "extended_hours_entry", order_id, json.dumps({"stop_loss": sl})))
    conn.execute(
        "INSERT INTO open_positions (symbol, position_id, direction, size, "
        " avg_entry_price, initial_sl, current_sl, stop_loss_price, metadata_json) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (symbol, "EXT-seeded", direction, 3.0, 101.0, sl, sl, sl,
         json.dumps({"stop_loss": sl})))
    conn.commit()
    conn.close()


def test_existing_wrong_direction_conflicts_without_rewrite(_hermetic):
    _seed_existing(_hermetic, "R8", "US.MISM", "LONG", 95.95)
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    _, conflicts = _reconcile([_receipt("R8", "US.MISM", "SELL")], state=state)
    assert len(conflicts) == 1
    assert conflicts[0]["error"] == "reconcile_direction_mismatch:record=LONG,receipt=SHORT"
    # 旧账逐字不动 (不自动纠错), 也不重复入账.
    assert _rows(_hermetic,
                 "SELECT direction, initial_sl FROM open_positions WHERE symbol='US.MISM'") \
        == [("LONG", 95.95)]
    assert _rows(_hermetic,
                 "SELECT direction FROM trade_records WHERE futu_order_id='R8'") \
        == [("LONG",)]
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(1,)]
    assert state["attempts"][f"{TODAY}:US.MISM"]["status"] == "reconcile_conflict"
    assert state["opened_today"] == {}


def test_existing_matching_short_record_skips_idempotently(_hermetic):
    _seed_existing(_hermetic, "R9", "US.OKSH", "SHORT", 106.05)
    state = {"version": 2, "opened_today": {}, "attempts": {}}
    _, conflicts = _reconcile([_receipt("R9", "US.OKSH", "SELL")], state=state)
    assert conflicts == []
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(1,)]
    assert state["attempts"][f"{TODAY}:US.OKSH"]["status"] == "opened"


# ── 6. 写入口方向校验 + legacy 全量扫描路径也传方向 ──

@pytest.mark.parametrize("bad_side", ["SIDEWAYS", "", None])
def test_write_open_position_rejects_invalid_side(_hermetic, bad_side):
    with pytest.raises(ValueError, match="invalid_entry_side"):
        ex._write_open_position(
            "US.BAD", 3.0, 101.0, 101.0, "premarket", {}, 0.0, 0.0,
            buy_order_id="R10", side=bad_side)
    assert _rows(_hermetic, "SELECT COUNT(*) FROM open_positions") == [(0,)]
    assert _rows(_hermetic, "SELECT COUNT(*) FROM trade_records") == [(0,)]


def test_legacy_full_scan_without_today_passes_side(_hermetic):
    """_execute 下单前安全闸不传 state/today (全量扫描): 方向同样必须来自回执."""
    active, conflicts = ex._reconcile_broker_entry_orders(
        FakeTradeContext([_receipt("R11", "US.LEGACY", "SELL")]),
        "SIMULATE", 19930823, "premarket",
    )
    assert active == [] and conflicts == []
    pos = _rows(_hermetic,
                "SELECT direction, initial_sl FROM open_positions WHERE symbol='US.LEGACY'")
    assert pos == [("SHORT", 106.05)]
