"""Full-monitor large-move evidence, peak tracking and SIM-only reachability regressions."""

import json
import sys
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.playbook.test_entry_revalidation import env as entry_env  # noqa: F401
from tests.playbook.test_exit_recovery import recovery  # noqa: F401


CANARY_ENV = "PLAYBOOK_LARGE_MOVE_EXIT_CANARY"
LONG_MOVE = 116.0   # entry 100 -> +16% (>15% 门)
SHORT_MOVE = 84.0   # entry 100 -> -16% (>15% 门)


@pytest.fixture
def flow(recovery, entry_env, monkeypatch):
    env = recovery
    pipeline = env.pipeline
    clock = env.clock
    order = []            # 跨钩子调用序: og_enabled -> rules -> close
    rule_calls = []
    close_calls = []
    rule_outcome = {"reason": ""}

    # ── 真实源码: 报价龄 SSOT (_source_time) 及其依赖链 ──
    env.load("app.utils.timezone", "app/utils/timezone.py")
    env.load("app.utils.symbol_utils", "app/utils/symbol_utils.py")
    env.load("app.playbook.candidate_eligibility",
             "app/playbook/candidate_eligibility.py")
    env.load("app.playbook.overnight_decision",
             "app/playbook/overnight_decision.py")
    env.load("app.playbook.exit_engine", "app/playbook/exit_engine.py")

    # ── RFC-225 钩子观测桩 (enabled=False: 只记录被咨询的顺序, 不触发减仓) ──
    og = ModuleType("app.playbook.overnight_gap_budget")

    def _og_enabled():
        order.append("og_enabled")
        return False

    og.enabled = Mock(side_effect=_og_enabled)
    og.request_trim = Mock(return_value=None)
    monkeypatch.setitem(sys.modules, "app.playbook.overnight_gap_budget", og)

    # ── 退出规则 spy (替换 pipeline 转发器; 峰值推进语义与真实规则一致) ──
    def rules_spy(direction, entry_price, current_price, initial_sl,
                  peak_price, meta, held_minutes, minutes_to_close,
                  minutes_from_open, entry_time_str, earnings_guard=None):
        order.append("rules")
        rule_calls.append({
            "direction": direction, "entry_price": entry_price,
            "current_price": current_price, "initial_sl": initial_sl,
            "peak_price": peak_price, "held_minutes": held_minutes,
            "minutes_to_close": minutes_to_close,
            "entry_time_str": entry_time_str,
        })
        if direction == "LONG":
            peak = max(peak_price, current_price)
        else:
            peak = current_price if not peak_price else min(peak_price, current_price)
        return (rule_outcome["reason"], current_price, peak, False)

    monkeypatch.setattr(pipeline, "_check_playbook_exit_rules", rules_spy)

    # ── 平仓哨兵: 真实 close 调用被接住并记账, 绝不触达券商 ──
    def _fake_close(*args, **kwargs):
        order.append("close")
        close_calls.append({"args": args, "kwargs": kwargs})
        return {"success": False, "error": "test: broker close disabled"}

    close_spy = Mock(side_effect=_fake_close)
    monkeypatch.setattr(env.broker.broker, "close_position", close_spy)

    # 日志捕获 (wiring 在调用时取 pipeline.logger 全局)
    log = Mock()
    monkeypatch.setattr(pipeline, "logger", log)

    # 进程级状态复位 (monitor 函数属性 + pipeline 模块级缓存, 防跨测试串状态)
    for attr in ("_last_n", "_pb_stale_alerted", "_large_move_states",
                 "_og_warned", "_pyr_warned", "_bs_last_bad_rows",
                 "_bs_last_alert_ts"):
        pipeline.monitor_playbook_exits.__dict__.pop(attr, None)
    pipeline._quote_fail_streak.clear()
    pipeline._quote_fail_alerted.clear()
    pipeline._PB_EXIT_PRICE_CACHE.clear()
    pipeline._PB_EXIT_PRICE_CACHE_TS.clear()
    pipeline._PB_EXIT_FETCH_INFLIGHT.clear()
    pipeline._PB_EXIT_FETCH_BOX.clear()
    monkeypatch.delenv(CANARY_ENV, raising=False)

    # ── 可控行情面: 批量报价 + 独立 push orderbook ──
    live_quotes = {}
    live_books = {}

    def set_market(quotes, books):
        live_quotes.clear()
        live_quotes.update(quotes)
        live_books.clear()
        live_books.update(books)

    def make_quote(price, *, source_age_s=0.0, with_source=True):
        quote = {"last": price, "bid": price - 0.25, "ask": price + 0.25,
                 "data_source": "test_batch"}
        if with_source:
            quote["update_time"] = datetime.fromtimestamp(
                clock.now - source_age_s, timezone.utc).isoformat()
        return quote

    def make_book(price, *, age_s=0.0, proxy=False, bid=None, ask=None):
        book = {"BidPrice": price - 0.5 if bid is None else bid,
                "AskPrice": price + 0.5 if ask is None else ask,
                "timestamp": clock.now - age_s}
        if proxy:
            book["book_is_proxy"] = True
        return book

    router = SimpleNamespace(
        get_batch_quotes=lambda symbols: {s: live_quotes[s] for s in symbols
                                          if s in live_quotes},
        get_quote=lambda symbol: live_quotes.get(symbol),
        futu=SimpleNamespace(get_push_orderbook=lambda symbol: live_books.get(symbol)),
    )
    env.scheduler.data_router = router

    def trade(iid=1, symbol="US.LMV", direction="LONG", target_env="sim",
              stop_loss=95.0, peak=None):
        metadata = {"stop_loss": stop_loss, "take_profit": 110.0}
        if peak is not None:
            metadata["peak_price"] = peak
        entry_time = datetime.fromtimestamp(
            clock.now - 3600.0, timezone.utc).isoformat()  # held=60min, 过 5min grace
        return env.add_trade(iid=iid, symbol=symbol, direction=direction,
                             target_env=target_env, entry_time=entry_time,
                             metadata=metadata)

    def run_round():
        assert entry_env.violations == [], "I/O 哨兵违规 (pre-import 沙箱被击穿)"
        result = env.monitor()
        assert entry_env.violations == [], "I/O 哨兵违规 (pre-import 沙箱被击穿)"
        return result

    def row_meta(iid=1):
        row = next(r for r in env.rows() if r["id"] == iid)
        return row, json.loads(row["metadata_json"])

    def raw_meta(iid=1):
        return next(r for r in env.rows() if r["id"] == iid)["metadata_json"]

    def large_move_warnings():
        return [c for c in log.warning.call_args_list
                if c.args and str(c.args[0]).startswith("[playbook large-move]")]

    def canary(value):
        if value is None:
            monkeypatch.delenv(CANARY_ENV, raising=False)
        else:
            monkeypatch.setenv(CANARY_ENV, value)

    def advance(seconds):
        clock.now += seconds

    yield SimpleNamespace(
        env=env, pipeline=pipeline, clock=clock, order=order,
        rule_calls=rule_calls, close_calls=close_calls,
        rule_outcome=rule_outcome, log=log, trade=trade,
        run_round=run_round, row_meta=row_meta, raw_meta=raw_meta,
        set_market=set_market, make_quote=make_quote, make_book=make_book,
        large_move_warnings=large_move_warnings, canary=canary, advance=advance,
        violations=entry_env.violations, alerts=env.alerts)


class TestGateDefaultMode:
    """默认 (canary 关): >15% 且证据充分也照旧跳过, 只留结构化 warning。"""

    @pytest.mark.parametrize("env_value", [None, "0"], ids=["unset", "explicit-0"])
    def test_valid_match_still_skipped_and_metadata_unchanged(self, flow, env_value):
        f = flow
        f.canary(env_value)
        owner = f.trade(stop_loss=95.0)
        sym = owner["symbol"]
        f.set_market({sym: f.make_quote(LONG_MOVE)}, {sym: f.make_book(LONG_MOVE)})
        raw_before = f.raw_meta()
        assert f.run_round() == 0
        # 规则链/RFC-225/平仓全部未触达; metadata 原样 (峰值/MFE 不被污染)
        assert f.rule_calls == []
        assert f.close_calls == []
        assert f.order == []
        row, _ = f.row_meta()
        assert row["exit_time"] is None
        assert f.raw_meta() == raw_before
        # 但结构化 warning 可见: evidence=MATCH, proceed=False
        warns = f.large_move_warnings()
        assert len(warns) == 1
        assert warns[0].args[2] == sym
        assert warns[0].args[3] == LONG_MOVE
        assert '"status": "MATCH"' in warns[0].args[5]
        assert warns[0].args[6] is False

    def test_structured_warning_deduped_per_state(self, flow):
        f = flow
        sym = f.trade(stop_loss=95.0)["symbol"]
        match_market = ({sym: f.make_quote(LONG_MOVE)}, {sym: f.make_book(LONG_MOVE)})
        f.set_market(*match_market)
        assert f.run_round() == 0
        f.advance(20)
        f.set_market(*match_market)   # 同状态第二轮 -> 去重, 不重复告警
        assert f.run_round() == 0
        assert len(f.large_move_warnings()) == 1
        f.advance(20)
        f.set_market({sym: f.make_quote(LONG_MOVE)},
                     {sym: f.make_book(LONG_MOVE, proxy=True)})  # 状态翻转 -> 新告警
        assert f.run_round() == 0
        warns = f.large_move_warnings()
        assert len(warns) == 2
        assert '"status": "BOOK_MISMATCH"' in warns[1].args[5]
        assert warns[1].args[6] is False

    def test_normal_ten_percent_move_keeps_default_rules_path(self, flow):
        f = flow
        sym = f.trade(stop_loss=95.0)["symbol"]
        f.set_market({sym: f.make_quote(110.0)}, {sym: f.make_book(110.0)})
        assert f.run_round() == 0
        assert f.order == ["og_enabled", "rules"]   # 10% <= 15%: 门不触发, 默认链照旧
        assert len(f.rule_calls) == 1
        assert f.rule_calls[0]["current_price"] == 110.0
        assert f.large_move_warnings() == []
        _, meta = f.row_meta()
        assert meta["peak_price"] == 110.0
        assert meta["mfe_pct"] == pytest.approx(10.0)


class TestCanaryProceed:
    """canary=1 且 MATCH: 恢复既有规则链/RFC-225/峰值采集 (SIM only)。"""

    @pytest.mark.parametrize("direction,stop_loss,price,peak_after", [
        ("LONG", 95.0, LONG_MOVE, 116.0),
        ("LONG", 0.0, LONG_MOVE, 116.0),
        ("SHORT", 104.0, SHORT_MOVE, 84.0),
        ("SHORT", 0.0, SHORT_MOVE, 84.0),
    ], ids=["long-with-sl", "long-no-sl", "short-with-sl", "short-no-sl"])
    def test_match_proceeds_to_rules_and_records_peak_mfe(
            self, flow, direction, stop_loss, price, peak_after):
        f = flow
        f.canary("1")
        sym = f.trade(direction=direction, stop_loss=stop_loss)["symbol"]
        f.set_market({sym: f.make_quote(price)}, {sym: f.make_book(price)})
        assert f.run_round() == 0
        # 过门后顺序: RFC-225 咨询 -> 退出规则 (spy 返回 no exit -> 不平仓)
        assert f.order == ["og_enabled", "rules"]
        assert f.close_calls == []
        assert len(f.rule_calls) == 1
        call = f.rule_calls[0]
        assert call["direction"] == direction
        assert call["entry_price"] == 100.0
        assert call["current_price"] == price
        assert call["initial_sl"] == stop_loss
        assert call["held_minutes"] == pytest.approx(60.0)
        # 峰值/MFE 恢复采集: peak=116(84), mfe=16
        row, meta = f.row_meta()
        assert row["exit_time"] is None
        assert meta["peak_price"] == peak_after
        assert meta["mfe_pct"] == pytest.approx(16.0)
        # 放行轮同样留一条 proceed=True 的结构化 warning (可观测)
        warns = f.large_move_warnings()
        assert len(warns) == 1 and warns[0].args[6] is True

    def test_large_move_peak_carries_into_next_rules_call(self, flow):
        """116 放行轮写入峰值后, 回落到 108 (8%) 的常规轮规则收到 116, 不是 110。"""
        f = flow
        f.canary("1")
        sym = f.trade(stop_loss=95.0, peak=110.0)["symbol"]
        f.set_market({sym: f.make_quote(LONG_MOVE)}, {sym: f.make_book(LONG_MOVE)})
        assert f.run_round() == 0
        assert f.rule_calls[0]["peak_price"] == 110.0
        f.advance(20)
        f.set_market({sym: f.make_quote(108.0)}, {sym: f.make_book(108.0)})
        assert f.run_round() == 0
        assert len(f.rule_calls) == 2
        assert f.rule_calls[1]["peak_price"] == 116.0
        assert f.rule_calls[1]["current_price"] == 108.0
        _, meta = f.row_meta()
        assert meta["peak_price"] == 116.0
        assert meta["mfe_pct"] == pytest.approx(16.0)   # 回撤不降级 MFE

    def test_rule_trigger_reaches_existing_broker_close_path(self, flow):
        """规则返回 trigger 时沿既有 close 调用被哨兵 broker 接住 (可达性端到端)。"""
        f = flow
        f.canary("1")
        f.rule_outcome["reason"] = "TIME_EXIT"
        owner = f.trade(stop_loss=95.0)
        sym = owner["symbol"]
        f.set_market({sym: f.make_quote(LONG_MOVE)}, {sym: f.make_book(LONG_MOVE)})
        assert f.run_round() == 0   # close 被 spy 拒 (success=False) -> 不计 exited
        assert f.order == ["og_enabled", "rules", "close"]
        assert len(f.close_calls) == 1
        args = f.close_calls[0]["args"]
        kwargs = f.close_calls[0]["kwargs"]
        assert args[0] == sym
        assert args[2] == "LONG"
        assert kwargs["target_env"] == "sim"
        assert kwargs["exit_decision"]["reason"] == "TIME_EXIT"
        f.alerts.assert_called_once()   # EXIT_PENDING 告警 (Mock, 无外发)


class TestGateBoundaries:
    """证据不达标/非 SIM/非有限价: 即便 canary=1 也拒绝, 且不污染峰值。"""

    @pytest.mark.parametrize("case,status,quote_kwargs,book_kwargs", [
        ("stale-quote-source", "STALE_QUOTE", {"source_age_s": 60.0}, {}),
        ("missing-exchange-source", "UNKNOWN", {"with_source": False}, {}),
        ("stale-book", "STALE_BOOK", {}, {"age_s": 60.0}),
        ("future-book", "STALE_BOOK", {}, {"age_s": -60.0}),
        ("mismatched-book", "BOOK_MISMATCH", {}, {"bid": 110.0, "ask": 111.0}),
        ("proxy-book", "BOOK_MISMATCH", {}, {"proxy": True}),
        ("missing-book", "UNKNOWN", {}, None),
    ])
    def test_rejected_evidence_blocks_canary_and_keeps_peak_clean(
            self, flow, case, status, quote_kwargs, book_kwargs):
        f = flow
        f.canary("1")
        sym = f.trade(stop_loss=95.0, peak=110.0)["symbol"]
        quote = f.make_quote(LONG_MOVE, **quote_kwargs)
        books = {} if book_kwargs is None else {sym: f.make_book(LONG_MOVE, **book_kwargs)}
        f.set_market({sym: quote}, books)
        raw_before = f.raw_meta()
        assert f.run_round() == 0
        assert f.rule_calls == []
        assert f.close_calls == []
        assert f.order == []
        assert f.raw_meta() == raw_before   # 峰值仍 110, 无 mfe=16 写入
        warns = f.large_move_warnings()
        assert len(warns) == 1
        assert f'"status": "{status}"' in warns[0].args[5]
        assert warns[0].args[6] is False

    def test_live_arm_never_proceeds_even_with_canary_flag(self, flow):
        f = flow
        f.canary("1")
        sym = f.trade(target_env="real", stop_loss=95.0)["symbol"]
        f.set_market({sym: f.make_quote(LONG_MOVE)}, {sym: f.make_book(LONG_MOVE)})
        raw_before = f.raw_meta()
        assert f.run_round() == 0
        assert f.rule_calls == []
        assert f.close_calls == []
        assert f.order == []
        assert f.raw_meta() == raw_before
        warns = f.large_move_warnings()
        assert len(warns) == 1
        assert '"status": "MATCH"' in warns[0].args[5]
        assert warns[0].args[6] is False

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")],
                             ids=["nan", "inf", "neg-inf"])
    def test_nonfinite_price_calls_no_rules(self, flow, bad):
        f = flow
        sym = f.trade(stop_loss=95.0)["symbol"]
        f.set_market({sym: {"last": bad}}, {sym: f.make_book(LONG_MOVE)})
        assert f.run_round() == 0
        assert f.rule_calls == []
        assert f.close_calls == []
        assert f.large_move_warnings() == []   # 有限价检查先拒, 不产生大幅波动证据


class TestPriorityOrder:
    """真实硬 SL 兜底先于大幅波动门; 门又先于 RFC-225 (钩子序不变)。"""

    @pytest.mark.parametrize("direction,stop_loss,price", [
        ("LONG", 95.0, 84.0),     # -16% 且击穿 SL 95
        ("SHORT", 104.0, 120.0),  # +20% 且击穿 SL 104
    ], ids=["long-gap-through-sl", "short-gap-through-sl"])
    def test_hard_sl_fallback_precedes_large_move_gate(
            self, flow, direction, stop_loss, price):
        f = flow
        f.canary("1")   # 即便 canary 开着, SL 硬兜底也先行
        owner = f.trade(direction=direction, stop_loss=stop_loss)
        sym = owner["symbol"]
        f.set_market({sym: f.make_quote(price)}, {sym: f.make_book(price)})
        assert f.run_round() == 0
        # 只有 SL 兜底的 close; 大幅波动门/RFC-225/规则链均未触达
        assert f.order == ["close"]
        assert f.rule_calls == []
        assert f.large_move_warnings() == []
        assert len(f.close_calls) == 1
        args = f.close_calls[0]["args"]
        kwargs = f.close_calls[0]["kwargs"]
        assert args[0] == sym
        assert args[2] == direction
        assert kwargs["target_env"] == "sim"
        decision = kwargs["exit_decision"]
        assert decision["reason"]
        assert "sl_fallback_attribution" in decision
        f.alerts.assert_called_once()   # spy 拒单 -> SL_EXIT_PENDING 告警 (Mock)
