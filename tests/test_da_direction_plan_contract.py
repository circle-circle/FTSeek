"""DA priced-in UNKNOWN and deterministic SKIP plan-contract tests."""
from __future__ import annotations

import ast
import copy
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import textwrap

import pytest

from scripts import da_model_ab_replay as replay

SKILL = Path("/root/.hermes/skills/deep-stock-analysis/scripts")
LLM_SYNTH = SKILL / "llm_synth.py"
PILOT = Path("/opt/ftseek/FTSeek-US/data/shadow/da_instruction_prompt/pilot_20261217")

pytestmark = pytest.mark.skipif(not LLM_SYNTH.is_file(), reason="deep-stock-analysis skill 不可用")


def _function(name, **flags):
    tree = ast.parse(LLM_SYNTH.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(nodes) == 1
    module = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = {
        "config": SimpleNamespace(**flags),
        "SYSTEM_PROMPT": replay.load_system_prompt(),
        "_PRICED_IN_NO_MOVE_LEGACY": replay._PRICED_IN_NO_MOVE_LEGACY,
        "_PRICED_IN_NO_MOVE_UNKNOWN": replay._PRICED_IN_NO_MOVE_UNKNOWN,
        "_SKIP_DIRECTIONAL_PLAN_FIELDS": (
            "entry_price", "entry_archetype", "stop_loss", "stop_loss_price",
            "take_profit", "take_profit_price", "confirmation", "chase_cap_price",
        ),
    }
    exec(compile(module, str(LLM_SYNTH), "exec"), namespace)
    return namespace[name]


def _skip_card():
    return {
        "direction": "SKIP",
        "execution_plan": {
            "entry_price": 650.0,
            "entry_archetype": "PULLBACK_LIMIT",
            "stop_loss": "研究止损文本",
            "stop_loss_price": 636.5,
            "take_profit": "研究止盈文本",
            "take_profit_price": 673.0,
            "confirmation": {"price_level": 650.0},
            "chase_cap_price": 662.75,
            "entry_strategy": "放量收复后再评估",
            "tripwires": [{"metric": "量比", "operator": ">", "value": 2}],
            "invalidation": "放量收复MA60",
            "invalidation_triggers": [{"metric": "收盘价", "operator": ">", "value": 667.36}],
        },
    }


def test_skip_sanitizer_default_off_is_byte_identical():
    card = _skip_card()
    before = copy.deepcopy(card)
    assert _function("_enforce_direction_plan_consistency", DA_DIRECTION_PLAN_CONTRACT=False)(card) == before


def test_skip_sanitizer_clears_only_execution_fields():
    card = _skip_card()
    result = _function("_enforce_direction_plan_consistency", DA_DIRECTION_PLAN_CONTRACT=True)(card)
    for field in (
        "entry_price", "entry_archetype", "stop_loss", "stop_loss_price",
        "take_profit", "take_profit_price", "confirmation", "chase_cap_price",
    ):
        assert result["execution_plan"][field] is None
    assert result["execution_plan"]["entry_strategy"] == "放量收复后再评估"
    assert result["execution_plan"]["tripwires"]
    assert result["execution_plan"]["invalidation"] == "放量收复MA60"
    assert result["execution_plan"]["invalidation_triggers"]
    assert set(result["_direction_plan_contract_cleared"]) == {
        "entry_price", "entry_archetype", "stop_loss", "stop_loss_price",
        "take_profit", "take_profit_price", "confirmation", "chase_cap_price",
    }


def test_directional_card_and_empty_skip_plan_are_untouched():
    buy = {"direction": "BUY", "execution_plan": {"entry_price": 100}}
    assert _function("_enforce_direction_plan_consistency", DA_DIRECTION_PLAN_CONTRACT=True)(buy) == buy
    skip = {"direction": "SKIP", "execution_plan": {"entry_strategy": "只观察"}}
    result = _function("_enforce_direction_plan_consistency", DA_DIRECTION_PLAN_CONTRACT=True)(skip)
    assert result == skip
    assert "_direction_plan_contract_cleared" not in result


def test_effective_system_prompt_default_and_unknown_arm():
    original = replay.load_system_prompt()
    off = _function("_effective_system_prompt", DA_PRICED_IN_UNKNOWN=False)()
    on = _function("_effective_system_prompt", DA_PRICED_IN_UNKNOWN=True)()
    assert off == original
    assert on == replay.build_system_variant(original, "priced_in_unknown")
    assert "这是真 edge 来源" not in on
    assert "定价程度记为 UNKNOWN" in on


def test_new_flags_default_off_in_fresh_config(tmp_path, monkeypatch):
    empty = tmp_path / "empty.env"
    empty.write_text("")
    source = (SKILL / "config.py").read_text().replace(
        'FTSEEK_ENV = "/opt/ftseek/FTSeek-US/.env.us"', f'FTSEEK_ENV = "{empty}"',
    )
    path = tmp_path / "config_isolated.py"
    path.write_text(source)
    monkeypatch.delenv("DA_PRICED_IN_UNKNOWN", raising=False)
    monkeypatch.delenv("DA_DIRECTION_PLAN_CONTRACT", raising=False)
    loader = importlib.machinery.SourceFileLoader("da_contract_config_default", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    assert module.DA_PRICED_IN_UNKNOWN is False
    assert module.DA_DIRECTION_PLAN_CONTRACT is False


def test_pricing_flag_changes_prompt_hash_branch():
    tree = ast.parse(LLM_SYNTH.read_text(encoding="utf-8"))
    synthesize = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "synthesize")
    assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
               and node.func.id == "_prompt_fingerprint" for node in ast.walk(synthesize))
    assert "DA_PRICED_IN_UNKNOWN" in ast.get_source_segment(LLM_SYNTH.read_text(), synthesize)


@pytest.mark.skipif(not (PILOT / "2026-12-11_priced_in_unknown.jsonl").exists(),
                    reason="authorized pilot artifacts unavailable")
def test_actual_treatment_skip_violations_are_removed_without_llm():
    sanitizer = _function("_enforce_direction_plan_consistency", DA_DIRECTION_PLAN_CONTRACT=True)
    cleared = []
    for path in sorted(PILOT.glob("*_priced_in_unknown.jsonl")):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            card = record.get("card") or {}
            if card.get("direction") != "SKIP":
                continue
            before = copy.deepcopy(card)
            result = sanitizer(card)
            if result != before:
                cleared.append((path.name, record["symbol"], result))
    assert len(cleared) == 2
    for _, _, result in cleared:
        for field in (
            "entry_price", "entry_archetype", "stop_loss", "stop_loss_price",
            "take_profit", "take_profit_price", "confirmation", "chase_cap_price",
        ):
            assert result["execution_plan"].get(field) is None


def test_full_synthesize_applies_flags_and_fingerprint_without_model():
    code = textwrap.dedent("""
        import json
        import llm_synth as L
        captured = {}
        L._format_data_for_prompt = lambda collected: "## 标的基本面\\nTEST"
        L._apply_prev_close_fix = lambda collected: collected
        L._load_negative_claims_warning_for_prompt = lambda: ""
        L._load_condition_blacklist_for_prompt = lambda: ""
        L._load_symbol_card_for_prompt = lambda *args: ("", False)
        L._load_trading_card_for_prompt = lambda *args: ""
        L._run_challenger = lambda *args, **kwargs: None
        L._verify_sourced_numbers = lambda *args, **kwargs: {}
        def fake_call(system, user, **kwargs):
            captured["system"] = system
            return {
                "direction": "SKIP", "rating": "观望", "score": 4,
                "skip_reason": "定价程度未知，等待独立证据",
                "executive_summary": "summary", "causal_chain": "event -> price",
                "bull_case": [], "bear_case": [],
                "execution_plan": {
                    "entry_price": 650.0, "stop_loss_price": 636.5,
                    "take_profit_price": 673.0, "chase_cap_price": 662.75,
                    "confirmation": {"price_level": 650.0},
                    "entry_strategy": "放量后再评估",
                },
            }
        L._call_llm = fake_call
        result = L.synthesize({"symbol": "US.TEST", "snapshot": {}})
        print(json.dumps({
            "system": captured["system"],
            "result": result,
            "baseline_prompt_hash": L.PROMPT_HASH,
        }, ensure_ascii=False))
    """)
    env = os.environ.copy()
    env.update({
        "PYTHONPATH": os.pathsep.join([str(SKILL), str(Path(__file__).resolve().parents[1])]),
        "DA_PRICED_IN_UNKNOWN": "1", "DA_DIRECTION_PLAN_CONTRACT": "1",
        "DA_EVENT_CONTEXT_INJECT": "0", "PYTHONDONTWRITEBYTECODE": "1",
    })
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=env, timeout=30, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    result = payload["result"]
    assert "定价程度记为 UNKNOWN" in payload["system"]
    assert "这是真 edge 来源" not in payload["system"]
    for field in ("entry_price", "stop_loss_price", "take_profit_price", "chase_cap_price", "confirmation"):
        assert result["execution_plan"][field] is None
    assert result["execution_plan"]["entry_strategy"] == "放量后再评估"
    assert result["_prompt_hash"] != payload["baseline_prompt_hash"]
    assert result["_prompt_hash"]
