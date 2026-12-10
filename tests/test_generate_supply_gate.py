#!/usr/bin/env python3
"""[RFC-196 2026-11-10] 盘前供给闸 + 长步护栏 契约测试。

守的是什么 (每一条都对着 11-09 实盘事故的一个环节, logs/ftseek_us.log-20261110):
  1. 完成标记存在 → 跳过 (既有 #22 语义, 回归保护)
  2. DA 供给已完整落库 → 视作完成 + 写 source='da_supply' 标记 (新: 不再白跑 300-400s)
  3. DA 供给只落了一部分 → **仍跑生成** (保留 8/17 事故的自愈/补行能力, 不许静默缩供给)
  4. 组合闸 (方向偏斜/sector) 开启 → **不许跳过** (该闸只在生成侧执行, 跳过=静默摘风控)
  5. ET 过了启动截止 → 不启动长步 (长步跨开盘 = 阻塞入场)
  6. 当日尝试达上限 → 不再重试 (11-09 崩 18 轮/94min 的放大器)
  7. force=True → 一律放行 (人工应急通道)

纪律: 这些用例不碰生产库/不跑 MarketRegimeGate/不联网 —— 全部依赖经注入回调,
  "重活是否开跑"用第一个被调用的注入回调 (check_bridge_health_and_alert) 抛异常来判定。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.playbook.pipeline_parts import generation_flow as gf
from app.playbook.pipeline_parts import supply_gate as sg

TODAY = "2026-11-09"


class _FakeDB:
    def __init__(self, completed=False, rows=None, fail_regime_save=False):
        self._completed = completed
        self._rows = rows or []
        self.regime_rows = []
        self._fail_regime_save = fail_regime_save

    def is_generate_completed(self, date):
        return self._completed

    def get_instructions_by_date(self, date):
        return self._rows

    def save_regime_log(self, data):
        if self._fail_regime_save:
            raise RuntimeError("regime-save-failed")
        self.regime_rows.append(dict(data))


class _RegimeRecorder:
    """假 MarketRegimeGate: 记录 assess kwargs, 不联网/不读进程缓存/不 sleep。

    F2-② 后跳过分支会调 MarketRegimeGate().assess(publish_cache=False); 本假类
    经 _run 注入到所有用例, 守住"不跑真 MarketRegimeGate/不联网"的既有纪律。
    """

    def __init__(self):
        self.calls = []
        self.fail_assess = False
        self.ctx = SimpleNamespace(
            regime=SimpleNamespace(value="cautious"),
            vix=18.5, spy_price=600.0, spy_ma20=590.0, spy_ma50=580.0,
            score=3, top_n=8, position_multiplier=0.5,
            score_shadow=None, spy_pre_price=0.0, regime_shadow=None,
        )

    def factory(self):
        rec = self

        class _Gate:
            def __init__(self, *a, **k):
                pass

            def assess(self, **kwargs):
                rec.calls.append(kwargs)
                if rec.fail_assess:
                    raise RuntimeError("regime-assess-failed")
                return rec.ctx

        return _Gate


class _Heavy:
    """记录"重活是否真的开跑" — 第一个注入回调即抛, 不进入真实筛选/LLM。"""

    def __init__(self):
        self.started = 0
        self.marked = []

    def bridge_health(self, context):
        self.started += 1
        raise RuntimeError("heavy-path-entered")

    def mark_done(self, date, source="pipeline"):
        self.marked.append((date, source))


@pytest.fixture(autouse=True)
def _reset_module_state():
    gf._GENERATE_ATTEMPTS.clear()
    gf._GENERATE_CAPPED.clear()
    gf._GENERATE_NOTICE_ONCE.clear()
    yield
    gf._GENERATE_ATTEMPTS.clear()
    gf._GENERATE_CAPPED.clear()
    gf._GENERATE_NOTICE_ONCE.clear()


def _run(monkeypatch, *, marker=False, supply_state=None, guardrail=False,
         deadline=920, now_hhmm="09:05", force=False,
         fail_regime_save=False, fail_regime_assess=False,
         regime_timeout=False, bounded_calls=None):
    heavy = _Heavy()
    heavy.db = _FakeDB(completed=marker, fail_regime_save=fail_regime_save)
    heavy.regime = _RegimeRecorder()
    heavy.regime.fail_assess = fail_regime_assess
    monkeypatch.setattr(
        "app.playbook.db.PlaybookDB", lambda *a, **k: heavy.db
    )
    monkeypatch.setattr(
        "app.playbook.market_regime.MarketRegimeGate", heavy.regime.factory()
    )

    def _bounded_regime(_scheduler, timeout_s=None):
        if bounded_calls is not None:
            bounded_calls.append(timeout_s)
        if regime_timeout:
            raise TimeoutError("regime entry timed out")
        return heavy.regime.factory()().assess(publish_cache=False)

    monkeypatch.setattr(
        "app.playbook.entry_data_fetch.fetch_entry_market_regime", _bounded_regime)
    if supply_state is not None:
        monkeypatch.setattr(
            sg, "da_supply_state",
            lambda date: {"state": supply_state, "want": 22, "have": 22,
                          "missing": [] if supply_state == "complete" else ["US.XYZ"]},
        )
    else:  # 未显式给供给态 → 视作 absent (与无 bridge 文件同日语义)
        monkeypatch.setattr(
            sg, "da_supply_state",
            lambda date: {"state": "absent", "want": 0, "have": 0, "missing": []},
        )
    monkeypatch.setattr(sg, "guardrail_blocks_skip", lambda: guardrail)
    monkeypatch.setattr(sg, "latest_generate_start_hhmm", lambda: deadline)

    hh, mm = (int(x) for x in now_hhmm.split(":"))
    now = datetime(2026, 11, 9, hh, mm, tzinfo=timezone.utc)

    class _Scheduler:
        voting_coordinator = object()  # 非 NullVotingAdapter

    result = gf.run_playbook_generate(
        _Scheduler(),
        force=force,
        today_provider=lambda: TODAY,
        playbook_enabled=lambda: True,
        trading_day_today=lambda: True,
        reload_bridge_if_landed=lambda s: None,
        check_bridge_health_and_alert=heavy.bridge_health,
        build_runtime_context=lambda s: (_ for _ in ()).throw(AssertionError("unreached")),
        build_instructions_from_votes=lambda **k: [],
        instruction_to_db_dict=lambda *a, **k: {},
        mark_generate_done=heavy.mark_done,
        logger=logging.getLogger("test.generation_flow"),
        now_et_provider=lambda: now,
    )
    return result, heavy


def test_marker_present_skips(monkeypatch):
    result, heavy = _run(monkeypatch, marker=True)
    assert result is None
    assert heavy.started == 0


def test_da_supply_complete_skips_and_writes_source(monkeypatch):
    result, heavy = _run(monkeypatch, marker=False, supply_state="complete", guardrail=False)
    assert result is None
    assert heavy.started == 0, "供给已完整落库仍跑了全量生成 (RFC-196 未生效)"
    assert heavy.marked == [(TODAY, "da_supply")], "缺 source='da_supply' 标记 (审计留痕)"


# ── F2-② (DEB-20261209 §19.6→§20): 供给门跳过仍写每日 regime 快照 (测量恢复) ──
def test_da_supply_skip_writes_regime_snapshot(monkeypatch):
    result, heavy = _run(monkeypatch, marker=False, supply_state="complete", guardrail=False)
    assert result is None
    assert heavy.started == 0
    assert heavy.marked == [(TODAY, "da_supply")]
    assert len(heavy.db.regime_rows) == 1, "供给门跳过日缺每日 regime 快照 (F2-② 未生效)"
    row = heavy.db.regime_rows[0]
    assert row["date"] == TODAY
    assert row["regime"] == "cautious"
    assert row["score"] == 3
    assert "source=da_supply_skip" in row["notes"], "快照须带来源标记 (与正常生成行区分)"
    assert heavy.regime.calls == [{"publish_cache": False}], (
        "快照必须 publish_cache=False — 不得发布进程级缓存影响 auto_execute/sizing/风控兜底"
    )


def test_regime_snapshot_uses_bounded_entry_timeout_3s(monkeypatch):
    """快照必须走 fetch_entry_market_regime(有界 3s), 不得直调无界 assess。"""
    calls = []
    result, heavy = _run(monkeypatch, supply_state="complete", bounded_calls=calls)
    assert result is None and heavy.started == 0
    assert calls == [3.0], "regime 快照未使用 3s 有界入口"
    assert len(heavy.db.regime_rows) == 1


def test_regime_snapshot_timeout_keeps_skip(monkeypatch):
    """有界入口超时 ⇒ 只告警, 保持 skip, 不落快照/不跑全量生成。"""
    result, heavy = _run(monkeypatch, supply_state="complete",
                         regime_timeout=True, bounded_calls=[])
    assert result is None and heavy.started == 0, "超时后不得落入全量生成长步"
    assert heavy.marked == [(TODAY, "da_supply")]
    assert heavy.db.regime_rows == []


def test_regime_snapshot_assess_failure_keeps_skip(monkeypatch):
    """快照 assess 失败 ⇒ 只告警, 绝不落入外层'按未完成处理继续生成'长步。"""
    result, heavy = _run(monkeypatch, supply_state="complete", fail_regime_assess=True)
    assert result is None
    assert heavy.started == 0, "快照失败不得触发全量生成 (跳过决策不变)"
    assert heavy.marked == [(TODAY, "da_supply")]
    assert heavy.db.regime_rows == []


def test_regime_snapshot_save_failure_keeps_skip(monkeypatch):
    """快照落库失败 ⇒ 同样不改跳过决策 (测量 best-effort, 行为零变更)。"""
    result, heavy = _run(monkeypatch, supply_state="complete", fail_regime_save=True)
    assert result is None
    assert heavy.started == 0
    assert heavy.marked == [(TODAY, "da_supply")]


def test_marker_present_no_regime_snapshot(monkeypatch):
    """完成标记已在 (正常生成日已写 regime) ⇒ 幂等短路, 不重复快照。"""
    result, heavy = _run(monkeypatch, marker=True)
    assert result is None and heavy.started == 0
    assert heavy.db.regime_rows == []
    assert heavy.regime.calls == []


def test_guardrail_blocks_skip_no_regime_snapshot(monkeypatch):
    """组合闸开启 ⇒ 走正常生成 (其 Layer0 自写 regime), 跳过分支快照不执行。"""
    result, heavy = _run(monkeypatch, supply_state="complete", guardrail=True)
    assert heavy.started == 1
    assert heavy.db.regime_rows == []


def test_partial_supply_no_regime_snapshot(monkeypatch):
    result, heavy = _run(monkeypatch, supply_state="partial")
    assert heavy.started == 1
    assert heavy.db.regime_rows == []


def test_da_supply_partial_still_generates(monkeypatch):
    result, heavy = _run(monkeypatch, marker=False, supply_state="partial")
    assert heavy.started == 1, "供给只落了一部分时必须重跑生成补行 (不许静默缩供给)"
    assert heavy.marked == []


def test_guardrail_enabled_blocks_skip(monkeypatch):
    """组合闸开启 ⇒ 不许跳过 (该闸只在生成侧执行)。"""
    result, heavy = _run(monkeypatch, marker=False, supply_state="complete", guardrail=True)
    assert heavy.started == 1
    assert heavy.marked == []


def test_deadline_blocks_late_start(monkeypatch):
    result, heavy = _run(monkeypatch, supply_state="absent", deadline=920, now_hhmm="09:21")
    assert result is None
    assert heavy.started == 0, "过了启动截止仍启动长步 (会跨开盘阻塞入场)"


def test_start_allowed_before_deadline(monkeypatch):
    result, heavy = _run(monkeypatch, supply_state="absent", deadline=920, now_hhmm="09:19")
    assert heavy.started == 1


def test_attempt_cap_stops_crash_loop(monkeypatch):
    """11-09 放大器: 每轮崩→每轮重来。上限后当日不再重试。"""
    starts = 0
    for _ in range(5):
        result, heavy = _run(monkeypatch, supply_state="absent", deadline=2359)
        starts += heavy.started
    assert starts == gf._GENERATE_MAX_ATTEMPTS, (
        f"崩溃循环未被上限拦住: 启动 {starts} 次 (上限 {gf._GENERATE_MAX_ATTEMPTS})"
    )


def test_force_bypasses_all_guards(monkeypatch):
    result, heavy = _run(
        monkeypatch, marker=True, supply_state="complete", guardrail=True,
        deadline=920, now_hhmm="10:30", force=True,
    )
    assert heavy.started == 1, "force=True 是人工应急通道, 不得被任何护栏拦住"


# ── supply_gate 判据本体 ─────────────────────────────────────────────────────
def _rows(symbols):
    return [{"symbol": s, "decision_id": f"DA-20261109-US.{s}-x",
             "row_kind": "instruction"} for s in symbols]


def test_da_supply_state_complete(monkeypatch):
    monkeypatch.setattr(sg, "bridge_candidate_symbols", lambda d: ["US.BA", "US.XOM"])
    monkeypatch.setattr("app.playbook.db.PlaybookDB",
                        lambda *a, **k: _FakeDB(rows=_rows(["BA", "XOM"])))
    st = sg.da_supply_state(TODAY)
    assert (st["state"], st["want"], st["have"]) == ("complete", 2, 2)


def test_da_supply_state_partial_lists_missing(monkeypatch):
    monkeypatch.setattr(sg, "bridge_candidate_symbols", lambda d: ["US.BA", "US.XOM"])
    monkeypatch.setattr("app.playbook.db.PlaybookDB",
                        lambda *a, **k: _FakeDB(rows=_rows(["BA"])))
    st = sg.da_supply_state(TODAY)
    assert st["state"] == "partial" and st["missing"] == ["XOM"]  # 内部比对键去 US. 前缀


def test_placeholder_rows_do_not_count_as_supply(monkeypatch):
    """占位行是"未提名"标记, 不能算已落库 (否则供给缺口被占位掩埋)。"""
    monkeypatch.setattr(sg, "bridge_candidate_symbols", lambda d: ["US.BA"])
    monkeypatch.setattr("app.playbook.db.PlaybookDB", lambda *a, **k: _FakeDB(rows=[
        {"symbol": "US.BA", "decision_id": "", "row_kind": "supply_placeholder"},
    ]))
    assert sg.da_supply_state(TODAY)["state"] == "partial"


def test_absent_when_no_bridge(monkeypatch):
    monkeypatch.setattr(sg, "bridge_candidate_symbols", lambda d: None)
    assert sg.da_supply_state(TODAY)["state"] == "absent"


def test_guardrail_read_failure_keeps_generating(monkeypatch):
    """组合闸开关读失败 → 保守按"开启"处理 (宁可多跑一轮, 不可静默少一层风控)。"""
    def _boom():
        raise RuntimeError("config down")
    monkeypatch.setattr(
        "app.playbook.pipeline_parts.portfolio_guardrails.portfolio_guardrail_enabled", _boom
    )
    assert sg.guardrail_blocks_skip() is True
