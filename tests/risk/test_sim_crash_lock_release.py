"""[审计批次2] SIM 崩溃锁户释放 + SUBMIT_FAILED/TIMEOUT 终态识别回归。

全程 hermetic: 复用 test_sim_entry_budget 的 sealed_budget_io (临时 SQLite/禁网/禁 SDK)
与 admission 夹具。覆盖:
  A. 券商终态失败/超时单不再被全账户预检当在途 (SUBMIT_FAILED/TIMEOUT);
  B. 「可证明尚未发出」本地 marker 证明矩阵 + CAS 最后防线 + 释放后解除整户阻塞;
  C. db observe/unlock 对 SUBMIT_FAILED 零成交终态的识别。
隔离验证 ≠ 生产验收; 不触生产券商/库。
"""
import sqlite3

import pytest

from app.playbook.db import PlaybookDB
from app.risk import sim_entry_budget as budget
from tests.risk.test_sim_entry_budget import (  # noqa: F401  (sealed_budget_io autouse)
    sealed_budget_io, admission, preflight,
)


def _order(status, oid="F1", symbol="US.OTHER", dealt=0):
    return {"order_id": oid, "order_status": status, "code": symbol,
            "qty": 10, "dealt_qty": dealt, "trd_side": "BUY", "remark": "pb_999_sim_1"}


# ── A. 终态识别: 失败/超时单不再拦整户 ──────────────────────────────────
@pytest.mark.parametrize("status", ["SUBMIT_FAILED", "TIMEOUT", "FAILED", "CANCELLED_ALL", "DELETED", "DISABLED"])
def test_terminal_failure_orders_do_not_block_account(admission, status):
    admission.snapshot["orders"] = [_order(status)]
    with budget.sim_entry_account_guard():
        result = preflight(admission, "US.A")
    assert result["allowed"] is True, result


@pytest.mark.parametrize("status", ["SUBMITTED", "SUBMITTING", "FILLED_PART", "WAITING_SUBMIT", "CANCELLING_ALL"])
def test_nonterminal_orders_still_block_account(admission, status):
    admission.snapshot["orders"] = [_order(status)]
    with budget.sim_entry_account_guard():
        result = preflight(admission, "US.A")
    assert result["reason"] == "account_nonterminal_broker_order"


def test_submit_failed_with_fill_is_not_zero_terminal(admission):
    # 终态名 alone 不放行有成交单: dealt>0 的 SUBMIT_FAILED 仍须走成交簿记, 不零成交释放。
    db = PlaybookDB(conn=sqlite3.connect(":memory:"))
    db.ensure_tables()
    iid = db.save_instruction({"date": "2026-12-04", "symbol": "US.X", "direction": "BUY",
                               "entry_price": 100, "stop_loss": 95, "take_profit": 110,
                               "position_size": 10, "confidence": 70})
    attempt = db.try_claim_execution(iid)
    assert not db.unlock_execution_if_zero_fill_terminal(iid, attempt, "SUBMIT_FAILED", 3)
    assert db.unlock_execution_if_zero_fill_terminal(iid, attempt, "SUBMIT_FAILED", 0)


def test_observe_submit_failed_zero_receipt_is_zero_terminal():
    db = PlaybookDB(conn=sqlite3.connect(":memory:"))
    db.ensure_tables()
    iid = db.save_instruction({"date": "2026-12-04", "symbol": "US.X", "direction": "BUY",
                               "entry_price": 100, "stop_loss": 95, "take_profit": 110,
                               "position_size": 10, "confidence": 70})
    attempt = db.try_claim_execution(iid)
    obs = db.observe_execution_order(iid, attempt, "OID", "sim", {
        "order_id": "OID", "code": "US.X", "qty": 10,
        "order_status": "SUBMIT_FAILED", "dealt_qty": 0, "dealt_avg_price": 0})
    assert obs["terminal"] and obs["zero_terminal"] and not obs["confirmed"]
    assert db.unlock_execution_if_zero_fill_terminal(iid, attempt, obs["status"], dealt_qty=0)


# ── B. 「可证明尚未发出」本地证明矩阵 ───────────────────────────────────
@pytest.mark.parametrize("env,marker,expected", [
    ("real", None, False),                                   # LIVE 无 marker 协议, 绝不据此释放
    ("sim", None, True),                                     # 无 marker ⇒ begin 未完成 ⇒ 未发出
    ("sim", {"env": "sim", "instruction_id": 7}, False),     # marker 引用本指令 ⇒ 可能已发出
    ("sim", {"env": "sim", "client_order_id": "pb_7_sim_1"}, False),  # 引用本 attempt remark
    ("sim", {"env": "sim", "instruction_id": 99}, True),     # 引用其它指令 ⇒ 本行仍可证明未发出
    ("sim", {"env": "sim", "instruction_id": 7, "client_order_id": "pb_7_sim_2"}, False),  # 同指令旧 attempt 保守保留
    ("sim", {"env": "real", "instruction_id": 99}, False),   # 损坏/非 sim marker ⇒ 不确定保留
    ("sim", {"instruction_id": 99}, False),                  # 缺 env ⇒ 不确定保留
])
def test_provably_not_sent_decision_matrix(env, marker, expected):
    assert budget.provably_not_sent(marker, 7, env, 1) is expected


def test_provably_not_sent_cas_guards():
    db = PlaybookDB(conn=sqlite3.connect(":memory:"))
    db.ensure_tables()
    iid = db.save_instruction({"date": "2026-12-04", "symbol": "US.X", "direction": "BUY",
                               "entry_price": 100, "stop_loss": 95, "take_profit": 110,
                               "position_size": 10, "confidence": 70})
    attempt = db.try_claim_execution(iid)
    # 错误 attempt 不释放
    assert not db.unlock_execution_if_provably_not_sent(iid, attempt + 1)
    # 正确 UNKNOWN + 空 order_id + attempt ⇒ 释放为 PENDING/executed=0/留痕
    assert db.unlock_execution_if_provably_not_sent(iid, attempt)
    row = db._conn().execute("SELECT execution_state, executed, broker_order_status "
                             "FROM playbook_instructions WHERE id=?", (iid,)).fetchone()
    assert tuple(row) == ("PENDING", 0, "PROVABLY_NOT_SENT")
    # 已 PENDING ⇒ 再释放无效 (幂等防线)
    assert not db.unlock_execution_if_provably_not_sent(iid, attempt)


def test_provably_not_sent_cas_refuses_submitted_or_order_id():
    db = PlaybookDB(conn=sqlite3.connect(":memory:"))
    db.ensure_tables()
    iid = db.save_instruction({"date": "2026-12-04", "symbol": "US.X", "direction": "BUY",
                               "entry_price": 100, "stop_loss": 95, "take_profit": 110,
                               "position_size": 10, "confidence": 70})
    attempt = db.try_claim_execution(iid)
    db.mark_execution_submitted(iid, attempt, "OID-1", "sim")
    # 有单号 = 可能已发出 ⇒ CAS 拒绝 (即使调用方误判)
    assert not db.unlock_execution_if_provably_not_sent(iid, attempt)
    assert db._conn().execute("SELECT execution_state FROM playbook_instructions WHERE id=?",
                              (iid,)).fetchone()[0] == "SUBMITTED"


def test_crash_residue_blocks_then_release_unblocks_unrelated_candidate(admission):
    # 残留 UNKNOWN (未发单崩溃) 锁整户: 无关标的预检被 account_unresolved_entry 拒。
    with sqlite3.connect(admission.path) as conn:
        conn.execute("INSERT INTO playbook_instructions VALUES(7,'US.B','UNKNOWN','sim','')")
    with budget.sim_entry_account_guard():
        assert preflight(admission, "US.A")["reason"] == "account_unresolved_entry"
    # 经「可证明未发出」CAS 释放后, 无关标的预检恢复通过。
    with sqlite3.connect(admission.path) as conn:
        conn.execute("ALTER TABLE playbook_instructions ADD COLUMN execution_attempt INTEGER DEFAULT 0")
        conn.execute("ALTER TABLE playbook_instructions ADD COLUMN executed INTEGER DEFAULT 1")
        conn.execute("ALTER TABLE playbook_instructions ADD COLUMN broker_order_status TEXT")
        conn.execute("ALTER TABLE playbook_instructions ADD COLUMN updated_at TEXT")
        conn.execute("UPDATE playbook_instructions SET execution_attempt=1 WHERE id=7")
    pdb = PlaybookDB(conn=sqlite3.connect(admission.path))
    assert pdb.unlock_execution_if_provably_not_sent(7, 1)
    with budget.sim_entry_account_guard():
        assert preflight(admission, "US.A")["allowed"] is True
