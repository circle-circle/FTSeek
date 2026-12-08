"""DEB-20261204 后续批次1 验收: DA 暂缓后携带的自动股数必须同源重算。

审计反例: 第一轮暂缓持有 60 股计划; 第二轮风险变严 (RISK_ON→RISK_OFF)、
止损变宽 (ATR 2.5→3.9) ⇒ 当轮规则应重算为 38 股。旧实现 `ps<=0` 门让
携带股数整块跳过 sizing SSOT, 沿用 60 股 (计划风险超当轮预算 ~58%)。

复用 test_entry_data_bounded_fetch 的 hermetic env (外部边界全 fake、
只允许 tmp 写入); sizing 与 vol_bucket 用**真实** instruction_generator
实现, 证明「从风险基数×当轮乘数重算」而非「旧股数×系数」。
MOM 显式股数路径结构隔离 (_mom_policy≠None ⇒ _dr=None ⇒ 不进本块),
由 tests/playbook/test_mom_etf_v1_flow.py / test_mom_instruction_isolation.py
回归覆盖, 不在本文件重复造 MOM 夹具。
"""
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.playbook.test_entry_data_bounded_fetch import env  # noqa: F401


def _real_ig(env):
    """在 hermetic env 内加载真实 instruction_generator (补齐其模块级依赖桩)。"""
    sys.modules["app.playbook.market_regime"].RegimeContext = SimpleNamespace
    sys.modules["app.playbook.config"].PlaybookConfig = dict
    env.module("app.playbook.data_collector", PlaybookData=SimpleNamespace)
    env.module("app.playbook.condition_taxonomy", CONDITION_TAXONOMY={},
               validate_conditions=Mock(), get_taxonomy_for_prompt=Mock())
    return env.load("app.playbook.instruction_generator",
                    "app/playbook/instruction_generator.py")


def _setup(env):
    ig = _real_ig(env)
    env.cfg["risk_pct"] = 0.5
    env.cfg["max_position_pct"] = 0.06
    env.cfg["vol_buckets"] = {"mid": {"atr_pct_max": 999, "sl_multiplier": 1.0,
                                      "sl_floor_pct": 1.0, "sl_ceil_pct": 10.0,
                                      "tp_multiplier": 2.0}}
    env.row.update(position_size=0, direction="BUY", entry_price=100.0, stop_loss=96.0)
    env.module("app.risk.capital_safety", get_capital_safety_system=lambda: SimpleNamespace(
        get_position_multiplier=lambda: 1, get_risk_multiplier=lambda: 1))
    env.router.get_full_market_context.return_value = {
        "price": 100.0, "ask": 100.0, "bid": 99.9, "atr": 2.5, "prev_close": 100.0}
    return ig


def _gate(env, action):
    env.module("app.playbook.entry_confirm_gate", defer_pending=lambda *a: False,
               gate_at_execute=lambda *a, **k: action, confirm_gate_config=lambda cfg: {})


def _overrides(ig):
    return {"_compute_volatility_based_sl_tp": ig._compute_volatility_based_sl_tp,
            "_vol_bucket_sl_bounds": ig._vol_bucket_sl_bounds}


def test_deferred_60_shares_recomputed_to_38_after_risk_tightens(env):
    """必过验收: 第一轮暂缓写回 60 股; 第二轮 RISK_OFF+止损变宽 ⇒ 38 股, 不是 60。"""
    ig = _setup(env)
    _gate(env, "defer")
    r1 = env.run_auto(reprice=True, overrides=_overrides(ig))
    assert r1["executed"] == 0 and r1["skipped"] == 1
    # 第一轮: SL=100×(1−2.5%)=97.5, 风险预算$500/2.5=200股 → 6%帽 $6000/100=60
    assert env.row["position_size"] == 60
    assert env.row["stop_loss"] == 97.5
    env.service.execute_instruction.assert_not_called()

    # 第二轮: 风险变严 RISK_OFF(×0.3) + ATR 3.9 ⇒ SL=96.1, int(150/3.9)=38
    env.router.get_full_market_context.return_value = {
        "price": 100.0, "ask": 100.0, "bid": 99.9, "atr": 3.9, "prev_close": 100.0}
    env.regime_assess.return_value = SimpleNamespace(regime="RISK_OFF", vix=24.0)
    _gate(env, "allow")
    r2 = env.run_auto(reprice=True, overrides=_overrides(ig))
    assert r2["executed"] == 1
    cp = env.service.execute_instruction.call_args.kwargs["custom_params"]
    assert cp["position_size"] == 38, "携带 60 股必须按当轮规则重算为 38"
    assert cp["stop_loss"] == 96.1
    # 计划风险回到当轮预算内: 38×3.9=148.2 ≤ 500×0.3=150 (旧口径 60×3.9=234 超标)
    assert cp["position_size"] * abs(cp["entry_price"] - cp["stop_loss"]) <= 150.0


def test_carried_size_same_inputs_idempotent_not_double_shrunk(env):
    """输入不变 ⇒ 重算仍 60 (幂等), 不是 60×系数 的双重缩小。"""
    ig = _setup(env)
    _gate(env, "defer")
    env.run_auto(reprice=True, overrides=_overrides(ig))
    assert env.row["position_size"] == 60
    _gate(env, "allow")
    r2 = env.run_auto(reprice=True, overrides=_overrides(ig))
    assert r2["executed"] == 1
    assert env.service.execute_instruction.call_args.kwargs["custom_params"]["position_size"] == 60


@pytest.mark.parametrize("as_json", [True, False])
def test_explicit_manual_size_preserved(env, as_json):
    """显式人工股数 (metadata_json.size_source=='manual') 保留, 不触发重算。"""
    ig = _setup(env)
    sizing_spy = Mock(wraps=ig.compute_position_size)
    ig.compute_position_size = sizing_spy
    meta = {"size_source": "manual"}
    env.row["position_size"] = 25
    env.row["metadata_json"] = json.dumps(meta) if as_json else meta
    _gate(env, "allow")
    r = env.run_auto(reprice=True, overrides=_overrides(ig))
    assert r["executed"] == 1
    sizing_spy.assert_not_called()
    assert env.service.execute_instruction.call_args.kwargs["custom_params"]["position_size"] == 25


def test_corrupt_metadata_falls_back_to_recompute(env):
    """metadata 损坏 ⇒ 按自动股数同源重算 (可缩可放, 25→60), 不因解析失败保留旧股数。"""
    ig = _setup(env)
    env.row["position_size"] = 25
    env.row["metadata_json"] = "{broken json"
    _gate(env, "allow")
    r = env.run_auto(reprice=True, overrides=_overrides(ig))
    assert r["executed"] == 1
    assert env.service.execute_instruction.call_args.kwargs["custom_params"]["position_size"] == 60
