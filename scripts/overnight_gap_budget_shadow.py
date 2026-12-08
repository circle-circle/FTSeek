#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隔夜跳空风险预算前瞻影子 (B4, DEB-20261208-sim-acceleration §4) —— **record-only, 零干预**.

定位
----
两周 SIM 净 −$1,470.94 中 OVERNIGHT_GAP_STOP 9 笔 −$2,427.31 是唯一净负出血族
(累计 37 笔 −$10,404.30); 审计 §3.1 已证「名义额」不是左尾分离器, §7 明确不做
EOD 减半/取消隔夜。本影子测量一个**不同的、尚未被证伪的**分离轴:
  「每仓每晚隔夜跳空尾部风险预算」= 持仓名义 × 该标的隔夜跳空 q99 ≤ B × 当前权益,
  超限则在 EOD 反事实减仓到预算内, 逐夜结算「减仓臂 vs 实际持仓」的跳空段 PnL 差。
只回答: 事前 (EOD 已知) 的跳空风险预算能否在少亏的同时少杀赢家; **不产生任何交易授权**。

12-08 勘误 (口径描述, 不改预注册判据): OVERNIGHT_GAP_STOP 实际判据 = 持仓过夜 +
亏损 ≥ overnight_gap_stop_pct (默认 3%), **无 gap 校验** (app/core/models.py:140 /
exit_engine 规则2), "GAP" 只是历史命名。族内分解 (累计 37 笔, trade_records 只读):
真跳空 (开盘已穿 SL) 15 笔 −$5,237.70 + 盘中漂移触 SL 16 笔 −$3,529.94 +
SNDK 拆股基准隔离 3 + 无日K 3。本影子的隔夜跳空段只覆盖真跳空部分 (~60% 已分类族亏);
盘中漂移段属 entry-confirm/RFC-213 轴, 不在本影子射程。真跳空执行滑点 Σ$170.19
(~1.6% 族亏) ⇒ 执行改善非主杠杆, 事前敞口预算才是本轴要测的假设。

预注册判据 (读前写死; 读数出来前不得改本段)
------------------------------------------
- 对象: trade_records source_type='PLAYBOOK_SIM' ∧ decision_id≠'' ∧ open ∧ closed-twin 排除
  (与 playbook_event_risk_shadow.OPEN_SIM_SQL 同 SSOT; 含 DA-/EXT- 决策, 不含 LIVE/MANUAL)。
- 记录时点: EOD cron (CST 05:40 / 06:20 = ET 16:40 / 17:20, 日K缓存 ~16:30 ET 刷新后)。
  **仅当缓存最后一根日K日期 == 当前 ET 日**才记录该仓今晚 (close_date=今日);
  缓存迟到/缺失 ⇒ 记 coverage_gap, 不回填历史夜 (防事后选择)。
- 跳空度量: gap_i = |open_i / close_{i-1} − 1|, 取尾随 min(252, n) 个 gap 的 q99
  (线性插值分位), 地板 2%; n < 60 ⇒ 用全缓存 (n≥60 标的) q99 中位数兜底并标
  gap_source=lane_median; 仍不足 ⇒ 地板值并标 floor_only。q95 仅描述性展示。
- 预算臂: B ∈ {0.0015, 0.0030} × capital_state(trade_env=1).current_equity (EOD 快照)。
  每仓每晚独立: tail_risk = qty × close × gap_q99; allowed_qty = floor(budget / (close × gap_q99));
  trim_qty = max(0, qty − allowed_qty)。**逐夜独立反事实, 不是连续持仓路径模拟**。
- 结算: 缓存出现 close_date 之后首根日K (next_bar) 时, 用其 open 作两臂共同价格基:
    actual_gap_pnl  = (next_open − close) × signed_qty_actual
    trimmed_gap_pnl = (next_open − close) × signed_qty_allowed
    delta_gross = trimmed − actual  (>0 = 该夜减仓臂少亏/多赚)
    cost_est (trim>0 时) = trim×close×10bps + trim×next_open×10bps + 2×$1.99
      (EOD 卖出 + 次日开盘回补双腿滑点与费地板的保守估计)
    delta_net = delta_gross − cost_est  (**主读数**); delta_net < 0 = winner_miss (误杀)。
  两臂同用日K open 代理 ⇒ 价格基误差在 delta 中相消; 实际出场成交价/滑点不入 delta
  (actual_exit_reason/exit_price 仅作描述性上下文, 如该夜是否以 OVERNIGHT_GAP_STOP 收场)。
- 样本门: ≥30 position-nights ∧ ≥10 ET 日 (按 close_date 去重); **死线 2027-01-31**
  到期停止新夜记录; 已记录夜的结算不受死线阻断 (防右删失), 状态标 DEADLINE_REACHED。
- 裁决方向 (过门后另立 RFC + 用户裁, 不自动晋级):
  某臂 Σdelta_net > 0 ∧ winner_miss 率 ≤ 1/3 ∧ 剔最大绝对贡献单夜后仍 > 0 ⇒ 该臂值得生产接线评估;
  两臂均 Σdelta_net ≤ 0 ⇒ 记 FAIL 留档, 不复活 EOD 减半/取消隔夜旧提案。

硬边界
------
- 交易库 `file:...?mode=ro` + PRAGMA query_only=ON; 日K为只读 JSON 缓存。
- **零券商/模型调用**: 缓存缺失不请求历史K线 (与 overnight_gap_carry_audit 的 OpenQuoteContext
  路径刻意不同), 缺数即 coverage_gap。
- 不下单、不写交易 DB、不推送、不触碰退出链/Gate/仓位; 产物只落 --output-dir。
- 开关 OVERNIGHT_GAP_BUDGET_SHADOW (缺省 false, 每轮现读 .env.us/环境); 关闭 ⇒ DISABLED 零访问。
- 不改生产尺寸/止损/隔夜规则; SIM 新仓继续 (RFC-223 项1/2 否决沿用)。

产物
----
  <out>/nights.jsonl        append-only, 身份=sha256(trade_id+close_date+rule_version)
  <out>/settlements.jsonl   append-only, 身份=sha256(night_identity+next_bar_date+rule_version)
  <out>/latest.json         每轮原子覆盖 (counts/sample_gate/metrics/coverage/errors)
  <out>/report.json         --report 模式原子覆盖 (描述性敞口表 + 已结算聚合)

跑法: cron `40 5 * * 2-6` + `20 6 * * 2-6` (Asia/Shanghai, 幂等补tick), timeout 300。
     --dry 只打印不落盘; --report 描述性报告; --as-of ISO 覆盖 (测试用)。
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import shadow_runtime  # noqa: E402
from scripts.ext_event_risk_shadow import _open_ro, _parse_ts  # noqa: E402
from scripts.playbook_event_risk_shadow import (  # noqa: E402
    OPEN_SIM_SQL,
    load_open_sim_positions,
)
from app.playbook.overnight_gap_budget import (  # noqa: E402
    GAP_QUANTILE, GAP_DESC_QUANTILE, GAP_WINDOW_MAX, GAP_MIN_BARS, GAP_FLOOR,
    _percentile, overnight_gaps, load_kline, symbol_gaps, lane_median_q99,
    resolve_gap, budget_trim,
)

SCHEMA = "overnight_gap_budget_shadow.v1"
ENV_FLAG = "OVERNIGHT_GAP_BUDGET_SHADOW"
ET = ZoneInfo("America/New_York")

DEFAULT_TRADE_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "shadow" / "overnight_gap_budget"

# --- 预注册常量 (读数前写死, 契约测试钉死) ---
RULE_VERSION = "prereg-20261208-v1"
ARMS: Tuple[float, ...] = (0.0015, 0.0030)
SLIPPAGE_BPS = 10
FEE_FLOOR_USD = 1.99
SAMPLE_GATE_NIGHTS = 30
SAMPLE_GATE_ET_DAYS = 10
DEADLINE_ET = date(2027, 1, 31)
WINNER_MISS_MAX_RATE = 1.0 / 3.0

INTERPRETATION_GUARD = (
    "描述性前瞻影子: delta 是「EOD 减仓臂 vs 实际持仓」的逐夜跳空段差 (含双腿成本估计), "
    "不是 avoided PnL、不是可成交净值、不构成任何生产授权。名义额左尾分离已被审计 §3.1 证伪, "
    "本轴 (跳空风险预算) 的事前分离力未证 —— 这正是影子要测的。任何生产接线须过样本门后另立 RFC + 用户裁。"
    "12-08 勘误: OVERNIGHT_GAP_STOP 族名不副实 (判据=过夜+亏损≥3%, 无 gap 校验), "
    "本轴只覆盖其真跳空段 (~60% 已分类族亏), 盘中漂移段属 entry-confirm/RFC-213 轴。"
)


def _arm_key(arm: float) -> str:
    return f"{arm:.4f}"


def settle_night(night: Dict[str, Any], next_bar_date: str, next_open: float) -> Dict[str, Any]:
    """逐夜结算: 两臂同用 next_open 价格基; delta_net 为主读数 (扣双腿成本估计)。"""
    close = float(night["close_price"])
    sign = 1.0 if str(night["direction"]).upper() in ("LONG", "BUY") else -1.0
    qty_actual = float(night["qty_actual"])
    signed_actual = sign * qty_actual
    actual_gap = (float(next_open) - close) * signed_actual
    arms_out: Dict[str, Any] = {}
    for key, arm_rec in (night.get("arms") or {}).items():
        allowed = float(arm_rec["allowed_qty"])
        trim_qty = float(arm_rec["trim_qty"])
        signed_trimmed = sign * allowed
        trimmed_gap = (float(next_open) - close) * signed_trimmed
        delta_gross = trimmed_gap - actual_gap
        cost = 0.0
        if trim_qty > 0:
            cost = (trim_qty * close * SLIPPAGE_BPS / 1e4
                    + trim_qty * float(next_open) * SLIPPAGE_BPS / 1e4
                    + 2 * FEE_FLOOR_USD)
        delta_net = delta_gross - cost
        arms_out[key] = {
            "allowed_qty": int(allowed),
            "trim_qty": int(trim_qty),
            "trimmed_gap_pnl_usd": round(trimmed_gap, 2),
            "delta_gross_usd": round(delta_gross, 2),
            "cost_est_usd": round(cost, 2),
            "delta_net_usd": round(delta_net, 2),
            "winner_miss": bool(delta_net < 0),
        }
    return {
        "next_bar_date": next_bar_date,
        "next_open": float(next_open),
        "actual_gap_pnl_usd": round(actual_gap, 2),
        "adverse_gap": bool(actual_gap < 0),
        "arms": arms_out,
    }


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows


def _append_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n")


def _last_bar(symbols: Dict[str, Any], symbol: str) -> Optional[Dict[str, Any]]:
    bars = (symbols.get(symbol) or {}).get("bars") or []
    return bars[-1] if bars else None


def _next_bar(symbols: Dict[str, Any], symbol: str, after_date: str) -> Optional[Dict[str, Any]]:
    bars = (symbols.get(symbol) or {}).get("bars") or []
    for bar in bars:
        d = str(bar.get("time", ""))[:10]
        if d > after_date:
            try:
                if float(bar.get("open")) > 0:
                    return bar
            except (TypeError, ValueError):
                continue
    return None


def load_equity(conn) -> Optional[float]:
    row = conn.execute(
        "SELECT current_equity FROM capital_state WHERE trade_env=1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    try:
        value = float(row[0])
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _aggregate(settlements: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for arm in ARMS:
        key = _arm_key(arm)
        rows = [s["arms"][key] for s in settlements if key in (s.get("arms") or {})]
        deltas = [r["delta_net_usd"] for r in rows]
        trimmed = [r for r in rows if r["trim_qty"] > 0]
        sum_net = round(sum(deltas), 2)
        ex_top = None
        if deltas:
            top = max(deltas, key=abs)  # 剔最大绝对贡献单夜 (方向无关的稳健性)
            ex_top = round(sum_net - top, 2)
        out[key] = {
            "settled_n": len(rows),
            "trim_nights": len(trimmed),
            "sum_delta_gross_usd": round(sum(r["delta_gross_usd"] for r in rows), 2),
            "sum_cost_est_usd": round(sum(r["cost_est_usd"] for r in rows), 2),
            "sum_delta_net_usd": sum_net,
            "winner_miss_n": sum(1 for r in rows if r["winner_miss"]),
            "winner_miss_rate": round(sum(1 for r in rows if r["winner_miss"]) / len(rows), 4) if rows else None,
            "sum_delta_net_ex_max_abs_night_usd": ex_top,
        }
    return out


def _gate(nights: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    et_days = sorted({n["close_date"] for n in nights})
    return {
        "nights": len(nights),
        "nights_required": SAMPLE_GATE_NIGHTS,
        "et_days": len(et_days),
        "et_days_required": SAMPLE_GATE_ET_DAYS,
        "deadline_et": DEADLINE_ET.isoformat(),
        "gate_met": len(nights) >= SAMPLE_GATE_NIGHTS and len(et_days) >= SAMPLE_GATE_ET_DAYS,
    }


def run(args: argparse.Namespace) -> int:
    if not shadow_runtime.env_flag(ENV_FLAG):
        print("DISABLED")
        return 0
    now_dt = (_parse_ts(args.as_of, field="--as-of") if args.as_of
              else datetime.now(timezone.utc))
    today_et = now_dt.astimezone(ET).date()
    deadline_reached = today_et > DEADLINE_ET
    out_dir = Path(args.output_dir)
    nights_path = out_dir / "nights.jsonl"
    settle_path = out_dir / "settlements.jsonl"

    errors: List[str] = []
    coverage_gaps: List[Dict[str, Any]] = []
    symbols = load_kline(Path(args.kline))
    if not symbols:
        errors.append(f"kline cache empty/unreadable: {args.kline}")

    trade_conn = _open_ro(Path(args.trade_db))
    try:
        positions = load_open_sim_positions(trade_conn)
        equity = load_equity(trade_conn)
        trade_ctx = {int(r["id"]): dict(r) for r in trade_conn.execute(
            "SELECT id, exit_reason, exit_price, exit_time FROM trade_records")}
    finally:
        trade_conn.close()
    if equity is None:
        errors.append("capital_state(trade_env=1).current_equity missing/invalid → fail-closed, no new nights")

    nights = _read_jsonl(nights_path)
    settlements = _read_jsonl(settle_path)
    known_nights = {n["identity"] for n in nights}
    known_settles = {s["identity"] for s in settlements}
    settled_night_ids = {s["night_identity"] for s in settlements}

    lane_median = lane_median_q99(symbols) if symbols else None
    new_nights: List[Dict[str, Any]] = []
    new_settles: List[Dict[str, Any]] = []

    # 1) 结算已记录夜 (死线后仍允许, 防右删失)
    for night in nights:
        if night["identity"] in settled_night_ids:
            continue
        bar = _next_bar(symbols, night["symbol"], night["close_date"])
        if bar is None:
            continue
        next_date = str(bar["time"])[:10]
        result = settle_night(night, next_date, float(bar["open"]))
        identity = shadow_runtime.sha256_json(
            {"night": night["identity"], "next_bar_date": next_date, "rule": RULE_VERSION})
        if identity in known_settles:
            continue
        ctx = trade_ctx.get(int(night["trade_id"])) or {}
        exit_price = ctx.get("exit_price")
        actual_exit = None
        try:
            if exit_price is not None and float(exit_price) > 0:
                actual_exit = {"exit_reason": ctx.get("exit_reason"),
                               "exit_price": float(exit_price),
                               "exit_time": ctx.get("exit_time")}
        except (TypeError, ValueError):
            pass
        new_settles.append({
            "identity": identity,
            "night_identity": night["identity"],
            "trade_id": night["trade_id"],
            "symbol": night["symbol"],
            "close_date": night["close_date"],
            "rule_version": RULE_VERSION,
            "settled_at_utc": now_dt.astimezone(timezone.utc).isoformat(),
            "actual_exit": actual_exit,
            **result,
        })
        known_settles.add(identity)
        settled_night_ids.add(night["identity"])

    # 2) 记录今晚 (仅前瞻: 缓存最后日K == 今日 ET; 死线后停采)
    if not deadline_reached and equity is not None and symbols:
        for pos in positions:
            try:
                _pos_meta = json.loads(pos.get("metadata_json") or "{}")
            except (TypeError, ValueError):
                _pos_meta = {}
            if (_pos_meta.get("overnight_gap_budget_canary") or {}).get("events"):
                coverage_gaps.append({"symbol": pos["symbol"], "trade_id": pos["id"],
                                      "reason": "sim_canary_separate_ledger_rfc225"})
                continue
            symbol = str(pos["symbol"])
            bar = _last_bar(symbols, symbol)
            if bar is None:
                coverage_gaps.append({"symbol": symbol, "trade_id": pos["id"],
                                      "reason": "no_kline_cache"})
                continue
            close_date = str(bar.get("time", ""))[:10]
            if close_date != today_et.isoformat():
                coverage_gaps.append({"symbol": symbol, "trade_id": pos["id"],
                                      "reason": "stale_cache", "last_bar_date": close_date,
                                      "expected_et_date": today_et.isoformat()})
                continue
            try:
                close = float(bar["close"])
                qty = float(pos["quantity"])
            except (TypeError, ValueError, KeyError):
                coverage_gaps.append({"symbol": symbol, "trade_id": pos["id"],
                                      "reason": "bad_price_or_qty"})
                continue
            if close <= 0 or qty <= 0:
                coverage_gaps.append({"symbol": symbol, "trade_id": pos["id"],
                                      "reason": "nonpositive_price_or_qty"})
                continue
            identity = shadow_runtime.sha256_json(
                {"trade_id": int(pos["id"]), "close_date": close_date, "rule": RULE_VERSION})
            if identity in known_nights:
                continue
            gap = resolve_gap(symbols, symbol, lane_median)
            arms_rec: Dict[str, Any] = {}
            for arm in ARMS:
                arms_rec[_arm_key(arm)] = budget_trim(qty, close, gap["gap_q99"], arm * equity)
            new_nights.append({
                "identity": identity,
                "trade_id": int(pos["id"]),
                "symbol": symbol,
                "direction": str(pos["direction"]).upper(),
                "decision_id": pos.get("decision_id"),
                "qty_actual": qty,
                "close_date": close_date,
                "close_price": close,
                "notional_usd": round(qty * close, 2),
                "equity_usd": round(equity, 2),
                "rule_version": RULE_VERSION,
                "recorded_at_utc": now_dt.astimezone(timezone.utc).isoformat(),
                **gap,
                "arms": arms_rec,
            })
            known_nights.add(identity)

    all_nights = nights + new_nights
    all_settles = settlements + new_settles
    latest = {
        "schema": SCHEMA,
        "generated_at": now_dt.astimezone(timezone.utc).isoformat(),
        "as_of": now_dt.astimezone(timezone.utc).isoformat(),
        "mode": "dry" if args.dry else "run",
        "status": "DEADLINE_REACHED" if deadline_reached else ("ERROR" if errors else "OK"),
        "rule_version": RULE_VERSION,
        "arms": [_arm_key(a) for a in ARMS],
        "counts": {
            "positions_open": len(positions),
            "nights_new": len(new_nights),
            "nights_total": len(all_nights),
            "settlements_new": len(new_settles),
            "settlements_total": len(all_settles),
            "unsettled_n": len(all_nights) - len({s["night_identity"] for s in all_settles}),
            "coverage_gaps": len(coverage_gaps),
            "errors": len(errors),
        },
        "sample_gate": _gate(all_nights),
        "metrics": _aggregate(all_settles),
        "coverage_gaps": coverage_gaps,
        "errors": errors,
        "production_write": False,
        "orders_placed": 0,
        "limitations": [
            "逐夜独立反事实 (EOD 减仓 + 次日开盘回补), 非连续持仓路径模拟",
            "两臂同用日K open 代理价, 实际出场成交价/滑点不入 delta (仅 actual_exit 上下文)",
            "cost_est 为 10bps/腿 + $1.99/腿地板的估计, 非券商实测",
            "缓存迟到/缺失夜不回填 (coverage_gap), 样本可能非随机缺失",
            "gap_q99 尾随窗含当日之前历史, 事前可知; 但跳空分布非平稳, 历史分位≠未来保证",
        ],
        "interpretation_guard": INTERPRETATION_GUARD,
    }
    if args.dry:
        print(json.dumps(latest, ensure_ascii=False, indent=2, default=str))
        return 0
    _append_jsonl(nights_path, new_nights)
    _append_jsonl(settle_path, new_settles)
    shadow_runtime.atomic_write_json(out_dir / "latest.json", latest)
    print(json.dumps({"status": latest["status"], "counts": latest["counts"],
                      "sample_gate": latest["sample_gate"]}, ensure_ascii=False, default=str))
    return 0


def report(args: argparse.Namespace) -> int:
    if not shadow_runtime.env_flag(ENV_FLAG):
        print("DISABLED")
        return 0
    now_dt = (_parse_ts(args.as_of, field="--as-of") if args.as_of
              else datetime.now(timezone.utc))
    out_dir = Path(args.output_dir)
    nights = _read_jsonl(out_dir / "nights.jsonl")
    settlements = _read_jsonl(out_dir / "settlements.jsonl")
    symbols = load_kline(Path(args.kline))
    lane_median = lane_median_q99(symbols) if symbols else None
    trade_conn = _open_ro(Path(args.trade_db))
    try:
        positions = load_open_sim_positions(trade_conn)
        equity = load_equity(trade_conn)
    finally:
        trade_conn.close()
    exposure: List[Dict[str, Any]] = []
    for pos in positions:
        symbol = str(pos["symbol"])
        try:
            _pos_meta = json.loads(pos.get("metadata_json") or "{}")
        except (TypeError, ValueError):
            _pos_meta = {}
        canary_separate = bool((_pos_meta.get("overnight_gap_budget_canary") or {}).get("events"))
        bar = _last_bar(symbols, symbol)
        gap = resolve_gap(symbols, symbol, lane_median)
        close = float(bar["close"]) if bar else None
        qty = float(pos["quantity"] or 0)
        row = {"symbol": symbol, "trade_id": pos["id"], "direction": pos["direction"],
               "qty": qty, "last_bar_date": str(bar["time"])[:10] if bar else None,
               "close_price": close,
               "notional_usd": round(qty * close, 2) if close else None,
               "canary_separate_rfc225": canary_separate, **gap}
        if close and equity and not canary_separate:
            row["arms"] = {_arm_key(a): budget_trim(qty, close, gap["gap_q99"], a * equity)
                           for a in ARMS}
        exposure.append(row)
    payload = {
        "schema": SCHEMA,
        "generated_at": now_dt.astimezone(timezone.utc).isoformat(),
        "mode": "report",
        "rule_version": RULE_VERSION,
        "equity_usd": equity,
        "lane_median_q99": round(lane_median, 6) if lane_median is not None else None,
        "sample_gate": _gate(nights),
        "metrics": _aggregate(settlements),
        "current_exposure_descriptive": exposure,
        "production_write": False,
        "orders_placed": 0,
        "interpretation_guard": INTERPRETATION_GUARD,
    }
    if args.dry:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0
    shadow_runtime.atomic_write_json(out_dir / "report.json", payload)
    print(json.dumps({"sample_gate": payload["sample_gate"], "metrics": payload["metrics"],
                      "exposure_rows": len(exposure)}, ensure_ascii=False, default=str))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trade-db", default=str(DEFAULT_TRADE_DB))
    parser.add_argument("--kline", default=str(DEFAULT_KLINE))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--as-of", default=None, help="ISO timestamp override (testing)")
    parser.add_argument("--dry", action="store_true", help="print preview, zero writes")
    parser.add_argument("--report", action="store_true", help="descriptive exposure + settled report")
    args = parser.parse_args(argv)
    if args.report:
        return report(args)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
