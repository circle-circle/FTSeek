"""REAL 手动保护单：数量、撤单终态与重启恢复的合同测试（假券商）。"""
import sqlite3
from pathlib import Path

import pandas as pd
import pytest
from futu import ModifyOrderOp, TrdEnv

from app.web_dashboard.manual_order_service import ManualOrder
from app.web_dashboard.order import executor as ex


class ProtectiveBroker:
    def __init__(self):
        self.orders = {"PARENT": {"order_id": "PARENT", "order_status": "FILLED_PART",
                                  "qty": 100, "dealt_qty": 30, "dealt_avg_price": 100.0}}
        self.placed = []
        self.cancel_calls = []
        self.position_qty = 30
        self.cancel_ret_ok = True
        self.cancel_terminal = True
        self.sequence = 0

    def place_order(self, **kwargs):
        self.sequence += 1
        kind = "SL" if kwargs.get("aux_price") is not None else "TP"
        order_id = f"{kind}-{self.sequence}"
        self.placed.append((order_id, kwargs))
        self.orders[order_id] = {"order_id": order_id, "order_status": "SUBMITTED",
                                 "qty": int(kwargs["qty"]), "dealt_qty": 0,
                                 "dealt_avg_price": 0.0}
        return 0, pd.DataFrame([{"order_id": order_id}])

    def modify_order(self, **kwargs):
        order_id = str(kwargs["order_id"])
        self.cancel_calls.append(order_id)
        if not self.cancel_ret_ok:
            return -1, "cancel rejected"
        if self.cancel_terminal:
            self.orders[order_id]["order_status"] = "CANCELLED_ALL"
        return 0, "accepted"

    def order_list_query(self, order_id=None, **kwargs):
        row = self.orders[str(order_id)]
        return 0, pd.DataFrame([row])

    def position_list_query(self, **kwargs):
        return 0, pd.DataFrame([{"code": "US.TEST", "qty": self.position_qty}])


class ProtectiveService:
    def __init__(self, tmp_path):
        self.broker = ProtectiveBroker()
        self._broker_ctx = self.broker
        self._connected = True
        self.path = Path(tmp_path) / "protection.db"
        conn = sqlite3.connect(self.path)
        conn.executescript("""
            CREATE TABLE open_positions (
                symbol TEXT PRIMARY KEY, direction TEXT, size REAL, avg_entry_price REAL,
                current_sl REAL, initial_tp REAL, entry_broker_order_id TEXT,
                sl_broker_order_id TEXT, tp_broker_order_id TEXT,
                sl_broker_order_qty INTEGER, tp_broker_order_qty INTEGER,
                protection_pending INTEGER, owner TEXT, account_type TEXT,
                sync_status TEXT, updated_at TEXT
            );
            INSERT INTO open_positions VALUES (
                'US.TEST','LONG',100,100,95,110,'PARENT',NULL,NULL,NULL,NULL,1,
                'manual','real','pending_sync','2026-12-18'
            );
        """)
        conn.commit()
        conn.close()

    def _db(self):
        return sqlite3.connect(self.path)

    def _ensure_sl_column(self):
        return None

    def _trd_env(self):
        return TrdEnv.REAL

    def _acc_id(self):
        return 1

    def _is_live(self):
        return True

    def _get_mode_label(self):
        return "live"

    def _cancel_broker_order(self, order_id):
        ret, _ = self.broker.modify_order(
            modify_order_op=ModifyOrderOp.CANCEL, order_id=order_id)
        return ret == 0


def _order(quantity):
    return ManualOrder(
        symbol="US.TEST", direction="LONG", action="BUY", quantity=quantity,
        order_type="LIMIT", price=100.0, reason="test", mode="live",
        stop_loss=95.0, take_profit=110.0, order_id="PARENT",
    )


def _db_row(service):
    conn = service._db()
    row = conn.execute(
        "SELECT sl_broker_order_id,tp_broker_order_id,"
        "sl_broker_order_qty,tp_broker_order_qty,protection_pending "
        "FROM open_positions WHERE symbol='US.TEST'"
    ).fetchone()
    conn.close()
    return row


@pytest.fixture(autouse=True)
def fast_cancel(monkeypatch):
    monkeypatch.setattr(ex.time, "sleep", lambda _seconds: None)


def test_partial_fill_30_to_100_replaces_to_full_coverage_without_duplicates(tmp_path):
    service = ProtectiveService(tmp_path)
    order = _order(30)
    assert ex.place_protective_stop(service, order) is True
    assert [(call[1]["qty"]) for call in service.broker.placed] == [30, 30]

    order.quantity = 100
    service.broker.position_qty = 100
    service.broker.orders["PARENT"].update(order_status="FILLED_ALL", dealt_qty=100)
    assert ex.place_protective_stop(service, order) is True

    quantities = [call[1]["qty"] for call in service.broker.placed]
    assert quantities == [30, 30, 100, 100]
    assert len(set(quantities)) == 2  # 数量字段未退化为常量/布尔
    assert _db_row(service)[:4] == ("SL-3", "TP-4", 100, 100)
    # 同量重复回报不新增保护单。
    assert ex.place_protective_stop(service, order) is True
    assert len(service.broker.placed) == 4


def test_cancel_accepted_without_terminal_preserves_old_ids_and_blocks_rebuild(tmp_path):
    service = ProtectiveService(tmp_path)
    order = _order(30)
    assert ex.place_protective_stop(service, order) is True
    old_ids = _db_row(service)[:2]

    service.broker.cancel_terminal = False  # ACK 成功但一直 CANCELLING/ACTIVE
    order.quantity = 100
    service.broker.position_qty = 100
    assert ex.place_protective_stop(service, order) is False

    assert len(service.broker.placed) == 2  # 没有新 STOP/LIMIT
    assert _db_row(service)[:4] == (*old_ids, 30, 30)
    assert _db_row(service)[4] == 1

    service.broker.cancel_terminal = True
    assert ex.place_protective_stop(service, order) is True
    assert [call[1]["qty"] for call in service.broker.placed][-2:] == [100, 100]


def test_restart_restores_parent_and_protection_quantities(tmp_path):
    service = ProtectiveService(tmp_path)
    order = _order(30)
    assert ex.place_protective_stop(service, order) is True
    ex._pending_protections.clear()

    restored = ex._restore_pending_protections(service)

    assert restored == 1
    recovered = ex._pending_protections["PARENT"]["order"]
    assert recovered._sl_order_qty == 30 and recovered._tp_order_qty == 30
    recovered.quantity = 100
    service.broker.position_qty = 100
    assert ex.place_protective_stop(service, recovered) is True
    assert [call[1]["qty"] for call in service.broker.placed][-2:] == [100, 100]
    ex._pending_protections.clear()
