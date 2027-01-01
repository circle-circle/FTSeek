#!/usr/bin/env python3
"""RFC-188 分段落袋线影子结算器（record-only，严格配对）。

预注册经济判据不改：主桶严格配对 primary.paired_n>=120 或前向满 2 周
（2026-12-02 样本轴澄清：n 分支与注册表 count_mode 同分母，只收紧不放宽；
小样本走时间分支的 PASS 不构成转正证据，见 underpowered_n_lt_30 披露）；
主桶为真实 SL_BREAKEVEN 且 DB mfe_pct∈[0.3,0.8)（百分比）；反事实净 bps
均值>=8、相对真实同批 delta>=5bps；全样本 MAE>=2% 占比升幅<=10pp；
反事实净额<=真实或 top1 标的贡献>50% 则 KILL。

仪器纪律（2026-12-02 修复）：
  * 只有带正整数 trade_id 的行可进入裁决；旧行、空 symbol、坏行只计数隔离。
  * 同一 trade_id 跨日仍是一仓；DB 以 id 精确连接并核 symbol/entry/source。
  * 影子在真实出场前未破线且真实价也未越最终线 => CENSORED，禁止伪记 Δ=0。
  * MAE 护栏只消费有完整影子观测的已平仓配对；缺 MAE/净额/后续路径不会毕业。

本脚本只读 SQLite mode=ro，仅写指定 JSON 产物；不下单、不改交易行为。
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
SHADOW = REPO / "data/shadow/exit_staging_shadow.jsonl"
DB = REPO / "data/ftseek_us.db"
OUT = REPO / "data/shadow/exit_staging_shadow_settle.json"
ET = ZoneInfo("America/New_York")
N_TARGET = 120
TWO_WEEKS_DAYS = 14
MIN_PRIMARY_BPS = 8.0
MIN_EDGE_BPS = 5.0
MAX_MAE_INCREASE_PP = 10.0
TARGET_MFE_MIN_PCT = 0.3
TARGET_MFE_MAX_PCT = 0.8


def _timestamp(value):
    return datetime.fromisoformat(str(value)).astimezone(ET)


def _trade_id(value):
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed > 0 else None


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _net_usd(row):
    """净值 SSOT: pnl_net 优先；旧行才回退 realized_pnl-fees_est。"""
    net = _number(row.get("pnl_net"))
    if net is not None:
        return net
    gross = _number(row.get("realized_pnl"))
    fees = _number(row.get("fees_est"))
    return gross - fees if gross is not None and fees is not None else None


def _day_clustered_delta_stats(primary_rows):
    """主桶 Δbps 的日聚类描述统计（只披露不确定性，不参与机械门）。

    同一交易日多仓共享行情/制度状态，逐仓 iid 的 se 会低估不确定性。
    按入场日聚类，CR0 方差 + k/(k-1) 有限样本修正：
        score_g = Σ_i(x_i − mean)；var = k/(k−1) · Σ_g score_g² / n²
    CI80 = mean ± 1.2816·se；MDE80 = 2.8016·se（z_.975+z_.80，仓库既有口径）。
    缺 day/值、n<2、聚类数 k<2 或 se<=0 ⇒ None（fail-close，不编造）。
    """
    values = []
    for row in primary_rows:
        day = row.get("day")
        delta = _number(row.get("delta_bps"))
        if not day or delta is None:
            return None
        values.append((str(day), delta))
    n = len(values)
    if n < 2:
        return None
    clusters = defaultdict(list)
    for day, delta in values:
        clusters[day].append(delta)
    k = len(clusters)
    if k < 2:
        return None
    mu = sum(delta for _, delta in values) / n
    score_sq = sum((sum(deltas) - len(deltas) * mu) ** 2
                   for deltas in clusters.values())
    var = (k / (k - 1)) * score_sq / (n * n)
    if var <= 0:
        return None
    se = math.sqrt(var)
    return {"n_days": k, "se": se, "t": mu / se,
            "ci80": [mu - 1.2816 * se, mu + 1.2816 * se],
            "mde80": 2.8016 * se}


def _shadow_segments(path: Path):
    """按原单文件的 legacy→hot 顺序列出分段；写侧仍只写热文件。"""
    archive = path.parent / "archive"
    legacy = sorted(archive.glob(f"{path.stem}_legacy-202611*.jsonl"))
    return [*legacy, path]


def _iter_shadow_lines(path: Path):
    """逐行拼接冻结 legacy 段和热段，保持拆分前单文件的行序与空行。"""
    for segment in _shadow_segments(path):
        with segment.open(encoding="utf-8") as handle:
            yield from handle


def load_positions(path: Path):
    """流式读取热段及 202611 legacy 归档；返回 ({trade_id: rows}, intake)。

    归档按文件名排序后先于热段读取，与原单文件的时间顺序一致；无身份行
    绝不冒充独立仓，归档也不会被截断或跳过。
    """
    positions = defaultdict(list)
    intake = defaultdict(int)
    legacy_keys = set()
    for line in _iter_shadow_lines(path):
        if not line.strip():
            continue
        intake["rows_total"] += 1
        try:
            row = json.loads(line)
            symbol = str(row.get("symbol") or "").strip()
            entry = _number(row.get("entry"))
            initial = _number(row.get("initial_sl"))
            current = _number(row.get("cur"))
            direction = str(row.get("direction") or "").upper()
            ts = _timestamp(row.get("ts"))
            if (not symbol or entry is None or entry <= 0 or initial is None
                    or initial <= 0 or current is None or current < 0
                    or direction not in ("LONG", "SHORT")):
                raise ValueError("invalid symbol/price/direction")
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            intake["rows_invalid"] += 1
            continue
        trade_id = _trade_id(row.get("trade_id"))
        if trade_id is None:
            intake["rows_legacy_no_trade_id"] += 1
            legacy_keys.add((symbol, round(entry, 4), ts.date().isoformat()))
            continue
        row["_parsed_ts"] = ts
        row["trade_id"] = trade_id
        positions[trade_id].append(row)
        intake["rows_identified"] += 1
    for rows in positions.values():
        rows.sort(key=lambda item: item["_parsed_ts"])
    intake["legacy_position_keys_diagnostic_only"] = len(legacy_keys)
    intake["identified_positions"] = len(positions)
    return dict(positions), dict(intake)


def match_actual(conn, trade_id: int, symbol: str, entry: float):
    """身份精确配对；身份冲突显式排除，不退回模糊价格匹配。"""
    row = conn.execute(
        """SELECT id,symbol,direction,source_type,quantity,entry_price,exit_price,
                  exit_reason,realized_pnl,pnl_net,fees_est,entry_time,exit_time,mfe_pct,mae_pct
           FROM trade_records WHERE id=?""", (trade_id,)).fetchone()
    if row is None:
        return None, "trade_id_not_found"
    actual = dict(row)
    actual_entry = _number(actual.get("entry_price"))
    if actual["symbol"] != symbol:
        return None, "identity_symbol_mismatch"
    if actual_entry is None or actual_entry <= 0 or abs(actual_entry - entry) / actual_entry > 0.0001:
        return None, "identity_entry_mismatch"
    if actual.get("source_type") not in ("PLAYBOOK_SIM", "PLAYBOOK_LIVE"):
        return None, "unexpected_source_type"
    return actual, None


def bps(direction: str, entry: float, exit_price: float) -> float:
    move = exit_price - entry if direction == "LONG" else entry - exit_price
    return move / entry * 10000.0


def counterfactual(rows: list[dict], actual=None):
    """ratchet 后找首次破线；真实出场后路径不可得时返回 censored。"""
    direction = rows[0]["direction"]
    entry = float(rows[0]["entry"])
    initial = float(rows[0]["initial_sl"])
    exit_ts = None
    if actual and actual.get("exit_time"):
        try:
            exit_ts = _timestamp(actual["exit_time"])
        except (TypeError, ValueError):
            exit_ts = None
    line = initial
    armed = False
    peak = 0.0
    observed_rows = []
    for row in rows:
        if exit_ts is not None and row["_parsed_ts"] > exit_ts:
            continue
        observed_rows.append(row)
        peak = max(peak, float(row.get("peak_pct") or 0.0))
        staged = float(row["staged_sl"])
        line = max(line, staged) if direction == "LONG" else min(line, staged)
        better = line > initial + 1e-9 if direction == "LONG" else line < initial - 1e-9
        armed = armed or better
        if not armed:
            continue
        current = float(row["cur"])
        hit = current <= line + 1e-9 if direction == "LONG" else current >= line - 1e-9
        if hit:
            return {"status": "fired", "cf_exit": line, "cf_ts": row["ts"],
                    "cf_stage": row["stage"], "price_at_hit": current,
                    "snapshot_gap_pct": abs((current - line) / line) * 100.0,
                    "peak_pct": peak, "cf_mae_pct": _number(row.get("mae_pct"))}
    result = {"status": "open" if actual is None or not actual.get("exit_price") else "censored",
              "cf_exit": None, "cf_ts": None,
              "cf_stage": observed_rows[-1]["stage"] if observed_rows else rows[-1]["stage"],
              "armed": armed, "final_line": line, "peak_pct": peak,
              "cf_mae_pct": None}
    # 最小假设仅在真实出场价已经越过最终 ratchet 线时成立：反事实最迟
    # 也会在真实出场时刻按该线退出；否则真实 BE 后的路径被截断，必须 censored。
    if actual and actual.get("exit_price") and armed and line:
        actual_exit = float(actual["exit_price"])
        beyond = actual_exit <= line + 1e-9 if direction == "LONG" else actual_exit >= line - 1e-9
        if beyond:
            result.update(status="actual_crossing", cf_exit=line,
                          cf_ts=actual.get("exit_time"), cf_source="actual_crossing",
                          cf_mae_pct=_number(actual.get("mae_pct")))
    return result


def build_report(conn, positions, intake, now=None):
    now = now or datetime.now(ET)
    details = []
    identity_errors = defaultdict(int)
    for trade_id, rows in sorted(positions.items()):
        symbol = rows[0]["symbol"]
        direction = rows[0]["direction"]
        entry = float(rows[0]["entry"])
        identities = {(str(row.get("symbol") or ""), str(row.get("direction") or ""),
                       round(float(row["entry"]), 4)) for row in rows}
        if len(identities) != 1:
            actual, identity_error = None, "intra_position_identity_conflict"
        else:
            actual, identity_error = match_actual(conn, trade_id, symbol, entry)
        if identity_error:
            identity_errors[identity_error] += 1
        cf = counterfactual(rows, actual)
        record = {
            "trade_id": trade_id, "decision_id": rows[-1].get("decision_id"),
            "symbol": symbol, "direction": direction, "entry": entry,
            "day": rows[0]["_parsed_ts"].date().isoformat(), "n_rows": len(rows),
            "max_stage": max(row["stage"] for row in rows),
            "peak_pct": round(cf["peak_pct"], 4), "cf_status": cf["status"],
            "cf_stage": cf["cf_stage"], "cf_exit": cf["cf_exit"],
            "cf_bps": None, "actual_exit": None, "actual_bps": None,
            "actual_net_usd": None, "actual_net_bps": None,
            "cf_net_usd": None, "cf_net_bps": None,
            "delta_bps": None, "delta_net_usd": None, "actual_reason": None,
            "actual_mfe_pct": None, "actual_mae_pct": None,
            "cf_mae_pct": cf.get("cf_mae_pct"), "identity_error": identity_error,
        }
        if actual is None:
            details.append(record)
            continue
        record["actual_reason"] = actual.get("exit_reason")
        record["actual_mfe_pct"] = _number(actual.get("mfe_pct"))
        record["actual_mae_pct"] = _number(actual.get("mae_pct"))
        if not actual.get("exit_price"):
            details.append(record)
            continue
        actual_exit = float(actual["exit_price"])
        quantity = _number(actual.get("quantity")) or 0.0
        actual_net = _net_usd(actual)
        actual_notional = entry * quantity
        record.update(actual_exit=actual_exit,
                      actual_bps=round(bps(direction, entry, actual_exit), 4),
                      actual_net_usd=actual_net)
        if actual_net is not None and actual_notional > 0:
            record["actual_net_bps"] = round(actual_net / actual_notional * 10000.0, 4)
        if cf["cf_exit"] is not None:
            cf_exit = float(cf["cf_exit"])
            delta_bps = bps(direction, entry, cf_exit) - record["actual_bps"]
            record.update(cf_bps=round(bps(direction, entry, cf_exit), 4),
                          delta_bps=round(delta_bps, 4))
            if actual_net is not None and quantity > 0:
                sign = 1.0 if direction == "LONG" else -1.0
                delta_net = sign * quantity * (cf_exit - actual_exit)
                cf_net = actual_net + delta_net
                record.update(delta_net_usd=round(delta_net, 4),
                              cf_net_usd=round(cf_net, 4),
                              cf_net_bps=round(record["actual_net_bps"] + delta_bps, 4))
        details.append(record)

    closed = [row for row in details if row["delta_bps"] is not None]
    all_net = [row for row in closed if row["delta_net_usd"] is not None]
    target = [row for row in details
              if row["actual_reason"] == "SL_BREAKEVEN"
              and row["actual_mfe_pct"] is not None
              and TARGET_MFE_MIN_PCT <= row["actual_mfe_pct"] < TARGET_MFE_MAX_PCT]
    primary = [row for row in target if row["cf_net_bps"] is not None]
    primary_deltas = [row["delta_bps"] for row in primary]
    primary_cf_net = [row["cf_net_bps"] for row in primary]
    primary_actual_net_usd = sum(row["actual_net_usd"] for row in primary)
    primary_cf_net_usd = sum(row["cf_net_usd"] for row in primary)

    by_symbol = defaultdict(float)
    for row in primary:
        by_symbol[row["symbol"]] += row["delta_net_usd"]
    total_delta_usd = sum(by_symbol.values())
    top1_symbol = max(by_symbol, key=by_symbol.get) if by_symbol else None
    top1_share = (by_symbol[top1_symbol] / total_delta_usd
                  if top1_symbol is not None and total_delta_usd > 0 else None)

    mae_pairs = [row for row in closed
                 if row["actual_mae_pct"] is not None and row["cf_mae_pct"] is not None]
    actual_mae_share = (sum(row["actual_mae_pct"] >= 2.0 for row in mae_pairs) / len(mae_pairs)
                        if mae_pairs else None)
    cf_mae_share = (sum(row["cf_mae_pct"] >= 2.0 for row in mae_pairs) / len(mae_pairs)
                    if mae_pairs else None)
    mae_increase_pp = ((cf_mae_share - actual_mae_share) * 100.0
                       if mae_pairs else None)

    first_ts = min((rows[0]["_parsed_ts"] for rows in positions.values()), default=None)
    elapsed_days = (now.astimezone(ET).date() - first_ts.date()).days if first_ts else 0
    # 样本轴与注册表 count_mode=json_key:primary.paired_n 同分母（只收紧）：
    # 全 closed 够数不再放行；时间分支保留 RFC §5 预注册原文，小 n 须披露。
    sample_gate = len(primary) >= N_TARGET or elapsed_days >= TWO_WEEKS_DAYS
    target_censored = sum(row["delta_bps"] is None for row in target)
    all_censored = sum(row["cf_status"] == "censored" for row in details)
    instrument_complete = (
        bool(closed) and bool(target) and not identity_errors and target_censored == 0
        and len(primary) == len(target) and len(mae_pairs) == len(closed)
        and all_censored == 0
    )
    if not details:
        verdict = "INSTRUMENT_RESET"
    elif not sample_gate:
        verdict = "KEEP_SAMPLING"
    elif not instrument_complete:
        verdict = "INSTRUMENT_INCOMPLETE"
    else:
        verdict = "READY_TO_ADJUDICATE"

    criteria = {
        "sample": sample_gate,
        "primary_cf_net_bps_mean>=8": bool(primary_cf_net) and mean(primary_cf_net) >= MIN_PRIMARY_BPS,
        "paired_delta_bps_mean>=5": bool(primary_deltas) and mean(primary_deltas) >= MIN_EDGE_BPS,
        "cf_net_usd>actual": bool(primary) and primary_cf_net_usd > primary_actual_net_usd,
        "top1_share<=50%": top1_share is not None and top1_share <= 0.5,
        "mae_increase<=10pp": mae_increase_pp is not None and mae_increase_pp <= MAX_MAE_INCREASE_PP,
        "instrument_complete": instrument_complete,
    }
    mechanical_result = None
    if verdict == "READY_TO_ADJUDICATE":
        if primary and (primary_cf_net_usd <= primary_actual_net_usd
                        or (top1_share is not None and top1_share > 0.5)):
            mechanical_result = "KILLED"
        elif all(criteria[key] for key in (
                "primary_cf_net_bps_mean>=8", "paired_delta_bps_mean>=5",
                "cf_net_usd>actual", "top1_share<=50%", "mae_increase<=10pp")):
            mechanical_result = "PASS"
        else:
            mechanical_result = "NOT_MET"

    summary = {
        "n_positions": len(details), "n_closed": len(closed), "n_open": sum(
            row["cf_status"] == "open" for row in details),
        "n_rows": intake.get("rows_identified", 0), "cf_fired": sum(
            row["cf_status"] == "fired" for row in details),
        "censored_n": all_censored, "identity_errors": dict(identity_errors),
        "elapsed_calendar_days": elapsed_days, "sample_gate": sample_gate,
        "instrument_complete": instrument_complete,
        "delta_mean_bps": round(mean([row["delta_bps"] for row in closed]), 4) if closed else None,
        "delta_median_bps": round(median([row["delta_bps"] for row in closed]), 4) if closed else None,
        "delta_net_usd": round(sum(row["delta_net_usd"] for row in all_net), 4) if all_net else None,
        "top1_share": round(top1_share, 4) if top1_share is not None else None,
        "top1_symbol": top1_symbol, "verdict": verdict,
        "mechanical_result": mechanical_result,
    }
    cluster = _day_clustered_delta_stats(primary)
    primary_summary = {
        "target_n": len(target), "paired_n": len(primary),
        "censored_n": target_censored,
        "net_missing_n": sum(row["cf_net_bps"] is None and row["delta_bps"] is not None for row in target),
        "actual_net_bps_mean": round(mean([row["actual_net_bps"] for row in primary]), 4) if primary else None,
        "cf_net_bps_mean": round(mean(primary_cf_net), 4) if primary else None,
        "delta_bps_mean": round(mean(primary_deltas), 4) if primary else None,
        "actual_net_usd": round(primary_actual_net_usd, 4) if primary else None,
        "cf_net_usd": round(primary_cf_net_usd, 4) if primary else None,
        "delta_net_usd": round(total_delta_usd, 4) if primary else None,
        "delta_bps_day_clustered_n_days": cluster["n_days"] if cluster else None,
        "delta_bps_day_clustered_se": round(cluster["se"], 4) if cluster else None,
        "delta_bps_day_clustered_ci80": ([round(cluster["ci80"][0], 4),
                                          round(cluster["ci80"][1], 4)]
                                         if cluster else None),
        "delta_bps_day_clustered_mde80": round(cluster["mde80"], 4) if cluster else None,
        "delta_bps_day_clustered_t": round(cluster["t"], 4) if cluster else None,
        "underpowered_n_lt_30": len(primary) < 30,
        "statistical_note": "日聚类统计仅描述不确定性，不是毕业门；n<30 或跨日<2 时"
                            "时间分支 PASS 不得读作转正证据（CI/MDE 见上，缺值=None）。",
    }
    guardrail = {
        "evaluable_n": len(mae_pairs), "closed_n": len(closed),
        "actual_mae_ge_2_pct_share": actual_mae_share,
        "cf_mae_ge_2_pct_share": cf_mae_share,
        "increase_pp": mae_increase_pp,
        "note": "cf_mae 来自 record-only 快照的累计观察值；缺值不补 0，不完整不得毕业。",
    }
    criteria_definition = {
        "n_target": N_TARGET, "two_weeks_days": TWO_WEEKS_DAYS,
        "sample_axis": "primary.paired_n",
        "sample": "primary.paired_n>=n_target 或前向>=two_weeks_days（先到为准）；"
                  "n 分支与注册表计数轴同分母（2026-12-02 澄清，只收紧）",
        "primary_min_bps": MIN_PRIMARY_BPS, "edge_min_bps": MIN_EDGE_BPS,
        "target": "actual SL_BREAKEVEN and DB mfe_pct in [0.3,0.8) percent",
        "mae_max_increase_pp": MAX_MAE_INCREASE_PP,
        "kill": "primary cf net USD <= actual or top1 symbol share >50%",
    }
    return {"schema": "rfc188_staged_lock_settle_v2",
            "generated_at": now.astimezone(ET).isoformat(), "criteria": criteria_definition,
            "intake": intake, "summary": summary, "primary": primary_summary,
            "mae_guardrail": guardrail, "criteria_results": criteria,
            "positions": details}


def main(shadow=SHADOW, db=DB, out=OUT) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--shadow", type=Path, default=shadow)
    parser.add_argument("--db", type=Path, default=db)
    parser.add_argument("--out", type=Path, default=out)
    args = parser.parse_args()
    if not args.shadow.exists():
        print(f"影子文件不存在: {args.shadow}", file=sys.stderr)
        return 2
    positions, intake = load_positions(args.shadow)
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        report = build_report(conn, positions, intake)
    finally:
        conn.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.out.with_suffix(args.out.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(args.out)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    summary = report["summary"]
    primary = report["primary"]
    print("== RFC-188 分段落袋线影子结算 v2 ==")
    print(f"原始行 {intake.get('rows_total', 0)}；隔离坏行 {intake.get('rows_invalid', 0)}、"
          f"无身份旧行 {intake.get('rows_legacy_no_trade_id', 0)}")
    print(f"有效独立仓 {summary['n_positions']}（可结算 {summary['n_closed']} / "
          f"开放 {summary['n_open']} / censored {summary['censored_n']}）")
    print(f"主桶 target={primary['target_n']} paired={primary['paired_n']}；"
          f"cf净均值={primary['cf_net_bps_mean']}bps；Δ均值={primary['delta_bps_mean']}bps")
    print(f"样本轴=primary.paired_n；underpowered(<30)={primary['underpowered_n_lt_30']}；"
          f"日聚类CI80={primary['delta_bps_day_clustered_ci80']} "
          f"MDE80={primary['delta_bps_day_clustered_mde80']}")
    print(f"样本门={summary['sample_gate']} 仪器完整={summary['instrument_complete']} "
          f"state={summary['verdict']} result={summary['mechanical_result']}")
    print(f"产物: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
