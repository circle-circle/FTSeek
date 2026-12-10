#!/usr/bin/env python3
"""DEB-20261209：同资金/风控预算下的 11 月实现账与容量证据（只读）。

默认读取 2026-12-04 归档快照，按 ET 平仓日统计 2026-11。这里的“净”仅为
COALESCE(pnl_net, realized_pnl-fees_est)，不是全账户盯市净值，也不含完整模型、
数据、借券和资金成本。未成交候选绝不按事后开盘价/最高价补收益。

DA-only 与 DA+EXT 均为实际成交的子集账，不是重跑策略后的反事实组合。
winners-only 是删除亏损成交的事后可行子集参考，不是可事前实现的信号或全系统上界。

复跑：
  PYTHONPATH=. ./venv/bin/python scripts/deb20261209_portfolio_net_capacity.py
可选 --out PATH 写 JSON；不写 DB、不连券商、不取行情、不新增调度。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")
DEFAULT_DB = ROOT / "data/backups/2026-12-04/ftseek_us.db"
DEFAULT_LEDGER = ROOT / "data/backups/2026-12-04/exit_ledger.db"
DEFAULT_AUDIT = ROOT / "data/shadow/exec_gate_audit.jsonl"
WINDOW_START = "2026-11-01"
WINDOW_END = "2026-11-30"
TARGET_USD = 100.0
Z80 = 1.2816
ZPOWER80 = 0.8416
PARITY_TOL_USD = 0.02
CAP_ACTIONS = {
    "skipped_bp_cap",
    "skipped_notional_cap",
    "skipped_max_positions",
    "skipped_open_position_cap",
}


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def parse_et(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ET)
    return parsed.astimezone(ET)


def arm_of(row: dict[str, Any]) -> str:
    decision_id = str(row.get("decision_id") or "")
    if decision_id.startswith("DA-"):
        return "DA"
    if decision_id.startswith("EXT-"):
        return "EXT"
    return "OTHER"


def _market_holidays_2026() -> set[str]:
    """从 SSOT 源码 AST 提取常量，免拉起 app.core 导入链；任何异常回退真导入。"""
    global _HOLIDAYS_CACHE
    if _HOLIDAYS_CACHE is None:
        try:
            import ast

            source = (ROOT / "app/playbook/shadow_tracker.py").read_text(encoding="utf-8")
            value = None
            for node in ast.parse(source).body:
                if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "US_MARKET_HOLIDAYS_2026"
                    for target in node.targets
                ):
                    value = ast.literal_eval(node.value)
                    break
            if not isinstance(value, set) or not all(isinstance(day, str) for day in value):
                raise ValueError("日历常量非字面量集合")
            _HOLIDAYS_CACHE = value
        except Exception:
            from app.playbook.shadow_tracker import US_MARKET_HOLIDAYS_2026

            _HOLIDAYS_CACHE = US_MARKET_HOLIDAYS_2026
    return _HOLIDAYS_CACHE


_HOLIDAYS_CACHE: set[str] | None = None


def trading_days(start: str, end: str) -> list[str]:
    """纯本地 2026 美股日历；未知年份 fail-closed，不开行情连接。"""
    holidays = _market_holidays_2026()

    first = date.fromisoformat(start)
    last = date.fromisoformat(end)
    if first.year != 2026 or last.year != 2026:
        raise ValueError("本地日历只覆盖 2026；其他年份须先续编，不得猜测")
    days = []
    current = first
    while current <= last:
        if current.weekday() < 5 and current.isoformat() not in holidays:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def load_trades(db_path: Path, start: str = WINDOW_START,
                end: str = WINDOW_END) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """SQLite mode=ro；所有净额未知/元数据坏行单列，缺费不填零。"""
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    excluded: Counter[str] = Counter()
    rows: list[dict[str, Any]] = []
    try:
        cursor = connection.execute(
            "SELECT * FROM trade_records WHERE source_type='PLAYBOOK_SIM' "
            "AND exit_time IS NOT NULL AND exit_time<>'' ORDER BY id"
        )
        for raw_row in cursor:
            exit_raw = raw_row["exit_time"]
            exit_dt = parse_et(exit_raw)
            if exit_dt is None:
                if exit_raw:
                    excluded["invalid_exit_time"] += 1
                continue
            exit_day = exit_dt.date().isoformat()
            if not start <= exit_day <= end:
                continue
            # 仅入窗行转 dict，避免全量双份拷贝；键集与逐行语义不变
            row = dict(raw_row)
            if str(row.get("data_quality") or "") not in ("clean", "real"):
                excluded["data_quality"] += 1
                continue
            try:
                metadata = json.loads(row.get("metadata_json") or "{}")
            except (TypeError, json.JSONDecodeError):
                excluded["invalid_metadata"] += 1
                continue
            if metadata.get("exclusion_reason"):
                excluded["a9_exclusion"] += 1
                continue
            entry_price = _float(row.get("entry_price"))
            exit_price = _float(row.get("exit_price"))
            quantity = _float(row.get("quantity"))
            gross = _float(row.get("realized_pnl"))
            fees = _float(row.get("fees_est"))
            stored_net = _float(row.get("pnl_net"))
            net = stored_net
            if net is None and gross is not None and fees is not None:
                net = gross - fees
            if exit_price is None or exit_price <= 0:
                excluded["invalid_exit_price"] += 1
                continue
            if entry_price is None or entry_price <= 0 or quantity is None or quantity <= 0:
                excluded["invalid_entry_or_quantity"] += 1
                continue
            if net is None:
                excluded["net_unknown"] += 1
                continue
            row.update({
                "exit_day": exit_day,
                "entry_dt_et": parse_et(row.get("entry_time")),
                "exit_dt_et": exit_dt,
                "notional_usd": entry_price * quantity,
                "gross_usd": gross,
                "fees_usd": fees,
                "net_usd": net,
                "stored_net_usd": stored_net,
                "arm": arm_of(row),
            })
            rows.append(row)
    finally:
        connection.close()
    return rows, dict(sorted(excluded.items()))


def audit_identity(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """身份、方向、数量与费用算术对拍；不一致时调用方不得给经济 PASS。"""
    entry_ids = [str(row.get("futu_order_id") or "") for row in rows]
    exit_ids = [str(row.get("close_futu_order_id") or "") for row in rows]
    gross_errors = []
    net_errors = []
    bad_directions = []
    for row in rows:
        direction = str(row.get("direction") or "").upper()
        sign = 1 if direction == "LONG" else -1 if direction == "SHORT" else 0
        if sign == 0:
            bad_directions.append(row.get("id"))
            continue
        gross = row["gross_usd"]
        fees = row["fees_usd"]
        if gross is not None:
            expected = sign * (float(row["exit_price"]) - float(row["entry_price"])) * float(row["quantity"])
            gross_errors.append(abs(gross - expected))
            if fees is not None:
                net_errors.append(abs(row["net_usd"] - (gross - fees)))
    max_gross_error = max(gross_errors, default=None)
    max_net_error = max(net_errors, default=None)
    missing_entry_ids = sum(not value for value in entry_ids)
    missing_exit_ids = sum(not value for value in exit_ids)
    duplicate_entry_ids = len(entry_ids) - len(set(entry_ids))
    duplicate_exit_ids = len(exit_ids) - len(set(exit_ids))
    passed = bool(rows) and not any((
        missing_entry_ids, missing_exit_ids, duplicate_entry_ids,
        duplicate_exit_ids, bad_directions,
    )) and max_gross_error is not None and max_gross_error <= PARITY_TOL_USD \
        and max_net_error is not None and max_net_error <= PARITY_TOL_USD
    canonical = [
        [row.get("id"), row.get("futu_order_id"), row.get("close_futu_order_id"),
         row.get("symbol"), row.get("direction"), row.get("quantity"),
         row.get("exit_day"), round(row["net_usd"], 6)]
        for row in sorted(rows, key=lambda item: item["id"])
    ]
    return {
        "status": "PASS" if passed else "FIDELITY_FAIL",
        "passed": passed,
        "n": len(rows),
        "missing_entry_order_id_n": missing_entry_ids,
        "missing_exit_order_id_n": missing_exit_ids,
        "duplicate_entry_order_id_n": duplicate_entry_ids,
        "duplicate_exit_order_id_n": duplicate_exit_ids,
        "bad_direction_ids": bad_directions,
        "max_gross_rebuild_error_usd": max_gross_error,
        "max_net_rebuild_error_usd": max_net_error,
        "parity_tolerance_usd": PARITY_TOL_USD,
        "identity_sha256": hashlib.sha256(
            json.dumps(canonical, separators=(",", ":")).encode()
        ).hexdigest(),
    }


def summarize(rows: list[dict[str, Any]], days: list[str], *,
              net_key: str = "net_usd") -> dict[str, Any]:
    by_day: dict[str, float] = {day: 0.0 for day in days}
    for row in rows:
        by_day[row["exit_day"]] += float(row[net_key])
    daily = [by_day[day] for day in days]
    total = math.fsum(daily)
    notional = math.fsum(row["notional_usd"] for row in rows)
    mean = total / len(days) if days else None
    sd = statistics.stdev(daily) if len(daily) >= 2 else None
    se = sd / math.sqrt(len(days)) if sd is not None else None
    cumulative = peak = max_drawdown = 0.0
    for value in daily:
        cumulative += value
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    top_trade = max(rows, key=lambda row: row[net_key], default=None)
    best_day = max(days, key=lambda day: by_day[day], default=None)
    required_improvement = TARGET_USD - mean if mean is not None else None
    daily_notional = notional / len(days) if days else None
    return {
        "n_trades": len(rows),
        "calendar_trading_days": len(days),
        "notional_usd": round(notional, 2),
        "daily_notional_usd": round(daily_notional, 2) if daily_notional is not None else None,
        "net_usd": round(total, 2),
        "daily_mean_net_usd": round(mean, 4) if mean is not None else None,
        "daily_sd_usd": round(sd, 4) if sd is not None else None,
        "day_cluster_ci80_usd": ([round(mean - Z80 * se, 4), round(mean + Z80 * se, 4)]
                                  if mean is not None and se is not None else None),
        "mde80_usd_per_day": round((Z80 + ZPOWER80) * se, 4) if se is not None else None,
        "days_net_ge_100": sum(value >= TARGET_USD for value in daily),
        "worst_day": ({"date": min(days, key=lambda day: by_day[day]),
                       "net_usd": round(min(daily), 2)} if days else None),
        "closed_day_max_drawdown_usd": round(max_drawdown, 2),
        "required_improvement_to_100_usd_per_day": (
            round(required_improvement, 4) if required_improvement is not None else None),
        "required_net_bps_at_same_notional": (
            round(required_improvement / daily_notional * 10000, 4)
            if required_improvement is not None and daily_notional else None),
        "ex_top_trade_daily_mean_net_usd": (
            round((total - float(top_trade[net_key])) / len(days), 4)
            if top_trade is not None and days else None),
        "top_trade": ({"id": top_trade["id"], "symbol": top_trade["symbol"],
                       "net_usd": round(float(top_trade[net_key]), 2)}
                      if top_trade is not None else None),
        "ex_best_day_daily_mean_net_usd": (
            round((total - by_day[best_day]) / (len(days) - 1), 4)
            if best_day is not None and len(days) > 1 else None),
        "best_day": ({"date": best_day, "net_usd": round(by_day[best_day], 2)}
                     if best_day is not None else None),
        "daily_net_usd": {day: round(by_day[day], 2) for day in days},
    }


def audit_capacity(audit_path: Path, rows: list[dict[str, Any]],
                   start: str = WINDOW_START, end: str = WINDOW_END) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    malformed = 0
    if audit_path.exists():
        # 子串预过滤后才 json.loads；malformed_jsonl_n 只计候选行内坏行（2026-12-10 用户批准收窄）
        window_days = {
            (date.fromisoformat(start) + timedelta(days=offset)).isoformat()
            for offset in range((date.fromisoformat(end) - date.fromisoformat(start)).days + 1)
        }
        with audit_path.open(encoding="utf-8") as source:
            for line in source:
                # \uXXXX 是 ASCII 字符唯一 JSON 转义途径；含 \u 的行绕过预过滤防假阴性
                if "\\u" not in line:
                    if not any(action in line for action in CAP_ACTIONS):
                        continue
                    if not any(day in line for day in window_days):
                        continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    malformed += 1
                    continue
                day = str(event.get("date") or "")
                if not start <= day <= end or event.get("action") not in CAP_ACTIONS:
                    continue
                decision_id = str(event.get("decision_id") or "")
                if not decision_id.startswith("DA-"):
                    continue
                item = grouped.setdefault(decision_id, {
                    "decision_id": decision_id, "date": day,
                    "symbol": event.get("symbol"), "direction": event.get("direction"),
                    "action": event.get("action"), "event_n": 0,
                    "first_ts": event.get("ts"), "last_ts": event.get("ts"),
                    "notional_min_usd": _float(event.get("notional")),
                    "notional_max_usd": _float(event.get("notional")),
                })
                item["event_n"] += 1
                item["first_ts"] = min(item["first_ts"], event.get("ts"))
                item["last_ts"] = max(item["last_ts"], event.get("ts"))
                value = _float(event.get("notional"))
                if value is not None:
                    item["notional_min_usd"] = min(item["notional_min_usd"], value)
                    item["notional_max_usd"] = max(item["notional_max_usd"], value)
    candidates = []
    for item in sorted(grouped.values(), key=lambda value: value["decision_id"]):
        first_dt = parse_et(item["first_ts"])
        prior_ext = [row for row in rows
                     if row["arm"] == "EXT" and row.get("entry_dt_et") is not None
                     and row["entry_dt_et"].date().isoformat() == item["date"]
                     and first_dt is not None and row["entry_dt_et"] <= first_dt]
        item["prior_ext_entry_n_same_day"] = len(prior_ext)
        item["ext_crowdout_possible"] = bool(prior_ext)
        item["counterfactual_net_usd"] = None
        item["counterfactual_status"] = "UNMEASURABLE_NO_CAPACITY_TIME_EXECUTABLE_EXIT"
        candidates.append(item)
    return {
        "unique_da_capacity_rejected_n": len(candidates),
        "ext_crowdout_possible_n": sum(row["ext_crowdout_possible"] for row in candidates),
        "malformed_jsonl_n": malformed,
        "crowdout_adjusted_net_usd": None,
        "status": "UNIDENTIFIABLE_FROM_REALIZED_LEDGERS",
        "reason": "容量拒单不是成交；现有 shadow outcome 使用更早门因/入场锚，禁止补事后收益",
        "candidates": candidates,
    }


def exit_ledger_coverage(ledger_path: Path,
                         rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not ledger_path.exists():
        return {"status": "MISSING", "matched_close_order_id_n": 0,
                "trade_n": len(rows), "coverage_pct": 0.0}
    connection = sqlite3.connect(f"file:{ledger_path}?mode=ro", uri=True)
    try:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exit_legs'"
        ).fetchone()
        if not table:
            return {"status": "NO_EXIT_LEGS_TABLE", "matched_close_order_id_n": 0,
                    "trade_n": len(rows), "coverage_pct": 0.0}
        leg_n = connection.execute("SELECT COUNT(*) FROM exit_legs").fetchone()[0]
        close_ids = {str(row.get("close_futu_order_id") or "") for row in rows}
        close_ids.discard("")
        matched = 0
        if close_ids:
            placeholders = ",".join("?" for _ in close_ids)
            matched = connection.execute(
                f"SELECT COUNT(DISTINCT order_id) FROM exit_legs WHERE order_id IN ({placeholders})",
                tuple(sorted(close_ids)),
            ).fetchone()[0]
    finally:
        connection.close()
    return {
        "status": "LEG_MATCHED" if matched else "NO_LEG_COVERAGE_SINGLE_ORDER_FALLBACK",
        "exit_leg_rows_n": leg_n,
        "matched_close_order_id_n": matched,
        "trade_n": len(rows),
        "coverage_pct": round(100 * matched / len(rows), 4) if rows else None,
        "note": "无逐腿证据时 fees_est 仅是落库单订单估算；不得声称已核券商逐腿费用",
    }


def build_report(db_path: Path = DEFAULT_DB, ledger_path: Path = DEFAULT_LEDGER,
                 audit_path: Path = DEFAULT_AUDIT) -> dict[str, Any]:
    rows, excluded = load_trades(db_path)
    days = trading_days(WINDOW_START, WINDOW_END)
    identity = audit_identity(rows)
    da = [row for row in rows if row["arm"] == "DA"]
    ext = [row for row in rows if row["arm"] == "EXT"]
    da_ext = da + ext
    scenarios = {}
    if identity["passed"]:
        scenarios = {
            "actual_portfolio": summarize(rows, days),
            "actual_fee_free_impossible_upper_bound": summarize(rows, days, net_key="gross_usd"),
            "DA_only_realized_subset_not_counterfactual": summarize(da, days),
            "DA_plus_EXT_realized": summarize(da_ext, days),
            "EXT_all_realized": summarize(ext, days),
            "EXT_premarket_realized": summarize(
                [row for row in ext if row.get("entry_session") == "premarket"], days),
            "EXT_afterhours_realized": summarize(
                [row for row in ext if row.get("entry_session") == "afterhours"], days),
            "actual_ex_post_winners_only_reference": summarize(
                [row for row in rows if row["net_usd"] > 0], days),
            "DA_only_ex_post_winners_only_reference": summarize(
                [row for row in da if row["net_usd"] > 0], days),
            "DA_plus_EXT_ex_post_winners_only_reference": summarize(
                [row for row in da_ext if row["net_usd"] > 0], days),
        }
    return {
        "schema": "deb20261209_portfolio_net_capacity_v1",
        "window": {"start": WINDOW_START, "end": WINDOW_END, "close_day_tz": "America/New_York"},
        "source": {"db": str(db_path), "ledger": str(ledger_path), "audit": str(audit_path)},
        "status": "OK_RESEARCH_ACCOUNTING" if identity["passed"] else "FIDELITY_FAIL",
        "identity_audit": identity,
        "excluded": excluded,
        "exit_ledger_coverage": exit_ledger_coverage(ledger_path, rows),
        "capacity_attribution": audit_capacity(audit_path, rows),
        "scenarios": scenarios,
        "disclosures": [
            "USD；净额=pnl_net优先，否则realized_pnl-fees_est；fees_est是估算，非全成本实盘利润",
            "按ET平仓日；20个本地交易日包含零成交日；不含未平仓MTM",
            "DA-only/DA+EXT为实际成交子集，不是删除EXT后重跑DA的反事实",
            "winners-only只删除既有亏损成交，不增加仓位，故是同约束事后可行参考；不是事前策略或全系统上界",
            "容量挤占的真实DA-only反事实缺少容量时点可成交退出证据，净调整=None，不填零",
            "工程优化收益不记入此表；所有结果不产生REAL、加仓或放宽风控授权",
        ],
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "| 场景 | n | 净USD | 日均净USD | ≥$100日/20 | 最差日USD | 日SD | MDE80 USD/日 | 剔最大单笔后日均 | 剔最佳日后日均 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, stats in report["scenarios"].items():
        lines.append(
            f"| {name} | {stats['n_trades']} | {stats['net_usd']:.2f} | "
            f"{stats['daily_mean_net_usd']:.4f} | {stats['days_net_ge_100']}/20 | "
            f"{stats['worst_day']['net_usd']:.2f} | {stats['daily_sd_usd']:.2f} | "
            f"{stats['mde80_usd_per_day']:.2f} | "
            f"{stats['ex_top_trade_daily_mean_net_usd']:.4f} | "
            f"{stats['ex_best_day_daily_mean_net_usd']:.4f} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = build_report(args.db, args.ledger, args.audit)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(render_markdown(report))
    print(json.dumps({key: report[key] for key in (
        "status", "identity_audit", "exit_ledger_coverage", "capacity_attribution"
    )}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "OK_RESEARCH_ACCOUNTING" else 2


if __name__ == "__main__":
    raise SystemExit(main())
