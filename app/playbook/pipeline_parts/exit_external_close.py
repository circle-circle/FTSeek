"""RFC-227/228 外部对账平仓 ACK 收口原语（从 pipeline.py 逐字迁移，零行为变更）。

2026-12-15 行数棘轮整改：d575e27ff 把本域两函数直接加进 pipeline.py
(3676→3771 > 3700 棘轮)，违反 DEB-20261008 §9.5「新增逻辑一律进新模块」。
本文件承接逐字迁移；pipeline.py 继续 re-export，外部 import 与 monkeypatch
（tests/test_exit_external_close_ack.py 的 pl._annotate_external_close_race /
pipeline._exit_already_booked_elsewhere 注入面）不变。
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)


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


def _exit_already_booked_with_partials(conn, owner, *, price, close_order_id=None) -> bool:
    try:
        return _exit_already_booked_with_partials_impl(
            conn, owner, price=price, close_order_id=close_order_id)
    except (TypeError, ValueError, OverflowError, sqlite3.Error):
        return False


def _exit_already_booked_with_partials_impl(conn, owner, *, price, close_order_id=None) -> bool:
    """严格证明“历史减仓 + 最终腿 = 外部已合并的全部退出”。

    不把 owner.quantity 改成原始数量，也不放宽 immutable 校验；只有数量、
    加权价款、毛盈亏和全部身份同时守恒才允许进入 ACK 标注。
    """
    row = conn.execute(
        "SELECT symbol,direction,quantity,exit_price,close_futu_order_id,metadata_json,"
        "realized_pnl,entry_price,entry_time,source_type,futu_order_id,exit_time "
        "FROM trade_records WHERE id=?", (owner.get("trade_id"),),
    ).fetchone()
    if row is None:
        return False
    (symbol, direction, original_qty, exit_price, booked_order_id, raw_meta,
     booked_gross, entry_price, entry_time, source_type, entry_order_id, exit_time) = row
    try:
        meta = json.loads(raw_meta or "{}")
        if not isinstance(meta, dict):
            return False
        if (str(symbol) != str(owner.get("symbol"))
                or str(direction).upper() != str(owner.get("direction", "")).upper()
                or str(source_type) != str(owner.get("source_type"))
                or entry_time != owner.get("entry_time")
                or float(entry_price) != float(owner.get("entry_price"))
                or str(entry_order_id or "") != str(owner.get("entry_order_id") or "")
                or not exit_time or exit_price is None or booked_gross is None):
            return False
        if close_order_id and booked_order_id and str(close_order_id) != str(booked_order_id):
            return False
        instruction = meta.get("playbook_instruction_id")
        if (instruction is not None and owner.get("instruction_id") is not None
                and str(instruction) != str(owner.get("instruction_id"))):
            return False

        state = meta.get("overnight_gap_budget_canary") or {}
        events = list(state.get("events") or [])
        totals = state.get("completed_totals") or {}
        if not events or not totals:
            return False
        intent_ids = [str(event.get("intent_id") or "") for event in events]
        if len(set(intent_ids)) != len(intent_ids) or "" in intent_ids:
            return False
        # 当前最终 intent 不是历史减仓事件，禁止重复纳入。
        current_intent = str(owner.get("exit_intent_id") or "")
        if current_intent and current_intent in intent_ids:
            return False

        partial_qty = 0.0
        partial_gross = 0.0
        partial_notional = 0.0
        for event in events:
            qty = float(event.get("qty"))
            filled_price = float(event.get("filled_price"))
            gross = float(event.get("gross_pnl"))
            if qty <= 0 or filled_price <= 0 or not all(
                    math.isfinite(value) for value in (qty, filled_price, gross)):
                return False
            partial_qty += qty
            partial_gross += gross
            partial_notional += qty * filled_price
        total_qty = float(totals.get("qty"))
        total_gross = float(totals.get("gross"))
        total_notional = float(totals.get("exit_notional"))
        if not math.isclose(partial_qty, total_qty, abs_tol=1e-6):
            return False
        if not math.isclose(partial_gross, total_gross, abs_tol=0.02):
            return False
        if not math.isclose(partial_notional, total_notional, abs_tol=0.02):
            return False

        final_qty = float(owner.get("reduce_quantity", owner.get("quantity")))
        final_price = float(price)
        if final_qty <= 0 or final_price <= 0:
            return False
        expected_qty = final_qty + partial_qty
        if not math.isclose(float(original_qty), expected_qty, abs_tol=1e-6):
            return False
        expected_notional = final_qty * final_price + partial_notional
        if not math.isclose(float(exit_price) * expected_qty, expected_notional,
                            abs_tol=max(0.01, expected_notional * 1e-6)):
            return False
        final_gross = ((final_price - float(entry_price)) * final_qty
                       if str(direction).upper() == "LONG"
                       else (float(entry_price) - final_price) * final_qty)
        if not math.isclose(float(booked_gross), final_gross + partial_gross, abs_tol=0.02):
            return False
        return True
    except (TypeError, ValueError, OverflowError, sqlite3.Error):
        return False


def _persist_external_close_receipt(conn, owner, *, intent_id, reason, marked_at) -> bool:
    """独立短事务持久化标注，commit 成功后才允许调用方 ACK。

    不提交/回滚 monitor 或 EOD 的共享连接。``:memory:`` 仅保留单元测试兼容；
    生产 owner.db_path 均为文件库，统一走独立连接。
    """
    db_path = str(owner.get("db_path") or "")
    if db_path == ":memory:":
        row = conn.execute("SELECT metadata_json FROM trade_records WHERE id=?",
                           (owner.get("trade_id"),)).fetchone()
        if row:
            try:
                existing = json.loads(row[0] or "{}")
                if existing.get("exit_intent_id") == intent_id:
                    return True
            except (TypeError, ValueError):
                return False
        return _annotate_external_close_race(
            conn, owner, intent_id=intent_id, reason=reason, marked_at=marked_at)
    if not db_path or not Path(db_path).is_file():
        return False

    recovery = sqlite3.connect(db_path, timeout=5.0)
    try:
        recovery.execute("BEGIN IMMEDIATE")
        row = recovery.execute("SELECT metadata_json FROM trade_records WHERE id=?",
                               (owner.get("trade_id"),)).fetchone()
        if row is None:
            recovery.rollback()
            return False
        try:
            meta = json.loads(row[0] or "{}")
        except (TypeError, ValueError):
            recovery.rollback()
            return False
        existing_intent = meta.get("exit_intent_id") if isinstance(meta, dict) else None
        if existing_intent and existing_intent != intent_id:
            recovery.rollback()
            return False
        if existing_intent != intent_id:
            if not _annotate_external_close_race(
                    recovery, owner, intent_id=intent_id,
                    reason=reason, marked_at=marked_at):
                recovery.rollback()
                return False
        recovery.commit()
        return True
    except BaseException:
        recovery.rollback()
        raise
    finally:
        recovery.close()


def _release_owner_closed_zero_intent(dual, intent, result):
    """旧 owner 已平且旧腿全部终端零成交时，仅归档旧意图，不提交新订单。"""
    try:
        if dual._exit_lifecycle()._owner_trade_state(intent) != 'CLOSED':
            return False
        legs = dual._exit_lifecycle().ledger.legs(intent['intent_id'])
        for leg in legs:
            if (leg.get('state') != 'TERMINAL'
                    or leg.get('dealt_qty') is None
                    or float(leg.get('dealt_qty') or 0) != 0):
                return False
        archive_path, refuse = dual.release_exit_intent(
            intent['intent_id'], reason='superseded_owner_closed',
            evidence={'owner_trade_id': (intent.get('owner') or {}).get('trade_id'),
                      'legs_zero_terminal': True,
                      'position_open_guard': 'owner_trade_closed'},
            kind='superseded_owner_closed')
        if archive_path is not None:
            logger.warning(
                '[playbook] 旧owner已平且旧腿全部零成交，归档过期出场意图 '
                'symbol=%s intent=%s archive=%s',
                intent.get('symbol'), intent.get('intent_id'), archive_path)
            return True
        logger.warning('[playbook] 旧owner已平但归档拒绝 symbol=%s intent=%s refuse=%s',
                       intent.get('symbol'), intent.get('intent_id'), refuse)
        return False
    except Exception as error:
        logger.warning('[playbook] 旧owner已平意图归档异常 intent=%s: %s',
                       intent.get('intent_id'), error, exc_info=True)
        return False


def _release_eth_held_exit_for_rth_takeover(dual, intent, result):
    """Release a terminal ETH-held intent so regular-hours exits can resume."""
    try:
        from app.playbook.eth_held_exit_shadow import build_eth_held_rth_event
        try:
            dealt_qty = float(result.get("dealt_qty"))
        except (TypeError, ValueError):
            return False
        if dealt_qty > 0.0:
            return False
        event = build_eth_held_rth_event(intent, result)
        if event is None:
            return False
        evidence = {
            "remaining_qty": event.get("remaining_qty"),
            "futu_order_id": event.get("futu_order_id"),
            "position_open_guard": event.get("position_open_guard"),
            "rth_open": True,
        }
        _stale_unsubmitted = result.get("error") == "exit_stale_unsubmitted_intent"
        _release_kind = ("stale_unsubmitted_eth_intent" if _stale_unsubmitted
                         else "rth_intraday_takeover")
        archive_path, refuse = dual.release_exit_intent(
            intent["intent_id"], reason=_release_kind,
            evidence=evidence, kind=_release_kind)
        if archive_path is not None:
            logger.warning(
                "[playbook] ETH HELD出场已移交盘中策略 symbol=%s env=%s "
                "intent=%s archive=%s remaining_qty=%s — SL/BE/trailing/EOD评估恢复",
                intent["symbol"], intent["target_env"], intent["intent_id"],
                archive_path, event.get("remaining_qty"))
            return True
        logger.warning(
            "[playbook] ETH HELD出场移交盘中失败 symbol=%s intent=%s refuse=%s",
            intent["symbol"], intent["intent_id"], refuse)
        return False
    except Exception as error:
        logger.warning(
            "[playbook] ETH HELD出场移交盘中异常 symbol=%s intent=%s: %s",
            intent.get("symbol"), intent.get("intent_id"), error, exc_info=True)
        return False
