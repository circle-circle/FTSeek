#!/usr/bin/env python3
"""DA 前向方向收益评分器 (只读研究工具, 零行为变更)。

命题: DA 方向判断在**与退出规则无关**的固定持有期上是否具有可测的前向优势,
     其 DA 输出字段对该前向收益是否有区分度。

只读承诺: sqlite `mode=ro`; 只读 data/replay_bars 分钟缓存与 data/shadow/bars_cache.json;
         不写生产库、不下单、不改任何文件 (除 --out 指定的报告文件, 且拒绝覆盖)。

口径纪律 (仓内已判裁决):
- A9/A10 干净口径: exit_price>0 ∧ pnl_net IS NOT NULL ∧ exclusion_reason='' ∧
  source_type ∉ (POSITION_SYNC, MANUAL); DA 来源 = decision_id LIKE 'DA-%'。
- 指令 join 用 (date, id) 复合键 (裸 id 跨日复用会静默撞键), 并对指令侧做
  MIN(id) 去扇出 (C12 教训: 原始 join 曾扇出 18.3x)。
- 量纲陷阱 (C12 留痕): 每个分桶字段先打印实际值域/填充率, 值域退化为常量或
  混存两种量纲的字段标"不可测", 不给假读数。已验明: signal_confidence(0-1) ≡
  signal_strength(0-100)/100 完全重复; horizon 693/699 为 'short' (退化);
  horizon_confidence 混存 <1 与 ≥1 及 ~0 量级 (不可测); entry_archetype 填充 0。
- 统计报 n / 均值 / 标准误 / 按交易日聚类的 t / 正向占比 / 覆盖率; 缺缓存与
  右删失显式计数, 效应小于噪声只写"不可分辨"。

市场代理: bars_cache.json 的 182 只标的等权日收益均值累乘 (无 SPY)。
分钟级持有期 (30/60/120/240m) 无分钟级市场代理 → 市场调整列不可测, 如实标 null。
方向收益 = sign * (P_end / entry_price - 1); 市场调整方向收益 = sign * (sym_pct - mkt_pct)。

口径披露 (2026-12-03 第二轮更正):
- **时间轴 = trade_date (入场日)**。exit_time 轴会给出不同人群 (实例: MU 11-18 入场、
  11-20 跳空出场, trade_date 窗与 exit_time 窗归属不同月); 本工具测"入场时的方向判断",
  故用入场日, 输出中显式标明。
- **不读 playbook_instructions.fwd_return_*** 列: 它们已按方向预签名且锚 = 指令参考
  入场价 (ic_tracker.py:20-31, 2026-09-11 曾因读侧再乘方向致空头全反)。本脚本锚 =
  实际成交价, 从行情缓存独立重算, 避免双重符号。
- **日聚类统计两种口径并列**: (a) trade-level + 按日聚类的稳健方差 (influence-function,
  本脚本主口径 t_cl); (b) 「每日每笔均值的等权平均」(仓内既有读数口径, 见
  da_expectancy_report.daily_cluster_bps), 标 daily_mean_equal_weight。两者数值不同,
  不得混引。
- A10 时代谓词在本队列为 no-op (cohort data_quality 全 'real', 最早 2026-07-09)。
- da_* 字段来自 data/da_checkpoint/<date>/US.<SYM>.json, 用**预先固定阈值**分桶
  (非样本分位数, 避免前视)。
- 与 scripts/verdict_outcomes_ledger.py (表 verdict_outcomes) 交叉验证: 其 excess_dir
  锚 = 当日开盘 (daily basis) / 分钟收盘 (1m basis), 宇宙 = replay_bars 全符号; 本脚本
  锚 = 成交价, 宇宙 = bars_cache 182 只。锚与宇宙均不同, 只验方向符号一致性, 不逐值对齐。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve()
ROOT = SCRIPT_PATH.parents[1]
DB_PATH = ROOT / "data" / "ftseek_us.db"
MINUTE_DIR = ROOT / "data" / "replay_bars"
BARS_CACHE = ROOT / "data" / "shadow" / "bars_cache.json"

HORIZON_MINUTES = (30, 60, 120, 240)
HORIZON_DAYS = (1, 3, 5)

QUERY = """
SELECT t.id, t.trade_date, t.symbol, t.direction, t.entry_time, t.entry_price,
       json_extract(t.metadata_json, '$.playbook_instruction_id') AS pid,
       t.signal_strength, t.signal_confidence,
       p.confidence, p.decision_conf, p.risk_reward, p.ok_dimensions,
       p.horizon, p.horizon_confidence, p.vol_bucket, p.conditions_json,
       p.raw_instruction_json
  FROM trade_records t
  JOIN (SELECT date, id FROM playbook_instructions GROUP BY date, id) d
    ON d.date = t.trade_date
   AND d.id = json_extract(t.metadata_json, '$.playbook_instruction_id')
  JOIN playbook_instructions p
    ON p.date = d.date AND p.id = d.id
 WHERE t.decision_id LIKE 'DA-%'
   AND t.exit_price > 0 AND t.pnl_net IS NOT NULL
   AND COALESCE(json_extract(t.metadata_json, '$.exclusion_reason'), '') = ''
   AND COALESCE(t.source_type, '') NOT IN ('POSITION_SYNC', 'MANUAL')
"""
# 扇出防护: 指令侧先按 (date,id) 去重 (MIN(id)), join 后行数必须等于成交行数,
# main() 里用裸 (date,id) 连接行数交叉验证并打印。


def open_ro(db_path: Path) -> sqlite3.Connection:
    """只读连接 (mode=ro)。任何写操作都会在 sqlite 层被拒绝。"""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def popcount(mask) -> int | None:
    """ok_dimensions 位掩码 -> 置位数。None/非法 -> None (禁止当 0)。"""
    if mask is None:
        return None
    try:
        return int(mask).bit_count()
    except (TypeError, ValueError):
        return None


# ---------- 统计 ----------

def _pos(vals):
    return sum(1 for v in vals if v > 0) / len(vals)


def mean_stats(vals, dates):
    """n / mean / se / 按交易日聚类的 t / pos_rate。空样本 -> None (禁止返回 0)。"""
    if not vals:
        return None
    n = len(vals)
    mean = sum(vals) / n
    if n < 2:
        return {"n": n, "mean": mean, "se": None, "se_cl": None, "t_cl": None,
                "pos_rate": _pos(vals)}
    var = sum((x - mean) ** 2 for x in vals) / (n - 1)
    se = math.sqrt(var / n)
    by_day = defaultdict(list)
    for v, d in zip(vals, dates):
        by_day[d].append(v)
    # cluster-robust (trade-day 聚类) 方差: sum_d (sum_i∈d (x_i-mean))^2 / n^2
    v_cl = sum(sum(x - mean for x in g) ** 2 for g in by_day.values()) / (n * n)
    se_cl = math.sqrt(v_cl) if v_cl > 0 else None
    t_cl = (mean / se_cl) if se_cl else None
    return {"n": n, "mean": mean, "se": se, "se_cl": se_cl, "t_cl": t_cl,
            "pos_rate": _pos(vals)}


def diff_cluster_t(vals_a, dates_a, vals_b, dates_b):
    """两桶均值差的按日聚类 t (influence-function 近似)。任一空 -> None。"""
    if not vals_a or not vals_b:
        return None
    ma, mb = sum(vals_a) / len(vals_a), sum(vals_b) / len(vals_b)
    ga, gb = defaultdict(float), defaultdict(float)
    for v, d in zip(vals_a, dates_a):
        ga[d] += v - ma
    for v, d in zip(vals_b, dates_b):
        gb[d] += v - mb
    psi = defaultdict(float)
    for d, g in ga.items():
        psi[d] += g / len(vals_a)
    for d, g in gb.items():
        psi[d] -= g / len(vals_b)
    var = sum(p * p for p in psi.values())
    if var <= 0:
        return None
    return (ma - mb) / math.sqrt(var)


def eta_sq(groups):
    """组间方差占比 (eta^2)。少于 2 个非空组或总 n<2 -> None。"""
    groups = [g for g in groups if g]
    if len(groups) < 2:
        return None
    allv = [x for g in groups for x in g]
    n = len(allv)
    grand = sum(allv) / n
    ss_t = sum((x - grand) ** 2 for x in allv)
    if ss_t <= 0:
        return None
    ss_b = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups)
    return ss_b / ss_t


# ---------- 行情加载 ----------

_minute_cache: dict = {}


def load_minute(symbol: str, date: str):
    """data/replay_bars/US_{SYM}_{date}.json -> (ts_list, close_list) 或 None。"""
    key = (symbol, date)
    if key in _minute_cache:
        return _minute_cache[key]
    fn = MINUTE_DIR / f"US_{symbol.replace('US.', '')}_{date}.json"
    if not fn.exists():
        _minute_cache[key] = None
        return None
    try:
        rows = json.loads(fn.read_text())
        ts = [r[0] for r in rows]
        cl = [float(r[4]) for r in rows]
        _minute_cache[key] = (ts, cl)
        return _minute_cache[key]
    except (json.JSONDecodeError, ValueError, IndexError):
        _minute_cache[key] = None
        return None


def load_market():
    """bars_cache.json -> ({sym: {date: close}}, {date: 等权日收益})。"""
    bars = {}
    data = json.loads(BARS_CACHE.read_text())
    for sym, rows in data.items():
        bars[sym] = {r[0]: float(r[4]) for r in rows}
    all_dates = sorted({d for m in bars.values() for d in m})
    rets = {}
    prev = None
    for d in all_dates:
        rs = []
        for m in bars.values():
            c = m.get(d)
            if c is not None and prev is not None and prev in m:
                rs.append(c / m[prev] - 1.0)
        if rs:
            rets[d] = sum(rs) / len(rs)
        prev = d
    return bars, rets


# ---------- 前向收益 ----------

def _entry_dt(entry_time: str):
    s = str(entry_time)
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")  # ET 本地, 缓存同口径
    except ValueError:
        return None


def minute_return(symbol, date, entry_time, entry_px, minutes, sign):
    """入场后 N 分钟的 bar 收盘方向收益。目标越过当日 16:00 -> None (右删失)。"""
    mc = load_minute(symbol, date)
    if not mc:
        return None, "no_minute_cache"
    ed = _entry_dt(entry_time)
    if ed is None or entry_px is None or entry_px <= 0:
        return None, "bad_entry"
    ts, cl = mc
    target = (ed + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
    i = bisect_left(ts, target)
    if i >= len(ts):
        return None, "right_censored_intraday"
    return sign * (cl[i] / entry_px - 1.0) * 100.0, None


def eod_return(symbol, date, entry_px, sign):
    """入场价 -> 入场日最后一根分钟 bar 收盘 的方向收益。"""
    mc = load_minute(symbol, date)
    if not mc:
        return None, "no_minute_cache"
    if entry_px is None or entry_px <= 0:
        return None, "bad_entry"
    return sign * (mc[1][-1] / entry_px - 1.0) * 100.0, None


def day_return(bars, symbol, date, entry_px, n_days, sign):
    """entry_px -> t+N 交易日收盘 的方向收益。缺缓存/右删失 -> None。"""
    m = bars.get(symbol)
    if not m or date not in m:
        return None, "no_daily_cache"
    if entry_px is None or entry_px <= 0:
        return None, "bad_entry"
    dates = sorted(m)
    i = dates.index(date)
    if i + n_days >= len(dates):
        return None, "right_censored_daily"
    end = m[dates[i + n_days]]
    return sign * (end / entry_px - 1.0) * 100.0, None


def market_pct(mkt_rets, d0, d1):
    """等权代理在 (d0, d1] 的累计收益。缺 -> None。"""
    ds = [d for d in mkt_rets if d0 < d <= d1]
    if not ds:
        return None
    c = 1.0
    for d in ds:
        c *= 1.0 + mkt_rets[d]
    return (c - 1.0) * 100.0


# ---------- 字段分桶定义 ----------

def bucket_conf(v):
    if v is None:
        return None
    v = float(v)
    return "low(<40)" if v < 40 else "mid(40-60)" if v < 60 else "high(>=60)"


def bucket_dconf(v):
    if v is None:
        return None
    v = float(v)
    return "low(<0.55)" if v < 0.55 else "mid(0.55-0.7)" if v < 0.7 else "high(>=0.7)"


def bucket_rr(v):
    if v is None:
        return None
    v = float(v)
    return "low(<1.5)" if v < 1.5 else "mid(1.5-2)" if v < 2.0 else "high(>=2)"


def bucket_pop(v):
    p = popcount(v)
    if p is None:
        return None
    return f"bits{min(p, 4)}" + ("+" if p >= 4 else "")


def bucket_vol(v):
    return str(v) if v else None


def bucket_cond_first(cond_json):
    try:
        j = json.loads(cond_json) if cond_json else None
        if isinstance(j, list) and j:
            return str(j[0])
    except (json.JSONDecodeError, TypeError) as exc:
        print(f"conditions_json 解析失败，condition 桶置空: {exc}", file=sys.stderr)
    return None


def bucket_archetype(raw_json):
    try:
        j = json.loads(raw_json) if raw_json else None
        v = j.get("entry_archetype") if isinstance(j, dict) else None
        return str(v) if v else None
    except (json.JSONDecodeError, TypeError):
        return None


DA_CKPT_DIR = ROOT / "data" / "da_checkpoint"


def load_da_fields(row):
    """data/da_checkpoint/<date>/US.<SYM>.json -> DA 原始输出字段 (固定阈值分桶用)。
    只在读取时驻留单文件, 不缓存整个 JSON (内存纪律)。"""
    out = {"da_score": None, "da_score_band": None, "da_confidence": None,
           "da_challenger_agreed": None, "da_entry_archetype": None,
           "da_coverage_pct": None}
    fn = DA_CKPT_DIR / str(row["trade_date"]) / f"{row['symbol']}.json"
    if not fn.exists():
        return out
    try:
        j = json.loads(fn.read_text())
        lo = j.get("_llm_output") or {}
        out["da_score"] = lo.get("score")
        out["da_score_band"] = lo.get("score_band")
        out["da_confidence"] = lo.get("confidence") or j.get("confidence")
        deb = (lo.get("_debate") or {})
        ca = deb.get("challenger_agreed")
        out["da_challenger_agreed"] = (None if ca is None
                                       else "agreed" if ca else "disagreed")
        out["da_entry_archetype"] = ((lo.get("execution_plan") or {})
                                     .get("entry_archetype"))
        out["da_coverage_pct"] = ((j.get("data_quality") or {})
                                   .get("coverage_pct"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"DA checkpoint 读取失败 {fn}: {exc}", file=sys.stderr)
    return out


def bucket_da_score(v):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return "low(<6)" if v < 6 else "mid(6-7)" if v < 7 else "high(>=7)"


def bucket_da_cov(v):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return "low(<95)" if v < 95 else "high(>=95)"


FIELD_SPECS = [
    ("confidence", lambda r: r["confidence"], bucket_conf, ""),
    ("decision_conf", lambda r: r["decision_conf"], bucket_dconf, ""),
    ("risk_reward", lambda r: r["risk_reward"], bucket_rr, ""),
    ("ok_dimensions_popcount", lambda r: r["ok_dimensions"], bucket_pop,
     "位掩码, 先 popcount"),
    ("signal_strength", lambda r: r["signal_strength"], bucket_conf, ""),
    ("signal_confidence", lambda r: r["signal_confidence"],
     lambda v: bucket_conf(float(v) * 100) if v is not None else None,
     "0-1 小数; 实测 == signal_strength/100, 与 signal_strength 完全重复"),
    ("horizon", lambda r: r["horizon"], bucket_vol, ""),
    ("horizon_confidence", lambda r: r["horizon_confidence"], None,
     "混存 <1 与 >=1 及 ~0 量级 -> 不可测 (C12 量纲陷阱)"),
    ("entry_archetype", lambda r: r["raw_instruction_json"], bucket_archetype, ""),
    ("conditions_first", lambda r: r["conditions_json"], bucket_cond_first, ""),
    ("vol_bucket", lambda r: r["vol_bucket"], bucket_vol, ""),
    ("da_score", lambda r: r.get("da_score"), bucket_da_score,
     "da_checkpoint._llm_output.score, 固定阈值 6/7"),
    ("da_score_band", lambda r: r.get("da_score_band"), bucket_vol,
     "da_checkpoint._llm_output.score_band, 原始类目"),
    ("da_confidence", lambda r: r.get("da_confidence"), bucket_vol,
     "da_checkpoint confidence 词面 (高/中/低), 原始类目"),
    ("da_challenger_agreed", lambda r: r.get("da_challenger_agreed"),
     bucket_vol, "da_checkpoint._llm_output._debate.challenger_agreed"),
    ("da_entry_archetype", lambda r: r.get("da_entry_archetype"), bucket_vol,
     "da_checkpoint._llm_output.execution_plan.entry_archetype"),
    ("da_coverage_pct", lambda r: r.get("da_coverage_pct"), bucket_da_cov,
     "da_checkpoint data_quality.coverage_pct, 固定阈值 95"),
]


# ---------- 主流程 ----------

def collect(conn, start=None, end=None):
    q = QUERY
    params = []
    if start:
        q += " AND t.trade_date >= ?"
        params.append(start)
    if end:
        q += " AND t.trade_date <= ?"
        params.append(end)
    q += " ORDER BY t.trade_date, t.id"
    return [dict(r) for r in conn.execute(q, params)]


def compute_forward(trades, bars, mkt_rets):
    """给每笔打上前向收益 (原始 + 市场调整)。返回 (rows, censor 计数)。"""
    out, censor = [], defaultdict(int)
    for t in trades:
        sign = 1 if str(t["direction"]).upper() == "LONG" else -1
        date, sym = t["trade_date"], t["symbol"]
        px = float(t["entry_price"]) if t["entry_price"] else None
        row = dict(t)
        row["sign"] = sign
        for mnt in HORIZON_MINUTES:
            r, why = minute_return(sym, date, t["entry_time"], px, mnt, sign)
            row[f"ret_{mnt}m"] = r
            if why:
                censor[f"{mnt}m:{why}"] += 1
            row[f"ret_{mnt}m_adj"] = None  # 无分钟级市场代理, 不可测
        r, why = eod_return(sym, date, px, sign)
        row["ret_eod"] = r
        if why:
            censor[f"eod:{why}"] += 1
        # eod 市场调整已删除 (2026-12-03 R2): 交易锚=盘中成交价, 基准只有
        # 昨收→收盘的日收益, 窗口起点不一致会把盘前~成交时刻的市场涨跌
        # 错计入超额; 无分钟级宇宙代理 => 只报原始方向收益, 不造未对齐读数
        for nd in HORIZON_DAYS:
            # (i) 原始口径: entry_price -> t+N 收盘 (锚=实际成交价)
            r, why = day_return(bars, sym, date, px, nd, sign)
            row[f"ret_t{nd}"] = r
            if why:
                censor[f"t{nd}:{why}"] += 1
            # (ii) 对齐口径: 交易与基准都用「入场日收盘 -> t+N 收盘」,
            #      窗口严格一致 (代价: 锚从成交价换成收盘价, 报告显式披露)
            row[f"ret_t{nd}_close"] = None
            row[f"ret_t{nd}_adj"] = None
            md = sorted(bars.get(sym, {}))
            if date in md:
                i = md.index(date)
                if i + nd < len(md):
                    end_d = md[i + nd]
                    mpx = bars[sym][date]  # 入场日收盘 (日线缓存)
                    row[f"ret_t{nd}_close"] = (
                        sign * (bars[sym][end_d] / mpx - 1.0) * 100.0)
                    mp = market_pct(mkt_rets, date, end_d)
                    if mp is not None:
                        row[f"ret_t{nd}_adj"] = row[f"ret_t{nd}_close"] - sign * mp
                    else:
                        censor[f"t{nd}_adj:no_mkt_proxy"] += 1
                else:
                    censor[f"t{nd}_close:right_censored"] += 1
            else:
                censor[f"t{nd}_close:no_daily_cache"] += 1
        out.append(row)
    return out, censor


HORIZON_KEYS = ([f"ret_{m}m" for m in HORIZON_MINUTES]
                + ["ret_eod"] + [f"ret_t{n}" for n in HORIZON_DAYS])
CLOSE_KEYS = [f"ret_t{n}_close" for n in HORIZON_DAYS]
ADJ_KEYS = [f"ret_t{n}_adj" for n in HORIZON_DAYS]  # 对齐口径: 收盘锚, 窗口一致


def daily_mean_equal_weight(vals, dates):
    """仓内既有口径 (da_expectancy_report.daily_cluster_bps 同义):
    每日每笔均值的等权平均, t = mean / se(daily means)。空样本 -> None。"""
    if not vals:
        return None
    by = defaultdict(list)
    for v, d in zip(vals, dates):
        by[d].append(v)
    dm = [sum(g) / len(g) for g in by.values()]
    days = len(dm)
    mean = sum(dm) / days
    if days < 2:
        return {"days": days, "mean": mean, "se": None, "t": None}
    var = sum((x - mean) ** 2 for x in dm) / (days - 1)
    se = math.sqrt(var / days)
    return {"days": days, "mean": mean, "se": se,
            "t": (mean / se) if se else None}


def horizon_block(rows, key, label):
    """单个 horizon 的总体 + 按月统计。两种日聚类口径并列 (见模块 docstring)。"""
    pairs = [(r[key], r["trade_date"]) for r in rows if r.get(key) is not None]
    covered, total = len(pairs), len(rows)
    block = {"horizon": label, "coverage": f"{covered}/{total}", "overall": None,
             "daily_mean_equal_weight": None, "by_month": {}}
    if covered:
        vals = [p[0] for p in pairs]
        dates = [p[1] for p in pairs]
        block["overall"] = mean_stats(vals, dates)
        block["daily_mean_equal_weight"] = daily_mean_equal_weight(vals, dates)
        by = defaultdict(list)
        for v, d in pairs:
            by[d[:7]].append((v, d))
        for m in sorted(by):
            block["by_month"][m] = mean_stats([x[0] for x in by[m]],
                                              [x[1] for x in by[m]])
    return block


MIN_BUCKET_N = 5  # 固定阈值: 桶 n<5 不进 range/eta2 (n=1 桶会炮制假梯度)


def eligible_buckets(buckets_by_h, min_n=MIN_BUCKET_N):
    """按桶样本量拆分: (过阈桶名, 被剔除的 [(桶名, n)])。空 -> ([], [])。"""
    if not buckets_by_h:
        return [], []
    keep = [b for b, v in buckets_by_h.items() if len(v) >= min_n]
    drop = [(b, len(v)) for b, v in buckets_by_h.items() if len(v) < min_n]
    return keep, drop


def run_field_analysis(rows):
    """功能 B: 按 DA 字段分桶的前向收益区分度。
    range/eta2 只用 n>=MIN_BUCKET_N 的桶; 被剔除桶显式列出。"""
    horizons = [("ret_30m", "30m"), ("ret_120m", "120m"),
                ("ret_eod", "eod"), ("ret_t1", "t1")]
    results = {}
    for name, get, bucket, note in FIELD_SPECS:
        diag = {"note": note or None}
        vals = [get(r) for r in rows]
        nonnull = [v for v in vals if v is not None and v != ""]
        diag["fill"] = f"{len(nonnull)}/{len(rows)}"
        cnt = defaultdict(int)
        for v in nonnull:
            cnt[str(v)] += 1
        diag["distinct_count_raw"] = len(cnt)
        if bucket is not None:
            # 诊断用分桶后的值域 (原始值可能是长 JSON 串)
            bcnt = defaultdict(int)
            for v in nonnull:
                b = bucket(v)
                if b is not None:
                    bcnt[b] += 1
            diag["distinct_count"] = len(bcnt)
            diag["distinct_sample"] = sorted(bcnt)
        else:
            diag["distinct_count"] = len(cnt)
            diag["distinct_sample"] = sorted(cnt)[:12]
        if bucket is None:
            diag["measurable"] = False
            diag["reason"] = "量纲混存/退化, 按口径纪律标不可测"
            results[name] = diag
            continue
        if len(cnt) < 2:
            diag["measurable"] = False
            diag["reason"] = "值域退化为常量"
            results[name] = diag
            continue
        buckets, bdates = defaultdict(list), defaultdict(list)
        for r, v in zip(rows, vals):
            b = bucket(v)
            if b is None:
                continue
            for hk, _ in horizons:
                x = r.get(hk)
                if x is not None:
                    buckets[(b, hk)].append(x)
                    bdates[(b, hk)].append(r["trade_date"])
        if not buckets:
            diag["measurable"] = False
            diag["reason"] = "分桶后无样本"
            results[name] = diag
            continue
        diag["measurable"] = True
        diag["horizons"] = {}
        for hk, hl in horizons:
            by_h = {b: v for (b, k), v in buckets.items() if k == hk}
            keep, drop = eligible_buckets(by_h)
            if drop:
                diag.setdefault("excluded_small_buckets", {})[hl] = drop
            if len(keep) < 2:
                if by_h:
                    diag["horizons"][hl] = {
                        "buckets": {b: mean_stats(v, bdates[(b, hk)])
                                    for b, v in by_h.items()},
                        "eta_sq": None, "range": None, "range_cluster_t": None,
                        "note": f"过阈桶<2 (n>={MIN_BUCKET_N}), 仅列桶读数"}
                continue
            hout = {"buckets": {b: mean_stats(buckets[(b, hk)],
                                              bdates[(b, hk)]) for b in by_h},
                    "eta_sq": None, "range": None, "range_cluster_t": None}
            groups = [by_h[b] for b in keep]
            hout["eta_sq"] = eta_sq(groups)
            means = {b: hout["buckets"][b]["mean"] for b in keep
                     if hout["buckets"][b]}
            if len(means) >= 2:
                bmax, bmin = max(means, key=means.get), min(means, key=means.get)
                hout["range"] = means[bmax] - means[bmin]
                hout["range_cluster_t"] = diff_cluster_t(
                    by_h[bmax], bdates[(bmax, hk)],
                    by_h[bmin], bdates[(bmin, hk)])
                hout["extreme_buckets"] = [bmin, bmax]
            diag["horizons"][hl] = hout
        results[name] = diag
    return results


def threshold_passing(fa):
    """全量过阈组合 (eta2>=0.01 且 |range_t|>=2, 且极值桶均 n>=MIN_BUCKET_N)。"""
    out = []
    for name, d in fa.items():
        for hl, h in (d.get("horizons") or {}).items():
            es, rt = h.get("eta_sq"), h.get("range_cluster_t")
            if (es is not None and es >= 0.01 and rt is not None
                    and abs(rt) >= 2):
                out.append({"field": name, "horizon": hl, "eta_sq": es,
                            "range": h.get("range"), "range_t": rt,
                            "extreme_buckets": h.get("extreme_buckets")})
    return out


def cross_validate_verdicts(conn, rows):
    """与 verdict_outcomes (source='instruction') 交叉验证方向符号。
    锚不同 (成交价 vs 当日开盘/分钟收盘), 宇宙不同 (182 只 vs replay_bars 全符号),
    只验 sign 一致性与相关性, 不逐值对齐。返回摘要 dict。"""
    vo = {}
    for r in conn.execute(
            "SELECT src_key, verdict_date, basis, horizon, excess_dir, ret "
            "FROM verdict_outcomes WHERE source='instruction'"):
        vo[(r["verdict_date"], str(r["src_key"]), r["basis"], r["horizon"])] =             (r["ret"], r["excess_dir"])
    pairs = {"eod": [], "t1": [], "30m": []}
    keymap = {"eod": ("daily", "eod"), "t1": ("daily", "t1"),
              "30m": ("1m", "30m")}
    for row in rows:
        pid = row.get("pid")
        if pid is None:
            continue
        for mine, (basis, hz) in keymap.items():
            k = (row["trade_date"], str(pid), basis, hz)
            if k in vo:
                my = row.get("ret_eod" if mine == "eod"
                             else "ret_t1" if mine == "t1" else "ret_30m")
                if my is not None and vo[k][1] is not None:
                    pairs[mine].append((my / 100.0, vo[k][1]))
    out = {}
    for hz, pp in pairs.items():
        if not pp:
            out[hz] = {"n": 0}
            continue
        a = [x[0] for x in pp]
        b = [x[1] for x in pp]
        agree = sum(1 for x, y in pp if (x > 0) == (y > 0))
        ma = sum(a) / len(a)
        mb = sum(b) / len(b)
        cov = sum((x - ma) * (y - mb) for x, y in pp)
        va = math.sqrt(sum((x - ma) ** 2 for x in a))
        vb = math.sqrt(sum((y - mb) ** 2 for y in b))
        corr = cov / (va * vb) if va > 0 and vb > 0 else None
        out[hz] = {"n": len(pp), "sign_agreement": agree / len(pp),
                   "mean_mine_pct": ma * 100.0, "mean_vo_pct": mb * 100.0,
                   "pearson_r": corr}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="DA 前向方向收益评分器 (只读)")
    ap.add_argument("--start", help="trade_date 下界 (含), YYYY-MM-DD")
    ap.add_argument("--end", help="trade_date 上界 (含), YYYY-MM-DD")
    ap.add_argument("--json", action="store_true", help="stdout 打印完整 JSON")
    ap.add_argument("--out", help="报告 JSON 输出路径; 已存在则拒绝覆盖")
    args = ap.parse_args()

    out_path = Path(args.out) if args.out else None
    if out_path and out_path.exists():
        print(f"REFUSED: {out_path} 已存在, 拒绝覆盖", file=sys.stderr)
        return 2

    conn = open_ro(DB_PATH)
    trades = collect(conn, args.start, args.end)
    rng_sql = ""
    params = []
    if args.start:
        rng_sql += " AND t.trade_date>=?"
        params.append(args.start)
    if args.end:
        rng_sql += " AND t.trade_date<=?"
        params.append(args.end)
    total_clean = conn.execute(
        "SELECT COUNT(*) FROM trade_records t WHERE t.decision_id LIKE 'DA-%'"
        " AND t.exit_price>0 AND t.pnl_net IS NOT NULL"
        " AND COALESCE(json_extract(t.metadata_json,'$.exclusion_reason'),'')=''"
        " AND COALESCE(t.source_type,'') NOT IN ('POSITION_SYNC','MANUAL')"
        + rng_sql, params).fetchone()[0]
    fanout_probe = conn.execute(
        "SELECT COUNT(*) FROM trade_records t JOIN playbook_instructions p"
        " ON p.date=t.trade_date AND p.id=json_extract(t.metadata_json,'$.playbook_instruction_id')"
        " WHERE t.decision_id LIKE 'DA-%' AND t.exit_price>0 AND t.pnl_net IS NOT NULL"
        " AND COALESCE(json_extract(t.metadata_json,'$.exclusion_reason'),'')=''"
        " AND COALESCE(t.source_type,'') NOT IN ('POSITION_SYNC','MANUAL')"
        + rng_sql, params).fetchone()[0]
    conn.close()

    bars, mkt_rets = load_market()
    rows, censor = compute_forward(trades, bars, mkt_rets)
    for row in rows:
        row.update(load_da_fields(row))

    print(f"干净 DA 成交 (A9/A10, 时间轴=trade_date 入场日): {total_clean}; "
          f"去扇出 join 后行数: {len(trades)}; "
          f"裸 (date,id) 连接行数: {fanout_probe} "
          f"(裸==去扇出 => 无扇出; total_clean-len(trades) 行为指令缺行)")
    print(f"删失/缺缓存计数: {dict(censor) or '无'}")
    print(f"市场代理: bars_cache 等权日收益 {min(mkt_rets)} ~ {max(mkt_rets)}")
    print("口径: 锚=实际成交价 (不读已预签名的 fwd_return_* 列); "
          "t_cl=trade级+按日聚类稳健方差; daily_mean_equal_weight=仓内口径")

    xval = cross_validate_verdicts(open_ro(DB_PATH), rows)
    print("verdict_outcomes 交叉验证 (锚不同, 只验符号一致): "
          + "; ".join(f"{k}: n={v.get('n')} agree={v.get('sign_agreement', 0):.1%}"
                      f" r={v.get('pearson_r')}"
                      if v.get("n") else f"{k}: n=0"
                      for k, v in xval.items()))

    labels = {"ret_30m": "30m", "ret_60m": "60m", "ret_120m": "120m",
              "ret_240m": "240m", "ret_eod": "eod",
              "ret_t1": "t+1", "ret_t3": "t+3", "ret_t5": "t+5",
              "ret_t1_close": "t+1_close_anchor", "ret_t3_close": "t+3_close_anchor",
              "ret_t5_close": "t+5_close_anchor",
              "ret_t1_adj": "t+1_mkt_adj_aligned", "ret_t3_adj": "t+3_mkt_adj_aligned",
              "ret_t5_adj": "t+5_mkt_adj_aligned"}

    script_sha = hashlib.sha256(SCRIPT_PATH.read_bytes()).hexdigest()
    report = {"generated_by": "scripts/da_forward_edge_scorecard.py",
              "script_sha256": script_sha,
              "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
              "read_only": True,
              "time_axis": "trade_date (入场日; exit_time 轴人群不同, 未用)",
              "anchor": ("原始列=实际成交价; t+N 的 _close/_adj 列=入场日收盘价 "
                         "(窗口与市场基准严格对齐, 口径已显式披露); "
                         "未用预签名的 fwd_return_* 列"),
              "day_cluster_defs": {
                  "t_cl": "trade 级均值 + 按日聚类的稳健方差 (influence-function)",
                  "daily_mean_equal_weight": "每日每笔均值的等权平均 (仓内既有口径)"},
              "verdict_cross_validation": xval,
              "cohort": {"clean_da_trades": total_clean,
                         "joined_rows": len(rows),
                         "join_note": "(date,id) 复合键 + MIN(id) 去扇出; "
                                      "total_clean-joined 为指令缺行",
                         "start": args.start, "end": args.end},
              "censorship": dict(censor),
              "forward_returns": {},
              "field_analysis": run_field_analysis(rows)}

    for key in HORIZON_KEYS + CLOSE_KEYS + ADJ_KEYS:
        lbl = labels.get(key, key)
        b = horizon_block(rows, key, lbl)
        report["forward_returns"][lbl] = b
        o = b["overall"]
        if o:
            t = f"{o['t_cl']:+.2f}" if o.get("t_cl") is not None else "n/a"
            dm = b["daily_mean_equal_weight"] or {}
            dms = (f"dayEW mean={dm['mean']:+.3f}% t={dm['t']:+.2f} "
                   f"(days={dm['days']})") if dm.get("days") else "dayEW n/a"
            print(f"  {lbl:14s} n={o['n']:3d}/{len(rows)} mean={o['mean']:+.3f}% "
                  f"se={o['se']:+.3f} t_cl={t} pos={o['pos_rate']:.1%} | {dms}")
        else:
            print(f"  {lbl:14s} 无样本")

    print("\n字段值域/填充率 (先验后分, C12 量纲纪律):")
    for name, get, bucket, note in FIELD_SPECS:
        vals = [get(r) for r in rows]
        nonnull = [v for v in vals if v is not None and v != ""]
        if bucket is not None:
            cnt = defaultdict(int)
            for v in nonnull:
                b = bucket(v)
                if b is not None:
                    cnt[b] += 1
        else:
            cnt = defaultdict(int)
            for v in nonnull:
                cnt[str(v)[:24]] += 1
        top = sorted(cnt.items(), key=lambda kv: -kv[1])[:8]
        print(f"  {name:24s} fill={len(nonnull):3d}/{len(rows)} "
              f"distinct={len(cnt):3d} top={top}"
              + (f"  [{note}]" if note else ""))

    passing = threshold_passing(report["field_analysis"])
    print("\n字段分桶区分度 (目标=前向方向收益; 30m/120m/eod/t1; "
          f"桶 n<{MIN_BUCKET_N} 已剔除, 不进 range/eta2):")
    for name, diag in report["field_analysis"].items():
        if not diag.get("measurable"):
            print(f"  {name:24s} 不可测: {diag.get('reason')}")
            continue
        for hl, h in (diag.get("horizons") or {}).items():
            es = h["eta_sq"]
            rt = h["range_cluster_t"]
            ess = f"{es:.3f}" if es is not None else "n/a"
            rts = f"{rt:+.2f}" if rt is not None else "n/a"
            verdict = ("不可分辨" if (es is None or es < 0.01 or rt is None
                                     or abs(rt) < 2) else "有梯度")
            bk = {k: v["n"] for k, v in h["buckets"].items() if v}
            print(f"  {name:24s} {hl:4s} eta2={ess} range={(h['range'] or 0):+.3f}% "
                  f"range_t={rts} [{verdict}] buckets={bk}")

    print("\n全量过阈组合 (eta2>=0.01 且 |range_t|>=2, 极值桶 n>=%d):" % MIN_BUCKET_N)
    if passing:
        for c in passing:
            print(f"  {c['field']} x {c['horizon']}: eta2={c['eta_sq']:.3f} "
                  f"range={c['range']:+.3f}% t={c['range_t']:+.2f} "
                  f"extremes={c['extreme_buckets']}")
    else:
        print("  无 (所有字段×持有期组合均未过阈)")
    report["threshold_passing_combos"] = passing

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1,
                                       default=str))
        print(f"\n报告已写: {out_path}")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
