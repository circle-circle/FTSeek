"""日复盘的进程内版本化读模型。

同一 ET 复盘日、同一交易库指纹只采集一次。日报统计/渲染使用 ``trades``，
Orchestrator 的 LLM 输入使用带 Playbook 上下文的 ``llm_trades``；两者来自同一次
SQLite 读事务，且日报投影会移除 JOIN 增补字段，保持既有 JSON/Obsidian 契约。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from app.core.paths import get_trade_records_db


DAILY_BASE_SQL = (
    "SELECT * FROM trade_records WHERE (trade_date = ? OR substr(exit_time, 1, 10) = ?) "
    "AND source_type IN ('PLAYBOOK_SIM', 'PLAYBOOK_LIVE') "
    "AND (exit_reason IS NULL OR exit_reason != 'PHANTOM_RECONCILE_VOID') "
    "ORDER BY created_at"
)

OPEN_TRADES_SQL = (
    "SELECT * FROM trade_records "
    "WHERE (exit_price IS NULL OR exit_price <= 0) "
    "AND source_type IN ('PLAYBOOK_SIM', 'PLAYBOOK_LIVE') "
    "AND (exit_reason IS NULL OR exit_reason != 'PHANTOM_RECONCILE_VOID') "
    "ORDER BY trade_date, id"
)

# 与 ReviewDataCollector 原 JOIN 逐字同口径；同一笔成交最多命中一条指令。
DAILY_LLM_SQL = """SELECT
    tr.*,
    pi.max_favorable_excursion  AS mfe,
    pi.max_adverse_excursion   AS mae,
    pi.mfe_analysis            AS mfe_analysis,
    pi.conditions_json         AS pb_conditions,
    pi.thesis                  AS pb_thesis,
    pi.matched_patterns_json   AS pb_patterns,
    pi.pattern_verdict         AS pb_pattern_verdict,
    pi.fwd_return_t1           AS fwd_t1,
    pi.fwd_return_t3           AS fwd_t3,
    pi.fwd_return_t5           AS fwd_t5,
    pi.confidence              AS pb_confidence,
    pi.market_regime           AS pb_market_regime,
    pi.vix_at_generation       AS pb_vix,
    pi.stop_loss               AS pb_stop_loss,
    pi.take_profit             AS pb_take_profit
   FROM trade_records tr
   LEFT JOIN playbook_instructions pi
     ON pi.id = COALESCE(
          (SELECT p1.id FROM playbook_instructions p1
            WHERE p1.id = CAST(
              CASE WHEN json_valid(tr.metadata_json)
                   THEN json_extract(tr.metadata_json, '$.playbook_instruction_id')
              END AS INTEGER)),
          (SELECT MIN(p2.id) FROM playbook_instructions p2
            WHERE p2.decision_id = tr.decision_id
              AND p2.decision_id IS NOT NULL
              AND p2.decision_id <> ''
            GROUP BY p2.decision_id
           HAVING COUNT(*) = 1)
     )
     AND COALESCE(pi.decision_id, '') NOT LIKE 'EXT-%'
   WHERE (tr.trade_date = ? OR substr(tr.exit_time, 1, 10) = ?)
     AND tr.source_type IN ('PLAYBOOK_SIM', 'PLAYBOOK_LIVE')
     AND (tr.exit_reason IS NULL OR tr.exit_reason != 'PHANTOM_RECONCILE_VOID')
   ORDER BY tr.created_at"""

_LLM_ONLY_FIELDS = frozenset({
    "mfe", "mae", "mfe_analysis", "pb_conditions", "pb_thesis", "pb_patterns",
    "pb_pattern_verdict", "fwd_t1", "fwd_t3", "fwd_t5", "pb_confidence",
    "pb_market_regime", "pb_vix", "pb_stop_loss", "pb_take_profit",
})


@dataclass(frozen=True)
class ReviewSnapshot:
    report_date: str
    db_path: str
    input_fingerprint: Optional[str]
    version: str
    trades: List[Dict]
    closed_trades: List[Dict]
    open_trades: List[Dict]
    llm_trades: List[Dict]
    llm_closed_trades: List[Dict]
    by_source: Dict


def fingerprint_paths(paths: Iterable[Path]) -> Optional[str]:
    """周报与 ReviewSnapshot 共用的文件身份指纹；异常时禁用复用。"""
    try:
        signatures = []
        for source in paths:
            path = Path(source)
            try:
                stat = path.stat()
                signatures.append((str(path), "present", stat.st_dev, stat.st_ino,
                                   stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
            except FileNotFoundError:
                signatures.append((str(path), "missing"))
            except OSError:
                return None
        payload = json.dumps(signatures, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    except Exception:
        return None


def trade_db_fingerprint(db_path: Path = None) -> Optional[str]:
    path = Path(db_path or get_trade_records_db())
    return fingerprint_paths([
        path, Path(f"{path}-wal"), Path(f"{path}-journal"),
    ])


def summarize_closed_by_source(closed: List[Dict]) -> Dict:
    """保留 Orchestrator 既有 COALESCE 净口径与来源键插入顺序。"""
    by_source = {}
    for trade in closed:
        source = trade.get("source_type", "MAIN_PIPELINE")
        if source not in by_source:
            by_source[source] = {"trades": 0, "wins": 0, "losses": 0, "pnl": 0.0}
        stats = by_source[source]
        stats["trades"] += 1
        pnl = trade.get("pnl_net") if trade.get("pnl_net") is not None else (
            trade.get("realized_pnl", 0) or 0)
        stats["pnl"] += pnl
        if pnl > 0:
            stats["wins"] += 1
        elif pnl < 0:
            stats["losses"] += 1
    for stats in by_source.values():
        stats["win_rate"] = stats["wins"] / stats["trades"] if stats["trades"] else 0
        stats["avg_pnl"] = stats["pnl"] / stats["trades"] if stats["trades"] else 0
    return by_source


def _build_review_snapshot(report_date: str, db_path: Path,
                           input_fingerprint: Optional[str]) -> ReviewSnapshot:
    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN")
        llm_trades = [dict(row) for row in connection.execute(
            DAILY_LLM_SQL, (report_date, report_date)).fetchall()]
        all_open = [dict(row) for row in connection.execute(OPEN_TRADES_SQL).fetchall()]
    finally:
        connection.close()

    # tr.* 是日报的旧投影；pb_* / mfe 等仅为 LLM 上下文，不能泄入日报 JSON。
    trades = [
        {key: value for key, value in row.items() if key not in _LLM_ONLY_FIELDS}
        for row in llm_trades
    ]
    closed_trades = [
        trade for trade in trades if trade.get("exit_price") and trade.get("exit_price") > 0]
    llm_closed_trades = [
        trade for trade in llm_trades if trade.get("exit_price") and trade.get("exit_price") > 0]
    open_same_day = [
        trade for trade in trades if not (trade.get("exit_price") and trade.get("exit_price") > 0)]
    seen_open_ids = {trade.get("id") for trade in open_same_day}
    open_trades = open_same_day + [
        trade for trade in all_open if trade.get("id") not in seen_open_ids]
    version = input_fingerprint or f"unavailable:{time.time_ns()}"
    return ReviewSnapshot(
        report_date=report_date,
        db_path=str(db_path),
        input_fingerprint=input_fingerprint,
        version=version,
        trades=trades,
        closed_trades=closed_trades,
        open_trades=open_trades,
        llm_trades=llm_trades,
        llm_closed_trades=llm_closed_trades,
        by_source=summarize_closed_by_source(llm_closed_trades),
    )


_CACHE = {}
_CACHE_LOCK = threading.Lock()


def get_review_snapshot(report_date: str, db_path: Path = None) -> ReviewSnapshot:
    """返回当前输入版本的快照；指纹变化或不可用时绝不复用旧快照。"""
    path = Path(db_path or get_trade_records_db())
    fingerprint = trade_db_fingerprint(path)
    key = (str(path), report_date)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if (fingerprint is not None and cached is not None
                and cached.input_fingerprint == fingerprint):
            return cached
        snapshot = _build_review_snapshot(report_date, path, fingerprint)
        if fingerprint is None:
            _CACHE.pop(key, None)
        else:
            _CACHE[key] = snapshot
        return snapshot
