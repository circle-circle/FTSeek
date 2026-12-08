"""首批B 回归 (2026-12-04 审计, DEB-20261204-ext-short-backfill-and-da-zero-bp-failclose §2 风控反例):
DA 零购买力不得被回填为正预算.

修前病灶 (隔离复现 /tmp/recheck_20261204/repro02_da_zero_bp.py):
  capital_safety.get_available_budget_for_auto 已正确返回 0 (#187), 但只返回 float;
  execution_flow.load_budget_and_guardrails 见 0 一律按权益×80% 回填
  ($100k 权益/零购买力 → $80k 本地预算); auto_execute_flow 旧条件 `_bp_limit > 0`
  才比较 ⇒ 零预算静默放行; sim_entry_preflight 纯权益口径对 BP 全盲.

修后契约 (本文件):
  A. capital_safety 结构化状态 SSOT: ok / exhausted / bootstrap / unknown,
     float 契约逐值不变 (order_executor 等旧消费方不受影响).
  B. execution_flow: exhausted ⇒ 终止本轮 (broker_buying_power_exhausted), 不回填;
     unknown ⇒ 既有 equity×80% fallback 契约不变; bootstrap/ok ⇒ 不回填.
  C. auto_execute_flow 候选级守卫: `_bp_limit <= 0` fail-close (不再跳过比较).
  D. 行为级: 已刷新零购买力 + 正权益, 真实 run_playbook_auto_execute 入口
     ⇒ execute_instruction 调用次数 = 0.

全程临时 SQLite + 桩资本/桩服务, 零生产接触. 不触碰退出/撤单/对账链路
(load_budget_and_guardrails 只被新入场入口消费).
"""
import ast
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import app.coordinator.dual_mode_params as dmp
import app.risk.capital_safety as cs
from app.playbook.pipeline_parts import auto_execute_flow as aef
from app.playbook.pipeline_parts import execution_flow as ef


REPO = Path(__file__).resolve().parents[2]
FLOW_SRC = REPO / "app" / "playbook" / "pipeline_parts" / "auto_execute_flow.py"
TODAY = "2026-12-04"
REFRESHED = "2026-12-04T10:00:00-05:00"


def _fake_capital(bp, last_update, equity=100000.0):
    """真实 CapitalSafetySystem 方法 + 桩 _state (不触网络/配置初始化)."""
    obj = cs.CapitalSafetySystem.__new__(cs.CapitalSafetySystem)
    obj._state = SimpleNamespace(
        buying_power=bp, last_update=last_update, current_equity=equity)
    return obj


@pytest.fixture(autouse=True)
def _pinned_cap(monkeypatch):
    """激进度帽钉死 normal/0.6, 防生产配置漂移进断言."""
    monkeypatch.setattr(dmp, "get_current_aggression_level", lambda: "normal")
    monkeypatch.setattr(dmp, "get_conservative_param",
                        lambda key: 0.6 if key == "max_total_exposure" else None)


# ══ A. capital_safety 结构化状态 SSOT ══════════════════════════════════════

def test_refreshed_zero_bp_is_exhausted_not_bootstrap():
    st = _fake_capital(0.0, REFRESHED).get_auto_budget_status()
    assert st["status"] == "exhausted"
    assert st["budget"] == 0.0
    assert st["refreshed"] is True


def test_refreshed_negative_bp_is_exhausted():
    st = _fake_capital(-100.0, REFRESHED).get_auto_budget_status()
    assert st["status"] == "exhausted" and st["budget"] == 0.0


def test_never_refreshed_with_equity_is_bootstrap():
    """DEB-20260904 #187 既有安全契约: 启动早期估算保持不变."""
    st = _fake_capital(0.0, "", equity=100000.0).get_auto_budget_status()
    assert st["status"] == "bootstrap"
    assert st["budget"] == pytest.approx(100000.0 * 0.8 * 0.6)  # 48000
    assert st["refreshed"] is False


def test_never_refreshed_no_equity_is_unknown():
    st = _fake_capital(0.0, "", equity=0.0).get_auto_budget_status()
    assert st["status"] == "unknown" and st["budget"] == 0.0


def test_positive_bp_is_ok_with_cap():
    st = _fake_capital(50000.0, REFRESHED).get_auto_budget_status()
    assert st["status"] == "ok"
    assert st["budget"] == pytest.approx(30000.0)
    assert st["buying_power"] == 50000.0


def test_calculation_exception_is_unknown():
    obj = cs.CapitalSafetySystem.__new__(cs.CapitalSafetySystem)
    obj._state = None  # 属性访问异常 ⇒ unknown, 不抛
    st = obj.get_auto_budget_status()
    assert st["status"] == "unknown" and st["budget"] == 0.0


def test_cap_fallback_paths_unchanged(monkeypatch):
    # config 参数缺失 → _AUTO_LEVEL_CAPS[normal]=0.60
    monkeypatch.setattr(dmp, "get_conservative_param", lambda key: None)
    st = _fake_capital(50000.0, REFRESHED).get_auto_budget_status()
    assert st["budget"] == pytest.approx(30000.0)
    # 档位读取异常 → conservative 0.30 (原 fallback 语义)
    def _boom():
        raise RuntimeError("config unavailable")
    monkeypatch.setattr(dmp, "get_current_aggression_level", _boom)
    st = _fake_capital(50000.0, REFRESHED).get_auto_budget_status()
    assert st["budget"] == pytest.approx(15000.0)


@pytest.mark.parametrize("bp,last_update,equity", [
    (0.0, REFRESHED, 100000.0),
    (0.0, "", 100000.0),
    (0.0, "", 0.0),
    (50000.0, REFRESHED, 100000.0),
    (-5.0, REFRESHED, 100000.0),
])
def test_float_contract_parity(bp, last_update, equity):
    """float 口 = 结构化 budget 字段 (order_executor 等旧消费方逐值不变)."""
    obj = _fake_capital(bp, last_update, equity)
    assert obj.get_available_budget_for_auto() == obj.get_auto_budget_status()["budget"]


# ══ B. execution_flow 装配: exhausted 终止 / unknown 保持 fallback ═════════

@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    db = tmp_path / "tr.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE trade_records (entry_price REAL, quantity REAL, "
                 "source_type TEXT, exit_time TEXT, entry_time TEXT)")
    conn.commit()
    conn.close()
    import app.core.paths as core_paths
    import app.playbook.config as pb_config
    monkeypatch.setattr(core_paths, "get_trade_records_db_for_arm", lambda arm: str(db))
    monkeypatch.setattr(core_paths, "get_trade_records_db", lambda: str(db))
    monkeypatch.setattr(pb_config, "get_playbook_config", lambda: {})

    def _set_capital(obj):
        monkeypatch.setattr(cs, "get_capital_safety_system", lambda: obj)

    def _load():
        return ef.load_budget_and_guardrails(
            TODAY, resolve_sizing_base=lambda cfg: 100000.0,
            logger=logging.getLogger("test_zero_bp"))

    return SimpleNamespace(set_capital=_set_capital, load=_load, db=db)


def test_exhausted_terminates_without_equity_backfill(isolated_env):
    """核心反例: $100k 权益/已刷新零购买力 ⇒ 终止, 不得变 $80k 预算."""
    isolated_env.set_capital(_fake_capital(0.0, REFRESHED, equity=100000.0))
    ctx, term = isolated_env.load()
    assert ctx is None
    assert term["reason"] == "broker_buying_power_exhausted"
    assert term["executed"] == 0 and term["skipped"] == 0
    assert term["date"] == TODAY
    assert "refreshed=True" in term["detail"]


def test_unknown_keeps_existing_fallback_contract(isolated_env):
    """未知 (从未刷新且无权益) ⇒ 既有 equity×80% fallback 不变, 不冒充耗尽."""
    isolated_env.set_capital(_fake_capital(0.0, "", equity=0.0))
    ctx, term = isolated_env.load()
    assert term is None
    assert ctx["budget_limit"] == pytest.approx(80000.0)


def test_bootstrap_uses_estimate_without_fallback(isolated_env):
    isolated_env.set_capital(_fake_capital(0.0, "", equity=100000.0))
    ctx, term = isolated_env.load()
    assert term is None
    assert ctx["budget_limit"] == pytest.approx(48000.0)


def test_positive_bp_passes_with_cap(isolated_env):
    isolated_env.set_capital(_fake_capital(50000.0, REFRESHED))
    ctx, term = isolated_env.load()
    assert term is None
    assert ctx["budget_limit"] == pytest.approx(30000.0)


def test_legacy_float_stub_still_supported(isolated_env):
    """旧实现/桩只有 float 口: 正值照常, 0 视为 unknown 走 fallback."""
    isolated_env.set_capital(SimpleNamespace(get_available_budget_for_auto=lambda: 80000.0))
    ctx, term = isolated_env.load()
    assert term is None and ctx["budget_limit"] == pytest.approx(80000.0)
    isolated_env.set_capital(SimpleNamespace(get_available_budget_for_auto=lambda: 0.0))
    ctx, term = isolated_env.load()
    assert term is None and ctx["budget_limit"] == pytest.approx(80000.0)


def test_status_fn_exception_falls_back_not_crash(isolated_env):
    def _boom():
        raise RuntimeError("capital state unreadable")
    isolated_env.set_capital(SimpleNamespace(
        get_auto_budget_status=_boom,
        get_available_budget_for_auto=lambda: 0.0))
    ctx, term = isolated_env.load()
    assert term is None and ctx["budget_limit"] == pytest.approx(80000.0)


def test_capital_system_exception_falls_back(isolated_env):
    import app.risk.capital_safety as _cs
    import unittest.mock as _mock
    with _mock.patch.object(_cs, "get_capital_safety_system",
                            side_effect=RuntimeError("init failed")):
        ctx, term = isolated_env.load()
    assert term is None and ctx["budget_limit"] == pytest.approx(80000.0)


# ══ C. 候选级守卫: 生产表达式真值表 (ast 提取, 不是抄一份) ═════════════════

def test_bp_guard_expression_fails_close_on_zero():
    src = FLOW_SRC.read_text(encoding="utf-8")
    tree = ast.parse(src)
    conds = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            seg = ast.get_source_segment(src, node.test)
            if seg and "_bp_limit" in seg and "_new_notional" in seg:
                conds.append(seg)
    assert len(conds) == 1, f"守卫表达式应唯一, 实得: {conds}"
    expr = compile(conds[0], "<bp_guard>", "eval")
    # (bp_limit, max_deploy, new_notional) → 是否跳过
    cases = [
        (0.0, 0.0, 6000.0, True),     # 零预算 + $6k 候选 ⇒ 拒 (修前此处放行)
        (0.0, 0.0, 0.0, True),       # 零预算即便零名义也 fail-close
        (-1.0, 0.0, 100.0, True),    # 负值同样拒
        (30000.0, 0.0, 6000.0, False),   # 正预算足额 ⇒ 过
        (80000.0, 0.0, 6000.0, False),
        (30000.0, 25000.0, 6000.0, True),  # 正预算不足 ⇒ 拒 (原语义保持)
    ]
    for bp, deploy, new, expected in cases:
        got = bool(eval(expr, {"_bp_limit": bp, "_max_deploy": deploy,
                               "_new_notional": new}))
        assert got is expected, (bp, deploy, new, got, expected)
    # 旧病灶条件不得残留
    assert "if _bp_limit > 0 and" not in src


# ══ D. 行为级: 真实入口 + 已刷新零购买力 ⇒ 下单调用次数 = 0 ════════════════

def test_exhausted_bp_zero_order_calls_through_real_entry(isolated_env, monkeypatch):
    import app.playbook.db as pb_db
    import app.playbook.playbook_service as pb_service
    import app.playbook.pipeline_parts.risk_gates as rg

    isolated_env.set_capital(_fake_capital(0.0, REFRESHED, equity=100000.0))
    monkeypatch.setattr(rg, "no_trade_short_sim_experiment_active", lambda: False)

    class _FakeDB:
        def __init__(self):
            self.guardrail_skips = []

        def get_instructions_by_date(self, today):
            return [{"id": 1, "symbol": "US.TESTCO", "triggered": 1, "executed": 0,
                     "direction": "BUY", "entry_price": 100.0, "position_size": 60}]

        def mark_instruction_guardrail_skip(self, *a, **k):
            self.guardrail_skips.append((a, k))

    class _RecordingService:
        def __init__(self):
            self.calls = []

        def execute_instruction(self, **kwargs):
            self.calls.append(kwargs)
            return {"success": True}

    fake_db = _FakeDB()
    service = _RecordingService()
    audit_calls = []
    monkeypatch.setattr(pb_db, "route_playbook_db", lambda env: fake_db)
    monkeypatch.setattr(pb_service, "PlaybookService", lambda database=None: service)

    logger = logging.getLogger("test_zero_bp_behavior")
    result = aef.run_playbook_auto_execute(
        SimpleNamespace(),
        force=True,
        datetime_cls=datetime,
        _now_et=lambda: ZoneInfo("America/New_York"),
        _today_et_str=lambda: TODAY,
        module_file=str(Path(isolated_env.db).parent / "pipeline.py"),
        logger=logger,
        INVALIDATED_SKIP_REASONS=set(),
        _CC_NORM_LOGGED=set(),
        _CC_NORM_LOGGED_MAX=100,
        _auto_execute_preflight=lambda today, logger=None, regime_audit=None: None,
        _chase_cap_round_bump=lambda *a, **k: None,
        _check_bridge_health_and_alert=lambda *a, **k: None,
        _check_intraday_trigger=lambda *a, **k: None,
        _check_same_day_hard_stop_cooldown=lambda *a, **k: None,
        _compute_volatility_based_sl_tp=lambda *a, **k: None,
        _emit_exec_gate_audit=lambda *a, **k: audit_calls.append((a, k)),
        _is_trading_day_today=lambda: True,
        _live_engineering_probe_context=lambda: {},
        _load_execution_budget=lambda today: ef.load_budget_and_guardrails(
            today, resolve_sizing_base=lambda cfg: 100000.0, logger=logger),
        _mirror_instruction_to_live_if_allowed=lambda *a, **k: None,
        _normalize_regime_str=lambda ctx: "RISK_ON",
        _playbook_cfg=lambda k, d=None: {"auto_execute": True}.get(k, d),
        _positive_finite_atr=lambda v: False,
        _resolve_sizing_base=lambda cfg: 100000.0,
        _shadow_dedup_claim=lambda *a, **k: True,
        _shadow_dedup_commit=lambda *a, **k: None,
        _vol_bucket_sl_bounds=lambda *a, **k: None,
    )
    assert result is not None
    assert result["reason"] == "broker_buying_power_exhausted"
    assert result["executed"] == 0 and result["skipped"] == 0
    # 核心验收: 下单调用次数为零 (候选 $6,000 在旧病灶下会通过本地预检).
    assert service.calls == []
    assert audit_calls == []
    assert fake_db.guardrail_skips == []
