#!/usr/bin/env python3
"""Per-symbol comparator for the DA instruction-prompt offline A/B pilot.

Small adapter over existing da_model_ab_replay records and
app.event_stream.instructions.compare_instruction_cards.  It does not call LLMs,
Gate, Playbook, brokers, DBs, notifiers, or production prompt code.

The archived production card defines "before" for the pre-registered pricing
endpoint. A1/A2 measure replay noise. Direction/plan attribution is allowed only
when archived direction == A1 == A2 and all replay rows are ok + valid_card.
Archived cards may include challenger effects; this caveat is never hidden.

Analyst-only reach/hit and one-day PnL are not economic promotion evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import re
import statistics
from pathlib import Path
from typing import Any

from app.event_stream.instructions import compare_instruction_cards
from scripts.da_model_ab_replay import score as score_card

logger = logging.getLogger(__name__)

SCHEMA = "da_instruction_prompt_comparison_v1"
PRICING_CLAIM = re.compile(r"尚未定价|未充分定价|尚未反映")
UNKNOWN_WORDING = re.compile(
    r"UNKNOWN|未知|无法判断|不能确定|无法确定|尚不足以判断|不足以判断|不能证明|无法证实"
)
CANDIDATES = {
    ("2026-12-10", "US.CRM"), ("2026-12-10", "US.MPC"), ("2026-12-10", "US.MSFT"),
    ("2026-12-11", "US.CRM"), ("2026-12-11", "US.UBER"),
    ("2026-12-14", "US.META"), ("2026-12-14", "US.ORKA"), ("2026-12-14", "US.UNH"),
}
MSFT_EXAMPLE = ("2026-12-14", "US.MSFT")
CONTROLS = {
    ("2026-12-10", "US.NVDA"), ("2026-12-11", "US.META"), ("2026-12-14", "US.TSLA"),
}
EXPECTED_CASES = CANDIDATES | {MSFT_EXAMPLE} | CONTROLS
ARM_FILES = ("current", "priced_in_unknown")
CHECKPOINT_ROOT = Path(__file__).resolve().parents[1] / "data" / "da_checkpoint"
PLAN_FIELDS = ("entry_price", "stop_loss_price", "take_profit_price",
               "chase_cap_price", "confirmation", "invalidation")


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _manifest_for(path: Path) -> dict[str, Any]:
    return json.loads(path.with_suffix(".manifest.json").read_text(encoding="utf-8"))


def _cohort(day: str, symbol: str) -> str:
    key = (day, symbol)
    if key in CANDIDATES:
        return "price_in_candidate"
    if key == MSFT_EXAMPLE:
        return "msft_executive_summary_example"
    if key in CONTROLS:
        return "skip_control" if symbol == "US.TSLA" else "direction_control"
    raise ValueError(f"unregistered pilot case: {day}/{symbol}")


def _numeric(value: Any) -> float | int | None:
    """Accept finite numeric prices only; SKIP prose is not a price."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return value if isinstance(value, (int, float)) else number


def _price(plan: dict[str, Any], card: dict[str, Any], primary: str, fallback: str) -> Any:
    for mapping, key in ((plan, primary), (plan, fallback), (card, primary), (card, fallback)):
        value = _numeric(mapping.get(key))
        if value is not None:
            return value
    return None


def _plan(card: dict[str, Any]) -> dict[str, Any]:
    plan = card.get("execution_plan") or {}
    invalidation = plan.get("invalidation")
    if invalidation is None:
        invalidation = card.get("invalidation")
    confirmation = plan.get("confirmation")
    if confirmation is None:
        confirmation = card.get("confirmation")
    return {
        "entry_price": _price(plan, card, "entry_price", "entry_price"),
        "stop_loss_price": _price(plan, card, "stop_loss_price", "stop_loss"),
        "take_profit_price": _price(plan, card, "take_profit_price", "take_profit"),
        "chase_cap_price": _price(plan, card, "chase_cap_price", "chase_cap_price"),
        "confirmation": confirmation,
        "invalidation": invalidation,
    }


def _comparison_shape(record: dict[str, Any]) -> dict[str, Any]:
    card = record.get("card") or {}
    plan = _plan(card)
    direction = card.get("direction")
    opposition = card.get("bear_case") if direction == "BUY" else card.get("bull_case")
    return {
        "symbol": record["symbol"], "direction": direction,
        "score": card.get("score", card.get("score_band")),
        "event_role": card.get("event_role") or "NONE",
        "event_ids": card.get("event_ids") or [],
        "entry_trigger": plan["entry_price"], "stop_loss": plan["stop_loss_price"],
        "target": plan["take_profit_price"], "opposition": opposition or [],
        "fatal_flaw": card.get("evidence_gaps") or [],
        "status": "VALID" if record.get("valid_card") else "DEGRADED",
        "validation_errors": [] if record.get("valid_card") else ["invalid_card"],
    }


def compare_records(control: dict[str, Any], treatment: dict[str, Any]) -> dict[str, Any]:
    """Reuse the existing comparator and cover the remaining execution-plan fields."""
    result = compare_instruction_cards(_comparison_shape(control), _comparison_shape(treatment))
    control_plan = _plan(control.get("card") or {})
    treatment_plan = _plan(treatment.get("card") or {})
    changed_fields = [field for field in PLAN_FIELDS if control_plan[field] != treatment_plan[field]]
    result["core_plan_changed"] = result["plan_changed"]
    result["plan_change_fields"] = changed_fields
    result["execution_semantics_changed"] = any(
        field in changed_fields for field in ("chase_cap_price", "confirmation", "invalidation")
    )
    result["plan_changed"] = bool(changed_fields)
    return result


def _text(record: dict[str, Any], field: str) -> str:
    return str((record.get("card") or {}).get(field) or "")


def _summary_record(record: dict[str, Any]) -> dict[str, Any]:
    card = record.get("card") or {}
    return {
        "basis": record.get("basis", "analyst_replay"),
        "direction": card.get("direction"),
        "score": card.get("score", card.get("score_band")),
        "valid_card": bool(record.get("valid_card")),
        "research_complete": bool(record.get("research_complete")),
        "direction_plan_consistent": record.get("direction_plan_consistent"),
        "plan": _plan(card),
        "price_in_evidence": _text(record, "price_in_evidence"),
        "executive_summary": _text(record, "executive_summary"),
        "thesis": _text(record, "thesis"),
        "evidence_gaps": card.get("evidence_gaps") or [],
        "tokens_in": record.get("tokens_in"), "tokens_out": record.get("tokens_out"),
        "cached_tokens": record.get("cached_tokens"),
        "reasoning_tokens": record.get("reasoning_tokens"),
        "cost_usd": record.get("cost_usd"), "latency_s": record.get("latency"),
        "content_sha256": record.get("content_sha256"),
    }


def _archived_record(day: str, symbol: str, checkpoint_root: Path) -> dict[str, Any]:
    path = checkpoint_root / day / f"{symbol}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    card = payload.get("_llm_output") or {}
    if not card:
        raise ValueError(f"archived analysis has no _llm_output: {path}")
    assessment = score_card(card, None)
    return {
        "day": day, "symbol": symbol, "repeat": 0, "ok": True,
        "basis": "post_challenger_production_archive",
        "valid_card": assessment["valid_card"],
        "research_complete": assessment["research_complete"],
        "card": card, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "archived_path": str(path),
    }


def _usable(record: dict[str, Any]) -> bool:
    return bool(record.get("ok") and record.get("valid_card"))


def _case(day: str, symbol: str, controls: list[dict[str, Any]], treatment: dict[str, Any],
          archived: dict[str, Any]) -> dict[str, Any]:
    a1, a2 = sorted(controls, key=lambda row: row["repeat"])
    if not all(_usable(record) for record in (a1, a2, treatment, archived)):
        raise ValueError(f"invalid/failed A1/A2/B/archive records for {day}/{symbol}")
    ab1 = compare_records(a1, treatment)
    ab2 = compare_records(a2, treatment)
    archived_b = compare_records(archived, treatment)
    repeat = compare_records(a1, a2)
    stable = _text(a1, "direction") == _text(a2, "direction")
    archived_direction = _text(archived, "direction")
    archived_agrees = stable and _text(a1, "direction") == archived_direction
    cohort = _cohort(day, symbol)
    endpoint_field = "executive_summary" if cohort == "msft_executive_summary_example" else "price_in_evidence"
    archived_text = _text(archived, endpoint_field)
    new_text = _text(treatment, endpoint_field)
    return {
        "day": day, "symbol": symbol, "cohort": cohort,
        "control_stable_direction": stable,
        "archived_control_agreement": archived_agrees,
        "attribution_eligible": archived_agrees,
        "archived": _summary_record(archived),
        "archived_vs_treatment": archived_b,
        "control": [_summary_record(a1), _summary_record(a2)],
        "treatment": _summary_record(treatment),
        "control_vs_treatment": [ab1, ab2], "control_repeatability": repeat,
        "pricing_claim_before": bool(PRICING_CLAIM.search(archived_text)),
        "pricing_claim_after": bool(PRICING_CLAIM.search(new_text)),
        "pricing_claim_removed": bool(PRICING_CLAIM.search(archived_text)) and not bool(PRICING_CLAIM.search(new_text)),
        "unknown_wording_before": bool(UNKNOWN_WORDING.search(archived_text)),
        "unknown_wording_after": bool(UNKNOWN_WORDING.search(new_text)),
        "unknown_wording_added": not bool(UNKNOWN_WORDING.search(archived_text)) and bool(UNKNOWN_WORDING.search(new_text)),
        "control_pricing_claims": [bool(PRICING_CLAIM.search(_text(a1, endpoint_field))),
                                   bool(PRICING_CLAIM.search(_text(a2, endpoint_field)))],
        "manual_review_required": True, "economic_verdict_eligible": False,
    }


def _prompt_map(manifest: dict[str, Any]) -> dict[tuple[str, str], str]:
    return {(row["day"], row["symbol"]): row["prompt_sha256"]
            for row in manifest.get("input_arms") or []}


def _validate_manifest_pair(current: dict[str, Any], treatment: dict[str, Any], day: str) -> None:
    if current.get("system_mode") != "current" or treatment.get("system_mode") != "priced_in_unknown":
        raise ValueError(f"system_mode mismatch for {day}")
    if current.get("models") != ["qwen4-max"] or treatment.get("models") != ["qwen4-max"]:
        raise ValueError(f"model mismatch for {day}")
    if current.get("thinking") is not True or treatment.get("thinking") is not True:
        raise ValueError(f"pilot requires thinking=true for {day}")
    for arm, manifest in (("current", current), ("treatment", treatment)):
        settings = manifest.get("production_settings") or {}
        if settings.get("temperature") != 0.0 or settings.get("thinking") is not True:
            raise ValueError(f"pilot requires temp=0 and thinking=true for {day}/{arm}")
        if not manifest.get("input_arms"):
            raise ValueError(f"missing input_arms for {day}/{arm}")
    for key in ("input_modes", "skip_contract", "thinking", "production_settings",
                "production_system_prompt_sha256", "regenerated_input_contract"):
        if current.get(key) != treatment.get(key):
            raise ValueError(f"cross-arm confounder for {day}: {key}")
    if current.get("input_modes") != ["frozen"] or current.get("skip_contract") is not False:
        raise ValueError(f"pilot requires frozen user prompt and skip_contract=false for {day}")
    if current.get("repeats") != 2 or treatment.get("repeats") != 1:
        raise ValueError(f"pilot requires A1/A2=2 and B=1 repeats for {day}")
    production_hash = current.get("production_system_prompt_sha256")
    if current.get("system_prompt_sha256") != production_hash:
        raise ValueError(f"current arm differs from production system for {day}")
    if treatment.get("system_prompt_sha256") == production_hash:
        raise ValueError(f"treatment system did not change for {day}")
    current_prompts = _prompt_map(current)
    treatment_prompts = _prompt_map(treatment)
    expected_keys = {(case_day, symbol) for case_day, symbol in EXPECTED_CASES if case_day == day}
    if set(current_prompts) != expected_keys or set(treatment_prompts) != expected_keys:
        raise ValueError(f"input_arms case coverage mismatch for {day}")
    if current_prompts != treatment_prompts:
        raise ValueError(f"user-prompt hash mismatch for {day}")


def build_comparison(input_dir: Path, checkpoint_root: Path = CHECKPOINT_ROOT) -> dict[str, Any]:
    records: dict[str, list[dict[str, Any]]] = {}
    manifests = {}
    days = sorted({case[0] for case in EXPECTED_CASES})
    for arm in ARM_FILES:
        for day in days:
            stem = f"{day}_{arm}"
            path = input_dir / f"{stem}.jsonl"
            records[stem] = _load_jsonl(path)
            manifests[stem] = _manifest_for(path)
    for day in days:
        _validate_manifest_pair(manifests[f"{day}_current"],
                                manifests[f"{day}_priced_in_unknown"], day)

    cases = []
    paired_record_sources = []
    for day, symbol in sorted(EXPECTED_CASES):
        control = [row for row in records[f"{day}_current"]
                   if row["day"] == day and row["symbol"] == symbol]
        treatment = [row for row in records[f"{day}_priced_in_unknown"]
                     if row["day"] == day and row["symbol"] == symbol]
        if len(control) != 2 or len(treatment) != 1:
            raise ValueError(f"incomplete A1/A2/B rows for {day}/{symbol}: {len(control)}/{len(treatment)}")
        for row in control + treatment:
            if row.get("model") != "qwen4-max" or row.get("input_mode") != "frozen":
                raise ValueError(f"row-level model/input mismatch for {day}/{symbol}")
        if sorted(row.get("repeat") for row in control) != [1, 2] or treatment[0].get("repeat") != 1:
            raise ValueError(f"row-level repeat mismatch for {day}/{symbol}")
        archived = _archived_record(day, symbol, checkpoint_root)
        cases.append(_case(day, symbol, control, treatment[0], archived))
        paired_record_sources.extend((f"{day}_current", row) for row in control)
        paired_record_sources.append((f"{day}_priced_in_unknown", treatment[0]))

    paired_records = [row for _, row in paired_record_sources]
    priced = [row for row in paired_records if row.get("cost_usd") is not None]
    candidate_cases = [case for case in cases if case["cohort"] == "price_in_candidate"]
    stable_cases = [case for case in cases if case["archived_control_agreement"]]
    latencies = [row["latency"] for row in paired_records if row.get("latency") is not None]
    summary = {
        "case_count": len(cases), "candidate_count": len(candidate_cases),
        "control_count": len(cases) - len(candidate_cases) - 1,
        "pricing_claim_removed_count": sum(case["pricing_claim_removed"] for case in candidate_cases),
        "unknown_wording_added_count": sum(case["unknown_wording_added"] for case in candidate_cases),
        "control_direction_unstable_count": sum(not case["control_stable_direction"] for case in cases),
        "archived_control_disagreement_count": len(cases) - len(stable_cases),
        "direction_changed_attributable_count": sum(
            case["archived_vs_treatment"]["direction_changed"] for case in stable_cases),
        "plan_changed_attributable_count": sum(
            case["archived_vs_treatment"]["plan_changed"] for case in stable_cases),
        "direction_changed_all_including_noise_count": sum(
            case["archived_vs_treatment"]["direction_changed"] for case in cases),
        "api_call_count": len(paired_records),
        "api_ok_count": sum(bool(row.get("ok")) for row in paired_records),
        "valid_card_count": sum(bool(row.get("valid_card")) for row in paired_records),
        "direction_plan_inconsistent_count": sum(
            row.get("direction_plan_consistent") is False for row in paired_records),
        "current_direction_plan_inconsistent_count": sum(
            row.get("direction_plan_consistent") is False
            for stem, row in paired_record_sources if stem.endswith("_current")),
        "treatment_direction_plan_inconsistent_count": sum(
            row.get("direction_plan_consistent") is False
            for stem, row in paired_record_sources if stem.endswith("_priced_in_unknown")),
        "ignored_stray_row_count": sum(len(rows) for rows in records.values()) - len(paired_records),
        "tokens_in": sum(row.get("tokens_in") or 0 for row in paired_records),
        "tokens_out": sum(row.get("tokens_out") or 0 for row in paired_records),
        "cached_tokens": sum(row.get("cached_tokens") or 0 for row in paired_records),
        "reasoning_tokens": sum(row.get("reasoning_tokens") or 0 for row in paired_records),
        "cost_usd_estimate": round(sum(row["cost_usd"] for row in priced), 5)
            if len(priced) == len(paired_records) else None,
        "cost_coverage": len(priced) / len(paired_records) if paired_records else 0,
        "mean_latency_s": statistics.mean(latencies) if latencies else None,
        "execution_impact": "NOT_MEASURED_ANALYST_ONLY",
        "economic_verdict_eligible": False,
        "archived_basis": "post_challenger_production_archive",
    }
    arm_records: dict[str, list[str | None]] = {stem: [] for stem in records}
    for stem, row in paired_record_sources:
        arm_records[stem].append(row.get("content_sha256"))
    archived_hashes = {
        f"{case['day']}/{case['symbol']}": case["archived"]["content_sha256"] for case in cases
    }
    input_hash = hashlib.sha256(json.dumps({
        "replay_content_sha256": arm_records,
        "archived_content_sha256": archived_hashes,
        "manifests": manifests,
    }, sort_keys=True).encode()).hexdigest()
    return {
        "schema": SCHEMA, "mode": "offline_analyst_only_comparison",
        "summary": summary, "cases": cases, "manifests": manifests,
        "input_results_sha256": input_hash,
        "llm_calls_by_this_tool": 0, "production_write": False,
        "economic_value_claimed": False, "manual_review_required": True,
        "archived_plan_comparison_caveat": "archived_may_include_challenger_effects",
        "status": "STRUCTURAL_COMPARISON_ONLY",
    }


def _fence(text: str) -> str:
    return text.replace("```", "'''") if text else "(空)"


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    cost = (f"${s['cost_usd_estimate']}" if s["cost_usd_estimate"] is not None
            else f"n/a（覆盖率 {s['cost_coverage']:.1%}）")
    latency = f"{s['mean_latency_s']:.1f}s" if s["mean_latency_s"] is not None else "n/a"
    lines = [
        "# DA 定价判断 Prompt：逐票离线 A/B 对照", "",
        "> 仅分析师离线回放；不经过挑战者、Gate 或 Playbook。归档卡可能含挑战者影响；文字/结构变化不等于 SIM 经济改善。", "",
        "| 日期 | 标的 | 队列 | 归档原DA | A1方向 | A2方向 | B方向 | 可归因 | B计划变化(归档/A1/A2) | 定价断言去除 | UNKNOWN新增 |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for case in report["cases"]:
        a1, a2 = case["control"]
        treatment = case["treatment"]
        comparisons = case["control_vs_treatment"]
        lines.append(
            f"| {case['day']} | {case['symbol']} | {case['cohort']} | {case['archived']['direction']} | "
            f"{a1['direction']} | {a2['direction']} | {treatment['direction']} | "
            f"{'是' if case['attribution_eligible'] else '否'} | "
            f"{'是' if case['archived_vs_treatment']['plan_changed'] else '否'}/"
            f"{'/'.join('是' if row['plan_changed'] else '否' for row in comparisons)} | "
            f"{'是' if case['pricing_claim_removed'] else '否'} | {'是' if case['unknown_wording_added'] else '否'} |"
        )
    lines += [
        "", "## 汇总", "",
        f"- 定价候选断言去除（相对归档原卡）：{s['pricing_claim_removed_count']}/{s['candidate_count']}",
        f"- 候选 UNKNOWN 措辞新增（相对归档原卡）：{s['unknown_wording_added_count']}/{s['candidate_count']}",
        f"- 原 Prompt 自身方向不稳定：{s['control_direction_unstable_count']}/{s['case_count']}",
        f"- 归档与两次基线未能形成一致方向：{s['archived_control_disagreement_count']}/{s['case_count']}",
        f"- 可归因样本中 B 相对归档方向变化：{s['direction_changed_attributable_count']}",
        f"- 可归因样本中 B 相对归档计划价格变化：{s['plan_changed_attributable_count']}",
        f"- API 成功/有效卡：{s['api_ok_count']}/{s['api_call_count']}、{s['valid_card_count']}/{s['api_call_count']}",
        f"- 方向—计划不一致：全部 {s['direction_plan_inconsistent_count']}；控制臂 {s['current_direction_plan_inconsistent_count']}；实验臂 {s['treatment_direction_plan_inconsistent_count']}",
        f"- 估算成本（非账单）：{cost}；平均时延：{latency}",
        f"- Token in/out/cached/reasoning：{s['tokens_in']}/{s['tokens_out']}/{s['cached_tokens']}/{s['reasoning_tokens']}",
        "- 执行影响：未测量（分析师单臂）；经济毕业：不允许。", "",
        "## 逐票定价证据原文", "",
    ]
    for case in report["cases"]:
        archived = case["archived"]
        a1 = case["control"][0]
        treatment = case["treatment"]
        lines += [
            f"### {case['day']} {case['symbol']} ({case['cohort']})", "",
            "**归档原卡 price_in_evidence**", "", "```text", _fence(archived["price_in_evidence"]), "```", "",
            "**原 A1 price_in_evidence**", "", "```text", _fence(a1["price_in_evidence"]), "```", "",
            "**新 B price_in_evidence**", "", "```text", _fence(treatment["price_in_evidence"]), "```", "",
            "**归档原卡 executive_summary**", "", "```text", _fence(archived["executive_summary"]), "```", "",
            "**新 B executive_summary**", "", "```text", _fence(treatment["executive_summary"]), "```", "",
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-prefix", type=Path, required=True,
                        help="new .json/.md paths; existing files are never overwritten")
    args = parser.parse_args(argv)
    try:
        report = build_comparison(args.input_dir)
    except (FileNotFoundError, ValueError, json.JSONDecodeError):
        logger.exception("DA comparison preflight failed")
        raise SystemExit(2)
    json_path = args.output_prefix.with_suffix(".json")
    md_path = args.output_prefix.with_suffix(".md")
    for path in (json_path, md_path):
        if path.exists():
            raise FileExistsError(path)
    args.output_prefix.parent.mkdir(parents=True, exist_ok=True)
    with json_path.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    with md_path.open("x", encoding="utf-8") as handle:
        handle.write(render_markdown(report))
    print(json.dumps({"json": str(json_path), "markdown": str(md_path), "summary": report["summary"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
