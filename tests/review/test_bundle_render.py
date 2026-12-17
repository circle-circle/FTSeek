from app.review.bundle_builder import build
from app.review.bundle_render import render_md

from tests.review.test_bundle_builder import _create_db, _insert_trade


def test_render_contains_result_stage_plan_and_anomaly():
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=125.0, gross=130.0, fees=5.0, mfe=0.0,
    )
    bundle = build(connection, "2026-09-18")

    full_md, push_text = render_md(bundle)

    assert "# FTSeek-US 每日复盘 2026-09-18" in full_md
    assert "| 已知净收益（可核子集） | +$125.00 |" in full_md
    assert "| 盘中 | 1 | 1 | 0 | +$125.00 | +$130.00 |" in full_md
    assert "非 DA 成交总账" in full_md
    assert "证据" in full_md
    assert "2026-09-18" in push_text
    assert "已知净 +$125.00" in push_text


def test_render_explicitly_lists_p0_anomalies():
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T00:30:00", exit_time="2026-09-19T00:30:00",
        session="regular", net=-10.0,
    )
    bundle = build(connection, "2026-09-18")

    full_md, push_text = render_md(bundle)

    assert "P0" in full_md
    assert "exit_date_mismatch" in full_md
    assert "P0 异常 1" in push_text


def test_render_reports_ready_adjudications_without_flooding_push():
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": f"ready-{index}", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "needs_adjudication": True, "ready_since": f"2026-09-1{index}",
         "criteria": "criteria"}
        for index in range(6)
    ] + [
        {"id": "observing", "status": "OBSERVING", "progress": "1/30", "ready": False,
         "criteria": "criteria C"},
    ]

    full_md, push_text = render_md(bundle)

    assert "待裁决" in full_md
    assert "ready-0" in full_md
    assert "ready-5" in full_md
    assert "observing" in full_md
    # 契约 (2026-09-22 用户令「白话主要是对这些影子的解释」): 推送只讲最久等待前 3 项,
    # 每项两行白话; 第 4 项起只报计数, 逐条全量留在 MD/影子验收清单 (防刷屏).
    assert "待裁决 6 项" in push_text
    assert "ready-0" in push_text and "ready-2" in push_text
    assert "ready-3" not in push_text and "ready-5" not in push_text
    assert "其余 3 项" in push_text, "被折叠的条数必须写明 (读者要知道还有多少)"
    assert "样本攒够 ≠ 判据通过" in push_text


def test_push_pending_count_uses_needs_adjudication_not_ready():
    """「待裁决 N 项」计数 = 真待裁面 (needs_adjudication), 不是裸 ready (样本量达标)。

    实锤 2026-10-06: 29 个 READY 里 28 个已出读数登记 (recheck 未到期), 推送却报
    「待裁决 29 项」+ 把已裁项顶上白话前三 ⇒ 用户被催裁不存在的事 (幽灵 P0)。
    """
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "adjudicated-ghost", "status": "READY_TO_EVALUATE", "progress": "2400/600",
         "ready": True, "needs_adjudication": False, "ready_since": "2026-09-19",
         "adjudicated_at": "2026-09-21", "recheck_after": "2026-10-21",
         "criteria": "已裁项的判据原文"},
        {"id": "truly-pending", "status": "READY_TO_EVALUATE", "progress": "4/3",
         "ready": True, "needs_adjudication": True, "ready_since": "2026-09-23",
         "criteria": "待裁项判据"},
    ]

    _full, push_text = render_md(bundle)

    assert "待裁决 1 项" in push_text, "已裁项不得计入待裁决数"
    assert "待裁决 2 项" not in push_text
    assert "truly-pending" in push_text
    assert "adjudicated-ghost" not in push_text, "已裁项不得顶上白话位 (那是催裁不存在的事)"


def test_push_omits_pending_block_when_all_rows_adjudicated():
    """全部 READY 项都已出读数 ⇒ 无待裁块 (零噪声), 不得假装有事。"""
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "ghost-a", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "needs_adjudication": False, "ready_since": "2026-09-01",
         "criteria": "c"},
        {"id": "ghost-b", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "needs_adjudication": False, "ready_since": "2026-09-02",
         "criteria": "c"},
    ]

    _full, push_text = render_md(bundle)

    assert "待裁决" not in push_text
    assert "样本攒够 ≠ 判据通过" not in push_text


# ─────────────────────────────────────────────────────────────────────────────
# 推送白话注释 (2026-09-22 用户令「需要推送 添加容易理解的注释」)
# 推送面必须自解释: 收货人不在终端, 术语就地翻译 + 数字就地给口径.
# ─────────────────────────────────────────────────────────────────────────────


def test_push_carries_glossary_with_caliber_numbers():
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=125.0, gross=130.0, fees=5.0, mfe=0.0,
    )
    bundle = build(connection, "2026-09-18")

    _full, push_text = render_md(bundle)

    assert "白话：" in push_text, "推送必须带白话注释行"
    assert "「已知净」只覆盖可核交易" in push_text
    assert "毛 +$130.00" in push_text and "已记录费 +$5.00" in push_text, (
        "白话行必须就地给出本日毛/费 (口径可见, 不是要读者自己算)")
    assert "（已平仓·按退出日·美元）" in push_text, "抬头须标口径 (窗口/口径/单位)"
    assert "「EXT独立成交」=授权的延长时段策略" in push_text
    assert "「其他未成交」" in push_text and "「P0 异常」" in push_text


def test_glossary_never_invents_numbers_when_headline_lacks_gross_or_fees():
    """缺失即省: headline 没给毛/费时只保留口径文字, 不得编造数字 (禁自造叙事)."""
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    payload = bundle.to_dict()
    payload["headline"].pop("gross_pnl", None)
    payload["headline"].pop("fees", None)
    from app.review.bundle_render import _push_glossary
    text = _push_glossary(payload["headline"], [])
    assert "「已知净」只覆盖可核交易" in text
    assert "$" not in text, "无数据时不得出现金额"
    assert "「待裁决」" not in text, "无 ready 行时不该解释待裁决"


def test_push_explains_each_shadow_in_plain_language(monkeypatch):
    """词典命中时: 逐条给「是什么 + 现在读数」, 且抬头说明这三件事 (用户 2026-09-22 令)."""
    from app.review import bundle_render

    monkeypatch.setattr(bundle_render, "_shadow_lexicon", lambda: {
        "ready-0": {"plain": "白话名A(这是什么/在问什么)", "conclusion": "读数A ⇒ 结论A", "cls": "NEEDS_USER"},
    })
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "ready-0", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "needs_adjudication": True, "ready_since": "2026-09-15",
         "criteria": "注册判据原文"},
    ]

    full_md, push_text = render_md(bundle)

    assert "是什么 / 在问什么 / 现在读数" in push_text, "抬头须说明白话讲哪三件事"
    assert "白话名A(这是什么/在问什么)" in push_text
    assert "读数: 读数A ⇒ 结论A" in push_text
    assert "白话名A(这是什么/在问什么)" in full_md, "MD 侧也要有白话 (全文不截断)"


def test_push_falls_back_to_registered_criteria_and_never_invents_plain_language(monkeypatch):
    """词典缺项: 回落**注册判据原文**并标注未收录 —— 不得为推文编一句白话 (禁自造叙事)."""
    from app.review import bundle_render

    monkeypatch.setattr(bundle_render, "_shadow_lexicon", lambda: {})
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "brand-new-shadow", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "needs_adjudication": True, "ready_since": "2026-09-15",
         "criteria": "注册的判据原文 text"},
    ]

    _full, push_text = render_md(bundle)

    assert "未收录白话名" in push_text, "缺词典必须可见 (否则读者以为那行就是白话解释)"
    assert "注册判据: 注册的判据原文 text" in push_text


def test_glossary_explains_pending_and_points_to_plain_list():
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "ready-0", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "needs_adjudication": True, "ready_since": "2026-09-15",
         "criteria": "c"},
    ]
    _full, push_text = render_md(bundle)
    assert "样本攒够 ≠ 判据通过" in push_text, (
        "必须点破 ready 只代表样本量够 (否则读者以为判据已过)")
    assert "最久 2026-09-15 起" in push_text, "须给出最久等待日期 (urgency)"
    assert "影子验收清单" in push_text, "须指向全量白话清单出处"


# ── 逾期升级催办渲染 (DEB-20260919 §13.4 / §20.2④) ─────────────────────────


def test_push_contains_escalation_line_when_overdue_candidate_provided():
    """escalated 非 None 时推送面出现催办行 (含 id / 天数 / 门槛提示)."""
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "old-shadow", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "ready_since": "2026-09-01", "criteria": "c"},
    ]
    escalated = {"id": "old-shadow", "ready_since": "2026-09-01", "days_ready": 23}

    _full, push_text = render_md(bundle, escalated=escalated)

    assert "⏰ 逾期催办" in push_text
    assert "`old-shadow`" in push_text
    assert "23 天" in push_text
    assert "14 天门槛" in push_text


def test_push_omits_escalation_block_when_no_candidate():
    """escalated=None 时整块不出现 (零噪声; 无逾期项不假装有事)."""
    connection = _create_db()
    _insert_trade(
        connection, symbol="US.A", direction="LONG",
        entry_time="2026-09-18T10:00:00-04:00", exit_time="2026-09-18T11:00:00-04:00",
        session="regular", net=25.0,
    )
    bundle = build(connection, "2026-09-18")
    bundle.pending_adjudications = [
        {"id": "recent-shadow", "status": "READY_TO_EVALUATE", "progress": "30/30",
         "ready": True, "ready_since": "2026-09-20", "criteria": "c"},
    ]

    _full, push_text = render_md(bundle, escalated=None)

    assert "⏰ 逾期催办" not in push_text, "无候选时不得出现催办块"

