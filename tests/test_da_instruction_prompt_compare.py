"""Offline per-symbol DA prompt comparison adapter tests."""
from __future__ import annotations

import json
from pathlib import Path

from scripts import da_instruction_prompt_compare as compare


def _record(day, symbol, repeat, direction, *, treatment=False):
    is_short = direction == "SELL_SHORT"
    entry = (90.0 if is_short else 100.0) + (1.0 if treatment else 0.0)
    return {
        "day": day, "symbol": symbol, "repeat": repeat, "ok": True,
        "model": "qwen4-max", "input_mode": "frozen",
        "valid_card": True, "research_complete": True,
        "direction_plan_consistent": not treatment or (day, symbol) != ("2026-12-10", "US.CRM"),
        "direction": direction, "cost_usd": 0.01, "latency": 1.0,
        "tokens_in": 100, "tokens_out": 50, "cached_tokens": 10, "reasoning_tokens": 20,
        "content_sha256": f"{day}-{symbol}-{repeat}-{direction}-{treatment}",
        "card": {
            "direction": direction, "score": 6.0,
            "price_in_evidence": "定价程度 UNKNOWN，低成交不能证明未定价" if treatment else "该信息尚未定价",
            "executive_summary": "定价程度 UNKNOWN，新版保留独立技术证据" if treatment else "旧版强调未定价",
            "thesis": "hypothesis",
            "evidence_gaps": [],
            "execution_plan": {
                "entry_price": entry,
                "stop_loss_price": 95.0 if is_short else 95.0,
                "take_profit_price": 80.0 if is_short else 110.0,
            },
        },
    }


def _write_fixture(root: Path):
    checkpoint = root / "checkpoint"
    for day, symbol in sorted(compare.EXPECTED_CASES):
        (checkpoint / day).mkdir(parents=True, exist_ok=True)
        direction = "SKIP" if symbol == "US.TSLA" else "SELL_SHORT"
        archived = _record(day, symbol, 0, direction)
        if (day, symbol) == compare.MSFT_EXAMPLE:
            archived["card"]["executive_summary"] = "尚未定价"
        (checkpoint / day / f"{symbol}.json").write_text(json.dumps({
            "_llm_output": archived["card"],
        }), encoding="utf-8")
    for day in sorted({case[0] for case in compare.EXPECTED_CASES}):
        for arm in compare.ARM_FILES:
            rows = []
            symbols = sorted(case[1] for case in compare.EXPECTED_CASES if case[0] == day)
            for symbol in symbols:
                if arm == "current":
                    rows.append(_record(day, symbol, 1, "SKIP" if symbol == "US.TSLA" else "SELL_SHORT"))
                    second_direction = "BUY" if symbol == "US.TSLA" else "SELL_SHORT"
                    rows.append(_record(day, symbol, 2, second_direction))
                else:
                    direction = "SKIP" if (day, symbol) in {
                        ("2026-12-10", "US.CRM"), ("2026-12-14", "US.TSLA"),
                    } else "SELL_SHORT"
                    rows.append(_record(day, symbol, 1, direction, treatment=True))
            (root / f"{day}_{arm}.jsonl").write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8",
            )
            (root / f"{day}_{arm}.manifest.json").write_text(json.dumps({
                "system_mode": arm,
                "models": ["qwen4-max"],
                "input_modes": ["frozen"],
                "skip_contract": False,
                "thinking": True,
                "production_settings": {"model": "qwen4-max", "temperature": 0.0, "thinking": True},
                "production_system_prompt_sha256": "production-system",
                "regenerated_input_contract": {"source": "raw.collected_only"},
                "repeats": 2 if arm == "current" else 1,
                "system_prompt_sha256": "production-system" if arm == "current" else "treatment-system",
                "input_arms": [
                    {"day": day, "symbol": symbol, "prompt_sha256": f"user-{day}-{symbol}"}
                    for symbol in symbols
                ],
            }), encoding="utf-8")


def test_build_comparison_has_per_case_text_noise_plan_and_cost(tmp_path):
    _write_fixture(tmp_path)
    report = compare.build_comparison(tmp_path, tmp_path / "checkpoint")
    summary = report["summary"]
    assert summary["case_count"] == 12
    assert summary["candidate_count"] == 8
    assert summary["control_count"] == 3
    assert summary["pricing_claim_removed_count"] == 8
    assert summary["unknown_wording_added_count"] == 8
    assert summary["control_direction_unstable_count"] == 1
    assert summary["archived_control_disagreement_count"] == 1
    assert summary["direction_changed_attributable_count"] == 1
    assert summary["direction_changed_all_including_noise_count"] == 1
    assert summary["plan_changed_attributable_count"] == 11
    assert summary["api_call_count"] == 36
    assert summary["treatment_direction_plan_inconsistent_count"] == 1
    assert summary["current_direction_plan_inconsistent_count"] == 0
    assert summary["cost_usd_estimate"] == 0.36
    assert summary["execution_impact"] == "NOT_MEASURED_ANALYST_ONLY"
    assert summary["economic_verdict_eligible"] is False
    assert report["llm_calls_by_this_tool"] == 0

    crm = next(case for case in report["cases"] if case["day"] == "2026-12-10" and case["symbol"] == "US.CRM")
    assert crm["pricing_claim_removed"] is True
    assert crm["unknown_wording_added"] is True
    assert crm["control_stable_direction"] is True
    assert all(row["direction_changed"] for row in crm["control_vs_treatment"])
    assert all(row["plan_changed"] for row in crm["control_vs_treatment"])

    msft = next(case for case in report["cases"] if case["cohort"] == "msft_executive_summary_example")
    assert msft["pricing_claim_before"] is True
    assert msft["pricing_claim_removed"] is True
    assert msft["unknown_wording_added"] is True

    tsla = next(case for case in report["cases"] if case["day"] == "2026-12-14" and case["symbol"] == "US.TSLA")
    assert tsla["attribution_eligible"] is False
    assert tsla["control_repeatability"]["direction_changed"] is True

    markdown = compare.render_markdown(report)
    assert "US.CRM" in markdown
    assert "旧版强调未定价" in markdown
    assert "新版保留独立技术证据" in markdown
    assert "不能作经济毕业" in markdown or "经济毕业：不允许" in markdown


def test_pricing_endpoint_uses_archived_not_noisy_a1(tmp_path):
    _write_fixture(tmp_path)
    path = tmp_path / "2026-12-10_current.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    crm_a1 = next(row for row in rows if row["symbol"] == "US.CRM" and row["repeat"] == 1)
    crm_a1["card"]["price_in_evidence"] = "A1 未复现归档断言"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    report = compare.build_comparison(tmp_path, tmp_path / "checkpoint")
    crm = next(case for case in report["cases"] if case["day"] == "2026-12-10" and case["symbol"] == "US.CRM")
    assert crm["pricing_claim_before"] is True
    assert crm["pricing_claim_removed"] is True
    assert crm["control_pricing_claims"] == [False, True]


def test_failed_treatment_fails_closed_instead_of_counting_improvement(tmp_path):
    _write_fixture(tmp_path)
    path = tmp_path / "2026-12-10_priced_in_unknown.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0].update({"ok": False, "valid_card": False, "card": None})
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    try:
        compare.build_comparison(tmp_path, tmp_path / "checkpoint")
    except ValueError as exc:
        assert "invalid/failed" in str(exc)
    else:
        raise AssertionError("failed B must not count as pricing improvement")


def test_manifest_confounder_fails_closed(tmp_path):
    _write_fixture(tmp_path)
    path = tmp_path / "2026-12-10_priced_in_unknown.manifest.json"
    manifest = json.loads(path.read_text())
    manifest["models"] = ["qwen3.7-max"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    try:
        compare.build_comparison(tmp_path, tmp_path / "checkpoint")
    except ValueError as exc:
        assert "model mismatch" in str(exc)
    else:
        raise AssertionError("different model must fail")


def test_plan_comparison_covers_execution_semantics_and_null_fallback():
    control = _record("2026-12-10", "US.CRM", 1, "SELL_SHORT")
    treatment = _record("2026-12-10", "US.CRM", 1, "SELL_SHORT", treatment=True)
    # Normalize core prices; only cap/confirmation/invalidation differ.
    treatment["card"]["execution_plan"]["entry_price"] = 90.0
    treatment["card"]["execution_plan"].update({
        "stop_loss_price": None, "stop_loss": 95.0,
        "chase_cap_price": 92.0,
        "confirmation": {"price_level": 91.0},
        "invalidation": "new invalidation",
    })
    result = compare.compare_records(control, treatment)
    assert result["core_plan_changed"] is False
    assert result["plan_changed"] is True
    assert result["execution_semantics_changed"] is True
    assert set(result["plan_change_fields"]) == {"chase_cap_price", "confirmation", "invalidation"}
    assert compare._plan(treatment["card"])["stop_loss_price"] == 95.0

    skip = _record("2026-12-14", "US.TSLA", 1, "SKIP")
    skip["card"]["entry_price"] = 101.0
    skip["card"]["execution_plan"].update({
        "entry_price": None, "stop_loss_price": None,
        "stop_loss": "N/A — direction=SKIP，未建仓",
        "take_profit_price": None, "take_profit": "不适用(未建仓)",
    })
    plan = compare._plan(skip["card"])
    assert plan["entry_price"] == 101.0
    assert plan["stop_loss_price"] is None
    assert plan["take_profit_price"] is None


def test_render_marks_unknown_cost_and_latency(tmp_path):
    _write_fixture(tmp_path)
    report = compare.build_comparison(tmp_path, tmp_path / "checkpoint")
    report["summary"]["cost_usd_estimate"] = None
    report["summary"]["mean_latency_s"] = None
    markdown = compare.render_markdown(report)
    assert "n/a（覆盖率" in markdown
    assert "平均时延：n/a" in markdown


def test_missing_arm_row_fails_closed(tmp_path):
    _write_fixture(tmp_path)
    path = tmp_path / "2026-12-10_priced_in_unknown.jsonl"
    rows = path.read_text().splitlines()
    path.write_text("\n".join(rows[:-1]) + "\n")
    try:
        compare.build_comparison(tmp_path, tmp_path / "checkpoint")
    except ValueError as exc:
        assert "incomplete A1/A2/B rows" in str(exc)
    else:
        raise AssertionError("missing treatment row must fail")
