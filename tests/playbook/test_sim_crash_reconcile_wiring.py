"""[审计批次2] position_sync 恢复接线 + SDK 调用边界断点注入。

复用 compensation_case 的隔离封边界 (临时 SQLite/禁网/禁 SDK/桩券商)。覆盖:
  · 「可证明尚未发出」(无 marker) 崩溃残留经恢复释放为 PENDING, 且不以券商查询为依据
    (超时/空查询同样释放 — 释放理由是本地 marker 证明, 不是空查询);
  · 「可能已发出」(marker 引用本指令/attempt, 或已有单号) 必须继续对账, 绝不释放;
  · LIVE 无 marker 协议 ⇒ 绝不据此释放; 账户锁 busy ⇒ 跳过释放;
  · 引用其它指令的 marker 不阻挡本行释放;
  · SDK 边界断点: marker 前崩溃 ⇒ 可证明未发出 ⇒ 安全恢复再发; marker 后崩溃 ⇒ 保留。
隔离验证 ≠ 生产验收。
"""
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from app.core.position_sync import USPositionSync
from app.playbook.db import PlaybookDB
from app.risk import sim_entry_budget as budget
from tests.playbook.test_exit_compensation import compensation_case  # noqa: F401


def _file_db(tmp_path):
    path = tmp_path / "crash.sqlite"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    db = PlaybookDB(conn=conn)
    db.ensure_tables()
    return path, conn, db


def _claimed(db, symbol="US.CRASH", env="sim"):
    iid = db.save_instruction({"date": "2026-12-04", "symbol": symbol, "direction": "BUY",
                               "entry_price": 100, "stop_loss": 95, "take_profit": 110,
                               "position_size": 10, "confidence": 70})
    attempt = db.try_claim_execution(iid)
    db.observe_execution_order(iid, attempt, "", env, {
        "order_id": "", "code": symbol, "qty": 10,
        "order_status": "SUBMITTING", "dealt_qty": None}, requested_qty=10)
    return iid, attempt


def _marker(iid, attempt, symbol="US.CRASH", order_id="", instruction_id=None):
    with budget.sim_entry_account_guard() as guard:
        assert guard.acquired
        guard.write_marker({
            "env": "sim", "account_id": "SIM-1",
            "instruction_id": iid if instruction_id is None else instruction_id,
            "client_order_id": f"pb_{iid}_sim_{attempt}", "order_id": order_id,
            "symbol": symbol, "signed_qty": 10, "identity": "sealed",
            "created_at": "2026-12-04T14:00:00+00:00"})


def _sync():
    sync = USPositionSync.__new__(USPositionSync)
    sync._backfill_playbook_trade_record = MagicMock(return_value=True)
    return sync


def _state(conn, iid):
    return conn.execute("SELECT execution_state, executed, broker_order_status, broker_order_id "
                        "FROM playbook_instructions WHERE id=?", (iid,)).fetchone()


@pytest.mark.parametrize("query", ["timeout", "empty"])
def test_crash_before_marker_releases_independent_of_broker_query(compensation_case, tmp_path, monkeypatch, query):
    path, conn, db = _file_db(tmp_path)
    iid, attempt = _claimed(db)
    conn.close()
    ctx = MagicMock()
    if query == "timeout":
        ctx.order_list_query.return_value = (-1, None)
    else:
        ctx.order_list_query.return_value = (0, pd.DataFrame(columns=["order_id", "remark"]))
    with patch("app.core.position_sync._get_db_path", return_value=str(path)):
        _sync()._reconcile_playbook_execution_states(ctx, "SIMULATE", "sim", {})
    check = sqlite3.connect(path); check.row_factory = sqlite3.Row
    row = _state(check, iid)
    assert row["execution_state"] == "PENDING" and row["executed"] == 0
    assert row["broker_order_status"] == "PROVABLY_NOT_SENT"
    # 释放发生在查询循环之前 ⇒ 完全不依赖券商查询 (超时/空查询都不构成释放理由)。
    ctx.order_list_query.assert_not_called()
    check.close()


def test_marker_referencing_instruction_retains(compensation_case, tmp_path, monkeypatch):
    path, conn, db = _file_db(tmp_path)
    iid, attempt = _claimed(db)
    conn.close()
    _marker(iid, attempt)
    ctx = MagicMock(); ctx.order_list_query.return_value = (-1, None)
    with patch("app.core.position_sync._get_db_path", return_value=str(path)):
        _sync()._reconcile_playbook_execution_states(ctx, "SIMULATE", "sim", {})
    check = sqlite3.connect(path); check.row_factory = sqlite3.Row
    row = _state(check, iid)
    assert row["execution_state"] == "UNKNOWN" and row["executed"] == 1
    assert row["broker_order_status"] != "PROVABLY_NOT_SENT"
    check.close()


def test_marker_with_order_id_retains(compensation_case, tmp_path, monkeypatch):
    path, conn, db = _file_db(tmp_path)
    iid, attempt = _claimed(db)
    conn.close()
    _marker(iid, attempt, order_id="OID-SENT")
    ctx = MagicMock(); ctx.order_list_query.return_value = (0, pd.DataFrame(columns=["order_id", "remark"]))
    with patch("app.core.position_sync._get_db_path", return_value=str(path)):
        _sync()._reconcile_playbook_execution_states(ctx, "SIMULATE", "sim", {})
    check = sqlite3.connect(path); check.row_factory = sqlite3.Row
    assert _state(check, iid)["execution_state"] == "UNKNOWN"
    check.close()


def test_other_instruction_marker_does_not_block_this_row(compensation_case, tmp_path, monkeypatch):
    path, conn, db = _file_db(tmp_path)
    iid, attempt = _claimed(db)
    conn.close()
    _marker(999, 1, instruction_id=999)  # marker 引用其它指令
    ctx = MagicMock(); ctx.order_list_query.return_value = (-1, None)
    with patch("app.core.position_sync._get_db_path", return_value=str(path)):
        _sync()._reconcile_playbook_execution_states(ctx, "SIMULATE", "sim", {})
    check = sqlite3.connect(path); check.row_factory = sqlite3.Row
    assert _state(check, iid)["execution_state"] == "PENDING"
    check.close()


def test_live_unknown_never_released_by_marker_proof(compensation_case, tmp_path, monkeypatch):
    path, conn, db = _file_db(tmp_path)
    iid, attempt = _claimed(db, symbol="US.LIVE", env="real")
    conn.close()
    ctx = MagicMock(); ctx.order_list_query.return_value = (-1, None)
    with patch("app.core.position_sync._get_db_path", return_value=str(path)):
        _sync()._reconcile_playbook_execution_states(ctx, "REAL", "real", {})
    check = sqlite3.connect(path); check.row_factory = sqlite3.Row
    row = _state(check, iid)
    assert row["execution_state"] == "UNKNOWN"
    assert row["broker_order_status"] != "PROVABLY_NOT_SENT"
    check.close()


def test_account_guard_busy_skips_release(compensation_case, tmp_path, monkeypatch):
    path, conn, db = _file_db(tmp_path)
    iid, attempt = _claimed(db)
    conn.close()
    ctx = MagicMock(); ctx.order_list_query.return_value = (-1, None)
    with patch("app.core.position_sync._get_db_path", return_value=str(path)):
        with budget.sim_entry_account_guard() as outer:
            assert outer.acquired  # 发送路径持锁中 ⇒ 恢复不得抢锁释放
            _sync()._reconcile_playbook_execution_states(ctx, "SIMULATE", "sim", {})
    check = sqlite3.connect(path); check.row_factory = sqlite3.Row
    assert _state(check, iid)["execution_state"] == "UNKNOWN"
    check.close()


# ── SDK 调用边界断点注入 ────────────────────────────────────────────────
def test_sdk_boundary_crash_before_marker_recovers_and_resends(compensation_case, monkeypatch):
    case = compensation_case
    case.failure = "none"
    original = budget.begin_sim_submission
    calls = []

    def crash_once(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise SystemExit("process death before marker fsync")  # marker 前崩溃
        return original(*a, **k)

    monkeypatch.setattr(budget, "begin_sim_submission", crash_once)
    with pytest.raises(SystemExit):
        case.service.execute_instruction(case.iid, acknowledge_risk=True, target_env="sim")
    row = case.conn.execute("SELECT execution_state, execution_attempt, broker_order_id, broker_env "
                            "FROM playbook_instructions WHERE id=?", (case.iid,)).fetchone()
    assert row["execution_state"] == "UNKNOWN" and not row["broker_order_id"]
    assert row["broker_env"] == "sim"
    attempt = row["execution_attempt"]
    with budget.sim_entry_account_guard() as guard:
        assert guard.marker() is None  # marker 前崩溃 ⇒ 无 durable 标记
    assert budget.provably_not_sent(None, case.iid, "sim", attempt)
    assert case.db.unlock_execution_if_provably_not_sent(case.iid, attempt)
    # 安全恢复: 释放后 PENDING/executed=0, execute_instruction 内部自行重新领取再发
    # (第二次 begin 正常; 不得在外部预领取, 否则 executed=1 会被「指令已执行」拒绝)。
    released = case.conn.execute("SELECT execution_state, executed FROM playbook_instructions "
                                 "WHERE id=?", (case.iid,)).fetchone()
    assert released["execution_state"] == "PENDING" and released["executed"] == 0
    result = case.service.execute_instruction(case.iid, acknowledge_risk=True, target_env="sim")
    assert result["success"]
    case.broker.submit_order.assert_called_once()
    resend = case.conn.execute("SELECT execution_attempt FROM playbook_instructions "
                               "WHERE id=?", (case.iid,)).fetchone()
    assert resend["execution_attempt"] == attempt + 1


def test_sdk_boundary_crash_after_marker_retains(compensation_case, monkeypatch):
    case = compensation_case
    case.broker.submit_order.side_effect = SystemExit("process death after marker, before receipt")
    with pytest.raises(SystemExit):
        case.service.execute_instruction(case.iid, acknowledge_risk=True, target_env="sim")
    row = case.conn.execute("SELECT execution_state, execution_attempt, broker_order_id "
                            "FROM playbook_instructions WHERE id=?", (case.iid,)).fetchone()
    assert row["execution_state"] == "UNKNOWN" and not row["broker_order_id"]
    attempt = row["execution_attempt"]
    with budget.sim_entry_account_guard() as guard:
        marker = guard.marker()
    assert marker is not None and marker["instruction_id"] == case.iid
    # 可能已发出 ⇒ 不可证明未发出 ⇒ 绝不释放, 必须继续对账。
    assert not budget.provably_not_sent(marker, case.iid, "sim", attempt)
