"""执行漏斗审计必须留下「为什么被拒」(2026-12-09 缺陷修复).

病灶 (2026-12-08 实测): `data/shadow/exec_gate_audit.jsonl` 的
`action="skipped_fail"` 行只有符号/价格/尺寸, **没有原因** —— 当天 UBER 39 行、
BA 2 行全部无因。后果: 盘中诊断无法区分「价格门拦下 (根本没下单)」与
「下单发出却被账户风险预算拒」, 12/08 的 13 条挂单里 7 条其实是后者, 报告却
只显示 chase_cap/vwap/slope ⇒ 被读成"追价帽拦的"。

修法 (两处, 零交易行为变更):
  ① `auto_execute_flow.run_playbook_auto_execute` 的 skipped_fail 分支把
     `result["message"]` 存进 `_fail_why`, 并作为 `extra={"skip_why": ...}`
     传给 `_emit_exec_gate_audit` (每条指令前重置, 防跨条串味)。
  ② `risk_gates._emit_exec_gate_audit` 早已 `row.update(extra)`, 这里用一条
     行为用例钉住「extra 里的原因真的落盘」(不是只在源码里出现)。
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

REPO = Path(__file__).resolve().parent.parent
FLOW_SRC = (REPO / "app" / "playbook" / "pipeline_parts" /
            "auto_execute_flow.py").read_text(encoding="utf-8")


def test_emit_lands_skip_why_in_jsonl(tmp_path, monkeypatch):
    """行为: extra={"skip_why": ...} 必须出现在落盘行的顶层字段里。"""
    from app.playbook.pipeline_parts import risk_gates

    # 输出路径 = Path(module_file).parents[2]/data/shadow/exec_gate_audit.jsonl
    # 生产传的是 pipeline.py 的 __file__ (app/playbook/pipeline.py) ⇒ parents[2] = 仓根
    fake_module = tmp_path / "app" / "playbook" / "pipeline.py"
    fake_module.parent.mkdir(parents=True, exist_ok=True)
    fake_module.write_text("# stub\n", encoding="utf-8")

    inst = {"id": 1, "symbol": "US.BA", "direction": "SELL_SHORT",
            "confidence": 35, "decision_id": "DA-x", "date": "2026-12-08"}
    risk_gates._emit_exec_gate_audit(
        inst, action="skipped_fail", entry=163.29, size=23, notional=0.0,
        extra={"skip_why": "[SIM_ENTRY_BUDGET] remaining_budget_insufficient"},
        module_file=str(fake_module))

    out = tmp_path / "data" / "shadow" / "exec_gate_audit.jsonl"
    assert out.exists(), "审计行未落盘"
    row = json.loads(out.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert row["action"] == "skipped_fail"
    assert row["skip_why"].startswith("[SIM_ENTRY_BUDGET]"), row


def test_flow_records_failure_reason_instead_of_dropping_it():
    """源码契约: skipped_fail 分支必须留原因, 且每条指令前重置 (防跨条串味)。

    这条守的是「原因被静默丢弃」——修前该分支只 log WARNING, 审计行无原因,
    任何只查审计表的读数面都答不出"为什么没成交"。
    """
    assert '_fail_why = ""' in FLOW_SRC, "缺少逐指令重置 (_fail_why 会跨条串味)"
    assert '_fail_why = str(result.get("message") or "")' in FLOW_SRC, (
        "skipped_fail 分支未记录失败原因 ⇒ 审计只剩动作没有理由")
    assert '**({"skip_why": _fail_why} if _fail_why else {})' in FLOW_SRC, (
        "失败原因未传入 exec_gate_audit extra")