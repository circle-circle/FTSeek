#!/usr/bin/env python3
"""UBER trade 2023 出场补账 (2026-12-12, 用户批准; UBER 31秒往返事件修复批).

事件: 2026-12-11 09:54 ET 组合止损 FLAT_ALL 平 UBER SHORT 64, LIMIT 8459447 撤单,
MARKET 兜底 8459448 成交@60.58 但未注册 OrderTracker → 出场未入账 → 无推送;
PositionSync 误判幽灵删仓位行, trade 2023 孤儿未平 (幻影由 preflight fail-closed 遏制).

本脚本: 券商历史订单现查核验 (fail-closed) → 补录出场 (幂等) → 审计元数据 →
可选 hub 补推 TRADE_EXIT。默认 dry-run; --apply 先 sqlite backup 在线备份。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

DB = REPO / "data" / "ftseek_us.db"
TRADE_ID = 2023
ENTRY_ORDER = "8459444"
EXIT_ORDER = "8459448"
CANCELLED_ORDER = "8459447"
EXIT_REASON = "PORTFOLIO_DRAWDOWN_HARD_STOP"


def broker_evidence() -> dict:
    from futu import OpenSecTradeContext, TrdEnv, TrdMarket, RET_OK
    ctx = OpenSecTradeContext(host="127.0.0.1", port=11111, filter_trdmarket=TrdMarket.US)
    try:
        ret, data = ctx.history_order_list_query(
            start="2026-12-11", end="2026-12-11", trd_env=TrdEnv.SIMULATE, acc_id=19930823)
        if ret != RET_OK:
            raise RuntimeError(f"券商查询失败: {data}")
        rows = {str(r["order_id"]): r for r in data.to_dict("records")
                if str(r["order_id"]) in (ENTRY_ORDER, EXIT_ORDER, CANCELLED_ORDER)}
        for oid in (ENTRY_ORDER, EXIT_ORDER, CANCELLED_ORDER):
            if oid not in rows:
                raise RuntimeError(f"券商证据缺失订单 {oid} — fail-closed 不补账")
        e, x, c = rows[ENTRY_ORDER], rows[EXIT_ORDER], rows[CANCELLED_ORDER]
        if not (e["order_status"] == "FILLED_ALL" and x["order_status"] == "FILLED_ALL"
                and c["order_status"] == "CANCELLED_ALL" and float(c["dealt_qty"]) == 0
                and float(e["dealt_qty"]) == 64 and float(x["dealt_qty"]) == 64
                and e["trd_side"] == "SELL" and x["trd_side"] == "BUY"):
            raise RuntimeError("券商订单状态/方向/数量与事件记录不符 — fail-closed")
        return {"entry_price": float(e["dealt_avg_price"]),
                "exit_price": float(x["dealt_avg_price"]),
                "exit_time_et": str(x["updated_time"]),
                "qty": float(x["dealt_qty"])}
    finally:
        ctx.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--push", action="store_true", help="补账成功后经 hub 补推 TRADE_EXIT")
    args = ap.parse_args()

    ev = broker_evidence()
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM trade_records WHERE id=?", (TRADE_ID,)).fetchone()
    conn.close()
    if row is None:
        print(f"trade {TRADE_ID} 不存在"); return 1
    if row["exit_time"]:
        print(json.dumps({"status": "ALREADY_BOOKED", "exit_time": row["exit_time"]}, ensure_ascii=False))
        return 0
    if row["symbol"] != "US.UBER" or row["direction"] != "SHORT" or float(row["quantity"]) != ev["qty"]:
        print("trade 行与券商证据不符 — fail-closed"); return 1

    from app.execution.fee_model import estimate_round_trip
    entry_price = float(row["entry_price"])
    qty = ev["qty"]
    fees = estimate_round_trip(qty, entry_price, ev["exit_price"], "SHORT",
                               trade_date="2026-12-11", exit_date="2026-12-11")
    realized = round((entry_price - ev["exit_price"]) * qty, 4)  # SHORT
    net = round(realized - fees["total"], 4)
    notional = entry_price * qty
    pnl_pct = round(net / notional * 100, 4)
    entry_dt = datetime.fromisoformat(row["entry_time"])
    exit_dt = datetime.fromisoformat(ev["exit_time_et"]).replace(tzinfo=entry_dt.tzinfo)
    holding_hours = round((exit_dt - entry_dt).total_seconds() / 3600, 4)
    exit_time_iso = exit_dt.isoformat()

    plan = {"trade_id": TRADE_ID, "exit_price": ev["exit_price"], "exit_time": exit_time_iso,
            "exit_reason": EXIT_REASON, "close_futu_order_id": EXIT_ORDER,
            "realized_pnl": realized, "fees_est": fees["total"], "pnl_net": net,
            "pnl_pct": pnl_pct, "holding_hours": holding_hours,
            "fee_breakdown": fees, "apply": args.apply}
    print(json.dumps(plan, ensure_ascii=False, indent=1))
    if not args.apply:
        return 0

    backup = REPO / "data" / "backups" / f"pre_uber2023_repair_{datetime.now():%Y%m%d_%H%M%S}.db"
    backup.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    dst = sqlite3.connect(str(backup))
    src.backup(dst); dst.close(); src.close()

    meta = json.loads(row["metadata_json"] or "{}")
    meta["exit_price_source"] = "broker_history_backfill"
    meta["exit_backfill_order_id"] = EXIT_ORDER
    meta["exit_repair_20261212"] = {
        "reason": "FLAT_ALL MARKET 兜底单未注册 OrderTracker → 出场未入账 (用户批准补账)",
        "cancelled_limit_order": CANCELLED_ORDER,
        "broker_evidence": ev,
        "original": {"exit_time": None, "exit_price": None, "exit_reason": row["exit_reason"],
                     "pnl_pct": row["pnl_pct"]},
        "mfe_mae_note": "幻影窗口未追踪, mfe/mae 保持 0 不伪造",
        "backup": str(backup),
    }
    w = sqlite3.connect(str(DB), timeout=30)
    w.execute("PRAGMA busy_timeout=30000")
    w.execute("""UPDATE trade_records SET exit_time=?, exit_price=?, exit_reason=?,
                 close_futu_order_id=?, realized_pnl=?, fees_est=?, pnl_net=?, pnl_pct=?,
                 holding_hours=?, metadata_json=? WHERE id=? AND (exit_time IS NULL OR exit_time='')""",
              (exit_time_iso, ev["exit_price"], EXIT_REASON, EXIT_ORDER, realized,
               fees["total"], net, pnl_pct, holding_hours,
               json.dumps(meta, ensure_ascii=False), TRADE_ID))
    w.commit()
    changed = w.execute("SELECT changes()").fetchone()[0]
    w.close()
    print(json.dumps({"status": "BOOKED" if changed else "NO_CHANGE", "rows": changed}, ensure_ascii=False))

    if args.push and changed:
        from app.push import get_push_hub, PushMessage, Level, Category
        hub = get_push_hub()
        try:
            ok = hub.push(PushMessage(
                title="US.UBER 平仓补录 (组合止损)",
                body=(f"SHORT 64 股 入${entry_price} → 出${ev['exit_price']} "
                      f"(09:54:46 ET MARKET 兜底 8459448)\n"
                      f"触发: 组合回撤 −4.29% 硬停 FLAT_ALL\n"
                      f"净 PnL: ${net:+.2f} (毛 {realized:+.2f} − 费 {fees['total']:.2f})\n"
                      f"注: 原出场链断裂未入账, 本次为券商证据补录 (延迟推送)"),
                level=Level.NORMAL, category=Category.TRADE_EXIT,
                dedup_key=f"uber2023:exit_repair:{exit_time_iso}"), sync=True)
            print(json.dumps({"push_sent": ok}, ensure_ascii=False))
        finally:
            hub.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())