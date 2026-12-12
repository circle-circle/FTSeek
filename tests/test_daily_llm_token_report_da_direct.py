"""scripts/daily_llm_token_report.py DA 直连段契约测试 (2026-09-01, PE 审阅执行批).

背景: DA 走 skill urllib 直连 DashScope, 不落 llm_audit.db → 日报/预算告警此前对
全链最大 LLM 消费方 (~96% 成本, 8/31 实测 $2.97/$3.10) 完全失明。本批把
da_checkpoint/{day}/*.json 的 _llm_output._usage 归集进日报 (总计/预算/环比全链口径)。

本测试只验归集与展示逻辑 (tmp 目录打桩), 不碰生产 checkpoint / 不发飞书。
回滚: 删本文件 + revert scripts/daily_llm_token_report.py 即可。
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_spec = importlib.util.spec_from_file_location(
    "daily_llm_token_report", PROJECT_ROOT / "scripts" / "daily_llm_token_report.py"
)
rep = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rep)


def _mk_ckpt(day_dir: Path, symbol: str, tok_in: int, tok_out: int,
             cached: int = 0, finish: str = "stop", with_debate: bool = True,
             raw: bool = False, model: str = "qwen3.7-max"):
    day_dir.mkdir(parents=True, exist_ok=True)
    name = f"{symbol}.raw.json" if raw else f"{symbol}.json"
    doc = {}
    if not raw:
        doc["_llm_output"] = {
            "_usage": {"prompt_tokens": tok_in, "completion_tokens": tok_out,
                        "prompt_tokens_details": {"cached_tokens": cached}},
            "_finish_reason": finish,
            "_model_reported": model,
        }
        if with_debate:
            doc["_llm_output"]["_debate"] = {"challenger_verdict": "AGREE"}
    else:
        doc = {"schema": "da_raw_inputs/v1"}
    (day_dir / name).write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture
def tmp_data(monkeypatch, tmp_path):
    monkeypatch.setattr(rep, "DATA", tmp_path)
    return tmp_path


def test_da_direct_empty_day(tmp_data):
    out = rep._query_da_direct("2026-01-01")
    assert out["calls"] == 0 and out["cost"] == 0.0 and out["challenger_calls"] == 0


def test_da_direct_aggregates_usage_and_cost(tmp_data):
    day = tmp_data / "da_checkpoint" / "2026-08-31"
    _mk_ckpt(day, "US.AAA", 8000, 2000, cached=1800)
    _mk_ckpt(day, "US.BBB", 9000, 2500, finish="length")
    _mk_ckpt(day, "US.CCC", 100, 50, raw=True)  # 生料档必须被排除
    out = rep._query_da_direct("2026-08-31")
    assert out["calls"] == 2  # raw.json 不计
    assert out["tok_in"] == 17000 and out["tok_out"] == 4500
    assert out["cached"] == 1800
    assert out["trunc"] == 1  # finish_reason=length 计数
    assert out["challenger_calls"] == 2
    # 价格随 config/unified_config.yaml llm.models.qwen 变动 (2026-08-27 qwen-max→flash 降档
    # 后成本口径已迁; 硬编码 0.008/0.024 是旧价, 读 SSOT 对齐避免下次调价又红).
    costs = rep._llm_model_costs()
    cin, cout = costs.get("qwen3.7-max", (0.0, 0.0))
    assert out["cost"] == pytest.approx(17.0 * cin + 4.5 * cout, rel=1e-6)


def test_da_direct_tolerates_corrupt_file(tmp_data):
    day = tmp_data / "da_checkpoint" / "2026-08-31"
    day.mkdir(parents=True, exist_ok=True)
    (day / "BAD.json").write_text("{not json", encoding="utf-8")
    _mk_ckpt(day, "US.OKK", 1000, 500)
    out = rep._query_da_direct("2026-08-31")
    assert out["calls"] == 1


def _gw_day(cost=0.1, calls=2):
    return {"date": "2026-08-31",
            "total": {"calls": calls, "ok": calls, "tok_in": 5000, "tok_out": 1000,
                       "cost": cost, "lat_sum": 60000.0, "trunc": 0},
            "by_feature": {"ue": {"calls": calls, "ok": calls, "tok_in": 5000,
                                    "tok_out": 1000, "cost": cost, "lat_sum": 60000.0,
                                    "trunc": 0}},
            "by_model": {"glm-5.2": {"calls": calls, "ok": calls, "tok_in": 5000,
                                       "tok_out": 1000, "cost": cost, "trunc": 0}}}


def test_qwen4_max_uses_user_supplied_official_price(tmp_data):
    """qwen4-max 官方价 10/30 CNY每百万 → 0.001489/0.004467 USD每千。"""
    costs = rep._llm_model_costs()
    cached_costs = rep._llm_model_cached_costs()
    assert costs["qwen4-max"] == (pytest.approx(0.001489), pytest.approx(0.004467))
    assert cached_costs["qwen4-max"] == pytest.approx(0.00007445)
    day = tmp_data / "da_checkpoint" / "2026-12-09"
    _mk_ckpt(day, "US.Q4", 25000, 24000, model="qwen4-max", with_debate=False)
    out = rep._query_da_direct("2026-12-09")
    assert out["cost"] == pytest.approx(25.0 * 0.001489 + 24.0 * 0.004467)
    assert out["unpriced_models"] == [] and out["unpriced_calls"] == 0
    msg = rep._build_message(_gw_day(), _gw_day(cost=0.05), None, out, None)
    assert "成本口径不完整" not in msg and "已知成本下限" not in msg


def test_qwen4_cached_input_uses_half_yuan_price(tmp_data):
    """缓存命中按0.5元/百万；非缓存仍10元，输出30元，不重复计输入。"""
    day = tmp_data / "da_checkpoint" / "2026-12-09"
    _mk_ckpt(day, "US.Q4C", 25000, 24000, cached=4000,
             model="qwen4-max", with_debate=False)
    out = rep._query_da_direct("2026-12-09")
    expected = (21.0 * 0.001489 + 4.0 * 0.00007445 + 24.0 * 0.004467)
    assert out["cost"] == pytest.approx(expected)
    assert out["cached"] == 4000 and out["unpriced_models"] == []


def test_cached_tokens_are_clamped_to_prompt_tokens(tmp_data):
    """异常 cached>prompt 不得制造负的非缓存输入量。"""
    day = tmp_data / "da_checkpoint" / "2026-12-09"
    _mk_ckpt(day, "US.Q4X", 25000, 24000, cached=30000,
             model="qwen4-max", with_debate=False)
    out = rep._query_da_direct("2026-12-09")
    assert out["cost"] == pytest.approx(25.0 * 0.00007445 + 24.0 * 0.004467)


def test_unknown_da_model_is_explicitly_unpriced_not_free(tmp_data):
    day = tmp_data / "da_checkpoint" / "2026-12-08"
    _mk_ckpt(day, "US.Q4", 25000, 24000, model="qwen-unknown-future", with_debate=False)
    out = rep._query_da_direct("2026-12-08")
    assert out["calls"] == 1 and out["cost"] == 0.0
    assert out["unpriced_models"] == ["qwen-unknown-future"]
    assert out["unpriced_calls"] == 1
    assert out["unpriced_tokens"] == 49000

    msg = rep._build_message(_gw_day(), _gw_day(cost=0.05), None, out, None)
    assert "成本口径不完整" in msg
    assert "qwen-unknown-future" in msg and "已知成本下限" in msg
    assert "环比不可比" in msg


def test_build_message_includes_da_section_and_full_cost():
    da = {"calls": 26, "ok": 26, "tok_in": 220000, "tok_out": 46000, "cached": 27000,
          "cost": 2.97, "trunc": 0, "challenger_calls": 26}
    msg = rep._build_message(_gw_day(), _gw_day(cost=0.05), None, da, {"cost": 0.0})
    assert "DA 直连" in msg
    assert "分析师: 26次" in msg
    assert "挑战者: 26次" in msg
    assert "含 DA 直连 26 次" in msg  # 总计行合并口径
    assert "缓存命中27.0ktok" in msg


def test_build_message_full_cost_drives_budget_alert():
    # 网关 $0.1 远低于预算, 但加 DA $4.95 → 全链路 $5.05 超 $5 上限 → 必须告警
    da = {"calls": 30, "ok": 30, "tok_in": 1, "tok_out": 1, "cached": 0,
          "cost": 4.95, "trunc": 0, "challenger_calls": 0}
    msg = rep._build_message(_gw_day(cost=0.1), None, None, da, None)
    assert "超预算" in msg


def test_build_message_no_calls_no_da_unchanged():
    empty = _gw_day(cost=0.0, calls=0)
    empty["total"]["calls"] = 0
    msg = rep._build_message(empty, None, None, None, None)
    assert "无 LLM 调用记录" in msg


def test_model_costs_contains_da_model():
    costs = rep._llm_model_costs()
    assert "qwen3.7-max" in costs  # 旧 DA 生产模型仍可定价
    assert costs["qwen3.7-max"][0] > 0
    assert "qwen4-max" in costs  # 新 DA 生产模型不得再落入 UNPRICED
    assert costs["qwen4-max"][0] > 0 and costs["qwen4-max"][1] > 0


def _write_attempt_checkpoint(day_dir: Path):
    day_dir.mkdir(parents=True, exist_ok=True)
    attempts = [
        {"tier": "primary", "model": "deepseek-v4-pro", "success": False,
         "finish_reason": "length",
         "usage": {"prompt_tokens": 100, "completion_tokens": 200,
                   "completion_tokens_details": {"reasoning_tokens": 150}}},
        {"tier": "fallback_independent", "model": "deepseek-v4-pro", "success": True,
         "finish_reason": "stop",
         "usage": {"prompt_tokens": 300, "completion_tokens": 400,
                   "completion_tokens_details": {"reasoning_tokens": 250}}},
    ]
    doc = {"_llm_output": {
        "_usage": {"prompt_tokens": 1000, "completion_tokens": 500,
                   "completion_tokens_details": {"reasoning_tokens": 300}},
        "_model_reported": "qwen4-max",
        "_challenger_attempts": attempts,
        # 新 attempts 存在时，旧最终档不得再重复计费。
        "_debate": {"challenger_verdict": "AGREE",
                    "challenger_model": "deepseek-v4-pro",
                    "challenger_usage": {"prompt_tokens": 999999, "completion_tokens": 999999},
                    "challenger_attempts": attempts},
    }}
    (day_dir / "US.FAIL.json").write_text(json.dumps(doc), encoding="utf-8")


def test_challenger_attempts_cover_failures_reasoning_and_no_double_count(tmp_data):
    day = tmp_data / "da_checkpoint" / "2026-12-11"
    _write_attempt_checkpoint(day)
    out = rep._query_da_direct("2026-12-11")
    assert out["reasoning_tokens"] == 300
    assert out["challenger_calls"] == 2 and out["ch_failed_calls"] == 1
    assert out["ch_tok_in"] == 400 and out["ch_tok_out"] == 600
    assert out["ch_reasoning_tokens"] == 400
    cin, cout = rep._llm_model_costs()["deepseek-v4-pro"]
    assert out["ch_cost"] == pytest.approx(0.4 * cin + 0.6 * cout)
    msg = rep._build_message(_gw_day(), None, None, out, None)
    assert "reasoning 300tok (60.0%)" in msg
    assert "失败尝试 1次" in msg


def test_budget_alert_thresholds_and_incomplete_cost():
    day = _gw_day(cost=0.1)
    assert rep._budget_alert(day, {"cost": 1.0}, {})["level"] == "ok"
    assert rep._budget_alert(day, {"cost": 3.5}, {})["level"] == "warn"
    assert rep._budget_alert(day, {"cost": 5.0}, {})["level"] == "halt"
    incomplete = rep._budget_alert(day, {"cost": 0.0, "unpriced_models": ["future"]}, {})
    assert incomplete["level"] == "incomplete" and "已知成本下限" in incomplete["text"]


def _empty_audit_db(path: Path):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE llm_calls (
        timestamp REAL, feature TEXT, model TEXT, tokens_in INTEGER, tokens_out INTEGER,
        cost_usd REAL, latency_ms REAL, success INTEGER, error_msg TEXT,
        is_test INTEGER, created_at REAL)""")
    conn.close()


def test_alert_only_is_silent_below_threshold(tmp_data, monkeypatch, capsys):
    db = tmp_data / "audit.db"
    _empty_audit_db(db)
    monkeypatch.setattr(rep, "DB_PATH", db)
    monkeypatch.setattr(rep, "_push_budget_alert", lambda alert: (_ for _ in ()).throw(
        AssertionError("below threshold must not push")))
    rep.main(date="2026-12-11", alert_only=True)
    assert "静默" in capsys.readouterr().out
    assert (tmp_data / "llm_budget_alert_state.json").exists()
    assert (tmp_data / "llm_token_daily_2026-12-11.json").exists()


def test_alert_only_dedups_same_level_on_same_day(tmp_data, monkeypatch, capsys):
    db = tmp_data / "audit.db"
    _empty_audit_db(db)
    monkeypatch.setattr(rep, "DB_PATH", db)
    expensive = {"calls": 1, "cost": 4.0, "ch_cost": 0.0,
                 "unpriced_models": [], "tok_in": 1, "tok_out": 1}
    monkeypatch.setattr(rep, "_query_da_direct", lambda day: expensive)
    monkeypatch.setattr(rep, "_query_shadow", lambda day: {})
    pushed = []
    monkeypatch.setattr(rep, "_push_budget_alert", lambda alert: pushed.append(alert) or True)
    rep.main(date="2026-12-11", alert_only=True)
    rep.main(date="2026-12-11", alert_only=True)
    assert len(pushed) == 1
    assert "去重静默" in capsys.readouterr().out
