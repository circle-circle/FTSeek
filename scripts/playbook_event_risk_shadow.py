#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Playbook SIM 持仓事件风险影子 (DEB-20261208-catalyst-to-decision-feasibility-and-playbook-event-shadow §5,
2026-12-08 用户批准选项 A「如果可以从逻辑和流程上用于提升判断和决策的问题，可以做落地优化」) —— **record-only, 零干预**.

定位
----
补齐「催化剂→出场/隔夜侧」的 Playbook SIM 覆盖缺口 (ext_event_risk_live_shadow 仅 EXT-% decision_id;
DA- 决策的 PLAYBOOK_SIM 持仓此前无事件再评估)。本影子对每只未平 PLAYBOOK_SIM 持仓:
  1. 复用 scripts/ext_event_risk_shadow.evaluate() 词法/实体引擎做直接相关事件基线判决;
  2. 叠加 us_news 兜底源 (Bernstein-MU 实例证明 event_stream 覆盖≠保证) + 影子本地内存板块
     同业传播 {MU, SNDK, WDC, STX} (MU 负面→SNDK 跳空链);
  3. 新鲜度闸 (published→seen ≤24h) + 标题级 adverse/supportive 词法 + 同日多空 CONFLICT 仲裁;
  4. SHADOW_EXIT_CANDIDATE 只记录「下一个官方开盘 (RTH open 为主) 影子出场 vs 实际出场」费后反事实。

预注册判据 (读前写死; 读数出来前不得改本段)
------------------------------------------
- 对象: trade_records source_type='PLAYBOOK_SIM' ∧ decision_id≠'' ∧ open ∧ closed-twin 排除
  (与 app/playbook/pipeline.py load_playbook_open_symbols 同口径, 仅 SIM; 不含 LIVE/MANUAL)。
- 事件窗: first_seen ∈ (entry_time, as_of]; 新鲜 = 0 ≤ published→seen ≤ 24h (lag 不可解析 ⇒ 不具候选资格)。
- 候选 = 新鲜 ∧ (官方一手显式反证 OR 标题级 adverse 词法命中 [直接/us_news/内存同业]);
  summary-only adverse 或 stale material ⇒ REVIEW; 同标的同 ET 日新鲜 adverse+supportive 标题命中 ⇒ CONFLICT (不产生候选)。
- SHORT 持仓 adverse/supportive 角色互换。
- 反事实出场 = verdict 之后第一个官方 RTH 开盘 (09:30 ET; verdict<09:30 当日, 否则下一工作日;
  假日无 bar ⇒ 顺延首个可用 bar 并标 price_date)。滑点 10bps (RTH open) / 30bps (若用盘前 tick, 仅参考不计经济);
  费 $1.99/腿地板。delta_usd = 影子出场腿净 PnL − 实际出场腿净 PnL (入场腿两臂相同, 相消);
  delta<0 = winner-miss (误杀)。未平仓 ⇒ 最新夜盘 tick/日K收盘标记, provisional=True。
- 样本门: ≥30 position-event pairs ∧ ≥10 ET 日; **死线 2027-01-31** 到期停采留档。
- 日聚类: 报告按 verdict ET 日聚类 delta 均值, CI80 用 t 分布 (scipy)。

硬边界
------
- 三库全部 `file:...?mode=ro` + PRAGMA query_only=ON (trade/event/news); 日K/夜盘为只读文件。
- 不下单、不写交易 DB、不推送、不触碰退出链/Gate/仓位; 不自称 avoided PnL (只记 shadow delta 估计)。
- 零模型/券商调用; 产物只落 --output-dir (默认 data/shadow/playbook_event_risk/)。
- 开关 PLAYBOOK_EVENT_RISK_SHADOW (缺省 false, 每轮现读 .env.us/环境); 关闭 ⇒ DISABLED 零 DB/目录访问。
- 与 ext_event_risk_live_shadow 在 ASML (decision_id=EXT-) 上重叠覆盖: 两者均 record-only, 互不消费, 不改对方 cohort。
- 不改生产 sector map / DA 注入 (RFC-208 独立变量) / REAL / MU/HK 手动仓。
- 输入卫生 (激活前修复, 零读数时落地): GOOGLE_NEWS_RSS summary 的 news.google.com 跳转 URL 会令
  别名 "Google" 全 feed 假阳性; 本进程在 _event_from_row 咽喉剥 HTML/URL (共享文件零改动, EXT 进程不受影响)。

产物
----
  <out>/pairs.jsonl         append-only, 身份=sha256(trade_id+decision_id+verdict+primary+hit_ids+规则版本)
  <out>/settlements.jsonl   append-only, 同 pair 状态变化 (如实际平仓) 追加新行, 报告取每 pair 最新
  <out>/latest.json         每轮原子覆盖 (counts/metrics/sample/errors/limitations)
  <out>/report.json         --report 模式原子覆盖

跑法: cron `7-59/15 * * * 1-5` (与 ext_event_risk */15 错峰), timeout 300。
     cron 带 --non-trading-hourly: 非交易日仅每小时首个 15 分钟槽实际评估, 其余槽零 DB/产物访问;
     交易日仍每 15 分钟; 手工运行不带该开关则不做 cadence 跳过。
     --dry 只打印不落盘; --report 汇总样本/延迟/经济/门进度; --as-of ISO 覆盖 (测试用)。
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import sqlite3
import sys
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import shadow_runtime  # noqa: E402
from app.playbook.shadow_tracker import is_trading_day  # noqa: E402
from app.data.daily_bar_basis import normalize_basis, raw_anchor_comparable  # noqa: E402
import scripts.ext_event_risk_shadow as _ers  # noqa: E402
from scripts.ext_event_risk_shadow import (  # noqa: E402
    MATERIALITY_THRESHOLD,
    _alias_terms,
    _iso_utc,
    _open_ro,
    _parse_ts,
    _relevance,
    evaluate,
)

# --- 输入卫生 (2026-12-08 激活前修复, 零读数时落地; 非规则变更) -------------------
# 实证 bug: GOOGLE_NEWS_RSS 的 summary 是 HTML 锚片段 <a href="https://news.google.com/...">,
# 别名 "Google" (词边界正则把 "." 当边界) 命中每条 Google News 摘要里的跳转域名 ⇒
# GOOG 对全 feed 假阳性 (FCC/FDA/MSCS 等 19 条无关 adverse → 假 SHADOW_EXIT_CANDIDATE)。
# 修复 = 在行→事件转换的唯一咽喉 _event_from_row 处剥掉 HTML 标签与裸 URL, 只留正文文本。
# 作用域: 仅本进程 (monkeypatch 模块属性, 共享文件零改动); ext_event_risk_live_shadow
# 独立进程不受影响。evaluate() 内部 _load_events 与本脚本 load_recent_events 同走此咽喉。
# 不改相关性/新鲜度/词法等任何预注册规则; facts.query 别名命中本窗实测=0, 不动 facts 语义。
_URL_RE = re.compile(r"https?://\S+", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _sanitize_text(text: Any) -> str:
    """HTML 锚/标签 + 裸 URL → 纯文本 (实体解码后压缩空白)。"""
    if not text:
        return ""
    cleaned = _TAG_RE.sub(" ", str(text))
    cleaned = html_lib.unescape(cleaned)
    cleaned = _URL_RE.sub(" ", cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


_ORIG_EVENT_FROM_ROW = _ers._event_from_row


def _sanitized_event_from_row(row: Dict[str, Any]) -> Dict[str, Any]:
    event = _ORIG_EVENT_FROM_ROW(row)
    event["headline"] = _sanitize_text(event.get("headline"))
    event["summary"] = _sanitize_text(event.get("summary"))
    return event


_ers._event_from_row = _sanitized_event_from_row  # 仅本进程; 见上方注释

SCHEMA = "playbook_event_risk_shadow.v1"
ENV_FLAG = "PLAYBOOK_EVENT_RISK_SHADOW"
ET = ZoneInfo("America/New_York")
CST = ZoneInfo("Asia/Shanghai")

DEFAULT_TRADE_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_EVENT_DB = ROOT / "data" / "event_stream.db"
DEFAULT_NEWS_DB = ROOT / "data" / "rsshub_us" / "news_us.db"
DEFAULT_KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
DEFAULT_OVERNIGHT_DIR = ROOT / "data" / "shadow" / "us_overnight"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "shadow" / "playbook_event_risk"

# --- 预注册常量 (读数前写死) ---
FRESH_MAX_LAG_MS = 24 * 3600 * 1000
MEMORY_GROUP: Tuple[str, ...] = ("MU", "SNDK", "WDC", "STX")
SAMPLE_GATE_PAIRS = 30
SAMPLE_GATE_ET_DAYS = 10
DEADLINE_ET = date(2027, 1, 31)
FEE_FLOOR_USD = 1.99
SLIPPAGE_BPS_RTH_OPEN = 10
SLIPPAGE_BPS_PREMARKET = 30  # 仅盘前参考 tick, 不计经济
RULE_VERSION = "prereg-20261208-v1"

EXTRA_ALIASES: Dict[str, Tuple[str, ...]] = {
    "MU": ("Micron", "Micron Technology"),
    "SNDK": ("SanDisk", "Sandisk"),
    "WDC": ("Western Digital",),
    "STX": ("Seagate",),
    "AMZN": ("Amazon",),
    "GOOG": ("Google", "Alphabet"),
    "GOOGL": ("Google", "Alphabet"),
    "ASML": ("ASML Holding",),
    "NVDA": ("Nvidia",),
    "AMD": ("Advanced Micro Devices",),
    "QCOM": ("Qualcomm",),
}

# 催化剂类 adverse (分析师动作/指引/价格周期/监管法律/领导层); 不含纯价格动词 (plunge/surge 等),
# 防止把行情动量误当新闻催化剂。
ADVERSE_TITLE_RE = re.compile(
    r"\b(?:downgrade[ds]?|downgrading|"
    r"cut[s]? (?:its |the )?(?:price target|rating|guidance)|"
    r"lower(?:s|ed)? (?:its |the )?(?:price target|guidance|outlook)|"
    r"underperform|underweight|sell rating|bearish|"
    r"pricing peak|price peak|peak pricing|prices peak|oversupply|glut|"
    r"demand (?:weakness|slump|slowdown)|inventory correction|"
    r"miss(?:es|ed)? (?:estimates|expectations)|earnings miss|"
    r"warn(?:s|ed|ing)?|probe|investigat(?:e|ion|ing)|subpoena|export ban|"
    r"sanction|lawsuit|fraud|recall|bankruptcy|resign(?:ed|ation)?|steps down)\b",
    re.IGNORECASE,
)
SUPPORTIVE_TITLE_RE = re.compile(
    r"\b(?:upgrade[ds]?|upgrading|"
    r"raise[ds]? (?:its |the )?(?:price target|guidance|outlook)|"
    r"lift(?:s|ed)? (?:its |the )?(?:price target|guidance)|"
    r"outperform|overweight|buy rating|bullish|"
    r"beat(?:s|en)? (?:estimates|expectations)|record (?:revenue|profit|sales)|"
    r"price increase[s]?|pricing power|shortage|tight supply)\b",
    re.IGNORECASE,
)

# 与 load_playbook_open_symbols 同口径 (仅 SIM); closed-twin 排除谓词逐字镜像 SSOT。
_CLOSED_TWIN_NOT_EXISTS = (
    " AND NOT EXISTS ("
    "  SELECT 1 FROM trade_records t2"
    "  WHERE t2.id <> trade_records.id"
    "  AND t2.exit_price > 0 AND t2.exit_time IS NOT NULL AND t2.exit_time <> ''"
    "  AND ("
    "   (t2.futu_order_id = trade_records.futu_order_id"
    "    AND trade_records.futu_order_id <> '')"
    "   OR (t2.source_type = 'POSITION_SYNC'"
    "    AND t2.exit_reason = 'external_close'"
    "    AND t2.symbol = trade_records.symbol"
    "    AND t2.direction = trade_records.direction"
    "    AND t2.quantity = trade_records.quantity"
    "    AND t2.entry_price = trade_records.entry_price"
    "    AND t2.trade_date = trade_records.trade_date"
    "    AND t2.trade_mode = trade_records.trade_mode)"
    "  )"
    ")"
)
OPEN_SIM_SQL = (
    "SELECT id, symbol, direction, quantity, entry_price, entry_time, decision_id, "
    " exit_time, exit_price, realized_pnl, pnl_net, fees_est, metadata_json "
    "FROM trade_records "
    "WHERE source_type = 'PLAYBOOK_SIM' "
    "AND (exit_price = 0 OR exit_price IS NULL OR exit_time = '' OR exit_time IS NULL) "
    "AND decision_id IS NOT NULL AND decision_id <> ''"
    + _CLOSED_TWIN_NOT_EXISTS
    + " ORDER BY id"
)


def _ticker(symbol: str) -> str:
    text = str(symbol or "").strip().upper()
    return text.rsplit(".", 1)[1] if "." in text else text


def _lag_ms(event: Dict[str, Any]) -> Optional[int]:
    raw = event.get("published_to_seen_ms")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    pub = event.get("_event_time_dt")
    seen = event.get("_first_seen_dt")
    if pub is None or seen is None:
        return None
    return int((seen - pub).total_seconds() * 1000)


def _is_fresh(event: Dict[str, Any]) -> bool:
    lag = _lag_ms(event)
    return lag is not None and 0 <= lag <= FRESH_MAX_LAG_MS


def _et_date(dt: datetime) -> date:
    return dt.astimezone(ET).date()


def _non_trading_hourly_skip(now_dt: datetime) -> bool:
    """cron 非交易日只保留每小时首个 15 分钟槽; 日历未知时 fail-closed 抛错。"""
    local = now_dt.astimezone(ET)
    return not is_trading_day(local.date()) and local.minute >= 15


def load_open_sim_positions(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    cur = conn.execute(OPEN_SIM_SQL)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def load_recent_events(conn: sqlite3.Connection, since_utc_iso: str) -> List[Dict[str, Any]]:
    """只载持仓窗内事件 (first_seen >= 最早 entry), 避免全库 49k 行重复入内存。"""
    from scripts.ext_event_risk_shadow import EVENT_COLUMNS

    sql = (
        "SELECT " + ", ".join(EVENT_COLUMNS) + " FROM canonical_events "
        "WHERE first_seen_at IS NOT NULL AND first_seen_at >= ? "
        "ORDER BY first_seen_at, event_id"
    )
    return [_ers._event_from_row(dict(row)) for row in conn.execute(sql, (since_utc_iso,))]


def load_us_news_events(conn: sqlite3.Connection, since_cst_iso: str) -> List[Dict[str, Any]]:
    """us_news 行 → 事件形状 (fetched_at=本机 CST naive, 见 rsshub_us_news.py:433)。"""
    rows = conn.execute(
        "SELECT id, title, summary, source_name, published_at, fetched_at, symbols "
        "FROM us_news WHERE fetched_at >= ? ORDER BY fetched_at, id",
        (since_cst_iso,),
    ).fetchall()
    events: List[Dict[str, Any]] = []
    for row in rows:
        row = dict(row)
        try:
            fetched = datetime.fromisoformat(str(row["fetched_at"])).replace(tzinfo=CST)
        except (TypeError, ValueError):
            continue
        try:
            symbols = json.loads(row.get("symbols") or "[]")
        except (TypeError, ValueError):
            symbols = []
        event = {
            "event_id": f"usnews-{row['id']}",
            "source_id": "RSSHUB_US_NEWS",
            "source_tier": "T2",
            "source_url": None,
            "event_type": "NEWS_DISCOVERY",
            "event_time": row.get("published_at"),
            "headline": _sanitize_text(row.get("title")),
            "summary": _sanitize_text(row.get("summary")),
            "facts": {},
            "facts_raw": "",
            "status": "UNVERIFIED",
            "confidence": None,
            "reasoning_version": None,
            "first_seen_at": _iso_utc(fetched),
            "published_to_seen_ms": None,
            "event_meta": {"entities": {"symbols": symbols}},
            "parse_warnings": [],
            "_first_seen_dt": fetched.astimezone(timezone.utc),
        }
        try:
            event["_event_time_dt"] = _parse_ts(row.get("published_at"), field="published_at")
        except ValueError:
            event["_event_time_dt"] = None
        lag = _lag_ms(event)
        event["published_to_seen_ms"] = lag
        events.append(event)
    return events


def _title_hits(event: Dict[str, Any], short: bool) -> Tuple[bool, bool]:
    title = event.get("headline") or ""
    adverse = bool(ADVERSE_TITLE_RE.search(title))
    supportive = bool(SUPPORTIVE_TITLE_RE.search(title))
    return (supportive, adverse) if short else (adverse, supportive)


def _summary_adverse(event: Dict[str, Any], short: bool) -> bool:
    text = (event.get("headline") or "") + "\n" + (event.get("summary") or "")
    rx = SUPPORTIVE_TITLE_RE if short else ADVERSE_TITLE_RE
    return bool(rx.search(text))


def classify_position(
    pos: Dict[str, Any],
    base: Dict[str, Any],
    events: Sequence[Dict[str, Any]],
    news_events: Sequence[Dict[str, Any]],
    as_of_dt: datetime,
) -> Dict[str, Any]:
    """直接 (evaluate 基线) + us_news + 内存同业传播 → 判决。纯函数, 便于契约测试。"""
    ticker = _ticker(pos["symbol"])
    short = str(pos.get("direction") or "").upper() == "SHORT"
    entry_dt = _parse_ts(pos.get("entry_time"), field="entry_time")
    terms = _alias_terms(ticker, EXTRA_ALIASES.get(ticker, ()))
    peer_terms = {
        peer: _alias_terms(peer, EXTRA_ALIASES.get(peer, ()))
        for peer in MEMORY_GROUP
        if peer != ticker and ticker in MEMORY_GROUP
    }
    by_id = {e.get("event_id"): e for e in events}

    adverse_hits: List[Dict[str, Any]] = []
    supportive_hits: List[Dict[str, Any]] = []
    summary_only_adverse = False
    stale_material = False

    def _record_hit(event: Dict[str, Any], kind: str, via: Optional[str]) -> None:
        lag = _lag_ms(event)
        hit = {
            "event_id": event.get("event_id"),
            "source_id": event.get("source_id"),
            "headline": event.get("headline"),
            "first_seen_at_utc": _iso_utc(event["_first_seen_dt"]) if event.get("_first_seen_dt") else None,
            "et_date": _et_date(event["_first_seen_dt"]).isoformat() if event.get("_first_seen_dt") else None,
            "published_to_seen_ms": lag,
            "kind": kind,
            "via_peer": via,
        }
        (adverse_hits if kind == "adverse" else supportive_hits).append(hit)

    # 1) 官方一手显式反证 (evaluate 基线): 新鲜 ⇒ 候选资格。
    official_fresh = False
    for cand in (base.get("contradiction_check") or {}).get("invalidation_candidates") or []:
        ev = by_id.get(cand.get("event_id"))
        if ev is not None and _is_fresh(ev):
            official_fresh = True
            _record_hit(ev, "adverse", None)

    # 2) 直接相关 (event_stream + us_news), 窗内 + 新鲜 + 标题级。
    for event in list(events) + list(news_events):
        seen = event.get("_first_seen_dt")
        if seen is None or seen <= entry_dt or seen > as_of_dt:
            continue
        rel = _relevance(event, ticker, terms)
        if not rel["direct"]:
            continue
        if not _is_fresh(event):
            if event.get("material") or (base.get("material_event_count") or 0) > 0:
                stale_material = True
            continue
        adv, sup = _title_hits(event, short)
        if adv:
            _record_hit(event, "adverse", None)
        elif sup:
            _record_hit(event, "supportive", None)
        elif _summary_adverse(event, short):
            summary_only_adverse = True

    # 3) 内存同业传播 (仅 MEMORY_GROUP 内; 影子本地映射, 不进生产 sector map)。
    for peer, pterms in peer_terms.items():
        for event in list(events) + list(news_events):
            seen = event.get("_first_seen_dt")
            if seen is None or seen <= entry_dt or seen > as_of_dt or not _is_fresh(event):
                continue
            if not _relevance(event, peer, pterms)["direct"]:
                continue
            adv, sup = _title_hits(event, short)
            if adv:
                _record_hit(event, "adverse", peer)
            elif sup:
                _record_hit(event, "supportive", peer)

    # 去重 (同 event_id 可能直接+同业双命中; 保留直接优先)。
    def _dedup(hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen_ids: Dict[str, Dict[str, Any]] = {}
        for hit in hits:
            eid = str(hit["event_id"])
            if eid not in seen_ids or (seen_ids[eid]["via_peer"] and not hit["via_peer"]):
                seen_ids[eid] = hit
        return sorted(seen_ids.values(), key=lambda h: (h["first_seen_at_utc"] or "", str(h["event_id"])))

    adverse_hits = _dedup(adverse_hits)
    supportive_hits = _dedup(supportive_hits)

    conflict_dates = sorted(
        {h["et_date"] for h in adverse_hits if h["et_date"]}
        & {h["et_date"] for h in supportive_hits if h["et_date"]}
    )
    base_verdict = str(base.get("verdict") or "NO_CHANGE")
    if conflict_dates:
        verdict = "CONFLICT"
        reason = f"same-ET-day fresh adverse+supportive title hits on {conflict_dates}; no candidate"
    elif adverse_hits:
        verdict = "SHADOW_EXIT_CANDIDATE"
        reason = "fresh (<=24h) title-level adverse catalyst (direct/us_news/memory-peer) or fresh official contradiction"
    elif base_verdict != "NO_CHANGE" or summary_only_adverse or stale_material:
        verdict = "REVIEW"
        reason = "material/official event exists but not fresh-eligible title-level adverse (stale, summary-only, or lag unknown)"
    else:
        verdict = "NO_CHANGE"
        reason = "no fresh adverse catalyst in holding window"

    primary = adverse_hits[0] if adverse_hits else None
    return {
        "verdict": verdict,
        "verdict_reason": reason,
        "base_verdict": base_verdict,
        "official_invalidate_candidate": base_verdict == "INVALIDATE",
        "official_fresh_contradiction": official_fresh,
        "conflict_et_dates": conflict_dates,
        "adverse_hits": adverse_hits[:20],
        "supportive_hits": supportive_hits[:20],
        "primary": primary,
        "via_peer": bool(primary and primary.get("via_peer")),
    }


def _next_open_target(verdict_dt: datetime) -> date:
    """verdict 之后第一个官方 RTH 开盘日: <09:30 ET 当日 (工作日), 否则下一工作日。"""
    local = verdict_dt.astimezone(ET)
    target = local.date()
    if local.hour * 60 + local.minute >= 9 * 60 + 30 or target.weekday() >= 5:
        target += timedelta(days=1)
    while target.weekday() >= 5:
        target += timedelta(days=1)
    return target


def _exit_leg_pnl(direction: str, entry: float, exit_price: float, qty: float,
                  fee: float, slippage_bps: float) -> float:
    sign = -1.0 if str(direction).upper() == "SHORT" else 1.0
    slip_cost = abs(qty) * exit_price * slippage_bps / 10000.0
    return sign * (exit_price - entry) * qty - fee - slip_cost


def settle_candidate(
    pair: Dict[str, Any],
    trade_row: Dict[str, Any],
    kline_symbols: Dict[str, Any],
    overnight_ticks: Dict[str, List[Tuple[datetime, float]]],
) -> Dict[str, Any]:
    """反事实结算 (只读价格源)。返回 settlement dict; 无价 ⇒ awaiting_data。"""
    symbol = trade_row["symbol"]
    verdict_dt = _parse_ts(pair["verdict_ts_utc"], field="verdict_ts_utc")
    target = _next_open_target(verdict_dt)
    entry = float(trade_row.get("entry_price") or 0.0)
    qty = float(trade_row.get("quantity") or 0.0)
    direction = str(trade_row.get("direction") or "LONG")

    shadow_price = None
    price_source = None
    price_date = None
    slip = SLIPPAGE_BPS_RTH_OPEN
    bars_payload = kline_symbols.get(symbol) or {}
    bars = bars_payload.get("bars") or []
    daily_basis = normalize_basis(bars_payload, bars)
    daily_raw_ok = raw_anchor_comparable(daily_basis)
    for bar in bars:
        try:
            bar_date = date.fromisoformat(str(bar.get("time"))[:10])
        except (TypeError, ValueError):
            continue
        if bar_date >= target and bar.get("open"):
            shadow_price = float(bar["open"])
            price_source = "rth_open_proxy"
            price_date = bar_date.isoformat()
            break
    premarket_ref = None
    for ts, price in overnight_ticks.get(symbol, []):
        if verdict_dt <= ts < datetime.combine(target, datetime.min.time(), tzinfo=ET).replace(hour=9, minute=30):
            premarket_ref = {"ts": _iso_utc(ts), "price": price}

    closed = bool(trade_row.get("exit_time")) and float(trade_row.get("exit_price") or 0) > 0
    if closed:
        actual_price = float(trade_row["exit_price"])
        actual_fee = max(FEE_FLOOR_USD, float(trade_row.get("fees_est") or 0.0))
        actual_status = "closed"
        provisional = False
    else:
        ticks = overnight_ticks.get(symbol, [])
        if ticks:
            actual_price = ticks[-1][1]
            actual_status = "open_mark_overnight_tick"
        elif bars:
            actual_price = float(bars[-1]["close"])
            actual_status = "open_mark_daily_close"
        else:
            actual_price = None
            actual_status = "open_no_mark"
        actual_fee = 0.0
        provisional = True

    result: Dict[str, Any] = {
        "pair_identity": pair["identity"],
        "trade_id": pair["trade_id"],
        "symbol": symbol,
        "target_open_et_date": target.isoformat(),
        "price_source": price_source,
        "price_date": price_date,
        "shadow_price": shadow_price,
        "premarket_reference": premarket_ref,
        "actual_status": actual_status,
        "actual_price": actual_price,
        "provisional": provisional,
        "daily_bar_basis": daily_basis,
        "status": "awaiting_data",
        "pnl_status": "UNKNOWN",
        "delta_usd": None,
        "winner_miss": None,
    }
    if shadow_price is None or actual_price is None:
        return result
    daily_leg_used = price_source == "rth_open_proxy" or actual_status == "open_mark_daily_close"
    if daily_leg_used and not daily_raw_ok:
        # Keep the candidate/price evidence and count, but never subtract raw
        # entry USD/share from QFQ/UNKNOWN daily OHLC.
        result.update({
            "status": "basis_mismatch",
            "basis_status": "basis_mismatch",
            "shadow_exit_leg_net_usd": None,
            "actual_exit_leg_net_usd": None,
            "delta_usd": None,
            "winner_miss": None,
        })
        return result
    shadow_net = _exit_leg_pnl(direction, entry, shadow_price, qty, FEE_FLOOR_USD, slip)
    actual_net = _exit_leg_pnl(direction, entry, actual_price, qty, actual_fee, 0.0)
    delta = shadow_net - actual_net
    result.update({
        "status": "settled" if not provisional else "settled_provisional",
        "pnl_status": "KNOWN",
        "basis_status": "ok",
        "shadow_exit_leg_net_usd": round(shadow_net, 4),
        "actual_exit_leg_net_usd": round(actual_net, 4),
        "delta_usd": round(delta, 4),
        "winner_miss": (delta < 0) if not provisional else None,
        "slippage_bps": slip,
        "fee_floor_usd": FEE_FLOOR_USD,
    })
    return result


def _load_overnight_ticks(overnight_dir: Path, symbols: Sequence[str]) -> Dict[str, List[Tuple[datetime, float]]]:
    ticks: Dict[str, List[Tuple[datetime, float]]] = {s: [] for s in symbols}
    if not overnight_dir.exists():
        return ticks
    wanted = set(symbols)
    for path in sorted(overnight_dir.glob("*.jsonl")):
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    sym = row.get("symbol")
                    if sym not in wanted or not row.get("overnight_price"):
                        continue
                    try:
                        ts = datetime.fromisoformat(str(row.get("ts")))
                    except (TypeError, ValueError):
                        continue
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=ET)
                    ticks[sym].append((ts.astimezone(timezone.utc), float(row["overnight_price"])))
        except OSError:
            continue
    for sym in ticks:
        ticks[sym].sort(key=lambda item: item[0])
    return ticks


def _read_identities(path: Path, key: str) -> set:
    identities = set()
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    identities.add(json.loads(line)[key])
                except (ValueError, KeyError, TypeError):
                    continue
    return identities


def _append_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n")


def run(args: argparse.Namespace) -> int:
    if not shadow_runtime.env_flag(ENV_FLAG):
        print("DISABLED")
        return 0
    now_dt = (
        _parse_ts(args.as_of, field="--as-of")
        if args.as_of
        else datetime.now(timezone.utc)
    )
    if args.non_trading_hourly and _non_trading_hourly_skip(now_dt):
        print(f"NON_TRADING_CADENCE_SKIP et={now_dt.astimezone(ET).isoformat()} next_slot=hourly")
        return 0
    out_dir = Path(args.output_dir)
    pairs_path = out_dir / "pairs.jsonl"
    settle_path = out_dir / "settlements.jsonl"
    deadline_reached = _et_date(now_dt) > DEADLINE_ET

    trade_conn = _open_ro(Path(args.trade_db))
    try:
        positions = load_open_sim_positions(trade_conn)
    finally:
        trade_conn.close()

    errors: List[str] = []
    verdicts_now: List[Dict[str, Any]] = []
    new_pairs: List[Dict[str, Any]] = []
    known_identities = _read_identities(pairs_path, "identity")

    events: List[Dict[str, Any]] = []
    news_events: List[Dict[str, Any]] = []
    if positions and not deadline_reached:
        min_entry = min(_parse_ts(p["entry_time"], field="entry_time") for p in positions)
        try:
            event_conn = _open_ro(Path(args.event_db))
            try:
                events = load_recent_events(event_conn, _iso_utc(min_entry))
            finally:
                event_conn.close()
        except (OSError, sqlite3.Error) as exc:
            errors.append(f"event_stream: {exc}")
        try:
            news_conn = _open_ro(Path(args.news_db))
            try:
                news_events = load_us_news_events(news_conn, min_entry.astimezone(CST).isoformat())
            finally:
                news_conn.close()
        except (OSError, sqlite3.Error) as exc:
            errors.append(f"us_news: {exc}")

    for pos in positions:
        if deadline_reached:
            break
        try:
            base = evaluate(
                trade_db=Path(args.trade_db),
                event_db=Path(args.event_db),
                trade_id=int(pos["id"]),
                decision_id=str(pos["decision_id"]),
                as_of_override=_iso_utc(now_dt),
                extra_aliases=EXTRA_ALIASES.get(_ticker(pos["symbol"]), ()),
                materiality_threshold=MATERIALITY_THRESHOLD,
            )
        except (OSError, sqlite3.Error, ValueError, LookupError) as exc:
            errors.append(f"evaluate trade {pos['id']}: {exc}")
            continue
        classified = classify_position(pos, base, events, news_events, now_dt)
        hit_ids = sorted({str(h["event_id"]) for h in classified["adverse_hits"] + classified["supportive_hits"]})
        identity = shadow_runtime.sha256_json({
            "rule_version": RULE_VERSION,
            "trade_id": pos["id"],
            "decision_id": pos["decision_id"],
            "verdict": classified["verdict"],
            "primary_event_id": (classified["primary"] or {}).get("event_id"),
            "hit_event_ids": hit_ids,
        })
        verdict_row = {
            "trade_id": pos["id"],
            "symbol": pos["symbol"],
            "direction": pos["direction"],
            "verdict": classified["verdict"],
            "via_peer": classified["via_peer"],
        }
        verdicts_now.append(verdict_row)
        if identity in known_identities or classified["verdict"] == "NO_CHANGE":
            continue
        primary = classified["primary"] or {}
        seen_dt = _parse_ts(primary["first_seen_at_utc"], field="first_seen") if primary.get("first_seen_at_utc") else None
        pair = {
            "schema": SCHEMA,
            "identity": identity,
            "rule_version": RULE_VERSION,
            "trade_id": pos["id"],
            "decision_id": pos["decision_id"],
            "symbol": pos["symbol"],
            "direction": pos["direction"],
            "quantity": pos["quantity"],
            "entry_price": pos["entry_price"],
            "entry_time": pos["entry_time"],
            "verdict": classified["verdict"],
            "verdict_reason": classified["verdict_reason"],
            "verdict_ts_utc": _iso_utc(now_dt),
            "verdict_et_date": _et_date(now_dt).isoformat(),
            "base_verdict": classified["base_verdict"],
            "official_invalidate_candidate": classified["official_invalidate_candidate"],
            "conflict_et_dates": classified["conflict_et_dates"],
            "via_peer": classified["via_peer"],
            "primary_event_id": primary.get("event_id"),
            "primary_headline": primary.get("headline"),
            "primary_published_to_seen_ms": primary.get("published_to_seen_ms"),
            "primary_seen_to_verdict_ms": int((now_dt - seen_dt).total_seconds() * 1000) if seen_dt else None,
            "adverse_hits": classified["adverse_hits"],
            "supportive_hits": classified["supportive_hits"],
            "hit_event_ids": hit_ids,
        }
        new_pairs.append(pair)
        known_identities.add(identity)

    # 结算: 历史候选 (含已平仓) 每轮重算, 状态变化追加新行。
    new_settlements: List[Dict[str, Any]] = []
    candidate_pairs: List[Dict[str, Any]] = []
    if pairs_path.exists():
        with pairs_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("verdict") == "SHADOW_EXIT_CANDIDATE":
                    candidate_pairs.append(row)
    settle_keys = _read_identities(settle_path, "settle_key")
    if candidate_pairs and not args.dry:
        kline_symbols: Dict[str, Any] = {}
        try:
            kline_symbols = json.loads(Path(args.kline).read_text(encoding="utf-8")).get("symbols") or {}
        except (OSError, ValueError) as exc:
            errors.append(f"kline: {exc}")
        symbols = sorted({p["symbol"] for p in candidate_pairs})
        overnight_ticks = _load_overnight_ticks(Path(args.overnight_dir), symbols)
        trade_conn = _open_ro(Path(args.trade_db))
        try:
            for pair in candidate_pairs:
                row = trade_conn.execute(
                    "SELECT * FROM trade_records WHERE id=?", (pair["trade_id"],)
                ).fetchone()
                if row is None:
                    continue
                settlement = settle_candidate(pair, dict(row), kline_symbols, overnight_ticks)
                settle_key = shadow_runtime.sha256_json({
                    "pair_identity": settlement["pair_identity"],
                    "status": settlement["status"],
                    "price_source": settlement["price_source"],
                    "price_date": settlement["price_date"],
                    "shadow_price": settlement["shadow_price"],
                    "actual_status": settlement["actual_status"],
                    "actual_price": settlement["actual_price"],
                })
                if settle_key in settle_keys:
                    continue
                settlement["settle_key"] = settle_key
                settlement["settled_ts_utc"] = _iso_utc(now_dt)
                new_settlements.append(settlement)
                settle_keys.add(settle_key)
        finally:
            trade_conn.close()

    all_pairs_count = len(known_identities)
    et_days = set()
    if pairs_path.exists():
        with pairs_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    et_days.add(json.loads(line)["verdict_et_date"])
                except (ValueError, KeyError, TypeError):
                    continue
    et_days.update(p["verdict_et_date"] for p in new_pairs)
    latest = {
        "schema": SCHEMA,
        "as_of": _iso_utc(now_dt),
        "mode": "live_record_only",
        "status": "deadline_stopped" if deadline_reached else "observing",
        "production_write": False,
        "auto_action": False,
        "orders_placed": 0,
        "dry_run": bool(args.dry),
        "counts": {
            "positions_total": len(positions),
            "pairs_new": len(new_pairs),
            "settlements_new": len(new_settlements),
            "basis_mismatch_settlements_new": sum(
                1 for s in new_settlements if s.get("status") == "basis_mismatch"),
            "errors": len(errors),
            "verdicts": {v: sum(1 for r in verdicts_now if r["verdict"] == v)
                         for v in ("NO_CHANGE", "REVIEW", "CONFLICT", "SHADOW_EXIT_CANDIDATE")},
        },
        "metrics": {
            # known_identities 已含本轮 new_pairs (dry/实跑同), 不再另加, 防 dry 双计。
            "pairs_total": all_pairs_count,
            "et_days": len(et_days),
        },
        "sample_gate": {
            "required_pairs": SAMPLE_GATE_PAIRS,
            "required_et_days": SAMPLE_GATE_ET_DAYS,
            "deadline_et": DEADLINE_ET.isoformat(),
            "deadline_reached": deadline_reached,
            "pairs_progress": f"{all_pairs_count}/{SAMPLE_GATE_PAIRS}",
            "et_days_progress": f"{len(et_days)}/{SAMPLE_GATE_ET_DAYS}",
        },
        "positions": verdicts_now,
        "errors": errors,
        "limitations": [
            "record-only: no orders, no position changes, no trade-DB writes, no push, no production consumer.",
            "delta_usd is a shadow counterfactual estimate (RTH-open proxy, 10bps slippage, $1.99/leg fee floor), NOT a claimed avoided PnL.",
            "premarket execution is not modeled; premarket ticks are reference-only (30bps assumption unused in economics).",
            "lexical/entity relevance + title-level catalyst regex: false positives/negatives possible; CONFLICT arbitration suppresses same-day mixed signals.",
            "first_seen/fetched_at is ingestion visibility time, not publication time; freshness gate uses published->seen <= 24h.",
            "memory-group peer map {MU,SNDK,WDC,STX} is shadow-local; production sector maps unchanged.",
            "daily-kline cache may lag (e.g. ASML); missing bars => awaiting_data, never fabricated prices.",
            "ASML (decision_id=EXT-) is dual-covered with ext_event_risk_live_shadow; neither consumes the other.",
        ],
    }
    if args.dry:
        print(json.dumps({"preview": latest, "new_pairs": new_pairs}, ensure_ascii=False, indent=2, default=str))
        return 0
    _append_jsonl(pairs_path, new_pairs)
    _append_jsonl(settle_path, new_settlements)
    shadow_runtime.atomic_write_json(out_dir / "latest.json", latest)
    print(json.dumps({"status": latest["status"], "counts": latest["counts"],
                      "metrics": latest["metrics"], "errors": errors}, ensure_ascii=False))
    return 0


def report(args: argparse.Namespace) -> int:
    out_dir = Path(args.output_dir)
    pairs: List[Dict[str, Any]] = []
    if (out_dir / "pairs.jsonl").exists():
        with (out_dir / "pairs.jsonl").open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    pairs.append(json.loads(line))
                except ValueError:
                    continue
    settlements: Dict[str, Dict[str, Any]] = {}
    if (out_dir / "settlements.jsonl").exists():
        with (out_dir / "settlements.jsonl").open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    settlements[row["pair_identity"]] = row  # 后行覆盖前行 = 每 pair 最新状态
                except (ValueError, KeyError, TypeError):
                    continue
    by_verdict: Dict[str, int] = {}
    for pair in pairs:
        by_verdict[pair["verdict"]] = by_verdict.get(pair["verdict"], 0) + 1
    et_days = sorted({p["verdict_et_date"] for p in pairs})
    lags = [p["primary_published_to_seen_ms"] for p in pairs
            if p.get("primary_published_to_seen_ms") is not None]
    seen_to_verdict = [p["primary_seen_to_verdict_ms"] for p in pairs
                       if p.get("primary_seen_to_verdict_ms") is not None]

    def _pct(values: List[float], q: float) -> Optional[float]:
        if not values:
            return None
        ordered = sorted(values)
        idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
        return round(ordered[idx] / 60000.0, 2)

    settled = [s for s in settlements.values() if s.get("delta_usd") is not None and not s.get("provisional")]
    day_deltas: Dict[str, List[float]] = {}
    for pair in pairs:
        s = settlements.get(pair["identity"])
        if s and s.get("delta_usd") is not None and not s.get("provisional"):
            day_deltas.setdefault(pair["verdict_et_date"], []).append(float(s["delta_usd"]))
    day_means = [sum(v) / len(v) for v in day_deltas.values()]
    clustered: Dict[str, Any] = {"n_days": len(day_means), "mean_usd": None, "ci80": None}
    if day_means:
        mean = sum(day_means) / len(day_means)
        clustered["mean_usd"] = round(mean, 4)
        if len(day_means) >= 2:
            from scipy.stats import t as t_dist

            var = sum((x - mean) ** 2 for x in day_means) / (len(day_means) - 1)
            se = (var / len(day_means)) ** 0.5
            half = float(t_dist.ppf(0.90, len(day_means) - 1)) * se
            clustered["ci80"] = [round(mean - half, 4), round(mean + half, 4)]
    report_payload = {
        "schema": SCHEMA + ".report",
        "generated_at": _iso_utc(datetime.now(timezone.utc)),
        "pairs_total": len(pairs),
        "by_verdict": by_verdict,
        "et_days": len(et_days),
        "et_day_list": et_days,
        "via_peer_pairs": sum(1 for p in pairs if p.get("via_peer")),
        "conflict_pairs": by_verdict.get("CONFLICT", 0),
        "latency_minutes": {
            "published_to_seen_p50": _pct(lags, 0.50),
            "published_to_seen_p90": _pct(lags, 0.90),
            "seen_to_verdict_p50": _pct(seen_to_verdict, 0.50),
            "seen_to_verdict_p90": _pct(seen_to_verdict, 0.90),
        },
        "settlements": {
            "settled_final": len(settled),
            "provisional": sum(1 for s in settlements.values() if s.get("provisional") and s.get("delta_usd") is not None),
            "awaiting_data": sum(1 for s in settlements.values() if s.get("status") == "awaiting_data"),
            "basis_mismatch": sum(1 for s in settlements.values() if s.get("status") == "basis_mismatch"),
            "winner_miss": sum(1 for s in settled if s.get("winner_miss")),
            "day_clustered_delta": clustered,
        },
        "sample_gate": {
            "required_pairs": SAMPLE_GATE_PAIRS,
            "required_et_days": SAMPLE_GATE_ET_DAYS,
            "pairs_met": len(pairs) >= SAMPLE_GATE_PAIRS,
            "et_days_met": len(et_days) >= SAMPLE_GATE_ET_DAYS,
            "deadline_et": DEADLINE_ET.isoformat(),
        },
        "interpretation_guard": (
            "Shadow counterfactual estimates only; not avoided PnL, not production authorization. "
            "Production wiring requires passing the pre-registered gate AND separate user approval."
        ),
    }
    if not args.dry:
        shadow_runtime.atomic_write_json(out_dir / "report.json", report_payload)
    print(json.dumps(report_payload, ensure_ascii=False, indent=2))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trade-db", default=str(DEFAULT_TRADE_DB))
    parser.add_argument("--event-db", default=str(DEFAULT_EVENT_DB))
    parser.add_argument("--news-db", default=str(DEFAULT_NEWS_DB))
    parser.add_argument("--kline", default=str(DEFAULT_KLINE))
    parser.add_argument("--overnight-dir", default=str(DEFAULT_OVERNIGHT_DIR))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--as-of", default=None, help="ISO timestamp override (testing)")
    parser.add_argument("--non-trading-hourly", action="store_true",
                        help="cron: 非交易日仅每小时首个15分钟槽执行; 交易日不变")
    parser.add_argument("--dry", action="store_true", help="print preview, zero writes")
    parser.add_argument("--report", action="store_true", help="aggregate pairs/settlements report")
    args = parser.parse_args(argv)
    if args.report:
        return report(args)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
