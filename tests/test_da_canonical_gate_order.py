"""DA canonical view 必须先于 Gate（测量完整性，非交易阈值变更）。"""
import ast
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL = Path("/root/.hermes/skills/deep-stock-analysis/scripts")
PIPELINE = SKILL / "pipeline.py"


def _tree():
    return ast.parse(PIPELINE.read_text(encoding="utf-8"))


def _func(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"pipeline.py 缺少入口 {name}")


def _calls(node):
    return [n for n in ast.walk(node) if isinstance(n, ast.Call)]


def _call_name(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        base = f.value.id if isinstance(f.value, ast.Name) else ""
        return f"{base}.{f.attr}"
    if isinstance(f, ast.Name):
        return f.id
    return ""


_DIRECT_ADAPT = ("adapter.to_voting_result", "_adapter.to_voting_result")


def test_helper_is_the_only_voting_result_constructor():
    """全文件唯一 to_voting_result 构造点 = helper, 且单参 (外部 monkeypatch 兼容)。"""
    tree = _tree()
    helper = _func(tree, "_ensure_ftseek_views")
    direct = [c for c in _calls(tree) if _call_name(c) in _DIRECT_ADAPT]
    assert len(direct) == 1
    assert helper.lineno < direct[0].lineno <= helper.end_lineno
    assert len(direct[0].args) == 1 and not direct[0].keywords


def test_run_full_builds_canonical_before_gate_and_stage4_reuses():
    fn = _func(_tree(), "run_full")
    calls = _calls(fn)
    build = [c.lineno for c in calls if _call_name(c) == "_ensure_ftseek_views"]
    gate = [c.lineno for c in calls if _call_name(c) == "signal_gate.evaluate_signal"]
    assert build and gate, "run_full 必须有 canonical 构造与 Gate"
    assert min(build) < min(gate), "canonical 必须先于 Gate"
    assert not [c for c in calls if _call_name(c) in _DIRECT_ADAPT], "入口不得重复适配"
    inst = [c for c in calls if _call_name(c) == "adapter.analysis_to_instruction"]
    assert inst, "Stage4 必须经 analysis_to_instruction"
    assert all(any(k.arg == "voting_result" for k in c.keywords) for c in inst), \
        "Stage4 必须复用 canonical voting_result"


def test_run_analyze_only_builds_canonical_before_gate():
    fn = _func(_tree(), "run_analyze_only")
    calls = _calls(fn)
    build = [c.lineno for c in calls if _call_name(c) == "_ensure_ftseek_views"]
    gate = [c.lineno for c in calls if _call_name(c) == "signal_gate.evaluate_signal"]
    assert build and gate, "run_analyze_only 必须有 canonical 构造与 Gate"
    assert min(build) < min(gate), "canonical 必须先于 Gate"
    assert not [c for c in calls if _call_name(c) in _DIRECT_ADAPT]


def test_bridge_reuses_canonical_and_warn_copy_does_not_pollute():
    fn = _func(_tree(), "_write_bridge_file")
    calls = _calls(fn)
    assert [c for c in calls if _call_name(c) == "_ensure_ftseek_views"], "bridge 必须复用 canonical"
    assert not [c for c in calls if _call_name(c) in _DIRECT_ADAPT], "bridge 不得重复适配"
    copies = [n for n in ast.walk(fn) if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "vr" for t in n.targets)
              and isinstance(n.value, ast.Call) and _call_name(n.value) == "dict"
              and n.value.args and isinstance(n.value.args[0], ast.Name)
              and n.value.args[0].id == "_canonical_vr"]
    assert copies, "WARN confidence 覆盖必须作用于 canonical 的局部 copy"


def test_adapter_reuse_signature():
    # 独立模块名加载，避免污染 pytest 进程的 sys.path/sys.modules。
    spec = importlib.util.spec_from_file_location("_deb20261213_da_adapter", SKILL / "adapter.py")
    assert spec is not None and spec.loader is not None
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    for name in ("to_signal_score", "to_exit_meta", "analysis_to_instruction"):
        params = inspect.signature(getattr(adapter, name)).parameters
        assert "voting_result" in params, f"{name} 必须支持 canonical 复用"
        assert params["voting_result"].default is None
    tv = inspect.signature(adapter.to_voting_result).parameters
    assert list(tv) == ["analysis"], "to_voting_result 签名单参不动 (外部契约)"


def test_gate_consumes_conditions_and_rr_when_view_is_present():
    # DA skill 与仓内都有 config.py；仅插 sys.path 不能覆盖已缓存的仓内 config。
    # 在干净子进程中让 skill path 优先，并 stub 全部 IO，避免混跑污染/生产读写。
    code = textwrap.dedent("""
        import json
        import strategy_memory
        import signal_gate

        strategy_memory.get_strategy_hint = lambda **_kwargs: {}
        signal_gate._load_claim_ic_for_gate = lambda *_args, **_kwargs: None
        signal_gate._load_regime_for_gate = lambda *_args, **_kwargs: None
        analysis = {
            "symbol": "US.TEST", "action": "BUY", "score": 7,
            "_llm_output": {"confidence": "中高"},
            "_ftseek": {"voting_result": {
                "conditions": ["price_above_vwap"],
                "entry_price": 100.0, "stop_loss": 95.0, "take_profit": 110.0,
            }},
        }
        print(json.dumps(signal_gate.evaluate_signal(analysis), ensure_ascii=False))
    """)
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(SKILL), str(REPO), env.get("PYTHONPATH", "")])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=30, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["strategy_hint"]["risk_reward"] == 2.0
    assert not any("无conditions" in reason for reason in result["reasons"])
