"""单日开仓数帽命中 ⇒ 终态 skip (2026-12-16).

背景: 2026-12-16 日计数帽 16 在 09:59:49 打满后, 5 个已触发候选被
`skipped_max_positions` 每 ~3 分钟复评一次, 共 64 轮/3.5h 直到 14:00 触发窗截止。
计数 (substr(entry_time,1,10)=today) 只增不减 ⇒ 这些复评不可能再放行。

本测试守三件事:
  1. `_mark_daily_cap_terminal` 把 skip_reason 写库 + 写回内存 inst
  2. 写库异常只 warn 且不污染 inst (退回旧行为: 下轮继续复评, 不误放行)
  3. 该 skip_reason 已并入 INVALIDATED_SKIP_REASONS (头检直接跳过) + 分支接线契约
"""
import logging
from types import SimpleNamespace

from app.playbook.pipeline_parts import auto_execute_flow as aef

LOG = logging.getLogger("test_daily_cap_terminal")


class _FakeDB:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def update_instruction_tracking(self, instruction_id, updates):
        if self.error is not None:
            raise self.error
        self.calls.append((instruction_id, dict(updates)))


def test_marks_terminal_skip_and_updates_memory():
    db = _FakeDB()
    inst = {"id": 77, "symbol": "US.SPCX", "skip_reason": ""}
    assert aef._mark_daily_cap_terminal(db, inst, LOG) is True
    assert db.calls == [(77, {"skip_reason": "daily_open_count_cap"})]
    assert inst["skip_reason"] == "daily_open_count_cap"


def test_db_failure_is_warn_only_and_leaves_instruction_pending():
    db = _FakeDB(error=RuntimeError("db locked"))
    inst = {"id": 78, "symbol": "US.GOOG", "skip_reason": "falsification_slope_blocked"}
    assert aef._mark_daily_cap_terminal(db, inst, LOG) is False
    # 不写内存 ⇒ 下一轮照旧复评 (旧行为), 不会因为写库失败而把指令静默作废
    assert inst["skip_reason"] == "falsification_slope_blocked"


def test_reason_is_invalidated_head_check_set():
    from app.playbook.pipeline import INVALIDATED_SKIP_REASONS
    assert aef.DAILY_CAP_TERMINAL_SKIP_REASON == "daily_open_count_cap"
    assert aef.DAILY_CAP_TERMINAL_SKIP_REASON in INVALIDATED_SKIP_REASONS


def test_cap_branch_calls_terminal_helper_after_audit():
    """源码契约: 数量帽分支在 audit 之后调用终态标记 (不能只加审计不落终态)."""
    src = aef.__file__
    with open(src, encoding="utf-8") as fh:
        text = fh.read()
    marker = 'action="skipped_max_positions"'
    idx = text.index(marker)
    tail = text[idx:idx + 400]
    assert "_mark_daily_cap_terminal(db, inst, logger)" in tail
