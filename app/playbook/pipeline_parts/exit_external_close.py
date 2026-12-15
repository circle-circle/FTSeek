"""RFC-227/228 外部对账平仓 ACK 收口原语（从 pipeline.py 逐字迁移，零行为变更）。

2026-12-15 行数棘轮整改：d575e27ff 把本域两函数直接加进 pipeline.py
(3676→3771 > 3700 棘轮)，违反 DEB-20261008 §9.5「新增逻辑一律进新模块」。
本文件承接逐字迁移；pipeline.py 继续 re-export，外部 import 与 monkeypatch
（tests/test_exit_external_close_ack.py 的 pl._annotate_external_close_race /
pipeline._exit_already_booked_elsewhere 注入面）不变。
"""
from __future__ import annotations

import json


def _exit_already_booked_elsewhere(conn, owner, *, price, close_order_id=None) -> bool:
    """该 intent 的成交是否已被外部对账路径落账 (只核验, 不写)。

    position_sync 的 upsert_external_close_trade_record 会直接 UPDATE trade_records,
    但不写 metadata.exit_intent_id; 随后 pipeline 的 ack 撞上 close_flow 的
    「trade is already closed without this exit receipt」守卫, intent 永久停在
    FILLED_UNBOOKED ⇒ exit_symbol_busy 冻结该标的全部后续出场 (SL/TP/时间/因子全停摆)。

    身份锚用**平仓订单号 / 指令号 / 数量 / 成交价**, 刻意**不用成交时刻**:
    `exit_lifecycle` 的 `confirmed_at=now` 是本轮巡检的观测时刻, 滞留 intent 每轮重试
    都会刷新它, 而外部落账的 exit_time 是当初那一次观测 ⇒ 任何时间窗比对在滞留后
    必然失配。跨库无事务, 订单号相等是同笔平仓的最强证据。
    """
    row = conn.execute(
        "SELECT symbol, direction, quantity, exit_price, close_futu_order_id, metadata_json "
        "FROM trade_records WHERE id=?", (owner.get("trade_id"),)).fetchone()
    if row is None:
        return False
    symbol, direction, quantity, exit_price, booked_order_id, metadata_json = row
    if exit_price in (None, 0, 0.0):
        return False
    if str(symbol or "") != str(owner.get("symbol") or ""):
        return False
    if str(direction or "").upper() != str(owner.get("direction") or "").upper():
        return False
    if abs(float(exit_price) - float(price)) > max(0.01, float(price) * 1e-4):
        return False
    # 两侧都带平仓订单号时必须相等; 只有一侧有 ⇒ 不作身份依据, 继续核其余维度。
    if close_order_id and booked_order_id:
        if str(close_order_id) != str(booked_order_id):
            return False
    _expected_qty = owner.get("reduce_quantity", owner.get("quantity"))
    if _expected_qty is not None and quantity is not None:
        if abs(float(quantity) - float(_expected_qty)) > 1e-9:
            return False
    try:
        _meta = json.loads(metadata_json or "{}")
    except (TypeError, ValueError):
        return False
    _inst = _meta.get("playbook_instruction_id") if isinstance(_meta, dict) else None
    if _inst is not None and owner.get("instruction_id") is not None:
        if str(_inst) != str(owner.get("instruction_id")):
            return False
    return True


def _annotate_external_close_race(conn, owner, *, intent_id, reason, marked_at) -> bool:
    """把「外部对账抢先落账」这一竞态的真实出场机制补进 metadata (只增不改)。

    刻意**不改 trade_records.exit_reason**: 本仓 `OPEN_SIM_SQL`、
    `scripts/playbook_event_risk_shadow.py`、`scripts/reconcile_extended_hours_exits.py`
    都按 exit_reason='external_close' 圈人群, 改写会静默改变已裁决 cohort 的组成。
    出场机制 (引擎 decision.reason) 与落账路径 (position_sync 外部对账) 是两个维度,
    分别记录, 由结算方显式选用。metadata.exit_intent_id 同时让随后的 ACK
    命中 close_flow 的幂等重放分支, 并供 repair_compensation_entry_ledger 定位。
    """
    row = conn.execute("SELECT metadata_json FROM trade_records WHERE id=?",
                       (owner.get("trade_id"),)).fetchone()
    if row is None:
        return False
    try:
        meta = json.loads(row[0] or "{}")
    except (TypeError, ValueError):
        return False
    if not isinstance(meta, dict) or meta.get("exit_intent_id") == intent_id:
        return False
    meta["exit_intent_id"] = intent_id
    meta["external_close_race"] = {
        "booking_path": "position_sync.external_close",
        "engine_exit_reason": reason,
        "ack_marked_at": marked_at,
    }
    return conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=?",
                        (json.dumps(meta, ensure_ascii=False),
                         owner.get("trade_id"))).rowcount == 1
