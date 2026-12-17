"""DA incremental offline-only optimization contracts; no paid/production calls."""
from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

import pytest

from scripts import da_incremental_offline_audit as audit
from scripts import da_model_ab_replay as replay

pytestmark = pytest.mark.skipif(not audit.LLM_SYNTH.is_file(), reason="deep-stock-analysis skill 不可用")


def _renderer() -> audit.Renderer:
    return audit.production_control_renderer(fact_consistency=True, full_data=True)


def _prompt(long_news: bool = True) -> str:
    news = "新闻事实" * 170 + " 事件后参考价 123.45 美元\n" if long_news else "短新闻 100.00\n"
    return (
        "## 数据覆盖统计: 19/19 维度有效\n- 完整\n"
        "## 历史负向论据警示\n- 历史目标价 71.23，仅作背景\n"
        "## 本系统成交档案（背景事实）\n- 上笔入场 100.00，费用 1.25 USD\n"
        "## 最新新闻 (共1条)\n" + news +
        "## 研报 (共1条)\n" + ("研报内容" * 170) + " 目标价 188.20\n"
        "## 社区讨论 (共1条)\n" + ("社区内容" * 170) + " 情绪占比 88%\n"
        "## 杂项未识别段\n不得进入控制视图\n"
    )


def _raw_prompt() -> str:
    return audit.wrap_raw_user_prompt(_prompt(), '{"json_contract":"prefix"}\n' * 100)


def test_raw_prompt_contract_prefix_is_excluded_exactly():
    raw = _raw_prompt()
    data = audit.extract_data_text(raw)
    assert data == _prompt()
    assert "json_contract" not in data
    assert audit.challenger_view(data, "current", _renderer()) == _renderer()(data)
    with pytest.raises(ValueError, match="exactly one"):
        audit.extract_data_text("missing production marker")


def test_full_data_off_uses_data_prefix_not_contract_prefix():
    renderer = audit.production_control_renderer(fact_consistency=True, full_data=False)
    data = _prompt() + "## 技术面\n" + ("x" * 4500)
    raw = audit.wrap_raw_user_prompt(data, "CONTRACT" * 1000)
    extracted = audit.extract_data_text(raw)
    control = audit.challenger_view(extracted, "current", renderer)
    assert control == extracted[:4000]
    assert not control.startswith("CONTRACT")
    assert audit.challenger_view(extracted, "evidence_parity", renderer)


def test_duplicate_headings_are_paired_positionally():
    renderer = _renderer()
    text = "## 技术面\nMA5=100\n## 技术面\nMA20=99\n"
    assert audit.challenger_view(text, "evidence_parity", renderer) == text
    rows = audit.audit_sections(text, renderer)
    assert [row["control_status"] for row in rows] == ["FULL", "FULL"]
    assert [row["analyst_chars"] for row in rows] == [len("## 技术面\nMA5=100\n"),
                                                     len("## 技术面\nMA20=99\n")]


def test_ast_renderer_missing_global_fails_before_fallback(tmp_path, monkeypatch):
    source = audit.LLM_SYNTH.read_text(encoding="utf-8")
    marker = '    if os.environ.get("DA_CHALLENGER_FULL_DATA", "1") != "1":'
    assert source.count(marker) == 1
    drifted = source.replace(marker, "    _NEW_MODULE_GLOBAL()\n" + marker, 1)
    path = tmp_path / "llm_synth.py"
    path.write_text(drifted, encoding="utf-8")
    monkeypatch.setattr(audit, "LLM_SYNTH", path)
    with pytest.raises(ValueError, match="_NEW_MODULE_GLOBAL"):
        audit.production_control_renderer(fact_consistency=True, full_data=True)


def test_ast_renderer_getattr_config_dependency_fails_closed(tmp_path, monkeypatch):
    source = audit.LLM_SYNTH.read_text(encoding="utf-8")
    marker = '        if getattr(config, "DA_CHALLENGER_FACT_CONSISTENCY", False):'
    assert source.count(marker) == 1
    drifted = source.replace(
        marker,
        '        if (getattr(config, "DA_CHALLENGER_FACT_CONSISTENCY", False)\n'
        '            or getattr(config, "NEW_FLAG", False)):',
        1,
    )
    path = tmp_path / "llm_synth.py"
    path.write_text(drifted, encoding="utf-8")
    monkeypatch.setattr(audit, "LLM_SYNTH", path)
    with pytest.raises(ValueError, match="NEW_FLAG"):
        audit.production_control_renderer(fact_consistency=True, full_data=True)


def test_flag_resolution_matches_actual_production_semantics(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "ENV_FILE", tmp_path / ".env.us")
    audit.ENV_FILE.write_text("DA_CHALLENGER_FULL_DATA=0\nDA_CHALLENGER_FACT_CONSISTENCY=false\n")
    monkeypatch.delenv("DA_CHALLENGER_FULL_DATA", raising=False)
    monkeypatch.delenv("DA_CHALLENGER_FACT_CONSISTENCY", raising=False)
    assert audit.production_full_data() is True  # renderer does not read .env.us
    assert audit.production_fact_consistency() is True  # config only special-cases literal "0"
    monkeypatch.setenv("DA_CHALLENGER_FULL_DATA", "true")
    assert audit.production_full_data() is False  # renderer only accepts literal "1"
    audit.ENV_FILE.write_text("DA_CHALLENGER_FACT_CONSISTENCY=0\n")
    assert audit.production_fact_consistency() is False
    audit.ENV_FILE.write_text("#DA_CHALLENGER_FACT_CONSISTENCY=1\n")
    monkeypatch.setenv("DA_CHALLENGER_FACT_CONSISTENCY", "")
    assert audit.production_fact_consistency() is True  # exact legacy _read_env substring behavior

    renderer = _renderer()
    text = _prompt()
    assert audit.challenger_view(text, "current", renderer) == renderer(text)
    rows = {row["heading"]: row for row in audit.audit_sections(text, renderer)}
    assert rows["历史负向论据警示"]["control_status"] == "DROPPED"
    assert rows["本系统成交档案（背景事实）"]["control_status"] == "DROPPED"
    assert rows["最新新闻 (共1条)"]["control_status"] == "TRUNCATED"
    assert rows["研报 (共1条)"]["control_status"] == "TRUNCATED"
    assert rows["社区讨论 (共1条)"]["control_status"] == "TRUNCATED"
    assert rows["杂项未识别段"]["control_status"] == "DROPPED"
    assert "123.45" in rows["最新新闻 (共1条)"]["numeric_samples_beyond_600_chars"]


def test_evidence_parity_is_offline_full_only_for_registered_sections():
    renderer = _renderer()
    text = _prompt()
    control = audit.challenger_view(text, "current", renderer)
    treatment = audit.challenger_view(text, "evidence_parity", renderer)
    assert treatment != control
    assert "71.23" in treatment and "71.23" not in control
    assert "1.25 USD" in treatment and "1.25 USD" not in control
    assert "123.45" in treatment and "123.45" not in control
    assert "188.20" in treatment and "188.20" not in control
    assert "杂项未识别段" not in treatment
    rows = audit.audit_sections(text, renderer)
    for row in rows:
        if row["experiment_full_section"]:
            assert row["evidence_parity_status"] == "FULL"
    # Recomputing must not mutate the source or leak environment changes.
    assert audit.challenger_view(text, "evidence_parity", renderer) == treatment
    with pytest.raises(ValueError, match="unknown challenger view mode"):
        audit.challenger_view(text, "production_enable", renderer)


def test_short_evidence_sections_stay_byte_identical_between_arms():
    renderer = _renderer()
    text = _prompt(long_news=False)
    # Long research/community remain full in treatment, while an already-full
    # control section and all unrecognized sections retain their control behavior.
    treatment = audit.challenger_view(text, "evidence_parity", renderer)
    assert "## 数据覆盖统计: 19/19 维度有效\n- 完整\n" in treatment
    assert "短新闻 100.00" in treatment
    assert "杂项未识别段" not in treatment


def test_report_explains_brief_et_date_mismatch_without_writes(tmp_path):
    day = "2026-12-16"
    raw_dir = tmp_path / "checkpoint" / day
    raw_dir.mkdir(parents=True)
    brief_path = tmp_path / "latest.json"
    brief_path.write_text(json.dumps({
        "status": "OK", "record_only": True,
        "as_of": "2026-12-15T11:30:02+00:00",
        "brief": {
            "brief_id": "brief-previous-day", "as_of": "2026-12-15T11:30:02+00:00",
            "validation_errors": [],
        },
    }), encoding="utf-8")
    raw_path = raw_dir / "US.TEST.raw.json"
    raw_path.write_text(json.dumps({
        "symbol": "US.TEST", "trade_date": day, "user_prompt": _raw_prompt(),
        "event_context": {
            "injected": False, "reason": "brief_date_mismatch",
            "latest_path": str(brief_path), "valid_until": "2026-12-16T16:00:00-05:00",
        },
    }), encoding="utf-8")
    report = audit.build_report(
        day, checkpoint_root=tmp_path / "checkpoint", brief_latest=brief_path,
        include_sections=True, fact_consistency=True, full_data=True, observation_date=day,
    )
    assert report["status"] == "AUDIT_ONLY"
    assert report["llm_calls"] == report["paid_calls"] == 0
    assert report["production_write"] is False
    assert report["experiment"]["production_active"] is False
    assert report["experiment"]["economic_verdict_eligible"] is False
    assert report["event_injection"]["reason_counts"] == {"brief_date_mismatch": 1}
    brief = report["event_injection"]["brief"]
    assert brief["as_of_et_date"] == "2026-12-15"
    assert brief["matches_session_et_date"] is False
    assert brief["diagnosis"] == "BRIEF_ET_DATE_MISMATCH_CONFIRMED"
    assert brief["checkpoint_reason_consistent"] is True
    assert report["symbols"][0]["sections"]

    output = tmp_path / "audit.json"
    argv = [
        "--date", day, "--checkpoint-root", str(tmp_path / "checkpoint"),
        "--brief-latest", str(brief_path), "--observation-date", day,
        "--output", str(output),
    ]
    assert audit.main(argv) == 0
    assert output.is_file()
    with pytest.raises(FileExistsError):
        audit.main(argv)


def test_brief_diagnosis_current_day_and_invalid_timestamp(tmp_path):
    path = tmp_path / "brief.json"
    path.write_text(json.dumps({"brief": {
        "brief_id": "b", "as_of": "2026-12-16T12:00:00+00:00",
    }}), encoding="utf-8")
    current = audit.brief_diagnosis(path, "2026-12-16", observation_date="2026-12-16")
    assert current["matches_session_et_date"] is True
    assert current["diagnosis"] == "BRIEF_CURRENT_ET_DAY"
    historical = audit.brief_diagnosis(path, "2026-12-15", observation_date="2026-12-16")
    assert historical["diagnosis"] == "HISTORICAL_BRIEF_STATE_UNAVAILABLE"
    assert historical["matches_session_et_date"] is None
    path.write_text(json.dumps({"brief": {"as_of": "2026-12-16 08:00"}}), encoding="utf-8")
    assert audit.brief_diagnosis(
        path, "2026-12-16", observation_date="2026-12-16",
    )["diagnosis"] == "BRIEF_AS_OF_INVALID"


def test_load_system_prompt_uses_ast_not_skill_import(monkeypatch):
    monkeypatch.setitem(sys.modules, "llm_synth", None)
    prompt = replay.load_system_prompt()
    assert "顶级美股投资研究分析师" in prompt
    assert replay._PRICED_IN_NO_MOVE_LEGACY in prompt


def test_priced_in_unknown_changes_only_the_no_move_clause():
    system = "prefix\n" + replay._PRICED_IN_NO_MOVE_LEGACY + "\nsuffix"
    assert replay.build_system_variant(system, "current") == system
    treatment = replay.build_system_variant(system, "priced_in_unknown")
    assert treatment.startswith("prefix\n") and treatment.endswith("\nsuffix")
    assert "这是真 edge 来源" not in treatment
    assert "定价程度记为 UNKNOWN" in treatment
    assert "不得据此提高 score_band" in treatment
    with pytest.raises(ValueError, match="exactly one"):
        replay.build_system_variant("missing clause", "priced_in_unknown")
    with pytest.raises(ValueError, match="unknown system mode"):
        replay.build_system_variant(system, "production_enable")


def test_priced_in_unknown_dry_run_does_not_call_key_loader_or_write(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(replay, "collect_samples", lambda *a, **k: [{
        "day": "2026-12-16", "symbol": "US.TEST", "prompt": "frozen-user",
        "raw_path": "x.raw.json", "prompt_sha256": "abc", "collected": {},
    }])
    monkeypatch.setattr(replay, "production_call_settings", lambda: {
        "model": "qwen4-max", "max_tokens": 131072,
    })
    monkeypatch.setattr(replay, "load_system_prompt", lambda: replay._PRICED_IN_NO_MOVE_LEGACY)
    monkeypatch.setattr(replay, "load_dashscope_key", lambda: (_ for _ in ()).throw(
        AssertionError("dry-run must not load credentials")
    ))
    monkeypatch.setattr(sys, "argv", [
        "da_model_ab_replay.py", "--n", "1", "--system-mode", "priced_in_unknown",
    ])
    assert replay.main() == 0
    output = capsys.readouterr().out
    assert "system_mode=priced_in_unknown" in output
    assert "DRY-RUN" in output
    assert list(tmp_path.glob("da_model_ab_*")) == []


def _merge_function():
    tree = ast.parse(audit.LLM_SYNTH.read_text(encoding="utf-8"))
    functions = [node for node in tree.body
                 if isinstance(node, ast.FunctionDef) and node.name == "_merge_debate_results"]
    assert len(functions) == 1
    module = ast.Module(body=functions, type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = {
        "os": os,
        "_SCORE_BAND_MAP": {},
        "classify_debate": __import__("scripts.da_chain_contract_audit", fromlist=["classify_debate"]).classify_debate,
        "MODEL": "primary-model",
        "CHALLENGER_MODEL": "challenger-model",
    }
    exec(compile(module, str(audit.LLM_SYNTH), "exec"), namespace)
    return namespace["_merge_debate_results"]


def _merge(analyst_direction, challenger_direction, *, analyst_score=8, challenger_score=7,
           verdict="DISAGREE"):
    initial = {
        "direction": analyst_direction, "score": analyst_score, "confidence": "中高",
        "risks": [], "bull_case": [], "bear_case": [],
    }
    challenge = {
        "my_direction": challenger_direction, "my_score": challenger_score,
        "verdict": verdict, "agreed": False, "missed_risks": [], "challenged_claims": [],
    }
    return _merge_function()(initial, challenge)


@pytest.fixture(autouse=True)
def _stable_merge_flags(monkeypatch):
    monkeypatch.setenv("DA_SCORE_BAND", "0")
    monkeypatch.setenv("DA_DEBATE_STATE_FIX", "1")


def test_analyst_skip_is_never_rescued_by_challenger_direction():
    result = _merge("SKIP", "BUY")
    assert result["direction"] == "SKIP"
    assert "execution_plan" not in result
    assert result["_debate"]["challenger_direction"] == "BUY"
    assert result["_debate"]["challenger_verdict_state"] == "ANALYST_SKIP"
    assert result["_debate"]["challenger_state_reason"] == "analyst_skip_preserved"


def test_challenger_abstention_preserves_analyst_direction_and_confidence():
    result = _merge("BUY", "SKIP")
    assert result["direction"] == "BUY"
    assert result["confidence"] == "中高"
    assert result["_challenger_abstained"] is True
    assert result["_debate"]["challenger_verdict_state"] == "ABSTAIN"


def test_true_reverse_large_score_gap_becomes_skip():
    result = _merge("BUY", "SELL_SHORT", analyst_score=8, challenger_score=4)
    assert result["direction"] == "SKIP"
    assert result["score"] == 4
    assert result["skip_reason"]


def test_true_reverse_small_score_gap_preserves_direction_and_lowers_confidence():
    result = _merge("BUY", "SELL_SHORT", analyst_score=8, challenger_score=7)
    assert result["direction"] == "BUY"
    assert result["confidence"] == "中"
