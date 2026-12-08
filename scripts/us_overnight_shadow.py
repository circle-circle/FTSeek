#!/usr/bin/env python3
"""美股夜盘影子 (record-only, 零下单, 零生产库写入).

为什么存在: Futu 已支持夜盘 (数据面 overnight_* 快照 + get_us_overnight_rank),
但 **SIM 硬拒夜盘下单** (实测 "模拟交易暂不支持夜盘时段") ⇒ 现阶段只能攒读数,
不能攒成交. 12/6 交易所级夜盘 (Nasdaq GTH / NYSE Arca 21:00-04:00 ET) 上线后,
流动性来源会从券商 ATS 变成交易所, 前 12/6 读数与后 12/6 读数不可混算 —— 本影子
按日期分文件, 天然分开.

写什么 (每 tick 每标的追加一行；消费方若需每 symbol 最新值，须按 ts 去重):
  overnight_price/high/low/volume/turnover/change_rate/amplitude,
  prev_close / RTH close / after_price / spread / 时段边界快照；
  session_date=采集会话分桶，trade_date=交易所官方交易日，market_structure=制度标签。

用法:
  PYTHONPATH=. venv/bin/python3.11 scripts/us_overnight_shadow.py [--top 40] [--dry]
  --dry 仅不写文件，仍会拉起 OpenD 拉取只读行情。
开关: US_OVERNIGHT_SHADOW=false 关闭。US_OVERNIGHT_START 可显式覆盖起点；
  未覆盖时 2026-12-06 起自动使用 21:00（此前 ATS 旧制为 20:00）。
回滚: 删本脚本 + cron 行.
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "shadow" / "us_overnight"
ET = ZoneInfo("America/New_York")
WATCH = ["US.NVDA", "US.SPY", "US.AAPL", "US.TSLA", "US.AMD", "US.AMZN"]
EXCHANGE_OVERNIGHT_START_DATE = date(2026, 12, 6)
EXCHANGE_OVERNIGHT_START = "21:00"
LEGACY_OVERNIGHT_START = "20:00"


def _enabled():
    return str(os.getenv("US_OVERNIGHT_SHADOW", "true")).strip().lower() not in ("0", "false", "no")


def _now_et():
    return datetime.now(ET)


def _local_holidays():
    """纯本地假日常量，不调用 Futu 日历单例。"""
    from app.playbook.shadow_tracker import US_MARKET_HOLIDAYS_2026
    from app.utils.holiday_calendar import US_HOLIDAYS
    holidays = {date.fromisoformat(str(value)) for value in US_MARKET_HOLIDAYS_2026}
    return holidays | {value for value in US_HOLIDAYS if value.year != 2026}


def _is_trading_date(value, holidays):
    return value.weekday() < 5 and value not in holidays


def in_window(now_et, start_hhmm, holidays=None):
    """周日至周四晚→下一交易日 04:00 ET；周末/假日不采。"""
    try:
        sh, sm = [int(x) for x in start_hhmm.split(":")]
    except Exception:
        sh, sm = 20, 0
    holidays = _local_holidays() if holidays is None else holidays
    m = now_et.hour * 60 + now_et.minute
    start = sh * 60 + sm
    end = 4 * 60
    if m >= start:
        return _is_trading_date(now_et.date() + timedelta(days=1), holidays)
    if m < end:
        return _is_trading_date(now_et.date(), holidays)
    return False


def _session_date(now_et, start_hhmm):
    """跨午夜样本归到启动夜盘的 ET 日期，避免同一 session 拆两个文件。"""
    try:
        sh, sm = [int(x) for x in start_hhmm.split(":")]
    except Exception:
        sh, sm = 20, 0
    if now_et.hour * 60 + now_et.minute >= sh * 60 + sm:
        return now_et.date()
    return now_et.date() - timedelta(days=1)


def default_window_start(now_et):
    """按采集会话所属日期自动切换交易所新制；午夜后不回退旧制。"""
    session_date = _session_date(now_et, LEGACY_OVERNIGHT_START)
    return (EXCHANGE_OVERNIGHT_START
            if session_date >= EXCHANGE_OVERNIGHT_START_DATE else LEGACY_OVERNIGHT_START)


def official_trade_date(now_et, start_hhmm, holidays=None):
    """返回交易所官方交易日；只有实际处于夜盘窗口时才返回日期。"""
    if not in_window(now_et, start_hhmm, holidays):
        return None
    if now_et.hour * 60 + now_et.minute < 4 * 60:
        return now_et.date()
    return now_et.date() + timedelta(days=1)


def market_structure_for(now_et):
    """扩容前后制度标签；禁止把 ATS 与交易所级夜盘样本混算。"""
    return ("exchange_overnight"
            if _session_date(now_et, EXCHANGE_OVERNIGHT_START) >= EXCHANGE_OVERNIGHT_START_DATE
            else "ats_overnight")


def load_open_us_symbols(db_paths=None):
    """只读加入 SIM/LIVE 实际持仓；失败只影响观察覆盖并显式告警。"""
    if db_paths is None:
        try:
            from app.core.paths import get_trade_records_db_for_arm
            db_paths = [get_trade_records_db_for_arm(arm) for arm in ("sim", "real")]
        except Exception as error:
            print(f"[overnight_shadow] 持仓DB路径解析失败: {error}", file=sys.stderr)
            return []
    symbols = set()
    seen_paths = set()
    for raw_path in db_paths or []:
        path = Path(raw_path).resolve()
        if path in seen_paths or not path.exists():
            continue
        seen_paths.add(path)
        conn = None
        try:
            conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            conn.execute("PRAGMA query_only=ON")
            rows = conn.execute(
                "SELECT DISTINCT symbol FROM trade_records "
                "WHERE source_type IN ('PLAYBOOK_SIM','PLAYBOOK_LIVE') "
                "AND (exit_time IS NULL OR exit_time='')").fetchall()
            symbols.update(str(row[0]) for row in rows
                           if str(row[0] or "").startswith("US."))
            # 手动 REAL 仓不要求存在未平 trade_record；券商同步快照是该臂的补充真值。
            # 只用最新快照日的非零美股仓，open_positions 的 size=0 手动壳不作数量真值。
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "live_position_snapshots" in tables:
                latest_day = conn.execute(
                    "SELECT MAX(snapshot_date) FROM live_position_snapshots WHERE market='US'"
                ).fetchone()[0]
                if latest_day:
                    manual_rows = conn.execute(
                        "SELECT symbol FROM live_position_snapshots "
                        "WHERE market='US' AND snapshot_date=? AND qty>0", (latest_day,)).fetchall()
                    symbols.update(str(row[0]) for row in manual_rows
                                   if str(row[0] or "").startswith("US."))
        except Exception as error:
            print(f"[overnight_shadow] 持仓只读覆盖失败 {path.name}: {error}", file=sys.stderr)
        finally:
            if conn is not None:
                conn.close()
    return sorted(symbols)


def maybe_write_da_input(path, now_et, out_dir=None):
    """最后一轮快照落盘后派生 DA 影子摘要；失败不影响原始采集。"""
    if not (now_et.hour == 3 and now_et.minute >= 55):
        return None
    try:
        from scripts.us_overnight_da_input import DEFAULT_OUT_DIR, _write_atomic, evaluate_file
        result = evaluate_file(path)
        output = (out_dir or DEFAULT_OUT_DIR) / f"{path.stem}.json"
        _write_atomic(output, result)
        print("[overnight_shadow] DA影子摘要 status=%s eligible=%d -> %s" %
              (result["status"], result.get("n_da_shadow_eligible", 0), output))
        return result
    except Exception as error:
        print(f"[overnight_shadow] DA影子摘要生成失败(原始采集已完成): {error}", file=sys.stderr)
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    if not _enabled():
        print("[overnight_shadow] US_OVERNIGHT_SHADOW=false, 跳过")
        return 0

    now = _now_et()
    start_hhmm = os.getenv("US_OVERNIGHT_START") or default_window_start(now)
    if not in_window(now, start_hhmm):
        print("[overnight_shadow] 当前 %.1f%% 不在夜盘窗口 (%s-04:00 ET), 跳过" %
              (now.hour + now.minute / 60.0, start_hhmm))
        return 0

    from futu import OpenQuoteContext, RET_OK

    ctx = OpenQuoteContext(host=os.getenv("FUTU_OPD_HOST", "127.0.0.1"),
                           port=int(os.getenv("FUTU_OPD_PORT", "11111")))
    try:
        ret, data = ctx.get_us_overnight_rank(count=max(1, min(args.top, 200)))
        if ret != RET_OK:
            print("[overnight_shadow] 夜盘榜失败: %s" % str(data)[:160])
            return 1
        all_count, df = data
        syms = [s for s in df["security"].tolist() if str(s).startswith("US.")]
        open_symbols = load_open_us_symbols()
        syms = list(dict.fromkeys(syms + WATCH + open_symbols))
        if open_symbols:
            print("[overnight_shadow] 已纳入实际持仓只读观察: %s" % ",".join(open_symbols))
        ret, snap = ctx.get_market_snapshot(syms)
        if ret != RET_OK:
            print("[overnight_shadow] 快照失败: %s" % str(snap)[:160])
            return 1
    finally:
        ctx.close()

    day = _session_date(now, start_hhmm).isoformat()
    trade_date = official_trade_date(now, start_hhmm)
    if trade_date is None:
        raise RuntimeError("夜盘窗口状态与交易日推导不一致")
    trade_date = trade_date.isoformat()
    market_structure = market_structure_for(now)
    rows = {}
    for _, r in snap.iterrows():
        px = float(r.get("overnight_price") or 0)
        if px <= 0:
            continue
        rows[r["code"]] = {
            "symbol": r["code"],
            "overnight_price": px,
            "overnight_high": float(r.get("overnight_high_price") or 0),
            "overnight_low": float(r.get("overnight_low_price") or 0),
            "overnight_volume": float(r.get("overnight_volume") or 0),
            "overnight_turnover": float(r.get("overnight_turnover") or 0),
            "overnight_change_rate": float(r.get("overnight_change_rate") or 0),
            "overnight_amplitude": float(r.get("overnight_amplitude") or 0),
            "prev_close": float(r.get("prev_close_price") or 0),
            "rth_close": float(r.get("last_price") or 0),
            "after_price": float(r.get("after_price") or 0),
            "spread": float(r.get("price_spread") or 0),
            # 保留富途快照自身 update_time 原文；采集时刻 ts 不冒充源端报价时刻。
            "snapshot_update_time": str(r.get("update_time") or "") or None,
            "rth_volume": float(r.get("volume") or 0),
            "ts": now.isoformat(timespec="seconds"),
            "session_date": day,
            "trade_date": trade_date,
            "session_phase": "OVERNIGHT_TRADING",
            "market_structure": market_structure,
            "window_start": start_hhmm,
        }

    if args.dry:
        print("[overnight_shadow] dry: %d 标的 (榜 %d 只), 示例 %s" %
              (len(rows), all_count, json.dumps(list(rows.values())[:1], ensure_ascii=False)[:300]))
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / (day + ".jsonl")
    seen = 0
    bad_rows = 0
    if path.exists():
        with path.open() as fh:
            for line in fh:
                try:
                    seen += 1 if json.loads(line).get("symbol") else 0
                except Exception:
                    bad_rows += 1
                    continue
    with path.open("a", encoding="utf-8") as fh:
        for rec in rows.values():
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("[overnight_shadow] 写入 %d 行 -> %s (榜共 %d 只, 历史行 %d, 坏行 %d)" %
          (len(rows), path, all_count, seen, bad_rows))
    maybe_write_da_input(path, now)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())