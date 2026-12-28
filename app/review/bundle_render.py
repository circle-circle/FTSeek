"""Human-readable rendering for the evidence-bearing review bundle."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Mapping, Optional, Tuple

from app.review.bundle_schema import Bundle
from app.utils.holiday_calendar import get_us_close_minutes_et


_STAGE_LABEL = {
    "premarket": "盘前",
    "regular": "盘中",
    "afterhours": "盘后",
    "": "未标注",
}


def _money(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"-${abs(float(value)):,.2f}" if float(value) < 0 else f"+${float(value):,.2f}"


def _ratio(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"{float(value) * 100:.1f}%"


def _direction_label(value: Any) -> str:
    return "做多" if str(value or "").upper() in ("LONG", "BUY") else "做空"


def _iter_metric_payload(
    node: Any, path: str = ""
):
    if isinstance(node, dict):
        if {"name", "value", "unit", "evidence"} <= node.keys():
            yield path, node
            return
        for key, value in node.items():
            child_path = f"{path}.{key}" if path else str(key)
            yield from _iter_metric_payload(value, child_path)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _iter_metric_payload(value, f"{path}[{index}]")


def _shadow_lexicon() -> dict:
    """影子白话词典 (SSOT: app/review/shadow_lexicon.py)。

    取不到 ⇒ 返回空 dict, 调用方一律回落到该影子的**注册判据原文** ——
    绝不因为词典缺失就编一句白话 (禁自造叙事)。
    """
    try:
        from app.review.shadow_lexicon import SHADOW_LEXICON

        return SHADOW_LEXICON
    except Exception:  # 词典缺失不是致命错误: 回落判据原文即可, 不得中断判决书构建
        return {}


def clip_for_push(text: str, limit: int = 90) -> str:
    """推送用截断: 优先落在句读边界, 并留「…」标记 —— 截断要看得见, 全文在 MD/清单里。

    2026-09-26 提为公开名 (RFC-109④收口): 本函数是**推送截断的唯一实现** (SSOT),
    scripts/pending_adjudication_report.py 也复用它 —— 该处原先用裸切片 `conclusion[:96]`
    / `[:100]`, 既无句读边界也无「…」标记 ⇒ 长结论被**拦腰截成半句**且读者看不出被截断
    (违反本函数 docstring 自己写的纪律)。别名 `_clip` 保留向后兼容。
    """
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    window = text[: limit + 30]
    cut = max(window.rfind("。"), window.rfind("；"), window.rfind("，"), window.rfind(" "))
    if cut < limit // 2:
        cut = limit
    return window[:cut].rstrip("。；， ") + "…"


_clip = clip_for_push  # 向后兼容别名 (本模块内旧调用点 + 可能的跨模块私有引用)


def _shadow_plain_lines(row: dict, lexicon: dict, *, width: int | None) -> list[str]:
    """一条待裁项的「是什么 / 在问什么 / 现在读数」两行白话。缺词典 ⇒ 回落判据原文并标注。"""
    entry = lexicon.get(row.get("id") or "") or {}
    plain = entry.get("plain")
    if not plain:
        plain = f"{row.get('id')}（未收录白话名 — 下面给注册判据原文）"
    reading = entry.get("conclusion") or (
        f"注册判据: {row.get('criteria') or '（无判据文本）'}"
    )
    if width is not None:
        plain, reading = _clip(plain, width), _clip(reading, width + 30)
    return [f"   {plain}", f"   读数: {reading}"]


def render_md(bundle: Bundle, escalated: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
    payload = bundle.to_dict()
    report_date = payload["report_date"]
    headline = payload["headline"]
    slices = payload["sections"]["slices"]
    plan = payload["sections"]["plan_vs_actual"]
    diagnostics = payload["sections"]["decision_diagnostics"]
    actionability = payload["sections"]["actionability"]
    research_arm = payload["sections"].get("research_arm", {})
    da_cohort_risk = payload["sections"].get("da_cohort_risk", {})
    shadow_paths = payload["sections"].get("shadow_paths", {})
    questions = diagnostics["three_questions"]
    stage_direction_reason = diagnostics["stage_direction_reason"]
    price_band_fees = diagnostics["price_band_fees"]
    bridge = diagnostics["sim_real_bridge"]
    actionable_mfe = actionability["actionable_mfe"]
    regret_price = actionability["regret_price"]
    delay_5 = actionability["delay_5"]
    pretrade_card = actionability["pretrade_card"]
    anomalies = payload["anomalies"]
    pending = payload.get("pending_adjudications", [])
    _lexicon = _shadow_lexicon()

    lines = [
        f"# FTSeek-US 每日复盘 {report_date}",
        "",
        "## 结果",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 已知净收益（可核子集） | {_money(headline['net_pnl']['value'])} |",
        f"| 毛收益（全部已平仓） | {_money(headline['gross_pnl']['value'])} |",
        f"| 已记录费用 | {_money(headline['fees']['value'])} |",
        f"| 费毛比 | {_ratio(headline['fee_to_gross']['value'])} |",
        f"| 已平仓 / 可核 / 待核 | {headline['trade_count']['value']} / "
        f"{headline.get('net_measurable_count', {}).get('value', headline['trade_count']['value'])} / "
        f"{headline.get('net_unknown_count', {}).get('value', 0)} |",
        f"| 可核胜率 | {_ratio(headline['win_rate']['value'])} |",
        f"| MFE=0 | {headline['mfe0_count']['value']} |",
        "",
        "## 阶段切片",
        "",
    ]
    if slices:
        lines.extend(
            [
                "| 阶段 | 已平 | 可核 | 待核 | 已知净额 | 毛额 | 可核胜率 | MFE=0 |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for stage, row in slices.items():
            lines.append(
                f"| {_STAGE_LABEL.get(stage, stage)} | "
                f"{row.get('closed_n', row['n'])['value']} | {row['n']['value']} | "
                f"{row.get('unknown_n', {}).get('value', 0)} | "
                f"{_money(row['net']['value'])} | {_money(row['gross']['value'])} | "
                f"{_ratio(row['win_rate']['value'])} | {row['mfe0']['value']} |"
            )
    else:
        lines.append("无已平仓样本。")

    lines.extend(
        [
            "",
            "## 三问诊断",
            "",
            "以下只列证据充分的问题候选，不直接等于策略裁决。",
            "",
            f"1. **哪些指令疑似不该发**：{questions['should_not_fire_count']['value']} 笔 MFE=0 且净亏损。",
            f"2. **哪些入场疑似追高**：{questions['chase_entry_count']['value']} 笔高于计划价 2% 或越过 chase cap。",
            f"3. **哪些坑在重复**：{questions['repeated_pitfall_count']['value']} 个 prompt 类达到重复亏损簇条件。",
            "",
        ]
    )
    for case in questions["should_not_fire_cases"]["value"]:
        lines.append(
            f"- 疑似错发 `{case['symbol']}` trade_id={case['trade_id']} / "
            f"{case['stage']} / {case['prompt_class']} / 净 {_money(case['net'])} / "
            f"MFE={case['mfe_pct']} / MAE={case['mae_pct']}"
        )
    for case in questions["chase_entry_cases"]["value"]:
        lines.append(
            f"- 疑似追高 `{case['symbol']}` trade_id={case['trade_id']} / "
            f"{case['prompt_class']} / 初始计划 {case['initial_planned_entry']} → "
            f"reprice {case['effective_planned_entry']} → 实际 {case['actual_entry']} "
            f"({case['entry_premium_pct'] * 100:.1f}%) / "
            f"{'越过 chase cap' if case['above_chase_cap'] else '未越 cap但溢价高'} / "
            f"净 {_money(case['net'])}"
        )
    for cluster in questions["repeated_pitfall_clusters"]["value"]:
        if cluster["qualifies"]["value"]:
            lines.append(
                f"- 重复亏损簇 `{cluster['prompt_class']}` / {cluster['window']} / "
                f"n={cluster['n']['value']} / 当前连亏 {cluster['current_loss_streak']['value']} 笔 / "
                f"连亏额 {_money(cluster['current_streak_loss']['value'])} / "
                f"标的 {', '.join(cluster['symbols']['value'])}"
            )

    lines.extend(
        [
            "",
            "## 阶段 × 方向 × 出场原因",
            "",
        ]
    )
    if stage_direction_reason:
        lines.extend(
            [
                "| 阶段 | 方向 | 出场原因 | n | 净额 | 胜率 | MFE=0 |",
                "|---|---|---|---:|---:|---:|---:|",
            ]
        )
        for stage, directions in stage_direction_reason.items():
            for direction, reasons in directions.items():
                for reason, row in reasons.items():
                    lines.append(
                        f"| {_STAGE_LABEL.get(stage, stage)} | {direction} | {reason} | "
                        f"{row['n']['value']} | {_money(row['net']['value'])} | "
                        f"{_ratio(row['win_rate']['value'])} | {row['mfe0']['value']} |"
                    )
    else:
        lines.append("无已平仓样本。")

    lines.extend(["", "## 价格带 × 费用", ""])
    if price_band_fees:
        lines.extend(
            [
                "| 价格带 | n | 净额 | 毛额 | 费用 | 费毛比 |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for band, row in price_band_fees.items():
            lines.append(
                f"| {band} | {row['n']['value']} | {_money(row['net']['value'])} | "
                f"{_money(row['gross']['value'])} | {_money(row['fees']['value'])} | "
                f"{_ratio(row['fee_to_gross']['value'])} |"
            )
    else:
        lines.append("无可用入场价样本。")

    lines.extend(
        [
            "",
            "## SIM ↔ 实盘桥",
            "",
            f"- 同信号配对：{bridge['paired_signal_count']['value']} 组（SIM {bridge['sim_trade_count']['value']} / 实盘 {bridge['real_trade_count']['value']}）。",
            f"- 近 20 组累计差：{_money(bridge['rolling_20_cumulative_difference']['value'])}，按 $5,000 名义本金折算 {_money(bridge['normalized_per_5000']['value'])}。",
            f"- 超过 $500 差异线：{'是' if bridge['rolling_20_exceeds_500']['value'] else '否'}。",
            "",
            "口径：只按同 signal/decision 配对；无配对时不推断实盘差异。",
            "",
            "## 可行动性诊断",
            "",
            "以下均为候选证据，不直接改变交易规则。",
            "",
            f"- 可行动 MFE：{actionable_mfe['actionable_count']['value']} / {actionable_mfe['evaluated_count']['value']}（缺 bar {actionable_mfe['bar_unavailable_count']['value']}）。",
            f"- Regret price：{regret_price['profitable_candidate_count']['value']} / {regret_price['evaluated_count']['value']}（缺 bar {regret_price['bar_unavailable_count']['value']}）。",
            f"- 延迟 5 分钟：实际更优 {delay_5['actual_better_count']['value']}，延迟更优 {delay_5['delayed_better_count']['value']}，持平 {delay_5['neutral_count']['value']}，缺 bar {delay_5['bar_unavailable_count']['value']}。",
            f"- Pretrade 卡片完整率：{pretrade_card['complete_card_count']['value']} / {pretrade_card['instruction_count']['value']}（{_ratio(pretrade_card['coverage_ratio']['value'])}）。",
            # 2026-11-03: 规格缺口层披露 — 这些字段当前管线从未产出 (须改 DA prompt,
            #   动 PROMPT_HASH ⇒ 走 DEB), 不计入上方完整率, 只在此声明, 防误读为退化。
            *(
                [f"- Pretrade 规格缺口（未接线字段，不计入完整率）：{', '.join(sorted({f for c in pretrade_card['cases']['value'] for f in c.get('spec_gap_fields', [])}))}。"]
                if any(c.get("spec_gap_fields") for c in pretrade_card["cases"]["value"])
                else []
            ),
            "",
        ]
    )
    if actionable_mfe["cases"]["value"]:
        lines.extend(
            [
                "### 可行动 MFE 候选",
                "",
                "| 标的 | 方向 | 持续bar | 救援动作 | 估算净额 |",
                "|---|---|---:|---|---:|",
            ]
        )
        for case in actionable_mfe["cases"]["value"][:5]:
            lines.append(
                f"| {case['symbol']} | {_direction_label(case['direction'])} | "
                f"{case['persistent_bars']} | {case['rescue_action']} | "
                f"{_money(case['estimated_rescue_net'])} |"
            )
    if regret_price["cases"]["value"]:
        lines.extend(
            [
                "### Regret price 候选",
                "",
                "| 标的 | 方向 | regret价 | 距实际入场 | 估算净额 | 口径 |",
                "|---|---|---:|---:|---:|---|",
            ]
        )
        for case in regret_price["cases"]["value"][:5]:
            gap = (
                _ratio(case["regret_gap_pct"])
                if case.get("regret_gap_pct") is not None
                else "—"
            )
            net = (
                _money(case["estimated_net_at_regret"])
                if case.get("estimated_net_at_regret") is not None
                else "—"
            )
            lines.append(
                f"| {case['symbol']} | {_direction_label(case['direction'])} | "
                f"{case.get('regret_price', '—')} | {gap} | {net} | {case['status']} |"
            )
    if delay_5["cases"]["value"]:
        lines.extend(
            [
                "### 延迟 5 分钟反事实",
                "",
                "| 标的 | 延迟价 | 延迟净额 | 实际-延迟 | 读法 |",
                "|---|---:|---:|---:|---|",
            ]
        )
        for case in delay_5["cases"]["value"][:5]:
            lines.append(
                f"| {case['symbol']} | {case['delayed_entry_price']} | "
                f"{_money(case['delayed_net'])} | "
                f"{_money(case['actual_minus_delayed'])} | {case['result']} |"
            )
    if pretrade_card["cases"]["value"]:
        missing_counts = {}
        for case in pretrade_card["cases"]["value"]:
            for field in case["missing_fields"]:
                missing_counts[field] = missing_counts.get(field, 0) + 1
        lines.extend(
            [
                "### Pretrade 卡片缺口",
                "",
                "| 缺失字段 | n |",
                "|---|---:|",
            ]
        )
        for field, count in sorted(
            missing_counts.items(), key=lambda item: (-item[1], item[0])
        ):
            lines.append(f"| {field} | {count} |")
    lines.extend(
        [
            "## 计划 vs 实际",
            "",
            f"- 计划指令：{plan['planned_count']['value']}",
            f"- 已执行计划：{plan['executed_count']['value']}",
            f"- 错过计划（不含确认后放弃）：{plan['missed_count']['value']}",
            f"- 入场确认后主动放弃：{plan.get('abandoned_count', {}).get('value', 0)}"
            + (
                f"（{', '.join(plan.get('abandoned_symbols', {}).get('value', []))}）"
                if plan.get('abandoned_symbols', {}).get('value')
                else ""
            ),
            f"- 计划价位偏离>1%：{plan.get('plan_gap_count', {}).get('value', 0)}"
            + (
                f"（{', '.join(plan.get('plan_gap_symbols', {}).get('value', []))}）"
                if plan.get('plan_gap_symbols', {}).get('value')
                else ""
            ),
            f"- EXT 独立策略成交：{plan.get('ext_independent_count', {}).get('value', 0)}"
            + (
                f"（{', '.join(plan.get('ext_independent_symbols', {}).get('value', []))}）"
                if plan.get('ext_independent_symbols', {}).get('value')
                else ""
            ),
            f"- 交易归属待核：{plan.get('attribution_pending_count', {}).get('value', 0)}"
            + (
                f"（{', '.join(plan.get('attribution_pending_symbols', {}).get('value', []))}）"
                if plan.get('attribution_pending_symbols', {}).get('value')
                else ""
            ),
            f"- 非 DA 成交总账（EXT＋待核，兼容字段）：{plan['unplanned_count']['value']}"
            + (
                f"（{', '.join(plan['unplanned_symbols']['value'])}）"
                if plan["unplanned_symbols"]["value"]
                else ""
            ),
            # 2026-11-12: 归因来源分层。执行率里若混入 decision_id 回退/陈旧 metadata 的
            #   "猜测归属", 单看执行率会以为是精确值 —— 必须与精确归属并列展示。
            "- 归因来源: 精确 metadata {p} / decision_id 回退 {d} / 陈旧 metadata {s}".format(
                p=plan.get("attribution_metadata_precise_count", {}).get("value", 0),
                d=plan.get("attribution_decision_fallback_count", {}).get("value", 0),
                s=plan.get("attribution_metadata_stale_count", {}).get("value", 0),
            ),
            f"- 执行率：{_ratio(plan['execution_rate']['value'])}",
            f"- 方向错配：{', '.join(plan['direction_mismatch']['value']) or '无'}",
            "",
        ]
    )
    if research_arm:
        lines.extend(
            [
                "## 研究臂分账（仅已平仓）",
                "",
                f"- 研究臂：{research_arm['research_trade_count']['value']} 笔 / "
                f"净 {_money(research_arm['research_net_pnl']['value'])} / "
                f"胜率 {_ratio(research_arm['research_win_rate']['value'])}",
                f"- 其余（DA+严格臂）：{research_arm['core_trade_count']['value']} 笔 / "
                f"净 {_money(research_arm['core_net_pnl']['value'])} / "
                f"胜率 {_ratio(research_arm['core_win_rate']['value'])}",
                f"- 研究来源：{research_arm['research_sources']['value'] or '无'}",
                f"- 未平研究仓：{research_arm['open_research_count']['value']}"
                + (
                    f"（{', '.join(research_arm['open_research_symbols']['value'])}）"
                    if research_arm['open_research_symbols']['value']
                    else ""
                ),
                f"- 未平研究来源：{research_arm['open_research_sources']['value'] or '无'}",
                "",
            ]
        )
    if da_cohort_risk and (
        da_cohort_risk["realized_trade_count"]["value"]
        or da_cohort_risk["open_trade_count"]["value"]
    ):
        realized_value = da_cohort_risk["realized_net_pnl"]["value"]
        open_value = da_cohort_risk["open_gross_mtm"]["value"]
        fees_value = da_cohort_risk["realized_fees"]["value"]
        realized_text = _money(realized_value) if realized_value is not None else "N/A"
        open_text = _money(open_value) if open_value is not None else "N/A"
        fees_text = f"${fees_value:.2f}" if fees_value is not None else "N/A"
        close_hour, close_minute = divmod(
            get_us_close_minutes_et(date.fromisoformat(report_date)), 60
        )
        lines.extend([
            "## 新 DA cohort 常规收盘风险（非 A9）",
            "",
            f"- {close_hour:02d}:{close_minute:02d} ET 前已平仓：{da_cohort_risk['realized_trade_count']['value']} 笔 / "
            f"费后净 {realized_text}",
            f"- 已平仓毛额 / 费用 / 费毛比："
            f"{_money(da_cohort_risk['realized_gross_pnl']['value']) if da_cohort_risk['realized_gross_pnl']['value'] is not None else 'N/A'} / "
            f"{fees_text} / "
            f"{_ratio(da_cohort_risk['realized_fee_to_gross']['value']) if da_cohort_risk['realized_fee_to_gross']['value'] is not None else 'N/A'}",
            f"- 常规收盘未平：{da_cohort_risk['open_trade_count']['value']} 笔 / "
            f"毛 MTM {open_text}（未扣持仓费用，不与已实现净额合并判分）",
            f"- MTM 时点：{da_cohort_risk['mtm_as_of']['value']}",
        ])
        missing = da_cohort_risk["open_mtm_missing_symbols"]["value"]
        if missing:
            lines.append(f"- MTM 缺精确日 K：{', '.join(missing)}；总额保持 N/A")
        positions = da_cohort_risk.get("positions") or []
        if positions:
            lines.extend([
                "",
                "| 标的 | 方向 | 入场 | 收盘 | 数量 | 毛 MTM | 初始止损 | 动态有效止损 |",
                "|" + "|".join(["---"] * 2 + ["---:"] * 6) + "|",
            ])
            for row in positions:
                initial_stop = row.get("initial_stop")
                dynamic_stop = row.get("effective_stop")
                lines.append(
                    f"| {row['symbol']} | {row['direction']} | {row.get('entry_price') or 'N/A'} | "
                    f"{row.get('close_price') or 'N/A'} | {row.get('quantity') or 'N/A'} | "
                    f"{_money(row['gross_mtm']) if row.get('gross_mtm') is not None else 'N/A'} | "
                    f"{initial_stop if initial_stop is not None else 'N/A'} | "
                    f"{dynamic_stop if dynamic_stop is not None else 'N/A'} |"
                )
        lines.append("")
    if shadow_paths and (
        shadow_paths["entry_trigger_count"]["value"]
        or shadow_paths["post_exit_n"]["value"]
    ):
        lines.extend(
            [
                "## 入场路径与出场后路径（影子）",
                "",
                f"- 入场触发：{shadow_paths['entry_trigger_count']['value']} 笔；"
                f"chase {shadow_paths['entry_chase_count']['value']}"
                + (
                    f"（{', '.join(shadow_paths['entry_chase_symbols']['value'])}）"
                    if shadow_paths['entry_chase_symbols']['value']
                    else ""
                )
                + f" / pullback {shadow_paths['entry_pullback_count']['value']}"
                + (
                    f"（{', '.join(shadow_paths['entry_pullback_symbols']['value'])}）"
                    if shadow_paths['entry_pullback_symbols']['value']
                    else ""
                ),
                f"- 全通道出场后到收盘（混合总览）：n={shadow_paths['post_exit_n']['value']}，"
                f"均值 {shadow_paths['post_exit_close_gap_mean']['value']:+.2f}% / "
                f"中位 {shadow_paths['post_exit_close_gap_median']['value']:+.2f}%；"
                f">1% {shadow_paths['post_exit_miss_gt1_count']['value']} 笔"
                + (
                    f"（{', '.join(shadow_paths['post_exit_miss_symbols']['value'])}）"
                    if shadow_paths['post_exit_miss_symbols']['value']
                    else ""
                ),
                "",
            ]
        )
    for channel_key, channel_label in (("da_post_exit", "DA"), ("ext_post_exit", "EXT")):
        channel = shadow_paths.get(channel_key, {}) if shadow_paths else {}
        if not channel or not channel["n"]["value"]:
            continue
        lines.extend([
            f"- {channel_label} 出场后到收盘：n={channel['n']['value']}，"
            f"均值 {channel['close_gap_mean']['value']:+.2f}% / "
            f"中位 {channel['close_gap_median']['value']:+.2f}%；"
            f">1% {channel['miss_gt1_count']['value']} 笔"
            + (f"（{', '.join(channel['miss_symbols']['value'])}）" if channel["miss_symbols"]["value"] else ""),
            "  分通道观察值，不是持有到收盘的反事实净 PnL；n<30 不据此调退出参数。",
        ])
    if shadow_paths and (shadow_paths.get("da_post_exit", {}).get("n", {}).get("value", 0)
                         or shadow_paths.get("ext_post_exit", {}).get("n", {}).get("value", 0)):
        lines.append("")
    lines.extend(["## 待裁决", ""])
    if pending:
        for row in pending:
            ready_text = "READY" if row["ready"] else "OBSERVING"
            ready_since = f" / since {row['ready_since']}" if row.get("ready_since") else ""
            lines.append(
                f"- {ready_text} `{row['id']}` {row['progress']}{ready_since} — "
                f"{row['criteria']}"
            )
            if row["ready"]:
                for plain_line in _shadow_plain_lines(row, _lexicon, width=None):
                    lines.append(f"  {plain_line.strip()}")
    else:
        lines.append("无待裁决事项。")

    lines.extend(
        [
            "",
            "## 异常",
            "",
        ]
    )
    if anomalies:
        for anomaly in anomalies:
            lines.append(
                f"- **{anomaly['severity']}** `{anomaly['kind']}` "
                f"trade_id={anomaly['trade_id']} "
                f"raw={anomaly['sqlite_date']} ET={anomaly['et_date']}"
            )
    else:
        lines.append("无 P0 异常。")

    lines.extend(["", "## 证据", ""])
    for path, metric in _iter_metric_payload(payload):
        evidence = metric["evidence"]
        lines.append(f"- `{path}`：{evidence['kind']} — {evidence['ref']}")
    lines.extend(
        [
            "",
            "完整 SQL/derived 证据、样本完整性与参数见同日 JSON 产物。",
            "",
        ]
    )
    full_md = "\n".join(lines)

    stage_text = "；".join(
        f"{_STAGE_LABEL.get(stage, stage)} 已平{row.get('closed_n', row['n'])['value']}/"
        f"可核{row['n']['value']}笔 {_money(row['net']['value'])}"
        for stage, row in slices.items()
    ) or "无已平仓样本"
    measurable_n = headline.get("net_measurable_count", {}).get(
        "value", headline["trade_count"]["value"]
    )
    unknown_n = headline.get("net_unknown_count", {}).get("value", 0)
    push_lines = [
        f"FTSeek-US 复盘 {report_date}（已平仓·按退出日·美元）",
        f"已平仓 {headline['trade_count']['value']}，可核 {measurable_n}，待核 {unknown_n}",
        f"已知净 {_money(headline['net_pnl']['value'])}"
        f" / 可核胜率 {_ratio(headline['win_rate']['value'])}",
        stage_text,
        f"DA 计划 {plan['planned_count']['value']}：成交 {plan['executed_count']['value']}，"
        f"确认后放弃 {plan.get('abandoned_count', {}).get('value', 0)}，"
        f"其他未成交 {plan['missed_count']['value']}",
        f"EXT 独立成交 {plan.get('ext_independent_count', {}).get('value', 0)}，"
        f"归属待核 {plan.get('attribution_pending_count', {}).get('value', 0)}",
    ]
    if anomalies:
        push_lines.append(f"P0 异常 {len(anomalies)}：{anomalies[0]['kind']}")
    else:
        push_lines.append("P0 异常 0")
    # 「待裁决」计数 = **真待裁面** (needs_adjudication, RFC-092 §10.3 语义), 不是裸 `ready`
    # (样本量达标)。实锤 2026-10-06: 29 个 READY 里 28 个已出读数登记 (recheck 未到期),
    # 推送却报「待裁决 29 项」并把已裁项顶上白话前三 ⇒ 用户被催裁不存在的事。
    # needs_adjudication 缺失 (旧 fixture/旧调用方) = 保守不计入, 不误催。
    adjudication_rows = sorted(
        (row for row in pending if row.get("needs_adjudication")),
        key=lambda row: str(row.get("ready_since", "")),
    )
    if adjudication_rows:
        oldest_since = str(adjudication_rows[0].get("ready_since") or "?")
        push_lines.append(
            f"待裁决 {len(adjudication_rows)} 项（最久 {oldest_since} 起）· 白话：这些影子是什么 / 在问什么 / 现在读数"
        )
        # 用户 2026-09-22 令: 「待裁决的影子背景和问题以及结论是不清楚的, 白话主要是对这些影子的解释」
        #   ⇒ 推送面按「每个影子讲三件事」排: 是什么(plain) / 在问什么(含在 plain 里) / 现读数(conclusion).
        #   只报最久等待前 3 项 (防刷屏, 与 DEB §279「只给计数 + 最久前 N」的防噪设计同宗),
        #   全文白话在 MD 与「影子验收清单」里; 词典缺项一律回落注册判据原文, 不编白话.
        for index, row in enumerate(adjudication_rows[:3], start=1):
            push_lines.append(f"{'①②③'[index - 1]} {row['id']}（{row['progress']}）")
            push_lines.extend(_shadow_plain_lines(row, _lexicon, width=90))
        if len(adjudication_rows) > 3:
            push_lines.append(
                f"（其余 {len(adjudication_rows) - 3} 项白话版见「影子验收清单」通知, 周六 09:15 有变化才发; "
                f"全量 {len(adjudication_rows)} 项逐条见判决书 MD）"
            )
        else:
            push_lines.append(
                "（全量逐条白话见判决书 MD; 「影子验收清单」周六 09:15 有变化才发）"
            )
        push_lines.append("样本攒够 ≠ 判据通过 —— 上面是读数, 留/停/转正要你裁。")
    # ── 逾期升级催办 (DEB-20260919 §13.4 / §20.2④, 2026-09-24 落地) ──────────
    # 每天最多 1 条 (caller 侧限流), 只点最久的那一项; 不替代上面的待裁清单,
    # 而是置顶一条"该裁了"的硬提醒。escalated=None 时整块不出现 (零噪声)。
    if escalated:
        push_lines.append("")
        push_lines.append(
            f"⏰ 逾期催办: `{escalated['id']}` 已 READY {escalated['days_ready']} 天"
            f"（自 {escalated['ready_since']}）— 超 14 天门槛, 请裁决 (留/停/转正)"
        )
    # 白话注释 (2026-09-22, 用户令「需要推送 添加容易理解的注释」):
    #   推送面必须自解释 — 收货人不在终端, 无法 grep/PRAGMA; 术语一律就地翻译, 数字就地给口径.
    #   与 shadow 验收清单同风格 (背景 30 秒 + 白话行), 两处口径一致: "待裁决" ≠ 判据通过.
    glossary = _push_glossary(headline, adjudication_rows)
    if glossary:
        push_lines.append("——")
        push_lines.append(glossary)
    push_text = "\n".join(push_lines)
    return full_md, push_text


def _push_glossary(headline: dict, ready_rows: list) -> str:
    """推送白话注释: 术语就地翻译 + 口径就地标注 (缺失即省, 绝不为文案编数)."""
    parts = []
    gross = (headline.get("gross_pnl") or {}).get("value")
    fees = (headline.get("fees") or {}).get("value")
    if gross is not None and fees is not None:
        parts.append(
            f"毛 {_money(gross)} / 已记录费 {_money(fees)}（全部已平仓；与可核净额覆盖范围可能不同）"
        )
    parts.append("「已知净」只覆盖可核交易，待核交易不按0或毛额补入")
    parts.append("「EXT独立成交」=授权的延长时段策略，不属于DA指令归属；"
                 "「归属待核」=缺少有效关联，需查证据，不等于违规")
    parts.append("「其他未成交」=扣除入场确认后主动放弃的计划")
    parts.append("「P0 异常」=当日数据自审发现的严重不一致（0=无）")
    return "白话：" + "；".join(parts) + "。"
