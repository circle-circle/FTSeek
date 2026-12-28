"""DEB-20261217 EXT 盘前硬化的回归钉 (2026-12-17 用户裁「执行落地优化」)。

两个病灶 (隔离复现 /tmp/repro_deb20261217_ext.py, 四项全 True):
  §2.1 在仓帽绕过 — collect() 只在循环前查一次 _open_exposure_gate; 严格臂同轮
       多候选成交后在仓数可突破 MAX_OPEN (起始 4 + 同轮提交 2 → 6 > 帽 5)。
       修复: 共享提交边界 _execute_account_locked 按单复核 (两臂都覆盖),
       读库失败 fail-closed; 严格臂触顶即 break (与研究臂同语义, 省券商查询额度)。
  §2.2 终算股数不回闸 — 初算股数按决策价, 限价取整后股数会变 (100.20 → 49 股
       过 2 倍深度闸, 限价 100.00 重算 50 股 > 深度 98×2 仍被提交)。
       修复: 三处 (研究臂 live / 严格 dry / 严格 live) 以最终股数对同一报价复核
       _pretrade_gate; decision_price 仍用原决策价 ⇒ 点差/漂移判据逐字不变,
       只收紧不放宽; 复核后的 gate 覆盖初判 gate (费用估计反映最终股数)。

打桩纪律: 券商口一律 FakeTradeContext (conftest `_block_live_broker_orders` 兜底);
生产 .env.us 的开关/阈值在 fixture 显式钉死, 断言不随操作者 env 漂移。
红→绿凭据: 本文件在 HEAD 52b06a498 (修复前) 的 worktree 上跑过, 除标注
[green-on-HEAD] 的对照用例外全部红 (见 DEB-20261217 实施轮记录)。
"""
import contextlib
import json
import sqlite3
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import scripts.extended_hours_entry_executor as executor


# ── 最小桩件 (先例: tests/test_ext_entry_research_arm.py) ─────────────────────


class FakeMode:
    is_simulate = True
    is_live = False

    def account_id(self):
        return 1

    def futu_trd_env(self):
        return "SIMULATE"


class DummyQuoteContext:
    def __init__(self, *args, **kwargs):
        pass

    def close(self):
        pass


class FakeSeries:
    def __init__(self, value):
        self.values = (value,)


class FakeOrderResponse:
    def __init__(self, order_id):
        self._order_id = FakeSeries(order_id)

    def __getitem__(self, key):
        if key != "order_id":
            raise KeyError(key)
        return self._order_id


class FakeTradeContext:
    def __init__(self, place_order_id="920001"):
        self.place_order_id = place_order_id
        self.placed = []

    def order_list_query(self, **kwargs):
        class _Empty:
            empty = True

            def iterrows(self):
                return iter(())

        return 0, _Empty()

    def place_order(self, **kwargs):
        self.placed.append(kwargs)
        return 0, FakeOrderResponse(self.place_order_id)

    def modify_order(self, *args, **kwargs):
        return 0, "ok"

    def close(self):
        pass


def _create_db(path):
    """完整双表 schema (逐字复制 tests/test_extended_hours_order_execution.py)."""
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE open_positions (
            symbol TEXT PRIMARY KEY, position_id TEXT, direction TEXT, size REAL,
            avg_entry_price REAL, entry_time TEXT, strategy_id TEXT, source TEXT,
            owner_strategy TEXT, owner TEXT, mode TEXT, account_type TEXT,
            trader_type TEXT, is_filled INTEGER, version INTEGER, updated_at TEXT,
            metadata_json TEXT, sync_status TEXT, initial_sl REAL, current_sl REAL,
            stop_loss_price REAL
        );
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT, symbol TEXT,
            direction TEXT, entry_time TEXT, exit_time TEXT, entry_price REAL,
            exit_price REAL, quantity REAL, realized_pnl REAL, pnl_pct REAL,
            exit_reason TEXT, holding_hours REAL, source_type TEXT,
            trade_mode TEXT, mode TEXT, owner_strategy TEXT, strategy_id TEXT,
            futu_order_id TEXT, close_futu_order_id TEXT, metadata_json TEXT,
            mfe_pct REAL, mae_pct REAL, max_drawdown REAL, created_at TEXT,
            config_version TEXT, entry_session TEXT, decision_id TEXT
        );
        """
    )
    connection.commit()
    connection.close()


def _quote(bid, ask, bid_volume, ask_volume, spread_pct, market_cap=10e9):
    return {"bid": bid, "ask": ask, "bid_volume": bid_volume,
            "ask_volume": ask_volume, "market_cap": market_cap,
            "spread_pct": spread_pct}


def _read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.fixture(autouse=True)
def hardening_env(tmp_path, monkeypatch):
    # 时钟钉: 2026-12-17 08:50 EST (盘前窗口内, 小时 8 ⇒ 分档量闸不命中)。
    fake_now = datetime(2026, 12, 17, 8, 50, tzinfo=ZoneInfo("America/New_York"))
    monkeypatch.setattr(executor, "_now_et", lambda: fake_now)

    db_path = tmp_path / "entry.db"
    _create_db(db_path)
    monkeypatch.setattr(executor, "DB", db_path)
    monkeypatch.setattr(executor, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(executor, "LOCK", tmp_path / "state.lock")
    monkeypatch.setattr(executor, "AUDIT", tmp_path / "audit.jsonl")
    monkeypatch.setattr(executor, "PRICE_GATE_REJECTS", tmp_path / "price-rejects.jsonl")
    monkeypatch.setattr(executor, "PRETRADE_GATE_REJECTS", tmp_path / "pretrade-rejects.jsonl")
    monkeypatch.setattr(executor, "EARNINGS_GATE_REJECTS", tmp_path / "earnings-rejects.jsonl")
    monkeypatch.setattr(executor, "EARNINGS_NEAR_MISSES", tmp_path / "near-misses.jsonl")
    monkeypatch.setattr(executor, "_PUSH_DEDUP", tmp_path / "dedup.json")
    monkeypatch.setattr(executor, "RESEARCH_FUNNEL", tmp_path / "research-funnel.jsonl")
    monkeypatch.setattr(executor, "EXEC_PRICE_SHADOW", tmp_path / "exec-price-shadow.jsonl")

    # 生产 .env.us 开关/阈值显式钉死 (import 期读 env ⇒ 必须 setattr 模块常量)。
    monkeypatch.setattr(executor, "ENTRY_CHG_BAND", "")
    monkeypatch.setattr(executor, "SHORT_ALLOW", False)
    monkeypatch.setattr(executor, "RESEARCH_ARM_ON", False)
    monkeypatch.setattr(executor, "RESEARCH_SOURCES_ON", False)
    monkeypatch.setattr(executor, "EXEC_PRICE_SHADOW_ON", False)
    monkeypatch.setattr(executor, "EARNINGS_NEAR_MISS_ON", False)
    monkeypatch.setattr(executor, "ALLOW_SIM_ENTRY", True)
    monkeypatch.setattr(executor, "PREMARKET_RESERVE_CONDITIONAL", False)
    monkeypatch.setattr(executor, "MAX_PER_DAY", 10)
    monkeypatch.setattr(executor, "PREMARKET_MAX_PER_DAY", 9)
    monkeypatch.setattr(executor, "MAX_OPEN", 5)
    monkeypatch.setattr(executor, "MAX_OPEN_NOTIONAL_USD", 25000.0)
    monkeypatch.setattr(executor, "POSITION_USD", 5000.0)
    monkeypatch.setattr(executor, "POSITION_B_USD", 2500.0)
    monkeypatch.setattr(executor, "MIN_VOLUME", 200000)
    monkeypatch.setattr(executor, "MIN_VOLUME_BUCKETS_RAW", "")
    monkeypatch.setattr(executor, "MIN_VOLUME_BUCKETS_SHADOW_RAW", "")
    monkeypatch.setattr(executor, "ENTRY_CHANGE_PCT", 2.0)
    monkeypatch.setattr(executor, "MIN_PRICE", 5.0)
    monkeypatch.setattr(executor, "MIN_EXT_TURNOVER_USD", 10e6)
    monkeypatch.setattr(executor, "A_GRADE_TURNOVER_USD", 20e6)
    monkeypatch.setattr(executor, "MIN_MARKET_CAP_USD", 1e9)
    monkeypatch.setattr(executor, "MAX_SPREAD_PCT_A", 0.5)
    monkeypatch.setattr(executor, "MIN_ASK_DEPTH_RATIO_A", 2.0)
    monkeypatch.setattr(executor, "MAX_SPREAD_PCT", 1.0)
    monkeypatch.setattr(executor, "MIN_ASK_DEPTH_RATIO", 1.0)
    monkeypatch.setattr(executor, "MAX_PRICE_DRIFT_PCT", 0.5)
    monkeypatch.setattr(executor, "MAX_ROUND_TRIP_FEE_PCT", 1.0)
    monkeypatch.setenv("EXT_ENTRY_RISK_SHADOW", "false")

    # 外部边界桩 (券商/行情/日历/网络一律不打真口)。
    trade = FakeTradeContext()
    monkeypatch.setattr(executor, "_mode", lambda: FakeMode())
    monkeypatch.setattr(executor, "_open_trade_context", lambda: trade)
    monkeypatch.setattr(executor, "_reconcile_broker_entry_orders", lambda *a, **k: ([], []))
    monkeypatch.setattr(executor, "_probe_env_only", lambda: False)
    monkeypatch.setattr(executor, "_is_trading_day", lambda: True)
    monkeypatch.setattr(executor, "_in_session_window", lambda session: True)
    monkeypatch.setattr(executor, "_entry_window_reason", lambda session, grade: None)
    monkeypatch.setattr(executor, "_entry_structure_gate",
                        lambda qctx, symbol, session, price: ({"vwap": 1.0}, None, {"vwap": 1.0}))
    monkeypatch.setattr(executor, "_prior_move_context", lambda *a, **k: {})
    monkeypatch.setattr(executor, "_push", lambda *a, **k: None)
    monkeypatch.setattr(executor, "_push_filled", lambda *a, **k: None)
    monkeypatch.setattr(executor, "_earnings_surprise", lambda symbol, session: (
        {"surprise_pct": 10.0, "period": "2026-12-17", "period_age_days": 0,
         "report_date": "2026-12-17", "report_phase": "pre-market"}, None))
    monkeypatch.setattr("futu.OpenQuoteContext", DummyQuoteContext)
    monkeypatch.setattr(executor, "wait_order_fill", lambda *a, **k: {
        "filled": True, "filled_qty": 50, "avg_fill_price": 100.0,
        "status": "FILLED_ALL", "remaining_qty": 0, "cancel_ok": True, "error": "",
    })

    movers = []
    quote_map = {}
    monkeypatch.setattr(executor, "_scan_candidates", lambda session, qctx: list(movers))
    monkeypatch.setattr(executor, "_liquidity_quote", lambda qctx, symbol: quote_map.get(symbol))

    # 费用模型: 调用期 `from app.execution.fee_model import estimate_round_trip` ⇒ 钉模块属性。
    monkeypatch.setattr("app.execution.fee_model.estimate_round_trip",
                        lambda qty, entry_px, exit_px, side, trade_date: {"total": 0.01 * float(qty)})
    # SIM 预算: 放行且不改股数 (预算自身行为见 tests/risk/test_sim_entry_budget_wiring.py)。
    import app.risk.sim_entry_budget as budget

    @contextlib.contextmanager
    def _guard(target_env="sim"):
        yield None

    monkeypatch.setattr(budget, "sim_entry_account_guard", _guard)
    monkeypatch.setattr(budget, "sim_entry_preflight",
                        lambda owner, **kwargs: {"allowed": True, "quantity": kwargs["quantity"]})
    monkeypatch.setattr(budget, "begin_sim_submission", lambda *a, **k: None)
    monkeypatch.setattr(budget, "observe_sim_submission", lambda *a, **k: None)
    monkeypatch.setattr(budget, "reject_sim_submission", lambda *a, **k: None)
    monkeypatch.setattr(budget, "finish_sim_submission", lambda *a, **k: True)
    monkeypatch.setattr("app.playbook.admission.evaluate",
                        lambda payload: {"verdict": "PASS", "reasons": [], "metrics": {}})

    return SimpleNamespace(tmp_path=tmp_path, db_path=db_path, trade=trade,
                           movers=movers, quote_map=quote_map)


# ── §2.1 共享提交边界按单复核在仓/金额帽 ─────────────────────────────────────


@pytest.mark.parametrize("gate_mode", ["strict", "research_momentum"])
def test_execute_rechecks_open_cap_per_order(hardening_env, monkeypatch, gate_mode):
    """提交边界触帽 ⇒ 拒单 + 审计落 skip; 两臂 gate_mode 都留痕。HEAD 无此复核 ⇒ 红。"""
    monkeypatch.setattr(executor, "_open_exposure_gate", lambda: {
        "skip": "ext_open_position_limit", "open_positions": 5, "limit": 5,
    })
    rec = executor._execute(
        "US.AAA", 50, 100.0, "premarket", 2.0, 300000.0,
        {"surprise_pct": 10.0}, dry=False, gate_mode=gate_mode,
    )
    assert rec["ok"] is False
    assert rec["skip"] == "ext_open_position_limit"
    assert rec["open_positions"] == 5 and rec["limit"] == 5
    assert rec["gate_mode"] == gate_mode
    assert hardening_env.trade.placed == []
    audit = _read_jsonl(executor.AUDIT)
    assert audit[-1]["skip"] == "ext_open_position_limit"
    assert audit[-1]["gate_mode"] == gate_mode


def test_execute_fail_closed_when_exposure_read_raises(hardening_env, monkeypatch):
    """复核读库失败 ⇒ fail-closed 跳过 (宁漏不开), error 截断 200。HEAD 无复核 ⇒ 红。"""
    def _boom():
        raise RuntimeError("locked-" * 40)

    monkeypatch.setattr(executor, "_open_exposure_gate", _boom)
    rec = executor._execute(
        "US.AAA", 50, 100.0, "premarket", 2.0, 300000.0,
        {"surprise_pct": 10.0}, dry=False,
    )
    assert rec["ok"] is False
    assert rec["skip"] == "ext_open_exposure_read_failed"
    assert len(rec["error"]) == 200
    assert hardening_env.trade.placed == []
    assert _read_jsonl(executor.AUDIT)[-1]["skip"] == "ext_open_exposure_read_failed"


def test_strict_loop_stops_at_open_cap_within_one_round(hardening_env):
    """集成 (真 _execute/真闸/真写库): 起始 4 仓 + 3 候选 ⇒ 只成交 1, 第 2 单触帽,
    第 3 候选因 break 不再尝试。HEAD: 3 单全下 ⇒ 7 仓 > 帽 5 ⇒ 红。"""
    connection = sqlite3.connect(hardening_env.db_path)
    for i in range(1, 5):
        connection.execute(
            "INSERT INTO open_positions (symbol, position_id, direction, size, "
            "avg_entry_price, owner_strategy, strategy_id, is_filled) "
            "VALUES (?, ?, 'LONG', 50, 100.0, 'extended_hours_entry', "
            "'extended_hours_entry', 1)",
            (f"US.SEED{i}", f"EXT-seed{i}"),
        )
    connection.commit()
    connection.close()
    for symbol in ("US.AAA", "US.BBB", "US.CCC"):
        hardening_env.movers.append({"symbol": symbol, "px": 100.0, "chg": 2.0, "vol": 300000})
        hardening_env.quote_map[symbol] = _quote(99.98, 100.0, 100000, 100000, 0.02)

    results = executor.collect("premarket", dry=False)

    assert len(hardening_env.trade.placed) == 1
    assert hardening_env.trade.placed[0]["code"] == "US.AAA"
    assert len(results) == 2
    assert results[0]["ok"] is True and results[0]["symbol"] == "US.AAA"
    assert results[1]["ok"] is False and results[1]["symbol"] == "US.BBB"
    assert results[1]["skip"] == "ext_open_position_limit"
    connection = sqlite3.connect(hardening_env.db_path)
    count = connection.execute("SELECT COUNT(*) FROM open_positions").fetchone()[0]
    connection.close()
    assert count == 5  # 4 种子 + AAA; BBB 被帽拦, CCC 未尝试
    state = json.loads(executor.STATE.read_text())
    assert "2026-12-17:US.CCC" not in state["attempts"]
    assert state["attempts"]["2026-12-17:US.BBB"]["status"] == "failed"


# ── §2.2 终算股数复核 (研究臂 live / 严格 dry / 严格 live 三处同构) ────────────


def test_research_live_final_qty_recheck_depth(hardening_env):
    """隔离反例: 100.20 → 49 股过 2 倍深度闸 (98≥98), 限价 100.00 重算 50 股
    (98<100) ⇒ 研究臂必须拒。HEAD 返回成交元组 ⇒ 红。"""
    hardening_env.quote_map["US.AAA"] = _quote(99.98, 100.0, 100000, 98, 0.02)
    item = {"symbol": "US.AAA", "px": 100.20, "chg": 2.5, "vol": 300000, "_source": "near_miss"}
    counts, rejects = {}, []
    out = executor._research_downstream_gates_live(item, "premarket", "2026-12-17", None, counts, rejects)
    assert out is None
    assert counts["research_liquidity"] == 1
    assert rejects[-1]["reason"] == "insufficient_ask_depth"
    assert rejects[-1]["qty"] == 50
    assert rejects[-1]["stage"] == "final_qty_recheck"
    assert rejects[-1]["gate_mode"] == "research_momentum"
    assert rejects[-1]["source"] == "near_miss"


def test_research_live_gate_fee_reflects_final_qty(hardening_env):
    """深盘口放行时, 返回 gate 的费用估计必须按最终股数 (50) 而非初算 (49)。
    HEAD: gate 费用 0.49 ⇒ 红。"""
    hardening_env.quote_map["US.AAA"] = _quote(99.98, 100.0, 100000, 1000, 0.02)
    item = {"symbol": "US.AAA", "px": 100.20, "chg": 2.5, "vol": 300000, "_source": "near_miss"}
    out = executor._research_downstream_gates_live(item, "premarket", "2026-12-17", None, {}, [])
    assert out is not None
    qty, order_price, position_usd, grade, structure, gate = out
    assert (qty, order_price, position_usd, grade) == (50, 100.0, 5000.0, "A")
    assert gate["round_trip_fee_est"] == pytest.approx(0.50)
    assert gate["round_trip_fee_pct"] == pytest.approx(0.01)


def _capture_execute(monkeypatch):
    calls = []

    def _fake(symbol, qty, price, session, chg, vol, earn, dry, **kwargs):
        calls.append({"symbol": symbol, "qty": qty, "price": price, **kwargs})
        return {"ok": True, "symbol": symbol, "buy_order_id": "920001",
                "filled_qty": qty, "avg_fill_price": price}

    monkeypatch.setattr(executor, "_execute", _fake)
    return calls


def test_strict_live_final_qty_recheck_blocks_submission(hardening_env, monkeypatch):
    """严格臂真单通道: 终算 50 股深度不足 ⇒ 不提交、不占 attempt、台账带 stage。
    HEAD: 直接 _execute(50 股) ⇒ 红。"""
    calls = _capture_execute(monkeypatch)
    hardening_env.movers.append({"symbol": "US.AAA", "px": 100.20, "chg": 2.5, "vol": 300000})
    hardening_env.quote_map["US.AAA"] = _quote(99.98, 100.0, 100000, 98, 0.02)

    results = executor.collect("premarket", dry=False)

    assert calls == []
    assert results == [{"skip": "no_signal_passed_all_gates"}]
    state = json.loads(executor.STATE.read_text())
    assert state["attempts"] == {}
    ledger = _read_jsonl(executor.PRETRADE_GATE_REJECTS)
    assert len(ledger) == 1 and ledger[0]["session"] == "premarket" and ledger[0]["n"] == 1
    row = ledger[0]["rejects"][0]
    assert row["reason"] == "insufficient_ask_depth"
    assert row["qty"] == 50 and row["stage"] == "final_qty_recheck"


def test_strict_dry_final_qty_recheck_blocks(hardening_env):
    """严格臂 dry 观测通道与 live 同构 (dry/live 对称义务)。HEAD: dry 列单 ⇒ 红。"""
    hardening_env.movers.append({"symbol": "US.AAA", "px": 100.20, "chg": 2.5, "vol": 300000})
    hardening_env.quote_map["US.AAA"] = _quote(99.98, 100.0, 100000, 98, 0.02)

    results = executor.collect("premarket", dry=True)

    assert results == [{"skip": "no_signal_passed_all_gates"}]
    row = _read_jsonl(executor.PRETRADE_GATE_REJECTS)[0]["rejects"][0]
    assert row["reason"] == "insufficient_ask_depth"
    assert row["qty"] == 50 and row["stage"] == "final_qty_recheck"


def test_strict_live_short_final_qty_recheck_bid_depth(hardening_env, monkeypatch):
    """空侧对称: SHORT 用 bid/bid_volume, 终算 50 股 ⇒ insufficient_bid_depth。
    HEAD: 直接 _execute(SHORT) ⇒ 红。"""
    monkeypatch.setattr(executor, "SHORT_ALLOW", True)
    monkeypatch.setattr(executor, "_earnings_calendar_event",
                        lambda symbol, session: ({"event": True}, None))
    calls = _capture_execute(monkeypatch)
    hardening_env.movers.append({"symbol": "US.AAA", "px": 100.20, "chg": 3.5, "vol": 300000})
    hardening_env.quote_map["US.AAA"] = _quote(100.0, 100.2, 98, 100000, 0.1998)

    results = executor.collect("premarket", dry=False)

    assert calls == []
    assert results == [{"skip": "no_signal_passed_all_gates"}]
    row = _read_jsonl(executor.PRETRADE_GATE_REJECTS)[0]["rejects"][0]
    assert row["reason"] == "insufficient_bid_depth"
    assert row["qty"] == 50 and row["stage"] == "final_qty_recheck"


def test_strict_dry_final_qty_recheck_fee(hardening_env, monkeypatch):
    """费用闸也要按终算股数: 初算 50 股 fee_pct 0.1200 过 0.121 帽,
    限价 100.01 重算 49 股 ⇒ 0.1224 超帽必须拒。HEAD: 放行 ⇒ 红。"""
    monkeypatch.setattr(executor, "MAX_ROUND_TRIP_FEE_PCT", 0.121)
    monkeypatch.setattr("app.execution.fee_model.estimate_round_trip",
                        lambda qty, entry_px, exit_px, side, trade_date: {"total": 6.0})
    hardening_env.movers.append({"symbol": "US.AAA", "px": 100.0, "chg": 2.0, "vol": 300000})
    hardening_env.quote_map["US.AAA"] = _quote(99.99, 100.006, 100000, 100000, 0.016)

    results = executor.collect("premarket", dry=True)

    assert results == [{"skip": "no_signal_passed_all_gates"}]
    row = _read_jsonl(executor.PRETRADE_GATE_REJECTS)[0]["rejects"][0]
    assert row["reason"] == "round_trip_fee_too_high"
    assert row["qty"] == 49 and row["stage"] == "final_qty_recheck"


def test_strict_dry_subdollar_gate_fee_reflects_final_qty(hardening_env, monkeypatch):
    """<$1 限价 3 位取整: 0.9987 → 5006 股初判, 限价 0.999 → 5005 股终算;
    放行单的 pretrade 费用必须按 5005 (5.005) 而非 5006 (5.006)。HEAD: 5.006 ⇒ 红。"""
    monkeypatch.setattr(executor, "MIN_PRICE", 0.5)
    monkeypatch.setattr("app.execution.fee_model.estimate_round_trip",
                        lambda qty, entry_px, exit_px, side, trade_date: {"total": 0.001 * float(qty)})
    hardening_env.movers.append({"symbol": "US.AAA", "px": 0.9987, "chg": 2.0, "vol": 25_000_000})
    hardening_env.quote_map["US.AAA"] = _quote(0.9984, 0.9986, 10_000_000, 10012, 0.02)

    results = executor.collect("premarket", dry=True)

    assert results[0]["ok"] is True and results[0]["dry"] is True
    assert results[0]["qty"] == 5005
    assert results[0]["price"] == 0.999
    assert results[0]["pretrade"]["round_trip_fee_est"] == pytest.approx(5.005)


def test_strict_live_gate_fee_reflects_final_qty(hardening_env, monkeypatch):
    """严格臂真单通道深盘口放行: 提交 50 股 @100.00, result.pretrade 费用按终算
    50 股 (0.50)。HEAD: 初判 gate 0.49 ⇒ 红。"""
    calls = _capture_execute(monkeypatch)
    hardening_env.movers.append({"symbol": "US.AAA", "px": 100.20, "chg": 2.5, "vol": 300000})
    hardening_env.quote_map["US.AAA"] = _quote(99.98, 100.0, 100000, 100000, 0.02)

    results = executor.collect("premarket", dry=False)

    assert len(calls) == 1
    assert calls[0]["qty"] == 50 and calls[0]["price"] == 100.0
    assert results[0]["ok"] is True
    assert results[0]["pretrade"]["round_trip_fee_est"] == pytest.approx(0.50)


@pytest.mark.parametrize("failure", [False, True])
def test_execute_final_kill_switch_gate_blocks_without_broker_submit(
        hardening_env, monkeypatch, failure):
    """HALTED 与检查异常都在最后 place_order 前 fail-closed，并释放未发送预算标记。"""
    monkeypatch.setattr(executor, "_open_exposure_gate", lambda: None)
    if failure:
        def _boom():
            raise RuntimeError("flag unreadable")
        monkeypatch.setattr("app.us_pipeline.emergency_interceptor.check_kill_switch", _boom)
    else:
        monkeypatch.setattr("app.us_pipeline.emergency_interceptor.check_kill_switch", lambda: True)
    releases = []
    monkeypatch.setattr("app.risk.sim_entry_budget.reject_sim_submission",
                        lambda **kwargs: releases.append(kwargs))

    rec = executor._execute(
        "US.AAA", 50, 100.0, "premarket", 2.0, 300000.0,
        {"surprise_pct": 10.0}, dry=False,
    )

    assert rec["ok"] is False
    assert rec["skip"] == "kill_switch_active_or_unknown"
    assert hardening_env.trade.placed == []
    assert releases == [{"submit_state": "DEFINITIVE_REJECT", "dealt_qty": 0}]
    assert _read_jsonl(executor.AUDIT)[-1]["skip"] == "kill_switch_active_or_unknown"
