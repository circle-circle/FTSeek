#!/usr/bin/env python3
"""SIM 扩展证据报告 · 只读离线（DA 基线赋值 + EXT_X1 实际交易）。

用途
----
在用户授权「DA/EXT 模拟基线不停、持续扩大交易机会、累积证据链」期间，
把每一个真实的 DA playbook 指令都当作一条 assignment 记账，并把 EXT_X1
实验臂的实际 SIM 交易单独成组，输出 JSON/Markdown 证据报告。

硬边界
------
- 只读：SQLite 以 ``file:...?mode=ro`` 打开并 ``PRAGMA query_only=ON``；
- 不 import 会 patch 连接的 app DB 层；只复用 ``app.review.net_basis.resolve_net_pnl``
  作为净额单一真源；
- 不写生产库、不下单、不调用券商/网络/模型、不改 cron/env/配置；
- 只写调用者显式给出的两个新路径，且拒绝覆盖已存在文件；
- DA 没有日上限供给，**不构造任何 DA 增量单**；只报告已存在于
  ``playbook_instructions`` 的指令行；
- 被拒赋值的反事实归属 RFC-158：``counterfactual_net_usd`` 恒为 ``null``，
  本报告不计算、不推测、不并入任何净额合计。

用法
----
    PYTHONPATH=. ./venv/bin/python scripts/sim_expansion_report.py \
        --from 2026-12-21 --to 2026-12-21 \
        --output-json /tmp/sim_expansion.json \
        --output-md /tmp/sim_expansion.md

字段口径
--------
- 金额 USD；收益/偏移百分比；计数为整数；枚举字段原样保留并附 raw 值；
- ``mfe_pct`` / ``mae_pct`` 沿用 trade_records 落库口径（百分比）；同一 DA
  赋值连接多笔交易时取最大值，并在 ``excursion_aggregation`` 标明；
- ``planned_risk_usd = abs(entry_price - stop_loss) * position_size``，仅当三者
  均为正数时有效，否则为 ``null``（绝不填 0）；
- DA 独立 ET 日取 ``playbook_instructions.date``；EXT_X1 取 ``entry_time`` 的
  ET 日期（缺失时回退 ``trade_date`` 的日期前缀）。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from scripts.deb20261218_offline_lib import (
    ET,
    normalize_side,
    parse_et,
    write_new_text_atomic,
)

ROOT = Path(__file__).resolve().parents[1]


def _load_resolve_net_pnl():
    """按文件加载净额 SSOT，避开 app.review.__init__ 牵连 DB 层。

    直接 ``from app.review.net_basis import ...`` 会先执行 ``app/review/__init__.py``，
    该 __init__ 会 import daily_review / playbook.db / storage.db_pool —— 对本只读
    报告来说是不必要的全局 DB 依赖。这里只执行 net_basis.py 本身（仅依赖 math/typing），
    函数语义仍是 app.review.net_basis.resolve_net_pnl 的唯一真源。
    """
    path = ROOT / "app" / "review" / "net_basis.py"
    spec = importlib.util.spec_from_file_location("_sim_expansion_net_basis", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load net basis from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.resolve_net_pnl


resolve_net_pnl = _load_resolve_net_pnl()
DEFAULT_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_ENTRY_CONFIRM_ARTIFACT = ROOT / "data" / "shadow" / "entry_confirm_forward_latest.json"
DAILY_ARCHIVE_DIR = ROOT / "data" / "shadow" / "sim_expansion"

SCHEMA_VERSION = "sim_expansion_report.v1"
REPORT_KIND = "read_only_sim_expansion_evidence"
DA_GROUP = "DA"
EXT_X1_GROUP = "EXT_X1"
EXT_X1_ARM = "EXT_X1"
DA_BASELINE_ARM = "DA_BASELINE"
DA_REJECTED_ARM = "DA_REJECTED_SHADOW"

#: DA 关联交易的回看/前瞻窗口（ET 日）。instruction.date 与 trade_date 理论上同日，
#: 留 31 天仅防周末/节假日/补录造成的日期错位；不用于 EXT_X1 的窗口归属。
DA_TRADE_DATE_MARGIN_DAYS = 31

UNITS: Dict[str, str] = {
    "money": "USD",
    "return": "percent",
    "count": "count",
    "ratio": "ratio",
    "enum": "enum",
    "time": "ET ISO-8601",
    "planned_risk_usd": "USD",
    "actual_net_usd": "USD",
    "counterfactual_net_usd": "USD",
    "mfe_pct": "percent",
    "mae_pct": "percent",
}

CARDINALITY_RULE = (
    "arm：仅在非单臂视图（DA 组）内 n>=10 且 independent_et_days>=2 且 "
    "distinct(arm)<2 时告警；EXT_X1 与按 arm 细分的视图为定义上的单臂，永久豁免。"
    "reason：仅当 rejected 赋值 n>=10 且 independent_et_days>=2 且 "
    "distinct(skip_reason)<2 时告警；单日报告豁免。n<10 一律不告警。"
    "告警只提示低基数，不等于数据错误，须人工确认。"
)

CAVEATS: Tuple[str, ...] = (
    "DA 赋值以 playbook_instructions 的 instruction 行为母体；DA 当前无日上限供给，"
    "本报告不构造、不补写任何 DA 增量单。",
    "未执行/被拒赋值 arm=DA_REJECTED_SHADOW，其反事实归 RFC-158；"
    "counterfactual_net_usd 恒为 null，绝不把 record-only 反事实净额并入 actual SIM 净额。",
    "actual net 只来自 trade_records，并统一经 app.review.net_basis.resolve_net_pnl 解析；"
    "净额未知保持 null（不是 0），汇总只对已知净额求和并同时给覆盖率。",
    "executed_count 是 arm 基线口径（DA_BASELINE 或 EXT_X1 实际成交）；"
    "resolved/pending 是结局状态，两者可重叠（已执行且已 resolved），不是互斥分桶。",
    "DA 身份连接要求同 symbol，且 metadata.playbook_instruction_id 与 decision_id 信号一致；"
    "信号冲突、同一交易可能归属多条赋值、或交易带非空 experiment_arm 时一律标 UNKNOWN，"
    "不猜测、不重复计数。",
    "mfe_pct/mae_pct 沿用 trade_records 落库口径（百分比）；多笔连接取最大值，"
    "并在 excursion_aggregation 标明；缺失保持 null。",
    "EXT_X1 仅认 trade_records.metadata_json.experiment_arm='EXT_X1' 的实际 SIM 交易"
    "（trade_mode='simulate'）；无 experiment_arm 的 EXT 基线交易只计数、不进入 X1 组。",
    "本报告 record_only=true、production_behavior_changed=false；"
    "不改变任何生产判据、参数、仓位、cron 或执行路径。",
)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _num(value: Any) -> Optional[float]:
    """有限数值；None/""/非数/NaN/inf → None（未知不归零）。"""
    try:
        if value is None or value == "":
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _round(value: Optional[float], digits: int = 6) -> Optional[float]:
    return None if value is None else round(float(value), digits)


def _mean(values: Sequence[float]) -> Optional[float]:
    return _round(sum(values) / len(values)) if values else None


def _json_object(raw: Any) -> Dict[str, Any]:
    if raw is None or _text(raw) == "":
        return {}
    try:
        value = json.loads(str(raw))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _iso_date(value: Any) -> Optional[str]:
    text = _text(value)
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10]).isoformat()
        except ValueError:
            return None
    return None


def _trade_et_date(trade: Dict[str, Any]) -> Optional[str]:
    entry_time = _text(trade.get("entry_time"))
    if entry_time:
        try:
            return parse_et(entry_time).date().isoformat()
        except (TypeError, ValueError):
            return None
    return _iso_date(trade.get("trade_date"))


def _symbol(value: Any) -> str:
    return _text(value).upper()


def _int_id(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None or _text(value) == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _planned_risk_usd(entry_price: Any, stop_loss: Any, quantity: Any) -> Optional[float]:
    entry = _num(entry_price)
    stop = _num(stop_loss)
    qty = _num(quantity)
    if entry is None or stop is None or qty is None:
        return None
    if entry <= 0 or stop <= 0 or qty <= 0:
        return None
    risk = abs(entry - stop) * qty
    return _round(risk) if risk > 0 else None


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """只读连接：mode=ro + query_only，任何写语句都会被 SQLite 拒绝。"""
    resolved = Path(db_path).expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"database not found: {resolved}")
    conn = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _fetch_dicts(
    conn: sqlite3.Connection,
    sql: str,
    params: Sequence[Any] = (),
) -> List[Dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]


def _dedupe_trades(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 trade id 去重并稳定排序；无 id 的行用全行指纹兜底，绝不丢弃。"""
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for row in rows:
        key: Any = row.get("id")
        if key is None:
            key = (
                _text(row.get("trade_date")),
                _text(row.get("symbol")),
                _text(row.get("entry_time")),
                _text(row.get("exit_time")),
                _text(row.get("futu_order_id")),
            )
        marker = ("id", key) if isinstance(key, (int, str)) else ("fp", key)
        if marker in seen:
            continue
        seen.add(marker)
        out.append(row)
    out.sort(
        key=lambda r: (
            _text(r.get("trade_date")),
            str(r.get("id") if r.get("id") is not None else ""),
        )
    )
    return out


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------


def load_instructions(conn: sqlite3.Connection, date_from: str, date_to: str) -> List[Dict[str, Any]]:
    rows = _fetch_dicts(
        conn,
        "SELECT * FROM playbook_instructions WHERE date BETWEEN ? AND ? "
        "AND COALESCE(decision_id,'') NOT LIKE 'EXT-%' ORDER BY date, id",
        (date_from, date_to),
    )
    return rows


def load_trades_for_instructions(
    conn: sqlite3.Connection,
    date_from: str,
    date_to: str,
    decision_ids: Sequence[str],
) -> List[Dict[str, Any]]:
    """加载 DA 连接候选：窗口 ±margin 的 trade_date，加上按 decision_id 精确补捞。"""
    start = (date.fromisoformat(date_from)).toordinal() - DA_TRADE_DATE_MARGIN_DAYS
    end = (date.fromisoformat(date_to)).toordinal() + DA_TRADE_DATE_MARGIN_DAYS
    margin_from = date.fromordinal(start).isoformat()
    margin_to = date.fromordinal(end).isoformat()
    rows = _fetch_dicts(
        conn,
        "SELECT * FROM trade_records WHERE trade_date BETWEEN ? AND ?",
        (margin_from, margin_to),
    )
    unique_decisions = sorted({_text(d) for d in decision_ids if _text(d)})
    for offset in range(0, len(unique_decisions), 400):
        chunk = unique_decisions[offset: offset + 400]
        placeholders = ",".join("?" for _ in chunk)
        rows.extend(
            _fetch_dicts(
                conn,
                f"SELECT * FROM trade_records WHERE decision_id IN ({placeholders})",
                chunk,
            )
        )
    return _dedupe_trades(rows)


# ---------------------------------------------------------------------------
# DA 身份连接（保守、无 fanout）
# ---------------------------------------------------------------------------


def _instruction_identity(instruction: Dict[str, Any]) -> Tuple[Optional[int], str, str]:
    return (
        _int_id(instruction.get("id")),
        _symbol(instruction.get("symbol")),
        _text(instruction.get("decision_id")),
    )


def link_da_trades(
    instructions: Sequence[Dict[str, Any]],
    trades: Sequence[Dict[str, Any]],
) -> Tuple[Dict[int, List[Dict[str, Any]]], Dict[int, str]]:
    """返回 (instruction_id -> linked trades, instruction_id -> conflict status)。

    规则：
    - 只接受同 symbol 的交易；
    - metadata.playbook_instruction_id 与 trade.decision_id 是两个独立信号；
    - 两信号都存在且指向不同赋值 → 该交易 AMBIGUOUS，两个方向都不计；
    - 交易带非空 experiment_arm → 不进入 DA 基线连接（跨臂冲突）；
    - 每笔交易最多归属一条赋值，确保无 fanout / 无重复计数。
    """
    by_id: Dict[int, Dict[str, Any]] = {}
    by_decision: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for instruction in instructions:
        iid, symbol, decision_id = _instruction_identity(instruction)
        if iid is None:
            continue
        by_id[iid] = instruction
        if decision_id:
            by_decision[(symbol, decision_id)].append(instruction)

    links: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    conflicts: Dict[int, str] = {}

    def mark(ids: Iterable[int], status: str) -> None:
        for iid in ids:
            # 冲突优先级：身份歧义 > 跨臂冲突
            if conflicts.get(iid) != "AMBIGUOUS_IDENTITY":
                conflicts[iid] = status

    for trade in trades:
        symbol = _symbol(trade.get("symbol"))
        metadata = _json_object(trade.get("metadata_json"))
        meta_id = _int_id(metadata.get("playbook_instruction_id"))
        decision_id = _text(trade.get("decision_id")) or _text(metadata.get("decision_id"))
        experiment_arm = _text(metadata.get("experiment_arm"))

        id_hits: List[Dict[str, Any]] = []
        if meta_id is not None:
            candidate = by_id.get(meta_id)
            if candidate is not None and _symbol(candidate.get("symbol")) == symbol:
                id_hits = [candidate]

        dec_hits: List[Dict[str, Any]] = []
        if decision_id:
            dec_hits = list(by_decision.get((symbol, decision_id), []))

        id_ids = {iid for iid in (_int_id(i.get("id")) for i in id_hits) if iid is not None}
        dec_ids = {iid for iid in (_int_id(i.get("id")) for i in dec_hits) if iid is not None}

        ambiguous = False
        affected: set = set()
        chosen_id: Optional[int] = None

        if meta_id is not None and not id_hits:
            # metadata 指向的指令不在窗口内或 symbol 不一致：与 decision 信号冲突。
            if dec_ids:
                ambiguous = True
                affected = set(dec_ids)
            else:
                continue
        elif id_ids and dec_ids:
            if id_ids == dec_ids:
                chosen_id = next(iter(id_ids))
            else:
                ambiguous = True
                affected = id_ids | dec_ids
        elif id_ids:
            chosen_id = next(iter(id_ids))
        elif dec_ids:
            if len(dec_ids) > 1:
                ambiguous = True
                affected = set(dec_ids)
            else:
                chosen_id = next(iter(dec_ids))

        if ambiguous:
            mark(affected, "AMBIGUOUS_IDENTITY")
            continue
        if chosen_id is None:
            continue
        if experiment_arm:
            mark([chosen_id], "CROSS_ARM_CONFLICT")
            continue
        links[chosen_id].append(trade)

    return links, conflicts


# ---------------------------------------------------------------------------
# 赋值构造
# ---------------------------------------------------------------------------


_REJECTED_OUTCOMES = {"skipped", "missed", "already_held", "void"}


def _rejected_evidence(instruction: Dict[str, Any]) -> bool:
    if _text(instruction.get("skip_reason")):
        return True
    if _text(instruction.get("direction")).upper() == "SKIP":
        return True
    if _text(instruction.get("execution_state")).upper().startswith("SKIPPED"):
        return True
    return _text(instruction.get("outcome")).lower() in _REJECTED_OUTCOMES


def _executed_evidence(instruction: Dict[str, Any]) -> bool:
    if bool(instruction.get("executed")):
        return True
    if _text(instruction.get("execution_time")):
        return True
    return _text(instruction.get("execution_state")).upper() in {
        "BOOKED",
        "FILLED_UNBOOKED",
        "SUBMITTED",
    }


def _trade_excursions(trades: Sequence[Dict[str, Any]]) -> Tuple[Optional[float], Optional[float], str]:
    mfe_values = [_num(t.get("mfe_pct")) for t in trades]
    mae_values = [_num(t.get("mae_pct")) for t in trades]
    mfe_known = [v for v in mfe_values if v is not None]
    mae_known = [v for v in mae_values if v is not None]
    aggregation = "single_trade" if len(trades) <= 1 else "max_over_linked_trades"
    return (
        _round(max(mfe_known)) if mfe_known else None,
        _round(max(mae_known)) if mae_known else None,
        aggregation,
    )


def _single_trade_exit(trades: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if len(trades) != 1:
        return {
            "exit_time": None,
            "exit_price": None,
            "exit_reason": None,
            "exit_aggregate_status": "NO_TRADE" if not trades else "MULTI_TRADE",
        }
    trade = trades[0]
    return {
        "exit_time": trade.get("exit_time"),
        "exit_price": _num(trade.get("exit_price")),
        "exit_reason": trade.get("exit_reason"),
        "exit_aggregate_status": "SINGLE_TRADE",
    }


def _linked_trade_ids(trades: Sequence[Dict[str, Any]]) -> List[Any]:
    return [t.get("id") for t in trades if t.get("id") is not None]


def _da_assignment(
    instruction: Dict[str, Any],
    linked_trades: Sequence[Dict[str, Any]],
    conflict_status: Optional[str],
    rfc158_assignment_status: str,
) -> Dict[str, Any]:
    iid, symbol, decision_id = _instruction_identity(instruction)
    rejected = _rejected_evidence(instruction)
    executed_flag = _executed_evidence(instruction)

    if conflict_status:
        link_status = conflict_status
        executed = False
        outcome_status = "unknown"
        net_status = "UNKNOWN_IDENTITY_CONFLICT"
    elif linked_trades:
        link_status = "LINKED" if len(linked_trades) == 1 else "LINKED_MULTI_TRADE"
        executed = True
        if rejected:
            # 实际存在交易却同时带被拒证据：不猜哪边为真。
            outcome_status = "unknown"
            link_status = "CONFLICTING_REJECTION_AND_TRADE"
            net_status = "UNKNOWN_CONFLICTING_EVIDENCE"
        elif all(_text(t.get("exit_time")) for t in linked_trades):
            outcome_status = "resolved"
            net_status = "ACTUAL_TRADE"
        else:
            outcome_status = "pending"
            net_status = "ACTUAL_TRADE"
    elif rejected:
        link_status = "NO_TRADE"
        executed = False
        outcome_status = "rejected"
        net_status = "COUNTERFACTUAL_ONLY"
    elif executed_flag:
        link_status = "NO_TRADE"
        executed = True
        outcome_status = "pending"
        net_status = "UNKNOWN_NO_TRADE"
    else:
        link_status = "NO_TRADE"
        executed = False
        outcome_status = "pending"
        net_status = "UNKNOWN_NO_TRADE"

    net_values = [resolve_net_pnl(dict(t)) for t in linked_trades]
    unknown_trade_ids = [
        t.get("id") for t, net in zip(linked_trades, net_values) if net is None
    ]
    if linked_trades and outcome_status == "pending":
        net_status = "PENDING_OPEN_TRADE"
    elif linked_trades and outcome_status == "resolved":
        net_status = (
            "ACTUAL_TRADE" if not unknown_trade_ids else "UNKNOWN_INCOMPLETE_TRADE_NET"
        )
    actual_net = None
    if linked_trades and outcome_status == "resolved" and not unknown_trade_ids:
        actual_net = _round(sum(float(v) for v in net_values if v is not None))

    mfe_pct, mae_pct, excursion_aggregation = _trade_excursions(linked_trades)
    exit_fields = _single_trade_exit(linked_trades)

    arm = DA_BASELINE_ARM if executed else DA_REJECTED_ARM
    raw_direction = _text(instruction.get("direction"))
    is_rejected = outcome_status == "rejected"

    return {
        "assignment_id": f"DA:{iid}",
        "group": DA_GROUP,
        "arm": arm,
        "instruction_id": iid,
        "date": _iso_date(instruction.get("date")),
        "symbol": symbol or None,
        "direction": normalize_side(raw_direction),
        "direction_raw": raw_direction or None,
        "confidence": _num(instruction.get("confidence")),
        "skip_reason": _text(instruction.get("skip_reason")) or None,
        "decision_id": decision_id or None,
        "outcome_status": outcome_status,
        "executed": executed,
        "execution_state": _text(instruction.get("execution_state")) or None,
        "execution_time": instruction.get("execution_time"),
        "planned_risk_usd": _planned_risk_usd(
            instruction.get("entry_price"),
            instruction.get("stop_loss"),
            instruction.get("position_size"),
        ),
        "planned_risk_units": "USD",
        "planned_risk_basis": "abs(instruction.entry_price - instruction.stop_loss) * instruction.position_size; "
                              "invalid or non-positive inputs -> null",
        "linked_trade_ids": _linked_trade_ids(linked_trades),
        "linked_trade_count": len(linked_trades),
        "link_status": link_status,
        "actual_net_usd": actual_net,
        "actual_net_units": "USD",
        "actual_net_known": actual_net is not None,
        "net_status": net_status,
        "net_unknown_trade_ids": unknown_trade_ids,
        "mfe_pct": mfe_pct,
        "mae_pct": mae_pct,
        "excursion_units": "percent",
        "excursion_aggregation": excursion_aggregation,
        **exit_fields,
        "counterfactual_net_usd": None,
        "counterfactual_owner": "RFC-158" if is_rejected else None,
        "counterfactual_status": rfc158_assignment_status if is_rejected else "NOT_APPLICABLE",
    }


def _ext_x1_assignment(trade: Dict[str, Any]) -> Dict[str, Any]:
    metadata = _json_object(trade.get("metadata_json"))
    exit_time = _text(trade.get("exit_time"))
    net = resolve_net_pnl(dict(trade))
    if exit_time:
        outcome_status = "resolved"
    else:
        outcome_status = "pending"

    # Only a closed trade can contribute realized actual net; an open row carrying a
    # provisional net (unrealized MTM) must stay unknown in the actual-net totals.
    actual_net = _round(net) if outcome_status == "resolved" else None
    if outcome_status == "resolved":
        net_status = "ACTUAL_TRADE" if net is not None else "UNKNOWN_INCOMPLETE_TRADE_NET"
    elif outcome_status == "pending":
        net_status = "PENDING_OPEN_TRADE"
    else:
        net_status = "UNKNOWN_INCOMPLETE_TRADE_NET"

    mfe_pct = _num(trade.get("mfe_pct"))
    mae_pct = _num(trade.get("mae_pct"))
    entry_price = _num(trade.get("entry_price"))
    stop_loss = _num(metadata.get("stop_loss"))
    quantity = _num(trade.get("quantity"))

    return {
        "assignment_id": f"EXT_X1:{trade.get('id')}",
        "group": EXT_X1_GROUP,
        "arm": EXT_X1_ARM,
        "trade_id": trade.get("id"),
        "date": _trade_et_date(trade),
        "symbol": _symbol(trade.get("symbol")) or None,
        "direction": normalize_side(trade.get("direction")),
        "direction_raw": _text(trade.get("direction")) or None,
        "confidence": _num(trade.get("signal_confidence")),
        "skip_reason": None,
        "decision_id": _text(trade.get("decision_id")) or _text(metadata.get("decision_id")) or None,
        "outcome_status": outcome_status,
        "executed": True,
        "execution_state": None,
        "execution_time": trade.get("entry_time"),
        "planned_risk_usd": _planned_risk_usd(entry_price, stop_loss, quantity),
        "planned_risk_units": "USD",
        "planned_risk_basis": "abs(trade.entry_price - metadata.stop_loss) * trade.quantity; "
                              "invalid or non-positive inputs -> null",
        "linked_trade_ids": _linked_trade_ids([trade]),
        "linked_trade_count": 1,
        "link_status": "LINKED",
        "actual_net_usd": actual_net,
        "actual_net_units": "USD",
        "actual_net_known": actual_net is not None,
        "net_status": net_status,
        "net_unknown_trade_ids": [] if net is not None else [trade.get("id")],
        "mfe_pct": _round(mfe_pct),
        "mae_pct": _round(mae_pct),
        "excursion_units": "percent",
        "excursion_aggregation": "single_trade",
        "exit_time": trade.get("exit_time"),
        "exit_price": _num(trade.get("exit_price")),
        "exit_reason": trade.get("exit_reason"),
        "exit_aggregate_status": "SINGLE_TRADE",
        "gate_mode": _text(metadata.get("gate_mode")) or None,
        "research_source": _text(metadata.get("research_source")) or None,
        "experiment_arm": _text(metadata.get("experiment_arm")) or None,
        "trade_mode": _text(trade.get("trade_mode")) or None,
        "mode": _text(trade.get("mode")) or None,
        "source_type": _text(trade.get("source_type")) or None,
        "owner_strategy": _text(trade.get("owner_strategy")) or None,
        "counterfactual_net_usd": None,
        "counterfactual_owner": None,
        "counterfactual_status": "NOT_APPLICABLE",
    }


# ---------------------------------------------------------------------------
# RFC-158 存在性/状态（只读，不并入净额）
# ---------------------------------------------------------------------------


def load_rfc158_artifact(path: str | Path | None) -> Dict[str, Any]:
    artifact: Dict[str, Any] = {
        "path": None if path is None else str(path),
        "status": "ABSENT",
        "assignment_status": "RFC158_ARTIFACT_ABSENT",
        "verdict": None,
        "verdict_why": None,
        "generated_at": None,
        "rfc_declared": None,
        "gate_live_date": None,
        "treatment": None,
        "holdout": None,
        "note": "只读呈现 RFC-158 反事实的 presence/status；其净额字段不并入本报告任何合计。",
    }
    if path is None:
        return artifact
    resolved = Path(path).expanduser()
    if not resolved.exists():
        return artifact
    artifact["path"] = str(resolved)
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        artifact["status"] = "INVALID"
        artifact["assignment_status"] = "RFC158_ARTIFACT_INVALID"
        artifact["error"] = f"{type(exc).__name__}"
        return artifact
    if not isinstance(data, dict):
        artifact["status"] = "INVALID"
        artifact["assignment_status"] = "RFC158_ARTIFACT_INVALID"
        artifact["error"] = "non_object_json"
        return artifact

    cohort = data.get("current_cohort") if isinstance(data.get("current_cohort"), dict) else {}
    tail = cohort.get("tail_objective") if isinstance(cohort.get("tail_objective"), dict) else {}
    arms = tail.get("arms") if isinstance(tail.get("arms"), dict) else {}

    def _arm(name: str) -> Optional[Dict[str, Any]]:
        arm = arms.get(name)
        if not isinstance(arm, dict):
            return None
        return {
            "assigned_n": arm.get("assigned_n"),
            "resolved_n": arm.get("resolved_n"),
            "unresolved_n": arm.get("unresolved_n"),
            "resolution_coverage": arm.get("resolution_coverage"),
        }

    artifact.update(
        {
            "status": "PRESENT",
            "assignment_status": "RFC158_AGGREGATE_ONLY",
            "verdict": data.get("verdict"),
            "verdict_why": data.get("verdict_why"),
            "generated_at": data.get("generated_at"),
            "rfc_declared": data.get("rfc"),
            "gate_live_date": data.get("gate_live_date"),
            "treatment": _arm("treatment"),
            "holdout": _arm("holdout"),
        }
    )
    return artifact


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------


def _cardinality_warnings(
    group: str,
    assignments: Sequence[Dict[str, Any]],
    *,
    single_arm_scope: bool = False,
) -> List[Dict[str, Any]]:
    warnings: List[Dict[str, Any]] = []
    n = len(assignments)
    days = sorted({a["date"] for a in assignments if a.get("date")})
    if n < 10 or len(days) < 2:
        return warnings

    if not single_arm_scope:
        arms = sorted({a.get("arm") for a in assignments if a.get("arm")})
        if len(arms) < 2:
            warnings.append(
                {
                    "group": group,
                    "field": "arm",
                    "n": n,
                    "independent_et_days": len(days),
                    "distinct": len(arms),
                    "values": arms,
                    "rule": CARDINALITY_RULE,
                    "note": "多日样本内 arm 退化；请确认是否确实没有未执行/被拒赋值。",
                }
            )

    rejected = [a for a in assignments if a.get("outcome_status") == "rejected"]
    if len(rejected) >= 10:
        reasons = sorted({a.get("skip_reason") for a in rejected if a.get("skip_reason")})
        if len(reasons) < 2:
            warnings.append(
                {
                    "group": group,
                    "field": "skip_reason",
                    "n": len(rejected),
                    "independent_et_days": len(days),
                    "distinct": len(reasons),
                    "values": reasons,
                    "rule": CARDINALITY_RULE,
                    "note": "多日被拒赋值理由退化；请确认是真单一闸门还是理由字段塌缩。",
                }
            )
    return warnings


def summarize(
    group: str,
    assignments: Sequence[Dict[str, Any]],
    *,
    single_arm_scope: bool = False,
) -> Dict[str, Any]:
    n = len(assignments)
    symbols = sorted({a["symbol"] for a in assignments if a.get("symbol")})
    days = sorted({a["date"] for a in assignments if a.get("date")})
    status_counts = Counter(a.get("outcome_status") for a in assignments)
    # counterfactual-only 是 NOT_APPLICABLE，不是“实际净额未知”，不得计成 0% 覆盖。
    actual_assignments = [
        a for a in assignments if a.get("net_status") != "COUNTERFACTUAL_ONLY"
    ]
    actual_n = len(actual_assignments)
    known = [a for a in actual_assignments if a.get("actual_net_usd") is not None]
    known_values = [float(a["actual_net_usd"]) for a in known]
    wins = [v for v in known_values if v > 0]
    losses = [v for v in known_values if v < 0]
    flats = [v for v in known_values if v == 0]
    mfe_values = [_num(a.get("mfe_pct")) for a in actual_assignments]
    mae_values = [_num(a.get("mae_pct")) for a in actual_assignments]
    mfe_known = [float(v) for v in mfe_values if v is not None]
    mae_known = [float(v) for v in mae_values if v is not None]
    reasons = Counter(a.get("skip_reason") for a in assignments if a.get("skip_reason"))
    arms = Counter(a.get("arm") for a in assignments if a.get("arm"))
    resolved_n = status_counts.get("resolved", 0)

    return {
        "group": group,
        "assignment_count": n,
        "distinct_symbols": len(symbols),
        "independent_et_days": len(days),
        "et_days": days,
        "executed_count": sum(1 for a in assignments if a.get("executed") is True),
        "rejected_count": status_counts.get("rejected", 0),
        "pending_count": status_counts.get("pending", 0),
        "resolved_count": resolved_n,
        "unknown_outcome_count": status_counts.get("unknown", 0),
        "known_net_assignment_count": len(known),
        "known_net_coverage": _round(len(known) / actual_n) if actual_n else None,
        "known_net_coverage_over_resolved": _round(len(known) / resolved_n) if resolved_n else None,
        "actual_net_sum_usd": _round(sum(known_values)) if known_values else None,
        "actual_net_mean_per_known_assignment_usd": _mean(known_values),
        "win_count": len(wins),
        "loss_count": len(losses),
        "flat_count": len(flats),
        "avg_win_usd": _mean(wins),
        "avg_loss_usd": _mean(losses),
        "mfe_known_count": len(mfe_known),
        "mfe_coverage": _round(len(mfe_known) / actual_n) if actual_n else None,
        "mfe_mean_pct": _mean(mfe_known),
        "mae_known_count": len(mae_known),
        "mae_coverage": _round(len(mae_known) / actual_n) if actual_n else None,
        "mae_mean_pct": _mean(mae_known),
        "rejection_reason_counts": dict(sorted(reasons.items())),
        "arm_counts": dict(sorted(arms.items())),
        "field_cardinality_warnings": _cardinality_warnings(
            group, assignments, single_arm_scope=single_arm_scope
        ),
    }


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------


def build_report(
    db_path: str | Path,
    date_from: str,
    date_to: str,
    entry_confirm_artifact: str | Path | None = None,
) -> Dict[str, Any]:
    date_from = date.fromisoformat(date_from).isoformat()
    date_to = date.fromisoformat(date_to).isoformat()
    if date_from > date_to:
        raise ValueError(f"--from ({date_from}) is after --to ({date_to})")

    conn = connect_readonly(db_path)
    try:
        instruction_rows = load_instructions(conn, date_from, date_to)
        instruction_decisions = [_text(r.get("decision_id")) for r in instruction_rows]
        trade_rows = load_trades_for_instructions(
            conn, date_from, date_to, instruction_decisions
        )
    finally:
        conn.close()

    # --- scope: trade population split -------------------------------------
    trades_in_window = [
        t for t in trade_rows if date_from <= (_iso_date(t.get("trade_date")) or "") <= date_to
    ]
    ext_baseline = 0
    ext_x1: List[Dict[str, Any]] = []
    ext_x1_non_sim: List[Dict[str, Any]] = []
    other_arms: Counter = Counter()
    for trade in trades_in_window:
        metadata = _json_object(trade.get("metadata_json"))
        arm = _text(metadata.get("experiment_arm"))
        is_ext = (
            _text(trade.get("owner_strategy")) == "extended_hours_entry"
            or _text(trade.get("decision_id")).startswith("EXT")
        )
        if arm == EXT_X1_ARM:
            if _text(trade.get("trade_mode")) == "simulate":
                ext_x1.append(trade)
            else:
                ext_x1_non_sim.append(trade)
        elif arm:
            other_arms[arm] += 1
        elif is_ext:
            ext_baseline += 1

    # --- DA assignments -----------------------------------------------------
    instruction_candidates = [
        row for row in instruction_rows
        if _text(row.get("row_kind")) != "supply_placeholder"
    ]
    supply_placeholders = len(instruction_rows) - len(instruction_candidates)
    rfc158 = load_rfc158_artifact(entry_confirm_artifact)
    links, conflicts = link_da_trades(instruction_candidates, trade_rows)
    da_assignments: List[Dict[str, Any]] = []
    for instruction in sorted(
        instruction_candidates,
        key=lambda r: (_text(r.get("date")), _int_id(r.get("id")) or 0),
    ):
        iid = _int_id(instruction.get("id"))
        if iid is None:
            continue
        da_assignments.append(
            _da_assignment(
                instruction,
                links.get(iid, []),
                conflicts.get(iid),
                rfc158["assignment_status"],
            )
        )

    # --- EXT_X1 assignments -------------------------------------------------
    ext_x1_with_id = [t for t in ext_x1 if t.get("id") is not None]
    ext_assignments = [
        _ext_x1_assignment(trade)
        for trade in sorted(ext_x1_with_id, key=lambda r: (_text(r.get("trade_date")), str(r.get("id"))))
    ]

    assignments = da_assignments + ext_assignments
    summaries = {
        DA_GROUP: summarize(DA_GROUP, da_assignments, single_arm_scope=False),
        EXT_X1_GROUP: summarize(EXT_X1_GROUP, ext_assignments, single_arm_scope=True),
    }
    summaries["ALL"] = summarize("ALL", assignments, single_arm_scope=True)
    summaries["ALL"]["field_cardinality_warnings"] = []

    summary_by_arm = {
        DA_BASELINE_ARM: summarize(
            DA_BASELINE_ARM,
            [a for a in da_assignments if a["arm"] == DA_BASELINE_ARM],
            single_arm_scope=True,
        ),
        DA_REJECTED_ARM: summarize(
            DA_REJECTED_ARM,
            [a for a in da_assignments if a["arm"] == DA_REJECTED_ARM],
            single_arm_scope=True,
        ),
        EXT_X1_ARM: summarize(EXT_X1_ARM, ext_assignments, single_arm_scope=True),
        "ALL": summaries["ALL"],
    }

    cardinality_warnings = [
        warning
        for group in (DA_GROUP, EXT_X1_GROUP)
        for warning in summaries[group]["field_cardinality_warnings"]
    ]

    identity_conflicts = sum(
        1 for a in da_assignments
        if a["link_status"] in {"AMBIGUOUS_IDENTITY", "CROSS_ARM_CONFLICT"}
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "report_kind": REPORT_KIND,
        "generated_at_et": datetime.now(ET).isoformat(),
        "record_only": True,
        "production_behavior_changed": False,
        "window": {
            "from": date_from,
            "to": date_to,
            "inclusive": True,
            "basis": {
                "DA": "playbook_instructions.date",
                "EXT_X1": "trade_records.trade_date (assignment date uses entry_time ET when available)",
            },
        },
        "units": UNITS,
        "separation": {
            "actual_sim_net_usd": {
                "included": True,
                "sources": ["trade_records"],
                "net_rule": "app.review.net_basis.resolve_net_pnl",
                "groups": [DA_GROUP, EXT_X1_GROUP],
            },
            "counterfactual_net_usd": {
                "included": False,
                "value": None,
                "owner": "RFC-158",
                "note": "被拒 DA 赋值的反事实归 RFC-158；本报告不计算、不推测、不并入 actual net。",
            },
        },
        "sources": {
            "db_path": str(Path(db_path).expanduser().resolve()),
            "sqlite_mode": "ro",
            "sqlite_pragma": "query_only=ON",
            "tables": ["playbook_instructions", "trade_records"],
            "entry_confirm_forward_latest": rfc158,
        },
        "rfc158": rfc158,
        "scope": {
            "instruction_rows_in_window": len(instruction_rows),
            "da_assignment_source_rows": len(instruction_candidates),
            "excluded_supply_placeholder_rows": supply_placeholders,
            "trade_records_in_window": len(trades_in_window),
            "ext_x1_sim_trades": len(ext_x1),
            "ext_x1_missing_trade_id": len(ext_x1) - len(ext_x1_with_id),
            "ext_x1_non_sim_excluded": len(ext_x1_non_sim),
            "ext_trades_without_experiment_arm": ext_baseline,
            "other_experiment_arm_counts": dict(sorted(other_arms.items())),
            "da_identity_conflict_assignments": identity_conflicts,
            "assignment_counts": {
                DA_GROUP: len(da_assignments),
                EXT_X1_GROUP: len(ext_assignments),
            },
        },
        "assignments": {
            DA_GROUP: da_assignments,
            EXT_X1_GROUP: ext_assignments,
        },
        "summary": summaries,
        "summary_by_arm": summary_by_arm,
        "cardinality_warnings": cardinality_warnings,
        "cardinality_rule": CARDINALITY_RULE,
        "caveats": list(CAVEATS),
    }


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _md_cell(value: Any) -> str:
    if value is None:
        return "null"
    text = str(value).replace("|", "\\|").replace("\n", " ")
    return text if text else "null"


def _md_money(value: Any) -> str:
    return "null" if value is None else f"{float(value):.2f}"


def _md_pct(value: Any) -> str:
    return "null" if value is None else f"{float(value):.3f}"


def render_markdown(report: Dict[str, Any]) -> str:
    window = report["window"]
    summaries = report["summary"]
    scope = report["scope"]
    rfc = report["rfc158"]

    lines: List[str] = []
    lines.append("# SIM 扩展证据报告（DA 基线赋值 + EXT_X1 实际交易）")
    lines.append("")
    lines.append(f"- schema：`{report['schema_version']}`")
    lines.append(f"- 窗口：`{window['from']}` 至 `{window['to']}`（含首尾，ET 日）")
    lines.append(f"- generated_at_et：`{report['generated_at_et']}`")
    lines.append(f"- record_only：`{str(report['record_only']).lower()}`")
    lines.append(
        f"- production_behavior_changed：`{str(report['production_behavior_changed']).lower()}`"
    )
    lines.append(
        "- 实际净额：仅 `trade_records` 经 `resolve_net_pnl`；"
        "反事实净额：`null`，归 RFC-158，不并入任何合计。"
    )
    lines.append("")

    lines.append("## 1. 读取范围与排除")
    lines.append("")
    lines.append("| 项目 | 值 |")
    lines.append("|---|---:|")
    for label, key in (
        ("窗口内 playbook_instructions 行", "instruction_rows_in_window"),
        ("作为 DA 赋值的 instruction 行", "da_assignment_source_rows"),
        ("排除的 supply_placeholder 行", "excluded_supply_placeholder_rows"),
        ("窗口内 trade_records 行", "trade_records_in_window"),
        ("EXT_X1（simulate）交易", "ext_x1_sim_trades"),
        ("EXT_X1 缺失 trade_id（无法稳定赋值）", "ext_x1_missing_trade_id"),
        ("EXT_X1 非 simulate 排除", "ext_x1_non_sim_excluded"),
        ("无 experiment_arm 的 EXT 基线交易（不入 X1）", "ext_trades_without_experiment_arm"),
        ("DA 身份冲突赋值", "da_identity_conflict_assignments"),
    ):
        lines.append(f"| {label} | {_md_cell(scope.get(key))} |")
    if scope.get("other_experiment_arm_counts"):
        lines.append(
            f"| 其他 experiment_arm | {_md_cell(scope['other_experiment_arm_counts'])} |"
        )
    lines.append("")

    lines.append("## 2. 分臂汇总")
    lines.append("")
    arm_names = [DA_BASELINE_ARM, DA_REJECTED_ARM, EXT_X1_ARM]
    by_arm = report["summary_by_arm"]
    lines.append("| 指标 | " + " | ".join(arm_names) + " |")
    lines.append("|---|" + "|".join("---:" for _ in arm_names) + "|")
    metric_rows = (
        ("赋值数", "assignment_count"),
        ("不同标的", "distinct_symbols"),
        ("独立 ET 日", "independent_et_days"),
        ("executed", "executed_count"),
        ("rejected", "rejected_count"),
        ("pending", "pending_count"),
        ("resolved", "resolved_count"),
        ("unknown outcome", "unknown_outcome_count"),
        ("已知净额赋值数", "known_net_assignment_count"),
        ("净额覆盖率（/实际赋值，剔除 counterfactual-only）", "known_net_coverage"),
        ("净额覆盖率（/已 resolved）", "known_net_coverage_over_resolved"),
        ("实际净额合计 USD（仅已知）", "actual_net_sum_usd"),
        ("已知净额均值 USD", "actual_net_mean_per_known_assignment_usd"),
        ("win / loss / flat", None),
        ("平均盈利 USD", "avg_win_usd"),
        ("平均亏损 USD", "avg_loss_usd"),
        ("MFE 已知数", "mfe_known_count"),
        ("MFE 覆盖率", "mfe_coverage"),
        ("MFE 均值 %", "mfe_mean_pct"),
        ("MAE 已知数", "mae_known_count"),
        ("MAE 覆盖率", "mae_coverage"),
        ("MAE 均值 %", "mae_mean_pct"),
    )
    for label, key in metric_rows:
        cells = []
        for arm in arm_names:
            summary = by_arm[arm]
            if key is None:
                cells.append(
                    f"{summary['win_count']} / {summary['loss_count']} / {summary['flat_count']}"
                )
            else:
                cells.append(_md_cell(summary.get(key)))
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append(
        f"- DA 组 arm 分布：`{summaries[DA_GROUP]['arm_counts']}`；"
        f"被拒理由：`{summaries[DA_GROUP]['rejection_reason_counts']}`"
    )
    lines.append(
        f"- EXT_X1 组 arm 分布：`{summaries[EXT_X1_GROUP]['arm_counts']}`；"
        "基线 EXT（无 experiment_arm）只在上表 scope 计数，不进入 X1 组。"
    )
    lines.append("")

    lines.append("## 3. DA 赋值明细")
    lines.append("")
    if not report["assignments"][DA_GROUP]:
        lines.append("（窗口内无 DA 赋值）")
    else:
        lines.append(
            "| assignment_id | date | symbol | dir | arm | outcome | planned R USD | "
            "actual net USD | net known | MFE % | MAE % | skip_reason / decision_id |"
        )
        lines.append("|---|---|---|---|---|---|---:|---:|---|---:|---:|---|")
        for a in report["assignments"][DA_GROUP]:
            reason = a.get("skip_reason") or a.get("decision_id") or ""
            lines.append(
                "| {id} | {date} | {sym} | {dir} | {arm} | {outcome} | {risk} | {net} | "
                "{known} | {mfe} | {mae} | {reason} |".format(
                    id=_md_cell(a.get("assignment_id")),
                    date=_md_cell(a.get("date")),
                    sym=_md_cell(a.get("symbol")),
                    dir=_md_cell(a.get("direction") or a.get("direction_raw")),
                    arm=_md_cell(a.get("arm")),
                    outcome=_md_cell(a.get("outcome_status")),
                    risk=_md_money(a.get("planned_risk_usd")),
                    net=_md_money(a.get("actual_net_usd")),
                    known=_md_cell(a.get("actual_net_known")),
                    mfe=_md_pct(a.get("mfe_pct")),
                    mae=_md_pct(a.get("mae_pct")),
                    reason=_md_cell(reason),
                )
            )
    lines.append("")

    lines.append("## 4. EXT_X1 实际交易明细")
    lines.append("")
    if not report["assignments"][EXT_X1_GROUP]:
        lines.append("（窗口内无 EXT_X1 实际 SIM 交易）")
    else:
        lines.append(
            "| assignment_id | date | symbol | dir | outcome | actual net USD | MFE % | MAE % | "
            "gate_mode | research_source | decision_id |"
        )
        lines.append("|---|---|---|---|---|---:|---:|---:|---|---|---|")
        for a in report["assignments"][EXT_X1_GROUP]:
            lines.append(
                "| {id} | {date} | {sym} | {dir} | {outcome} | {net} | {mfe} | {mae} | "
                "{gate} | {source} | {decision} |".format(
                    id=_md_cell(a.get("assignment_id")),
                    date=_md_cell(a.get("date")),
                    sym=_md_cell(a.get("symbol")),
                    dir=_md_cell(a.get("direction") or a.get("direction_raw")),
                    outcome=_md_cell(a.get("outcome_status")),
                    net=_md_money(a.get("actual_net_usd")),
                    mfe=_md_pct(a.get("mfe_pct")),
                    mae=_md_pct(a.get("mae_pct")),
                    gate=_md_cell(a.get("gate_mode")),
                    source=_md_cell(a.get("research_source")),
                    decision=_md_cell(a.get("decision_id")),
                )
            )
    lines.append("")

    lines.append("## 5. RFC-158 反事实归属（presence/status）")
    lines.append("")
    lines.append("| 项目 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| artifact 路径 | {_md_cell(rfc.get('path'))} |")
    lines.append(f"| 状态 | {_md_cell(rfc.get('status'))} |")
    lines.append(f"| verdict | {_md_cell(rfc.get('verdict'))} |")
    lines.append(f"| verdict_why | {_md_cell(rfc.get('verdict_why'))} |")
    lines.append(f"| generated_at | {_md_cell(rfc.get('generated_at'))} |")
    lines.append(f"| 自述 RFC | {_md_cell(rfc.get('rfc_declared'))} |")
    lines.append(f"| gate_live_date | {_md_cell(rfc.get('gate_live_date'))} |")
    lines.append(f"| treatment | {_md_cell(rfc.get('treatment'))} |")
    lines.append(f"| holdout | {_md_cell(rfc.get('holdout'))} |")
    lines.append("")
    lines.append(
        "被拒 DA 赋值的 `counterfactual_net_usd` **恒为 null**，owner=`RFC-158`；"
        "上表只呈现 artifact 是否存在及其自身状态，不读取、不并入其净额。"
    )
    lines.append("")

    lines.append("## 6. 字段基数告警")
    lines.append("")
    lines.append(f"规则：{report['cardinality_rule']}")
    lines.append("")
    warnings = report["cardinality_warnings"]
    if not warnings:
        lines.append("（无告警）")
    else:
        lines.append("| group | field | n | ET days | distinct | values | note |")
        lines.append("|---|---|---:|---:|---:|---|---|")
        for w in warnings:
            lines.append(
                f"| {_md_cell(w.get('group'))} | {_md_cell(w.get('field'))} | "
                f"{_md_cell(w.get('n'))} | {_md_cell(w.get('independent_et_days'))} | "
                f"{_md_cell(w.get('distinct'))} | {_md_cell(w.get('values'))} | "
                f"{_md_cell(w.get('note'))} |"
            )
    lines.append("")

    lines.append("## 7. 口径与边界")
    lines.append("")
    for caveat in report["caveats"]:
        lines.append(f"- {caveat}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _today_et() -> str:
    return datetime.now(ET).date().isoformat()


def _write_latest_atomic(path: Path, content: str) -> None:
    """Replace only a derived latest pointer; dated evidence archives stay immutable."""
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only SIM expansion evidence report (DA assignments + EXT_X1 actual trades).",
    )
    parser.add_argument("--from", dest="date_from", default=None, help="ET date YYYY-MM-DD (default: today ET)")
    parser.add_argument("--to", dest="date_to", default=None, help="ET date YYYY-MM-DD (default: today ET)")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="read-only SQLite path")
    parser.add_argument(
        "--entry-confirm-artifact",
        default=str(DEFAULT_ENTRY_CONFIRM_ARTIFACT),
        help="optional RFC-158 latest artifact for presence/status only",
    )
    parser.add_argument("--output-json", required=True, help="new JSON report path (or --daily latest path)")
    parser.add_argument("--output-md", required=True, help="new Markdown report path (or --daily latest path)")
    parser.add_argument("--daily", action="store_true",
                        help="write an immutable dated archive, then atomically refresh derived latest paths")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    date_from = args.date_from or _today_et()
    date_to = args.date_to or _today_et()
    try:
        date.fromisoformat(date_from)
        date.fromisoformat(date_to)
    except ValueError as exc:
        raise SystemExit(f"invalid --from/--to date: {exc}") from exc

    output_json = Path(args.output_json)
    output_md = Path(args.output_md)
    if output_json == output_md:
        raise SystemExit("--output-json and --output-md must be different paths")
    archive_json = archive_md = None
    if args.daily:
        DAILY_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        stem = date_from if date_from == date_to else f"{date_from}_{date_to}"
        version = 1
        while True:
            suffix = "" if version == 1 else f"_v{version}"
            candidate_json = DAILY_ARCHIVE_DIR / f"{stem}{suffix}.json"
            candidate_md = DAILY_ARCHIVE_DIR / f"{stem}{suffix}.md"
            if not candidate_json.exists() and not candidate_md.exists():
                archive_json, archive_md = candidate_json, candidate_md
                break
            version += 1
    else:
        for destination in (output_json, output_md):
            if destination.exists():
                raise SystemExit(f"refusing to overwrite existing report: {destination}")
    if args.daily:
        publication_paths = (output_json, output_md, archive_json, archive_md)
        if len({path.resolve() for path in publication_paths}) != len(publication_paths):
            raise SystemExit(
                "--daily latest and dated archive paths must be four distinct paths"
            )
    for destination in (output_json, output_md):
        if not destination.parent.is_dir():
            raise SystemExit(f"report parent does not exist: {destination.parent}")

    report = build_report(
        args.db,
        date_from,
        date_to,
        entry_confirm_artifact=args.entry_confirm_artifact,
    )
    json_text = json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n"
    markdown_text = render_markdown(report)

    if args.daily:
        write_new_text_atomic(archive_json, json_text)
        write_new_text_atomic(archive_md, markdown_text)
        _write_latest_atomic(output_json, json_text)
        _write_latest_atomic(output_md, markdown_text)
    else:
        write_new_text_atomic(output_json, json_text)
        write_new_text_atomic(output_md, markdown_text)
    print(
        f"[sim_expansion_report] wrote {output_json} and {output_md} "
        f"(DA={report['scope']['assignment_counts'][DA_GROUP]}, "
        f"EXT_X1={report['scope']['assignment_counts'][EXT_X1_GROUP]}, daily={args.daily})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())