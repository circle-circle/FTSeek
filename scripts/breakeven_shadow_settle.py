#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""保本影子实验 A/B 配对结算 (2026-08-19, DEB-20260819 §三十六 P1-a/P1-b).

三部分:
  [B] B_buffer_exit 配对结算: B锚(净保本线+0.15%)被碰到的反事实出场 vs 该仓真实净结局.
      join: symbol+direction+entry(±0.2%)+B.ts∈[entry_time,exit_time]; 排除 TEST 冒烟.
      口径: 双边净 (反事实扣该仓真实往返费率); 主判据=配对差均值+单侧符号检验(α=0.05,n≥30).
  [A] A_no_be_yet 结算 (武装线 0.5→0.8% 反事实): 真实保本出场后用1分K重放当日剩余:
      浮盈(bar收盘)≥0.8% 才武装 → 武装后止损=净保本线, 未武装止损=初始SL, 当日未触发收盘平.
      近似边界(已知偏差): bar收盘≈轮询报价 / 忽略 TIME_EXIT+trail lock+隔夜续持(W_WEEK).
  [W] 开盘窗武装量化: SL_BREAKEVEN/SL_TRAIL_LOCK 出场中, 峰值(time_to_mfe)落在
      开盘窗(<09:45, 含盘前打印)的案例 → 冷却窗峰值不武装(gating)反事实重放.

用法: PYTHONPATH=. venv/bin/python scripts/breakeven_shadow_settle.py
落盘: data/breakeven_shadow_settlement.json

T6 钩子已修 (2026-09-25 复活批, 用户裁「按最佳建议实施」): 原 partial_day 判定
    `exit_dt.date() == datetime.now().date()` 右侧为服务器 CST 墙钟 (跨 ET 午夜错分日)
    → 统一 now_et() (zoneinfo America/New_York, DST 自适, 不引入固定偏移假钟)。
同批三项 (停更 37 天根因 = 结算器从未挂 cron + bar 覆盖缺口):
  ① 挂 cron 38 6 * * 2-6 (台账 crontab-be-shadow-settle), 幂等可重跑;
  ② load_bars 增加 data/replay_bars/{SYM}_{day}.json 逐日全天文件兜底 —
     replay_bars_1m 全量文件仅 45 票 (fetch_minute_bars/pangan 日更名单), 而 A 行
     跨 ~50 票; 不兜底则 ~38% 样本静默 nobars 丢弃。逐日文件要求 ≥180 根 (半天市
     ≥210 根, 全天 390 根), 排除同目录的离场窗口小文件 (P1 口径污染先例);
  ③ 武装线 era 感知: be_0.4 于 2026-08-18 落地 (commit 43d2cda21, 用户裁「直接落地
     be_0.4」), W 节基线武装线按入场日分层 (之前 0.5 / 之后 0.4), A 节配对按触发日
     分 era 呈报 — 混合两个配置时期的数据会产生幻影模式 (Gate 1 分层纪律)。
"""
import json
import math
import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# ── 完整性哨兵计数 (2026-09-25 except:pass 棘轮清剿, RFC-107 §3E) ──
#   原 3 处 `except Exception: pass` 静默吞掉 bar 文件解析失败与 metadata JSON 失败。
#   本脚本的结论建立在「配对样本完整性」上 (docstring 自陈: 不兜底则 ~38% 样本静默
#   nobars 丢弃) — 吞错 = 结论可能建立在残缺样本上而无人知。
#   修法: 零控制流变更 (仍走原 fallback 路径), 只计数并在 main 汇总显式打印。
BAD_BARS: list[str] = []   # bar 文件解析失败 (路径)
BAD_META: list[int] = []   # trade_records.metadata_json 解析失败 (trade id)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / "data"
BARS_1M = DATA / "replay_bars_1m"
BARS_DAY = DATA / "replay_bars"   # 逐日全天文件 {SYM}_{day}.json (多写入者混杂目录, 用根数闸过滤)
DB = DATA / "ftseek_us.db"

BE_ARM_PCT = 0.5          # be_0.4 落地前的线上 breakeven_at_pct
BE_ARM_PCT_04 = 0.4       # 现行线上值 (2026-08-18 生效)
BE04_ERA_START = "2026-08-18"  # commit 43d2cda21, 用户裁「直接落地be_0.4」, ET 8/18 开盘起生效
A_ARM_PCT = 0.8           # 影子A变体武装线
COOLDOWN_SL_PCT = 4.0     # 规则0 开盘冷却放宽
WINDOW_END_HHMM = 9 * 60 + 45  # 冷却窗 = 开盘前15min → 09:45
DEFAULT_CUSHION_PCT = 0.08
MIN_DAY_BARS = 180        # 逐日文件根数闸: 全天390根/半天市≥210根; 排除离场窗口小文件 (P1口径污染先例)


def _now_et():
    """ET 当前时间 (zoneinfo, DST 自适) — T6 钩子修复: partial_day 判定禁 CST 墙钟."""
    return datetime.now(ZoneInfo("America/New_York"))


def entry_key_day(t):
    """该仓入场日 (ET, YYYY-MM-DD) — era 分层用 (be_0.4 于 2026-08-18 生效)."""
    return t["entry_dt"].strftime("%Y-%m-%d") if t["entry_dt"] else ""


# ── 解析缓存 (2026-12-10 提速批, DEB-20261210-netcap-speedup §5.1 S1) ──
#   原 load_bars 每次调用整读+解析全史文件 (D 节 ~717 笔逐笔重复, 实测 463s 主因)。
#   缓存按 symbol/日冻结解析结果; 解析失败哨兵按原行为逐次调用重放 (计数不变)。
#   main() 入口清空: D 方法学测试同进程多次 main() + monkeypatch 路径, 不得跨夹具污染。
_FULL_CACHE: dict = {}   # sym -> (out|None, err|None, days:set)
_DAY_FILE_CACHE: dict = {}  # (sym, day) -> (bars|None, err|None)
_DAY_INDEX: dict = {}    # id(bars) -> {day: [(ts, close)]} (与 bars 同序)


def _day_index(bars):
    # bars 必须是缓存持有的列表 (main 内 load_bars 返回值), 否则 id 复用会串索引;
    # main() 入口清缓存保证跨夹具/跨调用不残留。
    key = id(bars)
    idx = _DAY_INDEX.get(key)
    if idx is None:
        idx = defaultdict(list)
        for b in bars:
            idx[b[0][:10]].append(b)
        _DAY_INDEX[key] = idx
    return idx


def load_bars(sym, day=None):
    """返回 [(ts, close)] 升序. day 给定时: 全史文件缺该日则兜底逐日全天文件.

    兜底动机 (2026-09-25): replay_bars_1m 全量文件仅 45 票 (pangan 日更名单),
    而 A 行跨 ~50 票 → 不兜底则 ~38% 配对样本静默 nobars 丢弃。
    口径注记: 1m 全史文件为 QFQ 前复权, 逐日文件 (exit_replay_backtest.fetch_bars)
    为 AuType.NONE 原始价 — 后者与成交原值逐字一致, 跨除息日反而更准。
    """
    entry = _FULL_CACHE.get(sym)
    if entry is None:
        p = BARS_1M / (sym.replace(".", "_") + ".json")
        out = None
        err = None
        days = None
        days_err = None
        if p.exists():
            try:
                raw = json.loads(p.read_text())
                out = [(b[0], float(b[4])) for b in raw]  # (ts, close)
            except Exception as _e:
                err = f"{p.name}: {type(_e).__name__}"  # 仍走逐日兜底 (原行为)
            if out is not None:
                # days 构建与 out 解析分离: day=None 时原版不触 ts 切片 (非字符串 ts 未复现)
                try:
                    days = {ts[:10] for ts, _ in out}
                except Exception as _e:
                    days_err = f"{p.name}: {type(_e).__name__}"
        entry = (out, err, days, days_err, p.name)
        _FULL_CACHE[sym] = entry
    out, err, days, days_err, pname = entry
    if out is not None:
        if day is None:
            return out
        if days_err is None:
            if day in days:
                return out
        else:
            # 坏 ts 文件: 原 any() 短路语义逐调用重放 (匹配日在坏 ts 之前→返回全史不记哨兵)
            try:
                if any(ts[:10] == day for ts, _ in out):
                    return out
            except Exception as _e:
                BAD_BARS.append(f"{pname}: {type(_e).__name__}")
    elif err is not None:
        BAD_BARS.append(err)
    return _bars_fallback(sym, day)


def _bars_fallback(sym, day):
    """逐日全天文件兜底 (原 load_bars 尾段, 提取以便解析失败路径复用)."""
    if not day:
        return None
    key = (sym, day)
    entry = _DAY_FILE_CACHE.get(key)
    if entry is None:
        pd_ = BARS_DAY / (sym.replace(".", "_") + "_" + day + ".json")
        result = None
        err = None
        if pd_.exists():
            try:
                raw = json.loads(pd_.read_text())
                if len(raw) >= MIN_DAY_BARS:
                    result = [(b[0], float(b[4])) for b in raw]
            except Exception as _e:
                err = f"{pd_.name}: {type(_e).__name__}"  # 仍返回 None (原行为)
        entry = (result, err)
        _DAY_FILE_CACHE[key] = entry
    result, err = entry
    if err is not None:
        BAD_BARS.append(err)
    return result


def profit_pct(direction, entry, price):
    if direction == "SHORT":
        return (entry - price) / entry * 100
    return (price - entry) / entry * 100


def scale_out_delta(entry, qty, direction, arm_px, exit_px,
                    slip_bps=0.0, extra_fee=0.0):
    """50% 在 BE 武装点减半 vs 真实全仓出场, 价格层增量 (美元).

    2026-10-20 影子 D: 10-19 复查发现 BE 出场把 MFE 回吐到成本附近; 减半
    先锁定武装点价差, 剩余半仓仍走现行 BE/trail. slip_bps/extra_fee 用于
    保守口径 (武装点不利滑点 + 二次出场费), 默认 0 保留裸价格读数.
    """
    sign = -1.0 if str(direction).upper() == "SHORT" else 1.0
    fill = float(arm_px) * (1 - slip_bps / 10000.0) if sign > 0 else \
        float(arm_px) * (1 + slip_bps / 10000.0)
    return round((fill - float(exit_px)) * (float(qty) / 2.0) * sign
                 - float(extra_fee), 2)


def sign_test_p(diffs):
    """单侧精确二项检验: H1 = P(diff>0) > 0.5. 平局(=0)剔除."""
    vals = [d for d in diffs if d != 0]
    n = len(vals)
    if n == 0:
        return None
    wins = sum(1 for d in vals if d > 0)
    p = sum(math.comb(n, k) for k in range(wins, n + 1)) / 2 ** n
    return {"n": n, "wins": wins, "p_one_sided": round(p, 4)}


def agg(diffs, label):
    if not diffs:
        return {"label": label, "n": 0}
    s = sorted(diffs)
    return {
        "label": label, "n": len(diffs),
        "mean_pp": round(sum(diffs) / len(diffs), 3),
        "median_pp": round(s[len(s) // 2], 3),
        "win_pct": round(sum(1 for d in diffs if d > 0) / len(diffs) * 100, 1),
        "min_pp": round(s[0], 3), "max_pp": round(s[-1], 3),
        "sign_test": sign_test_p(diffs),
    }


def to_aware(dt):
    """部分历史记录 entry/exit_time 无时区 → 按 ET 补 (zoneinfo DST 自适)."""
    if dt is not None and dt.tzinfo is None:
        try:
            from zoneinfo import ZoneInfo
            return dt.replace(tzinfo=ZoneInfo("America/New_York"))
        except Exception:
            from datetime import timezone
            return dt.replace(tzinfo=timezone(timedelta(hours=-4)))
    return dt


def main():
    _FULL_CACHE.clear()
    _DAY_FILE_CACHE.clear()
    _DAY_INDEX.clear()
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    trades = []
    for r in c.execute(
        "SELECT id, symbol, direction, entry_price, exit_price, quantity, realized_pnl, "
        "fees_est, pnl_net, pnl_pct, exit_reason, entry_time, exit_time, mfe_pct, metadata_json "
        "FROM trade_records WHERE exit_time IS NOT NULL ORDER BY id"
    ):
        m = {}
        try:
            m = json.loads(r["metadata_json"] or "{}")
        except Exception as _e:
            BAD_META.append(int(r["id"]))  # 仍按空 meta 继续 (原行为), 但留痕
            print(f"⚠️ trade {r['id']} metadata_json 解析失败 ({type(_e).__name__}), 按空 meta 计入", file=sys.stderr)
        trades.append({
            "id": r["id"], "symbol": r["symbol"], "direction": r["direction"],
            "entry": float(r["entry_price"] or 0), "qty": float(r["quantity"] or 0),
            "exit": float(r["exit_price"] or 0),
            "pnl_net": r["pnl_net"], "fees_est": r["fees_est"] or 0,
            # [2026-12-08 复查批] 缺费不填零 (对齐 EXT 结算器审计 #12 原则):
            #   pnl_net 与 fees_est 双缺 ⇒ 净额不可算, 不得以毛额冒净额。
            "net_known": r["pnl_net"] is not None or r["fees_est"] is not None,
            "realized": float(r["realized_pnl"] or 0), "exit_reason": r["exit_reason"],
            "entry_dt": to_aware(datetime.fromisoformat(r["entry_time"]) if r["entry_time"] else None),
            "exit_dt": to_aware(datetime.fromisoformat(r["exit_time"]) if r["exit_time"] else None),
            "meta": m,
        })
    for t in trades:
        t["notional"] = t["entry"] * t["qty"] if t["entry"] > 0 and t["qty"] > 0 else 0
        net = (t["pnl_net"] if t["pnl_net"] is not None
               else (t["realized"] - t["fees_est"])) if t["net_known"] else None
        t["net_pct"] = net / t["notional"] * 100 if (net is not None and t["notional"] > 0) else None
        cush = t["meta"].get("_be_cushion_fee_aware")
        if cush is None and t["notional"] > 0:
            cush = t["fees_est"] / t["notional"] * 100
        t["cushion_pct"] = float(cush) if cush is not None else DEFAULT_CUSHION_PCT

    trades_by_id = {t["id"]: t for t in trades}
    trades_by_sym_dir = defaultdict(list)
    for t in trades:
        trades_by_sym_dir[(t["symbol"], t["direction"])].append(t)

    def match_trade(sym, direction, entry, ts_dt):
        best = None
        try:
            bucket = trades_by_sym_dir.get((sym, direction), ())
        except TypeError:
            return None  # 不可哈希 symbol/direction: 原线扫全不命中 → None (等价)
        for t in bucket:
            if not t["entry_dt"]:
                continue
            if abs(t["entry"] - entry) / entry > 0.002:
                continue
            if not (t["entry_dt"] <= ts_dt <= t["exit_dt"]):
                continue
            d = abs(t["entry"] - entry)
            if best is None or d < best[0]:
                best = (d, t)
        return best[1] if best else None

    # ══ [B] B_buffer_exit 配对结算 ══
    shadow = [json.loads(l) for l in (DATA / "breakeven_shadow.jsonl").open(encoding="utf-8")]
    b_pairs, b_pending, b_unmatched = [], [], []
    for rec in shadow:
        if rec.get("variant") != "B_buffer_exit" or rec.get("symbol") == "TEST":
            continue
        ts_dt = datetime.fromisoformat(rec["ts"])
        t = match_trade(rec["symbol"], rec["direction"], rec["entry_price"], ts_dt)
        if t is None:
            b_unmatched.append(rec)
            continue
        if t["net_pct"] is None:
            b_pending.append({"symbol": rec["symbol"], "ts": rec["ts"]})
            continue
        x = rec["shadow_exit_price"]
        b_net = profit_pct(rec["direction"], rec["entry_price"], x) - t["cushion_pct"]
        b_pairs.append({
            "symbol": rec["symbol"], "direction": rec["direction"], "trade_id": t["id"],
            "real_reason": t["exit_reason"], "mfe": rec.get("mfe_pct"),
            "b_net_pct": round(b_net, 3), "real_net_pct": round(t["net_pct"], 3),
            "diff_pp": round(b_net - t["net_pct"], 3),
            "diff_usd": round((b_net - t["net_pct"]) / 100 * t["notional"], 2),
        })
    b_diffs = [p["diff_pp"] for p in b_pairs]
    b_out = {
        "summary": agg(b_diffs, "B_buffer_exit vs 真实净结局 (全体)"),
        "by_direction": [agg([p["diff_pp"] for p in b_pairs if p["direction"] == d], f"direction={d}")
                         for d in ("LONG", "SHORT")],
        "by_mfe_split": [
            agg([p["diff_pp"] for p in b_pairs if (p["mfe"] or 0) < 0.65], "mfe<0.65 (次级,描述性)"),
            agg([p["diff_pp"] for p in b_pairs if (p["mfe"] or 0) >= 0.65], "mfe>=0.65 (次级,描述性)"),
        ],
        "real_reason_dist": {},
        "n_records": len([r for r in shadow if r.get("variant") == "B_buffer_exit" and r.get("symbol") != "TEST"]),
        "n_pending": len(b_pending), "n_unmatched": len(b_unmatched),
        "pairs": b_pairs,
    }
    for p in b_pairs:
        b_out["real_reason_dist"][p["real_reason"]] = b_out["real_reason_dist"].get(p["real_reason"], 0) + 1

    # ══ [C] C_late_buffer_touch 结算 (时间门控缓冲出场, 预注册于 DEB §三十七) ══
    #  C = 锚触碰时 held_minutes ≥ 60 的首次触碰反事实 (gate=60 为 B 数据事后选定切点)。
    #  历史基线: B 记录中 held≥60 的子集 (C 基建上线前). 翻开关判据: n≥30 + 单侧
    #  符号检验 p<0.05 + 均值>0 (三条全满足; B 教训: 84%胜率但均值≈0 不可翻)。
    c_pairs = []
    for rec in shadow:
        if rec.get("variant") != "C_late_buffer_touch" or rec.get("symbol") == "TEST":
            continue
        ts_dt = datetime.fromisoformat(rec["ts"])
        t = match_trade(rec["symbol"], rec["direction"], rec["entry_price"], ts_dt)
        if t is None or t["net_pct"] is None:
            continue
        x = rec["shadow_exit_price"]
        c_net = profit_pct(rec["direction"], rec["entry_price"], x) - t["cushion_pct"]
        c_pairs.append({
            "symbol": rec["symbol"], "direction": rec["direction"], "trade_id": t["id"],
            "real_reason": t["exit_reason"], "mfe": rec.get("mfe_pct"),
            "held_min": rec.get("held_minutes"),
            "c_net_pct": round(c_net, 3), "real_net_pct": round(t["net_pct"], 3),
            "diff_pp": round(c_net - t["net_pct"], 3),
            "diff_usd": round((c_net - t["net_pct"]) / 100 * t["notional"], 2),
        })
    # 历史基线: B 配对里 held≥60 的子集 (与 C 同口径)
    b_held = {}
    for rec in shadow:
        if rec.get("variant") == "B_buffer_exit" and rec.get("symbol") != "TEST":
            for p in b_pairs:
                if p["symbol"] == rec["symbol"] and p["mfe"] == rec.get("mfe_pct"):
                    b_held[id(p)] = rec.get("held_minutes")
                    break
    c_baseline = [p for p in b_pairs if (b_held.get(id(p)) or 0) >= 60]
    c_out = {
        "summary": agg([p["diff_pp"] for p in c_pairs], "C_late_buffer_touch vs 真实净结局"),
        "baseline_b_held_ge60": agg([p["diff_pp"] for p in c_baseline],
                                    "历史基线: B记录 held≥60min 子集 (探索性)"),
        "flip_criteria": "n>=30 AND 单侧符号检验p<0.05 AND 均值>0 (三条全满足才翻)",
        "n_records": len([r for r in shadow if r.get("variant") == "C_late_buffer_touch"
                          and r.get("symbol") != "TEST"]),
        "pairs": c_pairs,
    }

    # ══ [A] A_no_be_yet 结算 (0.8% 武装线反事实, bar重放) ══
    a_pairs, a_nobars, a_unmatched, a_net_unknown = [], [], [], []
    for rec in shadow:
        if rec.get("variant") != "A_no_be_yet" or rec.get("symbol") == "TEST":
            continue
        ts_dt = datetime.fromisoformat(rec["ts"])
        t = match_trade(rec["symbol"], rec["direction"], rec["entry_price"], ts_dt)
        if t is None:
            a_unmatched.append(rec)
            continue
        if t["net_pct"] is None:
            a_net_unknown.append(rec["symbol"])  # 缺费不填零: 净额不可算不入对照
            continue
        bars = load_bars(rec["symbol"], day=t["exit_dt"].strftime("%Y-%m-%d"))
        if not bars:
            a_nobars.append(rec["symbol"])
            continue
        entry, direction = rec["entry_price"], rec["direction"]
        is_short = direction == "SHORT"
        initial_sl = float(rec.get("initial_sl") or 0)
        cush = t["cushion_pct"]
        be_line = entry * (1 - cush / 100) if is_short else entry * (1 + cush / 100)
        exit_key = t["exit_dt"].strftime("%Y-%m-%d %H:%M:%S")
        armed = False
        exit_px = None
        exit_why = ""
        day_bars = [b for b in _day_index(bars).get(t["exit_dt"].strftime("%Y-%m-%d"), ())
                    if b[0] > exit_key]
        for ts, p in day_bars:
            prof = profit_pct(direction, entry, p)
            if not armed and prof >= A_ARM_PCT:
                armed = True
            if armed and ((is_short and p >= be_line) or (not is_short and p <= be_line)):
                exit_px, exit_why = p, "BE"
                break
            if initial_sl > 0 and ((is_short and p >= initial_sl) or (not is_short and p <= initial_sl)):
                exit_px, exit_why = p, "SL_INITIAL"
                break
        if exit_px is None:
            if day_bars:
                exit_px, exit_why = day_bars[-1][1], "EOD"
            else:
                continue
        counter_net = profit_pct(direction, entry, exit_px) - cush
        trigger_day = rec["ts"][:10]
        a_pairs.append({
            "symbol": rec["symbol"], "direction": direction, "trade_id": t["id"],
            "real_reason": t["exit_reason"], "mfe": rec.get("mfe_at_trigger"),
            "counter_exit_why": exit_why,
            "counter_net_pct": round(counter_net, 3), "real_net_pct": round(t["net_pct"], 3),
            "diff_pp": round(counter_net - t["net_pct"], 3),
            "era": "be0.4" if trigger_day >= BE04_ERA_START else "be0.5",
            # T6 修复: ET 口径比较 (原 datetime.now() = CST 墙钟, 跨 ET 午夜错分日)
            "partial_day": t["exit_dt"].date() == _now_et().date(),
        })
    a_diffs = [p["diff_pp"] for p in a_pairs]
    a_diffs_cur = [p["diff_pp"] for p in a_pairs if p["era"] == "be0.4"]
    # 预注册翻开关判据 (DEB-20260819 §37.1, 写死不得事后改): n≥30 AND 单侧p<0.05 AND 均值>0 三条全满足才翻
    # 裁决层 = era=be0.4 (现行武装线时代): 混合 be0.5 时代样本违反分层纪律 (幻影模式)
    st = sign_test_p(a_diffs_cur)
    mean_cur = sum(a_diffs_cur) / len(a_diffs_cur) if a_diffs_cur else 0.0
    flip_verdict = (
        "FLIP_CANDIDATE" if (len(a_diffs_cur) >= 30 and st and st["p_one_sided"] < 0.05
                             and mean_cur > 0)
        else ("KEEP_CURRENT_0.4" if len(a_diffs_cur) >= 30 else "SAMPLE_INSUFFICIENT")
    )
    a_out = {
        "summary": agg(a_diffs, "A变体(武装0.8%) vs 真实 (当日SL-or-EOD近似, 全era混合)"),
        "by_era": [
            agg([p["diff_pp"] for p in a_pairs if p["era"] == e],
                f"era={e} ({'现行0.4武装线时代, 有效对照' if e == 'be0.4' else '旧0.5基线, 描述性'})")
            for e in ("be0.4", "be0.5")],
        "flip_criteria": "n>=30 AND 单侧符号检验p<0.05 AND 均值>0 (三条全满足才翻; era=be0.4 为裁决层)",
        "flip_verdict": flip_verdict,
        "exit_why_dist": {},
        "n_records": len([r for r in shadow if r.get("variant") == "A_no_be_yet" and r.get("symbol") != "TEST"]),
        "n_nobars": a_nobars, "n_unmatched": len(a_unmatched),
        "n_net_unknown": len(a_net_unknown),
        "pairs": a_pairs,
        "caveats": "bar收盘近似轮询报价; 忽略TIME_EXIT/trail锁利/隔夜续持(W_WEEK); 当日未触发按收盘平; partial_day=true 的行为盘中部分日 (EOD腿截断)",
    }
    for p in a_pairs:
        a_out["exit_why_dist"][p["counter_exit_why"]] = a_out["exit_why_dist"].get(p["counter_exit_why"], 0) + 1

    # ══ [D] BE 武装点减半影子 (2026-10-20, 10-19 复查后新增) ══
    # 预注册: 主假设=在 MFE>=0.4% 武装点卖出 50%, 剩余 50% 仍走现行出场;
    # 历史 161 笔只作假设生成, 裁决只看 2026-10-20 之后的前瞻样本 (n>=30)。
    d_pairs = []
    d_net_unknown = []
    for t in trades:
        # [批次4 2026-12-04] 不再按最终 exit_reason==SL_BREAKEVEN 事后挑仓 (审计 #15):
        #   「武装点卖半」反事实适用于**所有持仓期内武装过**的仓, 无论最终退出原因
        #   (含武装后锁盈/超时退出者, 其 delta 可能为负)。事后只收 BE 出场会系统性
        #   高估减半增益 (排除了同样武装过、后来却锁盈退出的仓)。
        if not t["entry_dt"] or not t["exit_dt"]:
            continue
        if t["entry"] <= 0 or t["qty"] <= 0 or t["exit"] <= 0:
            continue
        day = t["entry_dt"].strftime("%Y-%m-%d")
        if day < BE04_ERA_START:
            continue
        # [2026-12-08 复查批] 缺费不填零: pnl_net 与 fees_est 双缺 ⇒ 净额不可算,
        #   剔出判据单列 (同 EXT 结算器 net_unknown_excluded 口径), 不以毛额冒净额。
        if not t["net_known"]:
            d_net_unknown.append({"trade_id": t["id"], "symbol": t["symbol"], "day": day})
            continue
        bars = load_bars(t["symbol"], day=day)
        if not bars:
            continue
        entry_naive = t["entry_dt"].replace(tzinfo=None)
        exit_naive = t["exit_dt"].replace(tzinfo=None)
        arm = None
        for ts, px in _day_index(bars).get(day, ()):
            try:
                bar_dt = datetime.fromisoformat(ts)
            except ValueError:
                BAD_BARS.append(f"{t['symbol']}:{ts}")
                continue
            # [批次4] 不时间穿越: 武装点必须落在持仓区间 [entry, exit] 内 (审计 #15);
            #   平仓后的报价不得给已平仓算减半增益 (10:05 已平不得用 10:10 报价)。
            if bar_dt < entry_naive or bar_dt > exit_naive:
                continue
            if profit_pct(t["direction"], t["entry"], px) >= BE_ARM_PCT_04:
                arm = (ts, px)
                break
        if arm is None:
            continue
        delta = scale_out_delta(t["entry"], t["qty"], t["direction"], arm[1], t["exit"])
        delta_cons = scale_out_delta(
            t["entry"], t["qty"], t["direction"], arm[1], t["exit"],
            slip_bps=10.0, extra_fee=float(t["fees_est"] or 0) * 0.25,
        )
        actual_net = t["pnl_net"] if t["pnl_net"] is not None else (
            t["realized"] - t["fees_est"])
        d_pairs.append({
            "trade_id": t["id"], "symbol": t["symbol"], "direction": t["direction"],
            "day": day, "arm_ts": arm[0], "arm_px": round(arm[1], 4),
            "exit_px": t["exit"], "delta_usd": delta, "delta_cons_usd": delta_cons,
            "actual_net_usd": round(float(actual_net or 0), 2),
            "scale_out_net_usd": round(float(actual_net or 0) + delta, 2),
        })
    d_deltas = [p["delta_usd"] for p in d_pairs]
    d_cons_deltas = [p["delta_cons_usd"] for p in d_pairs]
    d_actual = [p["actual_net_usd"] for p in d_pairs]
    d_by_day = defaultdict(list)
    d_cons_by_day = defaultdict(list)
    for p in d_pairs:
        d_by_day[p["day"]].append(p["delta_usd"])
        d_cons_by_day[p["day"]].append(p["delta_cons_usd"])
    d_daily = [sum(v) / len(v) for v in d_by_day.values() if v]
    d_cons_daily = [sum(v) / len(v) for v in d_cons_by_day.values() if v]
    d_t = (round(statistics.mean(d_daily) / (statistics.stdev(d_daily) / math.sqrt(len(d_daily))), 3)
           if len(d_daily) > 1 else None)
    d_cons_t = (round(statistics.mean(d_cons_daily) /
                      (statistics.stdev(d_cons_daily) / math.sqrt(len(d_cons_daily))), 3)
                if len(d_cons_daily) > 1 else None)
    d_excl = sorted(d_deltas, reverse=True)[3:]
    d_cons_excl = sorted(d_cons_deltas, reverse=True)[3:]
    d_by_month = defaultdict(list)
    d_cons_by_month = defaultdict(list)
    for p in d_pairs:
        d_by_month[p["day"][:7]].append(p["delta_usd"])
        d_cons_by_month[p["day"][:7]].append(p["delta_cons_usd"])
    d_pro = [p for p in d_pairs if p["day"] > "2026-10-20"]
    d_pro_cons = [p["delta_cons_usd"] for p in d_pro]
    d_pro_by_day = defaultdict(list)
    for p in d_pro:
        d_pro_by_day[p["day"]].append(p["delta_cons_usd"])
    d_pro_daily = [sum(v) / len(v) for v in d_pro_by_day.values() if v]
    d_pro_t = (round(statistics.mean(d_pro_daily) /
                     (statistics.stdev(d_pro_daily) / math.sqrt(len(d_pro_daily))), 3)
               if len(d_pro_daily) > 1 else None)
    d_pro_excl = sorted(d_pro_cons, reverse=True)[3:]
    if len(d_pro) < 30:
        d_verdict = "KEEP_SAMPLING"
    elif (sum(d_pro_cons) / len(d_pro_cons) > 0
          and (d_pro_t is not None and d_pro_t > 2)
          and (sum(d_pro_excl) / len(d_pro_excl) > 0 if d_pro_excl else False)):
        d_verdict = "PASS"
    else:
        d_verdict = "FAIL"
    d_out = {
        "summary_raw": agg(d_deltas, "D_raw_scale_out_50%@BE_arm (美元/笔, 1m收盘)"),
        "summary_conservative": agg(
            d_cons_deltas, "D_cons_scale_out_50%@BE_arm (10bps滑点+25%二次费, 美元/笔)"),
        "actual_net_mean_usd": round(sum(d_actual) / len(d_actual), 2) if d_actual else None,
        "scale_out_net_mean_usd_raw": (
            round(sum(d_actual) / len(d_actual) + sum(d_deltas) / len(d_deltas), 2)
            if d_deltas else None),
        "scale_out_net_mean_usd_conservative": (
            round(sum(d_actual) / len(d_actual) + sum(d_cons_deltas) / len(d_cons_deltas), 2)
            if d_cons_deltas else None),
        "day_clustered_t_conservative": d_cons_t,
        "mean_excl_top3_usd_conservative": (
            round(sum(d_cons_excl) / len(d_cons_excl), 2) if d_cons_excl else None),
        "by_month_conservative": {
            m: agg(v, f"month={m}") for m, v in sorted(d_cons_by_month.items())
        },
        "prospective": {
            "since": "2026-10-21",
            "n": len(d_pro),
            "summary_conservative": agg(d_pro_cons, "D prospective conservative (美元/笔)"),
            "day_clustered_t_conservative": d_pro_t,
            "mean_excl_top3_usd_conservative": (
                round(sum(d_pro_excl) / len(d_pro_excl), 2) if d_pro_excl else None),
        },
        "flip_criteria": "prospective n>=30 AND conservative mean_delta>0 AND day_clustered_t>2 AND mean_excl_top3>0; historical sample only hypothesis-generating",
        "flip_verdict": d_verdict,
        "n_pairs": len(d_pairs),
        # [批次4 2026-12-04] n_candidates 改为 era 内全部有效仓 (不再只数 SL_BREAKEVEN);
        #   n_armed = 其中持仓期内武装过的仓数。两者一起看才能知道武装覆盖率。
        "n_candidates": len([t for t in trades if t["entry_dt"] and t["exit_dt"]
                             and t["entry"] > 0 and t["qty"] > 0 and t["exit"] > 0
                             and t["entry_dt"].strftime("%Y-%m-%d") >= BE04_ERA_START]),
        "n_armed": len(d_pairs),
        "net_unknown_excluded": {
            "n": len(d_net_unknown),
            "trades": d_net_unknown,
            "note": "pnl_net 与 fees_est 双缺 ⇒ 净额不可算, 剔出判据不以毛额冒充净额 "
                    "(缺费不填零, 2026-12-08 复查批对齐 EXT 审计 #12 口径); "
                    "n_candidates 仍数 era 内全部有效仓, 两者差即覆盖缺口",
        },
        "caveats": ("raw uses first 1m close with MFE>=0.4% WITHIN [entry,exit] holding window "
                    "(no post-exit time travel); candidate set = ALL era trades regardless of "
                    "final exit_reason (no post-hoc SL_BREAKEVEN selection, audit #15 fix 2026-12-04); "
                    "conservative = 10bps adverse slip + 25% extra exit fee; remaining half unchanged; "
                    "bar close approximation; pre-2026-12-04 readings used biased selection and are NOT comparable; "
                    "net-unknown rows (pnl_net AND fees_est both missing) excluded since 2026-12-08 "
                    "(no gross-as-net); readings before that fix are NOT comparable if any such row was armed"),
        "pairs": d_pairs,
    }

    # ══ [W] 开盘窗武装量化 (冷却窗峰值不武装 gating 反事实) ══
    w_cases, w_normal = [], []
    for t in trades:
        if t["exit_reason"] not in ("SL_BREAKEVEN", "SL_TRAIL_LOCK"):
            continue
        if not t["entry_dt"] or t["entry_dt"] < datetime(2026, 7, 14, tzinfo=t["entry_dt"].tzinfo):
            continue
        t2m = t["meta"].get("time_to_mfe")
        if t2m is None:
            continue
        peak_dt = t["entry_dt"] + timedelta(minutes=float(t2m))
        mins = peak_dt.hour * 60 + peak_dt.minute
        row = {"trade_id": t["id"], "symbol": t["symbol"], "direction": t["direction"],
               "entry_dt": t["entry_dt"].isoformat(), "peak_dt": peak_dt.isoformat(),
               "mfe": t["meta"].get("mfe_pct"), "reason": t["exit_reason"],
               "real_net_pct": round(t["net_pct"], 3) if t["net_pct"] is not None else None}
        (w_cases if mins < WINDOW_END_HHMM else w_normal).append(row)

    w_pairs = []
    for case in w_cases:
        t = trades_by_id[case["trade_id"]]
        exit_day = t["exit_dt"].strftime("%Y-%m-%d")
        bars = load_bars(t["symbol"], day=exit_day)
        if not bars or t["net_pct"] is None:
            case["sim"] = "no_bars_or_net"
            continue
        entry, direction = t["entry"], t["direction"]
        is_short = direction == "SHORT"
        initial_sl = float(t["meta"].get("stop_loss") or 0)
        cush = t["cushion_pct"]
        be_line = entry * (1 - cush / 100) if is_short else entry * (1 + cush / 100)
        cooldown_sl = entry * (1 + COOLDOWN_SL_PCT / 100) if is_short else entry * (1 - COOLDOWN_SL_PCT / 100)
        # era 感知武装线: be_0.4 于 2026-08-18 落地, 之前的仓基线武装线是 0.5
        arm_pct = BE_ARM_PCT_04 if entry_key_day(t) >= BE04_ERA_START else BE_ARM_PCT
        entry_key = t["entry_dt"].strftime("%Y-%m-%d %H:%M:%S")
        armed = False
        exit_px = None
        exit_why = ""
        for ts, p in bars:
            if ts <= entry_key or ts[:10] > exit_day:
                continue
            hhmm = int(ts[11:13]) * 60 + int(ts[14:16])
            in_window = hhmm < WINDOW_END_HHMM
            if not in_window and not armed and profit_pct(direction, entry, p) >= arm_pct:
                armed = True
            if in_window:
                sl = cooldown_sl
            else:
                sl = be_line if armed else initial_sl
            if sl > 0 and ((is_short and p >= sl) or (not is_short and p <= sl)):
                exit_px, exit_why = p, ("WINDOW_COOLDOWN_SL" if in_window else ("BE" if armed else "SL_INITIAL"))
                break
        if exit_px is None:
            day_bars = [b for b in _day_index(bars).get(exit_day, ()) if b[0] > entry_key]
            if day_bars:
                exit_px, exit_why = day_bars[-1][1], "EOD"
        if exit_px is None:
            case["sim"] = "no_bars_in_range"
            continue
        counter_net = profit_pct(direction, entry, exit_px) - cush
        case["sim"] = {
            "counter_exit_why": exit_why,
            "counter_net_pct": round(counter_net, 3),
            "diff_pp": round(counter_net - t["net_pct"], 3),
            "partial_day": t["exit_dt"].date() == _now_et().date(),  # T6 修复: ET 口径
            "arm_pct": arm_pct,
        }
        w_pairs.append(case)
    w_out = {
        "n_window_armed": len(w_cases), "n_normal_armed": len(w_normal),
        "summary": agg([c["sim"]["diff_pp"] for c in w_pairs if isinstance(c.get("sim"), dict)],
                       "开盘窗武装案例: gating反事实 vs 真实 (全era混合)"),
        "by_era": [
            agg([c["sim"]["diff_pp"] for c in w_pairs
                 if isinstance(c.get("sim"), dict) and c["sim"]["arm_pct"] == ap],
                f"era={era} (武装线{ap}%)")
            for era, ap in (("be0.5(<8/18)", BE_ARM_PCT), ("be0.4(现行)", BE_ARM_PCT_04))],
        "cases": w_cases,
        "caveats": "gating=冷却窗(<09:45)内bar峰值不武装; 窗内SL=冷却放宽4%; 近似同[A]; era按入场日分层",
    }

    out = {"meta": {"generated": datetime.now().isoformat(), "generated_et": _now_et().isoformat(),
                    "parse_failures": {"bars": len(BAD_BARS), "metadata": len(BAD_META)},
                    "be_arm_pct": BE_ARM_PCT, "be_arm_pct_current": BE_ARM_PCT_04,
                    "be04_era_start": BE04_ERA_START,
                    "a_arm_pct": A_ARM_PCT, "cooldown_sl_pct": COOLDOWN_SL_PCT,
                    "c_gate_min": 60,
                    "flip_criteria_A": "n>=30 AND 单侧符号检验p<0.05 AND 均值>0 (era=be0.4 为裁决层)"},
           "B": b_out, "C": c_out, "A": a_out, "W": w_out, "D": d_out}
    outp = DATA / "breakeven_shadow_settlement.json"
    outp.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    slim = {k: {kk: vv for kk, vv in v.items() if kk not in ("pairs", "cases")}
            for k, v in out.items() if k != "meta"}
    print(json.dumps(slim, ensure_ascii=False, indent=1))
    print(f"\n落盘: {outp}")
    # 完整性哨兵 (2026-09-25): 吞错留痕 — 结论建立在样本完整性上, 解析失败必须可见
    if BAD_BARS or BAD_META:
        print(f"\n⚠️ 完整性哨兵: bar解析失败 {len(BAD_BARS)} 处 {BAD_BARS[:5]}{'...' if len(BAD_BARS)>5 else ''}"
              f"; metadata解析失败 {len(BAD_META)} 笔 {BAD_META[:5]}{'...' if len(BAD_META)>5 else ''}"
              f" → 结论可能建立在残缺样本上", file=sys.stderr)
    else:
        print("完整性哨兵: 0 解析失败 ✓")


if __name__ == "__main__":
    main()
