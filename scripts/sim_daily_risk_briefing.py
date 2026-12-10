#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SIM 每日风险简报 (记录侧, DEB-20261208-sim-acceleration §3) —— **record-only, 零干预, 文件产物无推送**.

定位
----
把「两周持续亏损」的决策信息合并成一份每晨可读的简报, 补三个已实证的盲区:
  ① 手动 REAL 券商真值从未被任何日报 surface (智谱 HK.02513 −59.96% 直到 12-08 才入档);
  ② SIM 左尾出血族 (OVERNIGHT_GAP_STOP) 没有每日可见的台账与趋势;
  ③ 当前持仓的隔夜跳空尾部敞口 / 新鲜催化剂 / 已知宏观事件分散在多个产物, 无合并视图。
本简报**只汇总只读事实**, 不下单、不改仓、不推送、不调模型/券商; 手动仓 (MU/HK) 决策权归用户,
简报只负责「让信息可见」。SIM 新仓继续 (RFC-223 项1/2 否决沿用), 本简报不改变任何交易行为。

五段
----
  §1 手动 REAL 券商真值: live_position_snapshots 最新 snapshot_date 全市场持仓,
     按 |pl_usd| 降序 (HKD→USD 固定近似 7.8, 声明性换算非实时汇率), synced_at >24h 标 STALE。
  §2 SIM 左尾台账: capital_state 权益/峰值回撤 + 滚动 14 ET 日 & 累计 exit_reason 族
     (n/净/胜率) + DA/EXT 车道拆分。
  §3 当前 SIM 隔夜敞口: 每仓 notional × 跳空 q95/q99 (B4 同口径纯函数) → 尾部风险 $,
     对照 B4 两预算臂的描述性 would-trim (非指令); 已知宏观事件 (手工日历) + 财报日历旗标。
  §4 催化剂: us_news 新鲜 ≤24h (fetched_at=本机 CST) 标题级 adverse/supportive 词法
     (复用 playbook_event_risk_shadow 常量与剥 URL 卫生) + 该影子最新 verdict (只读产物)。
  §5 闭环进度: 出血点 owner/下一机械点/验收门 (代码常量, 更新须同步 DEB) + 活体采样门进度。

硬边界
------
- 三库全部 `file:...?mode=ro` + PRAGMA query_only=ON; 日K/影子产物为只读文件。
- 零券商/模型/网络调用; 零交易 DB 写; **无推送** (文件产物 + stdout, 不接 app/push hub)。
- 开关 SIM_RISK_BRIEFING (缺省 false, 每轮现读 .env.us/环境); 关闭 ⇒ DISABLED 零访问。
- 缺失源 fail-soft: 单段失败标 errors 并继续其余段 (简报必须可达, 不因单源缺数整体消失)。
- 预算臂 would-trim 是**描述性反事实** (B4 影子预注册常量), 不构成任何交易指令或授权。

产物
----
  <out>/latest.json            每轮原子覆盖 (结构化全量)
  <out>/briefing_YYYYMMDD.md   当日人类可读简报 (CST 日期; 同日重跑原子覆盖当日文件)
  stdout                       打印 markdown (cron 日志留痕)

跑法: cron `30 8 * * 2-6` (Asia/Shanghai, B4 05:40/06:20 与事件影子 */15 之后), timeout 300。
     --dry 只打印不落盘; --as-of ISO 覆盖 (测试用)。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import shadow_runtime  # noqa: E402
from scripts.ext_event_risk_shadow import (  # noqa: E402
    _alias_terms,
    _open_ro,
    _parse_ts,
    _term_in_text,
)
from scripts.playbook_event_risk_shadow import (  # noqa: E402
    ADVERSE_TITLE_RE,
    EXTRA_ALIASES,
    SUPPORTIVE_TITLE_RE,
    _sanitize_text,
    _ticker,
    load_open_sim_positions,
)
from scripts.overnight_gap_budget_shadow import (  # noqa: E402
    ARMS,
    _arm_key,
    budget_trim,
    lane_median_q99,
    load_kline,
    resolve_gap,
)

SCHEMA = "sim_daily_risk_briefing.v1"
ENV_FLAG = "SIM_RISK_BRIEFING"
ET = ZoneInfo("America/New_York")
CST = ZoneInfo("Asia/Shanghai")

DEFAULT_TRADE_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_LIVE_DB = ROOT / "data" / "ftseek_us_live.db"
DEFAULT_NEWS_DB = ROOT / "data" / "rsshub_us" / "news_us.db"
DEFAULT_KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
DEFAULT_EVENT_LATEST = ROOT / "data" / "shadow" / "playbook_event_risk" / "latest.json"
DEFAULT_B4_LATEST = ROOT / "data" / "shadow" / "overnight_gap_budget" / "latest.json"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "shadow" / "sim_risk_briefing"

# --- 声明性常量 (非实时数据, 契约测试钉死) ---
HKD_PER_USD = 7.8          # 近似固定换算, 仅用于跨市场 |亏损| 排序与量级感知
STALE_HOURS = 24.0         # 券商快照 synced_at 超龄阈值
FRESH_NEWS_HOURS = 24.0    # 催化剂新鲜窗 (fetched_at, 本机 CST)
TWO_WEEK_ET_DAYS = 14
MAX_HITS_PER_SYMBOL = 5

# 手动仓别名 (US 新闻源对港股标的的覆盖有限, 仅描述性匹配; 不改生产 sector map)
MANUAL_ALIASES: Dict[str, Tuple[str, ...]] = {
    "HK.00700": ("Tencent", "腾讯"),
    "HK.02513": ("Zhipu", "智谱"),
    "HK.00100": ("MiniMax", "MINIMAX"),
}

# 已知宏观事件 (手工维护日历, 仅提示非信号; 以 handoff 现役队列为准)
KNOWN_MACRO_EVENTS: Tuple[Dict[str, str], ...] = (
    {"date_et": "2026-12-09", "time_et": "14:00",
     "label": "FOMC 利率决议+点阵图 (CST 12-10 03:00 凌晨)", "scope": "macro"},
)

# 出血点闭环台账 (2026-12-08 立档; 更新须同步 DEB-20261208-sim-acceleration §5)
BLEEDING_POINTS: Tuple[Dict[str, str], ...] = (
    {"id": "overnight_gap_stop",
     "title": "OVERNIGHT_GAP_STOP 隔夜尾部止损族 (两周唯一净负出血族; 12-08 勘误: 族名不副实, "
              "判据=持仓过夜+亏损≥3%, 无 gap 校验, 见 app/core/models.py:140)",
     "evidence": "审计窗(11-24起) 9 笔 −$2,427.31; 累计 37 笔 −$10,404.30 (trade_records 只读)。"
                 "12-08 分解: 真跳空(开盘已穿SL) 15 笔 −$5,237.70 + 盘中漂移触SL 16 笔 −$3,529.94 "
                 "+ SNDK 拆股基准隔离 3 + 无日K 3; 真跳空执行滑点 Σ$170.19 (~1.6% 族亏, 执行非主杠杆)",
     "owner": "agent 影子采证 + 用户裁决",
     "next": "B4 overnight_gap_budget_shadow ≥30 夜 ∧ ≥10 ET 日 或 2027-01-31 死线 "
             "(B4 只覆盖真跳空段 ~60% 已分类族亏; 盘中漂移段属 entry-confirm/RFC-213 轴)",
     "acceptance": "某臂 Σdelta_net>0 ∧ winner_miss≤1/3 ∧ 剔最大绝对贡献夜仍>0 ⇒ 另立 RFC+用户裁; 否则 FAIL 留档",
     "ref": "DEB-20261208-latest-trading-chain §3/§7 + DEB-20261208-sim-acceleration §4"},
    {"id": "sl_initial",
     "title": "SL_INITIAL 初始止损族 (累计第二大出血)",
     "evidence": "累计 52 笔 −$7,131.48; 审计窗(11-24起) 2 笔 −$230.24",
     "owner": "agent 采证 + 用户裁决",
     "next": "entry-confirm forward 两臂覆盖率≥95% (现役 A 表③); RFC-213 无 LLM trailing 配对影子为唯一候选新实验",
     "acceptance": "前瞻样本门 + 扣费/滑点/日聚类/误杀赢家一起验收; 不得拿回放直接转正",
     "ref": "DEB-20261208-latest-trading-chain §7"},
    {"id": "fees",
     "title": "费用侵蚀 (毛亏之外的第二层)",
     "evidence": "审计窗(11-24起) 费 $249.59 vs 毛 −$1,221.35 (费占毛亏 ~20%)",
     "owner": "agent 观察 + 用户裁决",
     "next": "fee_gate 层2 12-14 观察期满再议代码退役",
     "acceptance": "观察期满读数 + 注册表 note 更新; 生产 fee_gate 不动",
     "ref": "handoff 现役 A 表 fee_gate 行"},
    {"id": "manual_real_blindspot",
     "title": "手动 REAL 仓盲区 (智谱 −59.96% 此前从未被 surface)",
     "evidence": "live_position_snapshots 12-07: HK.02513 −HK$308,740 (≈−US$39.6k)",
     "owner": "用户自决 (agent 只 surface, 不触碰手动仓)",
     "next": "本简报 §1 每日可见 + RFC-223 项5 REAL 新鲜度契约 (候选, 另批)",
     "acceptance": "快照 ≤24h 且全市场持仓每日可见; STALE 旗标不被静默",
     "ref": "DEB-20261208-rfc223-phase0 §3 + DEB-20261208-sim-acceleration §3"},
    {"id": "catalyst_coverage",
     "title": "催化剂→出场/隔夜侧覆盖 (事件影子)",
     "evidence": "playbook_event_risk_shadow 12-08 激活, 首轮 2 pairs ∧ 1 ET 日",
     "owner": "agent 采证 + 用户裁决",
     "next": "cron 7-59/15 自然采样 ≥30 pairs ∧ ≥10 ET 日 或 2027-01-31 死线",
     "acceptance": "费后 delta/日聚类 CI80/winner-miss 率/延迟覆盖; 生产接线须过门后另立 RFC+用户裁",
     "ref": "DEB-20261208-catalyst §5/§7"},
)

# 观察日历 (手工维护, CST; 以 handoff 现役队列为准)
OBSERVATION_CALENDAR: Tuple[Dict[str, str], ...] = (
    {"date_cst": "2026-12-08", "label": "16:55 第二夜 FINAL / 17:00 EXT 首个盘前 cohort (RFC-220)"},
    {"date_cst": "2026-12-10", "label": "FOMC 凌晨 (CST 03:00) — 隔夜宏观事件窗"},
    {"date_cst": "2026-12-14", "label": "fee_gate 层2 观察期满"},
    {"date_cst": "2026-12-18", "label": "be_half 复核 (修正重算 FAIL, 仅设计)"},
    {"date_cst": "2026-12-28", "label": "da_frequency_cap_pivot 死线"},
)


def _f(value: Any, nd: int = 2) -> str:
    try:
        return f"{float(value):,.{nd}f}"
    except (TypeError, ValueError):
        return "—"


def _atomic_write_text(path: Path, text: str) -> None:
    """tmp + fsync + os.replace 原子写纯文本 (与 shadow_runtime.atomic_write_json 同纪律)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    os.replace(tmp, path)


def load_manual_positions(conn) -> Dict[str, Any]:
    """最新 snapshot_date 全市场手动仓快照; HKD→USD 声明性换算; |pl_usd| 降序。"""
    row = conn.execute("SELECT MAX(snapshot_date) FROM live_position_snapshots").fetchone()
    snapshot_date = row[0] if row else None
    if not snapshot_date:
        return {"snapshot_date": None, "positions": [], "total_pl_usd": 0.0}
    rows = conn.execute(
        "SELECT snapshot_date, market, symbol, stock_name, qty, cost_price, cur_price,"
        " market_val, pl_val, pl_ratio, currency, synced_at"
        " FROM live_position_snapshots WHERE snapshot_date = ?",
        (snapshot_date,),
    ).fetchall()
    positions: List[Dict[str, Any]] = []
    synced_at = None
    for r in rows:
        d = dict(r)
        currency = str(d.get("currency") or "").upper()
        fx = HKD_PER_USD if currency == "HKD" else 1.0
        try:
            pl_usd = float(d.get("pl_val") or 0) / fx
        except (TypeError, ValueError):
            pl_usd = 0.0
        try:
            mv_usd = float(d.get("market_val") or 0) / fx
        except (TypeError, ValueError):
            mv_usd = 0.0
        d["pl_usd"] = round(pl_usd, 2)
        d["market_val_usd"] = round(mv_usd, 2)
        d["fx_to_usd"] = fx
        positions.append(d)
        synced_at = d.get("synced_at") or synced_at
    positions.sort(key=lambda p: abs(p["pl_usd"]), reverse=True)
    return {
        "snapshot_date": snapshot_date,
        "synced_at": synced_at,
        "positions": positions,
        "total_pl_usd": round(sum(p["pl_usd"] for p in positions), 2),
    }


def staleness_hours(synced_at: Any, now_dt: datetime) -> Optional[float]:
    if not synced_at:
        return None
    try:
        ts = _parse_ts(str(synced_at), field="synced_at")
    except ValueError:
        return None
    return round((now_dt.astimezone(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds() / 3600.0, 2)


def left_tail_stats(conn, since_date: str) -> Dict[str, Any]:
    """滚动窗 + 累计 exit_reason 族台账 (只读 trade_records, PLAYBOOK_SIM 已平)。"""
    def _block(where: str, params: Sequence[Any]) -> Dict[str, Any]:
        rows = conn.execute(
            "SELECT exit_reason, COUNT(*) n, SUM(pnl_net) net, SUM(realized_pnl) gross,"
            " SUM(fees_est) fees, SUM(CASE WHEN pnl_net > 0 THEN 1 ELSE 0 END) wins"
            " FROM trade_records WHERE source_type='PLAYBOOK_SIM' AND exit_price > 0"
            + where + " GROUP BY exit_reason ORDER BY net ASC", params).fetchall()
        by_reason = [{"exit_reason": r["exit_reason"] or "(null)", "n": r["n"],
                      "net": round(r["net"] or 0, 2), "gross": round(r["gross"] or 0, 2),
                      "fees": round(r["fees"] or 0, 2), "wins": r["wins"] or 0,
                      "win_rate": round((r["wins"] or 0) / r["n"], 4) if r["n"] else None}
                     for r in rows]
        total_n = sum(r["n"] for r in by_reason)
        return {
            "n": total_n,
            "net": round(sum(r["net"] for r in by_reason), 2),
            "gross": round(sum(r["gross"] for r in by_reason), 2),
            "fees": round(sum(r["fees"] for r in by_reason), 2),
            "wins": sum(r["wins"] for r in by_reason),
            "win_rate": round(sum(r["wins"] for r in by_reason) / total_n, 4) if total_n else None,
            "by_reason": by_reason,
        }

    two_week = _block(" AND exit_time >= ?", (since_date,))
    cumulative = _block("", ())
    lanes = conn.execute(
        "SELECT CASE WHEN decision_id LIKE 'DA-%' THEN 'DA'"
        " WHEN decision_id LIKE 'EXT-%' THEN 'EXT' ELSE 'OTHER' END lane,"
        " COUNT(*) n, SUM(pnl_net) net,"
        " SUM(CASE WHEN exit_reason='OVERNIGHT_GAP_STOP' THEN 1 ELSE 0 END) gap_n,"
        " SUM(CASE WHEN exit_reason='OVERNIGHT_GAP_STOP' THEN pnl_net ELSE 0 END) gap_net"
        " FROM trade_records WHERE source_type='PLAYBOOK_SIM' AND exit_price > 0"
        " AND exit_time >= ? GROUP BY lane", (since_date,)).fetchall()
    two_week["by_lane"] = [
        {"lane": r["lane"], "n": r["n"], "net": round(r["net"] or 0, 2),
         "gap_stop_n": r["gap_n"] or 0, "gap_stop_net": round(r["gap_net"] or 0, 2)}
        for r in lanes]
    return {"since_et_date": since_date, "two_week": two_week, "cumulative": cumulative}


def sim_peak_drawdown_threshold() -> Optional[float]:
    """SIM 峰值回撤停新线 (SSOT: risk.account.sim.max_peak_drawdown).

    读取失败返回 None — 简报显示“未知”, 绝不回落硬编码 5% (会掩盖 10% 放宽)。
    """
    try:
        from app.risk.account_circuit_breaker import get_peak_drawdown_threshold
        value = float(get_peak_drawdown_threshold("sim"))
        return value if 0 < value < 1 else None
    except Exception as exc:
        print(f"[warn] SIM 峰值回撤阈值读取失败 (显示未知, 不假设 5%): {exc}",
              file=sys.stderr)
        return None


def load_capital(conn) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT current_equity, peak_equity, initial_capital, market_value, drawdown_pct, last_update"
        " FROM capital_state WHERE trade_env=1 ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return {}
    d = dict(row)
    try:
        d["drawdown_pct"] = round(float(d.get("drawdown_pct") or 0) * 100, 2)
    except (TypeError, ValueError):
        pass
    return d


def exposure_table(positions: Sequence[Dict[str, Any]], symbols: Dict[str, Any],
                   equity: Optional[float], lane_median: Optional[float],
                   today_et: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for pos in positions:
        symbol = str(pos["symbol"])
        bars = (symbols.get(symbol) or {}).get("bars") or []
        bar = bars[-1] if bars else None
        gap = resolve_gap(symbols, symbol, lane_median)
        close = None
        last_date = None
        if bar:
            try:
                close = float(bar["close"])
                last_date = str(bar.get("time", ""))[:10]
            except (TypeError, ValueError, KeyError):
                close = None
        qty = float(pos.get("quantity") or 0)
        row: Dict[str, Any] = {
            "symbol": symbol, "trade_id": pos.get("id"), "direction": pos.get("direction"),
            "qty": qty, "close_price": close, "last_bar_date": last_date,
            "kline_stale": bool(last_date and last_date < today_et),
            "notional_usd": round(qty * close, 2) if close else None,
            **gap,
        }
        if close and equity:
            row["tail_risk_usd"] = round(qty * close * gap["gap_q99"], 2)
            row["arms"] = {_arm_key(a): budget_trim(qty, close, gap["gap_q99"], a * equity)
                           for a in ARMS}
        out.append(row)
    return out


def catalyst_scan(news_conn, sim_positions: Sequence[Dict[str, Any]],
                  manual_positions: Sequence[Dict[str, Any]],
                  now_cst: datetime, event_latest: Dict[str, Any]) -> Dict[str, Any]:
    """新鲜 us_news 标题级词法 + 事件影子 verdict; 手动仓仅信息面 (用户自决)。"""
    since = (now_cst - timedelta(hours=FRESH_NEWS_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")
    rows = news_conn.execute(
        "SELECT id, title, summary, source_name, published_at, fetched_at, symbols"
        " FROM us_news WHERE fetched_at >= ? ORDER BY fetched_at DESC, id DESC", (since,)).fetchall()
    verdict_by_symbol = {}
    for p in (event_latest.get("positions") or []):
        verdict_by_symbol[str(p.get("symbol"))] = p.get("verdict")
    targets: List[Dict[str, Any]] = []
    for pos in sim_positions:
        ticker = _ticker(str(pos["symbol"]))
        targets.append({"symbol": str(pos["symbol"]), "origin": "SIM",
                        "direction": str(pos.get("direction") or "LONG").upper(),
                        "terms": _alias_terms(ticker, EXTRA_ALIASES.get(ticker, ()))})
    for pos in manual_positions:
        symbol = str(pos.get("symbol"))
        ticker = _ticker(symbol)
        extra = MANUAL_ALIASES.get(symbol, ())
        name = str(pos.get("stock_name") or "")
        terms = _alias_terms(ticker, tuple(extra) + ((name,) if name else ()))
        targets.append({"symbol": symbol, "origin": "MANUAL_REAL",
                        "direction": "LONG", "terms": terms})
    per_symbol: List[Dict[str, Any]] = []
    total_hits = 0
    for target in targets:
        short = target["direction"] == "SHORT"
        hits: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            title = _sanitize_text(d.get("title"))
            try:
                tagged = json.loads(d.get("symbols") or "[]")
            except (TypeError, ValueError):
                tagged = []
            tagged_match = target["symbol"] in tagged or any(
                str(t).upper().endswith("." + _ticker(target["symbol"])) for t in tagged)
            title_match = any(_term_in_text(title, term) for term in target["terms"])
            if not (tagged_match or title_match):
                continue
            adverse = bool(ADVERSE_TITLE_RE.search(title))
            supportive = bool(SUPPORTIVE_TITLE_RE.search(title))
            if short:
                adverse, supportive = supportive, adverse
            tone = "CONFLICT" if adverse and supportive else (
                "adverse" if adverse else ("supportive" if supportive else "neutral"))
            hits.append({"title": title, "source_name": d.get("source_name"),
                         "published_at": d.get("published_at"), "fetched_at": d.get("fetched_at"),
                         "tone": tone, "match": "tagged" if tagged_match else "title"})
            if len(hits) >= MAX_HITS_PER_SYMBOL:
                break
        total_hits += len(hits)
        per_symbol.append({"symbol": target["symbol"], "origin": target["origin"],
                           "event_shadow_verdict": verdict_by_symbol.get(target["symbol"]),
                           "hits": hits})
    return {"fresh_window_hours": FRESH_NEWS_HOURS, "news_rows_scanned": len(rows),
            "total_hits": total_hits, "per_symbol": per_symbol,
            "event_shadow_as_of": event_latest.get("as_of")}


def earnings_flags(conn, symbols: Sequence[str], today_et: str) -> List[Dict[str, Any]]:
    """earnings_calendar 未来 7 日旗标 (fail-soft: 表稀疏/缺失 ⇒ 空列表, 不造数据)。"""
    try:
        horizon = (datetime.fromisoformat(today_et) + timedelta(days=7)).date().isoformat()
        rows = conn.execute(
            "SELECT symbol, earnings_date, source FROM earnings_calendar"
            " WHERE earnings_date >= ? AND earnings_date <= ? ORDER BY earnings_date, symbol",
            (today_et, horizon)).fetchall()
    except Exception:
        return []
    wanted = {str(s) for s in symbols}
    return [{"symbol": r["symbol"], "earnings_date": r["earnings_date"], "source": r["source"]}
            for r in rows if str(r["symbol"]) in wanted]


def earnings_calendar_state(conn) -> str:
    """earnings_calendar 载体状态: ok / empty / missing (fail-soft, 不造数据)。

    empty = 已知接线缺口 (2026-08-28 D1 反向核查, app/risk/earnings_guard._calendar_empty):
    唯一写方 update_earnings_calendar 从未被喂数 ⇒ 主库整表 0 行, DB 财报门 (财报期 ATR
    上限) 恒不生效; 真实财报数据走 app/data/earnings_calendar.py (API+内存缓存) 喂另一套
    guard。是否接线属人工裁决 (DEB-20261208-sim-acceleration §9 P3), 本简报只让它可见。
    """
    try:
        n = conn.execute("SELECT COUNT(*) FROM earnings_calendar").fetchone()[0]
        return "ok" if n else "empty"
    except Exception:
        return "missing"


def render_markdown(payload: Dict[str, Any]) -> str:
    lines: List[str] = []
    ap = lines.append
    ap(f"# SIM 每日风险简报 · {payload.get('briefing_date_cst')} (CST)")
    ap("")
    ap(f"> 生成 {payload.get('generated_at')} · record-only 文件产物, 无推送/无订单 · "
       f"状态 {payload.get('status')}")
    ap("> 手动 REAL 仓 (MU/HK) 决策权归用户; 本简报只让信息可见。预算 would-trim 为描述性反事实, 非指令。")
    ap("")
    # §1
    man = payload["sections"]["manual_real"]
    ap("## §1 手动 REAL 券商真值 (最新快照, 按 |浮亏 USD| 降序)")
    if man.get("positions"):
        stale = man.get("stale")
        ap(f"- 快照日 {man.get('snapshot_date')} · synced_at {man.get('synced_at')} · "
           f"龄 {man.get('staleness_hours')}h {'⚠️ STALE(>24h)' if stale else '(≤24h)'}")
        ap("- HKD→USD 按固定近似 7.8 换算 (声明性, 非实时汇率)")
        ap("")
        ap("| 市场 | 标的 | 名称 | 数量 | 成本 | 现价 | 浮亏(原币) | 幅度% | ≈USD |")
        ap("|---|---|---|---|---|---|---|---|---|")
        for p in man["positions"]:
            ap(f"| {p.get('market')} | {p.get('symbol')} | {p.get('stock_name') or ''} "
               f"| {_f(p.get('qty'), 0)} | {_f(p.get('cost_price'))} | {_f(p.get('cur_price'))} "
               f"| {_f(p.get('pl_val'))} {p.get('currency')} | {_f(p.get('pl_ratio'))} "
               f"| {_f(p.get('pl_usd'))} |")
        ap(f"- 合计 ≈ **US${_f(man.get('total_pl_usd'))}** (跨市场声明性换算)")
    else:
        ap("- 无快照数据 (源缺失或空仓, 见 errors)")
    ap("")
    # §2
    lt = payload["sections"]["sim_left_tail"]
    cap = lt.get("capital") or {}
    tw = lt.get("two_week") or {}
    cum = lt.get("cumulative") or {}
    ap("## §2 SIM 左尾台账 (PLAYBOOK_SIM 已平)")
    _dd_thr = lt.get("sim_peak_drawdown_threshold")
    _dd_now = cap.get("drawdown_pct")
    if _dd_thr is None:
        _dd_rule = "ACB SIM 阈值**未知** (读取失败; 不猜默认档)"
    else:
        _dd_txt = f"{float(_dd_thr) * 100:.0f}%"
        if _dd_now is None:
            _dd_state = "回撤未知, 不判断"
        elif abs(float(_dd_now)) >= float(_dd_thr) * 100:
            # drawdown_pct 生产写入为负 (如 -12.0 表示回撤 12%), 必须取绝对值比较。
            _dd_state = f"已触/超过 {_dd_txt}"
        else:
            _dd_state = f"未触 {_dd_txt}"
        _dd_rule = f"ACB SIM {_dd_txt} 停新线 ({_dd_state})"
    ap(f"- 权益 **${_f(cap.get('current_equity'))}** / 峰值 ${_f(cap.get('peak_equity'))} / "
       f"回撤 **{_f(cap.get('drawdown_pct'))}%** ({_dd_rule})")
    ap(f"- 滚动 {TWO_WEEK_ET_DAYS} ET 日 (≥{tw.get('since_et_date', lt.get('since_et_date'))}): "
       f"n={tw.get('n')} 净 **${_f(tw.get('net'))}** (毛 ${_f(tw.get('gross'))} + 费 ${_f(tw.get('fees'))}) "
       f"胜率 {_f((tw.get('win_rate') or 0) * 100, 1)}%")
    ap(f"- 累计: n={cum.get('n')} 净 **${_f(cum.get('net'))}**")
    ap("")
    ap("| 出场族 | 两周n | 两周净$ | 累计n | 累计净$ |")
    ap("|---|---|---|---|---|")
    cum_by = {r["exit_reason"]: r for r in (cum.get("by_reason") or [])}
    for r in (tw.get("by_reason") or []):
        c = cum_by.get(r["exit_reason"], {})
        ap(f"| {r['exit_reason']} | {r['n']} | {_f(r['net'])} | {c.get('n', '—')} | {_f(c.get('net'))} |")
    for reason, c in cum_by.items():
        if reason not in {r["exit_reason"] for r in (tw.get("by_reason") or [])}:
            ap(f"| {reason} | 0 | 0.00 | {c.get('n')} | {_f(c.get('net'))} |")
    ap("")
    for lane in (tw.get("by_lane") or []):
        ap(f"- 车道 {lane['lane']}: n={lane['n']} 净 ${_f(lane['net'])} "
           f"(其中 GAP_STOP {lane['gap_stop_n']} 笔 ${_f(lane['gap_stop_net'])})")
    ap("")
    # §3
    ex = payload["sections"]["overnight_exposure"]
    ap("## §3 当前 SIM 隔夜跳空敞口 (描述性, B4 同口径)")
    eq = ex.get("equity_usd")
    arm_txt = " / ".join(
        f"{float(a) * 100:.2f}%权益=${_f(float(a) * eq)}" for a in (ex.get("arms") or [])
    ) if eq else "权益缺失"
    ap(f"- 权益基准 ${_f(eq)} · 预算臂 {arm_txt}")
    ap("")
    ap("| 标的 | 数量 | 收盘 | 名义$ | gap q95% | gap q99% | 尾部$ | 0.15%臂减至 | 0.30%臂减至 | K线 |")
    ap("|---|---|---|---|---|---|---|---|---|---|")
    for r in (ex.get("positions") or []):
        arms = r.get("arms") or {}
        a1 = arms.get("0.0015") or {}
        a2 = arms.get("0.0030") or {}
        ap(f"| {r['symbol']} | {_f(r.get('qty'), 0)} | {_f(r.get('close_price'))} "
           f"| {_f(r.get('notional_usd'))} | {_f((r.get('gap_q95') or 0) * 100)} "
           f"| {_f((r.get('gap_q99') or 0) * 100)} | {_f(r.get('tail_risk_usd'))} "
           f"| {a1.get('allowed_qty', '—')}/{_f(r.get('qty'), 0)} "
           f"| {a2.get('allowed_qty', '—')}/{_f(r.get('qty'), 0)} "
           f"| {'⚠️陈旧' if r.get('kline_stale') else r.get('last_bar_date') or '缺'} |")
    for ev in (ex.get("known_events") or []):
        ap(f"- 📅 已知事件: {ev.get('date_et')} {ev.get('time_et')} ET — {ev.get('label')}")
    if ex.get("known_events"):
        # 12-08 复核 B2: 已知宏观事件窗 (FOMC 等) 的 q99 尾窗低估描述句 — 仅提示非门,
        # 预注册常量/预算臂逐字未动。
        ap("- ⚠️ 注: 上表 gap q95/q99 为历史尾随窗估计, FOMC 等已知宏观事件窗分布非平稳, "
           "尾随窗 q99 系统性低估该窗真实尾部风险 (描述性提示, 非门/非指令)")
    for fl in (ex.get("earnings_flags") or []):
        ap(f"- 📅 财报旗标: {fl['symbol']} {fl['earnings_date']} (source={fl.get('source')})")
    if not ex.get("earnings_flags"):
        _est = ex.get("earnings_calendar_state")
        if _est == "empty":
            ap("- 财报日历: earnings_calendar **整表为空** —— 已知接线缺口 (2026-08-28 D1: 唯一写方"
               "未被喂数, DB 财报门恒不生效; 见 app/risk/earnings_guard._calendar_empty), 非「无财报」保证")
        elif _est == "missing":
            ap("- 财报日历: earnings_calendar 表缺失 (fail-soft), 非「无财报」保证")
        else:
            ap("- 财报日历: 持仓标的未来 7 日无落库记录 (日历稀疏, 非「无财报」保证)")
    ap("")
    # §4
    cat = payload["sections"]["catalysts"]
    ap(f"## §4 催化剂 (us_news 新鲜 ≤{FRESH_NEWS_HOURS:.0f}h, 标题级词法; 扫描 {cat.get('news_rows_scanned')} 行)")
    for s in (cat.get("per_symbol") or []):
        verdict = s.get("event_shadow_verdict")
        head = f"- **{s['symbol']}** ({s['origin']})"
        if verdict:
            head += f" · 事件影子 verdict={verdict}"
        ap(head)
        if not s.get("hits"):
            ap("  - 新鲜窗内无标题级命中 (覆盖≠保证)")
        for h in (s.get("hits") or []):
            ap(f"  - [{h['tone']}] {h['title']} — {h.get('source_name')} ({h.get('published_at')})")
    ap("")
    # §5
    cl = payload["sections"]["closure"]
    ap("## §5 出血点闭环进度 (owner/下一机械点/验收门)")
    for b in (cl.get("bleeding_points") or []):
        ap(f"- **{b['title']}**")
        ap(f"  - 证据: {b['evidence']}")
        ap(f"  - owner: {b['owner']} · 下一步: {b['next']}")
        ap(f"  - 验收: {b['acceptance']}")
        if b.get("live_progress"):
            ap(f"  - 活体进度: {b['live_progress']}")
    ap("")
    ap("### 观察日历 (手工维护, 以 handoff 现役队列为准)")
    for c in (cl.get("calendar") or []):
        ap(f"- {c['date_cst']}: {c['label']}")
    ap("")
    if payload.get("errors"):
        ap("### ⚠️ 本 run 错误/缺源 (fail-soft, 其余段照常)")
        for e in payload["errors"]:
            ap(f"- {e}")
        ap("")
    ap("---")
    ap("边界: 本简报是只读事实汇总, 不是交易信号/授权; 跳空分位为历史尾随窗估计, 非未来保证; "
       "B4/事件影子均 record-only, 生产接线须过样本门后另立 RFC + 用户裁。")
    return "\n".join(lines) + "\n"


def build_payload(args: argparse.Namespace, now_dt: datetime) -> Dict[str, Any]:
    errors: List[str] = []
    today_et = now_dt.astimezone(ET).date()
    now_cst = now_dt.astimezone(CST)
    since_date = (today_et - timedelta(days=TWO_WEEK_ET_DAYS)).isoformat()

    manual: Dict[str, Any] = {"positions": [], "total_pl_usd": 0.0}
    capital: Dict[str, Any] = {}
    left_tail: Dict[str, Any] = {}
    sim_positions: List[Dict[str, Any]] = []
    earn_flags: List[Dict[str, Any]] = []
    earn_state = "unknown"
    try:
        conn = _open_ro(Path(args.trade_db))
        try:
            sim_positions = load_open_sim_positions(conn)
            capital = load_capital(conn)
            left_tail = left_tail_stats(conn, since_date)
            earn_flags = earnings_flags(
                conn, [str(p["symbol"]) for p in sim_positions], today_et.isoformat())
            earn_state = earnings_calendar_state(conn)
        finally:
            conn.close()
    except Exception as exc:
        errors.append(f"trade_db: {exc}")
    try:
        conn = _open_ro(Path(args.live_db))
        try:
            manual = load_manual_positions(conn)
        finally:
            conn.close()
    except Exception as exc:
        errors.append(f"live_db: {exc}")
    age = staleness_hours(manual.get("synced_at"), now_dt)
    manual["staleness_hours"] = age
    manual["stale"] = bool(age is None or age > STALE_HOURS)

    symbols = load_kline(Path(args.kline))
    if not symbols:
        errors.append(f"kline cache empty/unreadable: {args.kline}")
    lane_median = lane_median_q99(symbols) if symbols else None
    equity = None
    try:
        equity = float(capital.get("current_equity")) if capital.get("current_equity") else None
    except (TypeError, ValueError):
        equity = None
    exposure = exposure_table(sim_positions, symbols, equity, lane_median, today_et.isoformat())

    event_latest = shadow_runtime.read_json(Path(args.event_latest), default={}) or {}
    if not event_latest:
        errors.append(f"event shadow latest missing/unreadable: {args.event_latest}")
    b4_latest = shadow_runtime.read_json(Path(args.b4_latest), default={}) or {}

    catalysts: Dict[str, Any] = {"per_symbol": [], "total_hits": 0, "news_rows_scanned": 0}
    try:
        conn = _open_ro(Path(args.news_db))
        try:
            catalysts = catalyst_scan(conn, sim_positions, manual.get("positions") or [],
                                      now_cst, event_latest)
        finally:
            conn.close()
    except Exception as exc:
        errors.append(f"news_db: {exc}")

    bleeding = [dict(b) for b in BLEEDING_POINTS]
    for b in bleeding:
        if b["id"] == "overnight_gap_stop" and b4_latest:
            g = b4_latest.get("sample_gate") or {}
            b["live_progress"] = (f"B4 nights {g.get('nights', 0)}/{g.get('nights_required', 30)}"
                                  f" ∧ ET日 {g.get('et_days', 0)}/{g.get('et_days_required', 10)}"
                                  f" (status={b4_latest.get('status')})")
        if b["id"] == "catalyst_coverage" and event_latest:
            m = (event_latest.get("metrics") or {})
            g = event_latest.get("sample_gate") or {}
            b["live_progress"] = (f"pairs_total={m.get('pairs_total', '?')}"
                                  f" gate={g.get('pairs_progress', '?')}"
                                  f" ∧ ET日 {g.get('et_days_progress', '?')}"
                                  f" (status={event_latest.get('status', '?')})")

    known_events = [dict(e) for e in KNOWN_MACRO_EVENTS
                    if today_et.isoformat() <= e["date_et"]
                    <= (today_et + timedelta(days=7)).isoformat()]
    sim_dd_thr = sim_peak_drawdown_threshold()
    payload = {
        "schema": SCHEMA,
        "generated_at": now_dt.astimezone(timezone.utc).isoformat(),
        "briefing_date_cst": now_cst.date().isoformat(),
        "mode": "dry" if args.dry else "run",
        "status": "PARTIAL" if errors else "OK",
        "sections": {
            "manual_real": manual,
            "sim_left_tail": {"capital": capital,
                              "sim_peak_drawdown_threshold": sim_dd_thr,
                              **left_tail},
            "overnight_exposure": {
                "equity_usd": equity,
                "arms": [_arm_key(a) for a in ARMS],
                "lane_median_q99": round(lane_median, 6) if lane_median is not None else None,
                "positions": exposure,
                "known_events": known_events,
                "earnings_flags": earn_flags,
                "earnings_calendar_state": earn_state,
            },
            "catalysts": catalysts,
            "closure": {"bleeding_points": bleeding, "calendar": [dict(c) for c in OBSERVATION_CALENDAR]},
        },
        "counts": {
            "positions_sim": len(sim_positions),
            "positions_manual": len(manual.get("positions") or []),
            "catalyst_hits": catalysts.get("total_hits", 0),
            "errors": len(errors),
        },
        "errors": errors,
        "production_write": False,
        "orders_placed": 0,
        "limitations": [
            "HKD→USD 固定 7.8 声明性换算, 非实时汇率",
            "券商快照可能陈旧 (STALE 旗标), 未直连券商刷新 (零券商调用)",
            "跳空 q95/q99 为历史尾随窗估计, 非平稳分布下不构成未来保证",
            "催化剂标题级词法存在误杀/漏检 (事件影子正在实测), 覆盖≠保证",
            "出血点台账/观察日历为代码常量 (2026-12-08 立档), 更新须同步 DEB",
        ],
    }
    return payload


def run(args: argparse.Namespace) -> int:
    if not shadow_runtime.env_flag(ENV_FLAG):
        print("DISABLED")
        return 0
    now_dt = (_parse_ts(args.as_of, field="--as-of") if args.as_of
              else datetime.now(timezone.utc))
    payload = build_payload(args, now_dt)
    markdown = render_markdown(payload)
    if args.dry:
        print(markdown)
        return 0
    out_dir = Path(args.output_dir)
    shadow_runtime.atomic_write_json(out_dir / "latest.json", payload)
    md_path = out_dir / f"briefing_{now_dt.astimezone(CST).strftime('%Y%m%d')}.md"
    _atomic_write_text(md_path, markdown)
    print(markdown)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trade-db", default=str(DEFAULT_TRADE_DB))
    parser.add_argument("--live-db", default=str(DEFAULT_LIVE_DB))
    parser.add_argument("--news-db", default=str(DEFAULT_NEWS_DB))
    parser.add_argument("--kline", default=str(DEFAULT_KLINE))
    parser.add_argument("--event-latest", default=str(DEFAULT_EVENT_LATEST))
    parser.add_argument("--b4-latest", default=str(DEFAULT_B4_LATEST))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--as-of", default=None, help="ISO timestamp override (testing)")
    parser.add_argument("--dry", action="store_true", help="print preview, zero writes")
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
