"""Full-cycle asynchronous booking, fresh-budget accounting and default-off fence regressions."""

import copy
import logging
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.playbook.test_entry_revalidation import env  # noqa: F401  hermetic 夹具

# ── 预算几何 (口径全部来自夹具真实链路, 不直改预算数) ──
# 风险基数 $100k (pipeline._resolve_sizing_base 桩) → 6% 单票帽 $6,000 =
# $100 × 60 股 (reprice 后 SSOT 重算); capital 桩预算 $80,000; 台账预置
# 昨日仍在仓 $70,000 → 本轮余量 $10,000: 单笔 $6k 可过, A+B=$12k 超帽.
BUDGET_LIMIT = 80000.0
CANDIDATE_NOTIONAL = 6000.0
PRELOADED_DEPLOY = 70000.0
PRELOAD_ENTRY_TIME = "2026-09-09 10:00:00"   # 昨日开仓, 不占当日 notional 帽
RECEIPT_ENTRY_TIME = "2026-09-10 10:30:00"   # 模拟 order 回执 reconcile 落账


def _ledger_write(budget_db, entry_price, quantity, entry_time):
    with sqlite3.connect(budget_db) as conn:
        conn.execute(
            "INSERT INTO trade_records "
            "(entry_price, quantity, source_type, entry_time, exit_time) "
            "VALUES (?, ?, 'PLAYBOOK_SIM', ?, NULL)",
            (entry_price, quantity, entry_time))


@pytest.fixture
def fence_env(env, monkeypatch):
    """在既有 hermetic env 上加装本回归所需的口: 状态读/服务副作用/影子收口桩."""
    db = env.db
    knobs = {"state_read_fail": False}
    behaviors = {}

    def get_instruction_by_id(iid):
        if knobs["state_read_fail"]:
            raise RuntimeError("forced execution_state read failure")
        row = db.rows.get(iid)
        return copy.deepcopy(row) if row else None

    db.get_instruction_by_id = get_instruction_by_id

    def service_execute(**kwargs):
        iid = kwargs["instruction_id"]
        plan = behaviors.get(iid) or {"success": True}
        if plan.get("raise"):
            raise RuntimeError(plan["raise"])
        env.submissions.append(copy.deepcopy(kwargs))
        if plan.get("success"):
            db.update_instruction_tracking(iid, {"executed": 1,
                                                 "execution_state": "BOOKED"})
        elif plan.get("state"):
            state = plan["state"]
            writes = {"execution_state": state}
            if state == "BOOKED":
                writes["executed"] = 1
            db.update_instruction_tracking(iid, writes)
        return {"success": bool(plan.get("success")),
                "message": plan.get("message", "receipt pending reconcile")}

    env.service.execute_instruction.side_effect = service_execute

    # TCA/RiskSize/early-risk 影子: 夹具未预载; 注入 Mock 以断言 fence break
    # 前收口完整 (真实模块的构建/收口契约不在本回归范围).
    tca_flush = Mock()
    tca_mod = ModuleType("app.playbook.execution_tca_shadow")
    tca_mod.tca_config = lambda pb_cfg: {"enabled": True}
    tca_mod.resolve_planned_entry = lambda inst: (inst.get("entry_price"), "db")
    tca_mod.build_attempt_row = Mock(return_value={"tca": "attempt"})
    tca_mod.finalize_and_record = tca_flush
    monkeypatch.setitem(sys.modules, "app.playbook.execution_tca_shadow", tca_mod)

    rs_flush = Mock()
    rs_mod = ModuleType("app.playbook.risk_size_shadow")
    rs_mod.risk_shadow_enabled = lambda pb_cfg: True
    rs_mod.build_row = Mock(return_value={"risk_size": "row"})
    rs_mod.finalize_and_record = rs_flush
    monkeypatch.setitem(sys.modules, "app.playbook.risk_size_shadow", rs_mod)

    early_mod = ModuleType("app.playbook.early_risk_shadow")
    early_mod.record_anchor_candidate = Mock()
    early_mod.record_queue_candidate = Mock()
    monkeypatch.setitem(sys.modules, "app.playbook.early_risk_shadow", early_mod)

    def run_cycle():
        return env.pipeline.run_playbook_auto_execute(env.scheduler, force=True)

    return SimpleNamespace(base=env, db=db, behaviors=behaviors, knobs=knobs,
                           run_cycle=run_cycle, tca_flush=tca_flush,
                           rs_flush=rs_flush, audit=env.audit,
                           submissions=env.submissions, cfg=env.cfg)


def _two_candidates(fence_env):
    return fence_env.db.add(triggered=1), fence_env.db.add(triggered=1)


def _preload_room(fence_env):
    _ledger_write(fence_env.base.budget_db, 100.0,
                  int(PRELOADED_DEPLOY / 100), PRELOAD_ENTRY_TIME)


def _submitted_ids(fence_env):
    return [call["instruction_id"] for call in fence_env.submissions]


def _audit_actions(fence_env):
    out = []
    for call in fence_env.audit.call_args_list:
        iid = call.args[0].get("id") if call.args else None
        out.append((iid, call.kwargs.get("action")))
    return out


def _fence_log_messages(caplog):
    return [r.getMessage() for r in caplog.records
            if "async-budget-fence" in r.getMessage()]


def test_async_booked_fences_cycle_and_leaves_b_unattempted(fence_env, caplog):
    """A 返回 success=False 但已异步 BOOKED: fence 开 → 只尝试 A, B 留待下轮."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False, "state": "BOOKED"}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    _preload_room(fence_env)
    with caplog.at_level(logging.WARNING):
        result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"]]
    assert result["executed"] == 0
    assert result["async_booked"] == 1
    assert result["submitted_pending"] == 0
    assert fence_env.db.rows[b["id"]]["executed"] == 0
    # 预算几何自校验: A 经真实 reprice/闸门链路后的名义额
    booked = [c for c in fence_env.audit.call_args_list
              if c.kwargs.get("action") == "booked_async"]
    assert booked and booked[0].kwargs["notional"] == CANDIDATE_NOTIONAL
    # B 从未进入执行漏斗 (无任何 exec-gate 审计行)
    assert not any(iid == b["id"] for iid, _ in _audit_actions(fence_env))
    # A 自身 TCA/RiskSize/审计在 break 前收口完整
    assert fence_env.tca_flush.call_count == 1
    assert fence_env.rs_flush.call_count == 1
    assert any("enabled=True" in m for m in _fence_log_messages(caplog))


def test_fence_off_preserves_legacy_double_count_exposure(fence_env):
    """fence 缺省关: B 仍被提交 — 钉死旧行为, 证明开关语义而非静默改默认."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False, "state": "BOOKED"}
    fence_env.behaviors[b["id"]] = {"success": True}
    _preload_room(fence_env)
    result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"], b["id"]]
    assert result["executed"] == 1
    assert fence_env.db.rows[b["id"]]["executed"] == 1
    # 场景不变量: B 单笔过帽, 但 A+B 真实部署超帽 — fence 关时护栏看不见 A
    assert PRELOADED_DEPLOY + 2 * CANDIDATE_NOTIONAL > BUDGET_LIMIT


def test_next_cycle_fresh_budget_counts_async_booking_once(fence_env):
    """下轮 fresh 预算重读台账: A 的异步成交只计一次, B 由 bp 帽拒绝."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False, "state": "BOOKED"}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    _preload_room(fence_env)
    first = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"]]
    assert first["async_booked"] == 1
    # 模拟 order 回执 reconcile: A 成交落台账 (今日开仓, 仍在仓)
    _ledger_write(fence_env.base.budget_db, 100.0,
                  int(CANDIDATE_NOTIONAL / 100), RECEIPT_ENTRY_TIME)
    second = fence_env.run_cycle()
    # B 未提交, A 不重复提交 (executed=1 已出执行漏斗)
    assert _submitted_ids(fence_env) == [a["id"]]
    assert second["executed"] == 0
    assert second["async_booked"] == 0
    assert second["skipped"] == 1
    # bp 帽护栏未被放宽: 台账已含 A → 70k+6k+6k > 80k 拒 B
    assert (b["id"], "skipped_bp_cap") in _audit_actions(fence_env)


@pytest.mark.parametrize("pending_state",
                         ["SUBMITTED", "FILLED_UNBOOKED", "UNKNOWN"])
def test_pending_receipt_also_fences_cycle(fence_env, pending_state):
    """A 受理在途 (pending→B 预算闸前可能已异步 BOOKED): 同样 fence."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False, "state": pending_state}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    _preload_room(fence_env)
    result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"]]
    assert result["submitted_pending"] == 1
    assert result["executed"] == 0
    assert result["async_booked"] == 0
    assert fence_env.db.rows[b["id"]]["executed"] == 0


def test_plain_terminal_failure_does_not_fence(fence_env):
    """普通终态失败 (无在途回执, 状态停 PENDING): 不误 fence, B 正常尝试."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    _preload_room(fence_env)
    result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"], b["id"]]
    assert result["executed"] == 1
    assert result["async_booked"] == 0
    assert result["submitted_pending"] == 0
    assert result["skipped"] == 1
    assert (a["id"], "skipped_fail") in _audit_actions(fence_env)


def test_sync_success_keeps_in_cycle_budget_accounting(fence_env):
    """同步 success 沿用原计数: _max_deploy 轮内累加, B 被 bp 帽拒, 不设 fence."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": True}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    _preload_room(fence_env)
    result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"]]
    assert result["executed"] == 1
    assert result["async_booked"] == 0
    assert (b["id"], "skipped_bp_cap") in _audit_actions(fence_env)


def test_execute_exception_fences_cycle(fence_env):
    """execute 抛异常: 同设 fence, B 不尝试; 异常路径 TCA 收口仍完整."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"raise": "broker submit exploded"}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    _preload_room(fence_env)
    result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == []
    assert result["executed"] == 0
    assert result["skipped"] == 1
    assert result["errors"]
    assert fence_env.db.rows[b["id"]]["executed"] == 0
    assert fence_env.tca_flush.call_count == 1
    assert "exploded" in str(fence_env.tca_flush.call_args.kwargs.get("error"))
    assert (a["id"], "error") in _audit_actions(fence_env)


def test_execution_state_read_failure_fences_cycle(fence_env, caplog):
    """execution_state 读取异常 (无法判在途/终态): fail-safe 设 fence."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False}
    fence_env.behaviors[b["id"]] = {"success": True}
    fence_env.cfg["async_budget_cycle_fence_enabled"] = True
    fence_env.knobs["state_read_fail"] = True
    _preload_room(fence_env)
    with caplog.at_level(logging.WARNING):
        result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"]]
    assert fence_env.db.rows[b["id"]]["executed"] == 0
    assert result["skipped"] == 1
    assert any("execution_state 读取失败" in r.getMessage()
               for r in caplog.records)
    assert any("enabled=True" in m for m in _fence_log_messages(caplog))


_ABSENT = object()


@pytest.mark.parametrize("flag", [_ABSENT, False, None, 1, "1", "true"],
                         ids=["absent", "false", "none", "int-1", "str-1",
                              "str-true"])
def test_non_true_flag_values_do_not_enable_fence(fence_env, caplog, flag):
    """只有 `is True` 才开 fence: 缺省/0-假值/字符串'true'一律不开."""
    a, b = _two_candidates(fence_env)
    fence_env.behaviors[a["id"]] = {"success": False, "state": "BOOKED"}
    fence_env.behaviors[b["id"]] = {"success": True}
    if flag is _ABSENT:
        fence_env.cfg.pop("async_budget_cycle_fence_enabled", None)
    else:
        fence_env.cfg["async_budget_cycle_fence_enabled"] = flag
    _preload_room(fence_env)
    with caplog.at_level(logging.WARNING):
        result = fence_env.run_cycle()
    assert _submitted_ids(fence_env) == [a["id"], b["id"]]
    assert result["executed"] == 1
    assert result["async_booked"] == 1
    assert any("enabled=False" in m for m in _fence_log_messages(caplog))
