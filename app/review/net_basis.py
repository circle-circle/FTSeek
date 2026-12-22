"""未知净额统一合同 (RFC-218 §22 P1-A) — 日报/教训验证与官方评分器同源。

背景 (独立审计 2026-11-27 隔离合成检查): 同一笔交易三套读数分叉 —
  毛10/费未知/净未知: 官方评分=不可测, 日报=10, 教训helper=10 (后两者把毛当净);
  毛10/费4/净缺失:    官方评分=6,    日报=10, 教训helper=6  (日报缺费不扣)。
教训验证 (validate_lessons) 会用该读数更新经验分值/有效期 ⇒ 未知收益不得自证经验正确。

合同 (与 scripts/okr_2026_11_scoring._row_net/_num 逐字同语义,  parity 有契约测试钉死):
  1) pnl_net 已知 (有限数值; None/"" 视为缺失) → 原样保留;
  2) pnl_net 缺失 → 仅当 realized_pnl(毛) 与 fees_est(费) 均已知才回算 毛-费;
  3) 其余 → None (NOT_MEASURABLE)。**未知绝不归零, 绝不用毛额顶替。**

消费方: app/review/daily_review._generate_summary / _calculate_review_score,
        app/review/lesson_injector._trade_net_pnl (validate_lessons 剔除 None 样本)。
完整旧数据 (pnl_net 在场) 的结果与修复前逐字一致。
"""
import json
import math
from typing import Any, Dict, List, Optional


def _num(value: Any) -> Optional[float]:
    """有限数值解析 (与官方评分器 _num 同语义): None/""/非数/NaN/inf → None。"""
    try:
        if value is None or value == "":
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def resolve_net_pnl(trade: Dict[str, Any]) -> Optional[float]:
    """单笔净额单一真源: 已知净保留 | 毛费双已知才回算 | 否则 None (不可测)。"""
    net = _num(trade.get("pnl_net"))
    if net is not None:
        return net
    gross = _num(trade.get("realized_pnl"))
    fees = _num(trade.get("fees_est"))
    if gross is None or fees is None:
        return None
    return gross - fees


def summarize_open_partial_reductions(
        trades: List[Dict[str, Any]], date_et: str) -> Dict[str, Any]:
    """按事件发生日汇总**仍未全平**交易的 canary 部分减仓（单位均为 USD）。

    已全平交易的最终 ``trade_records`` 毛/净额已合并减仓腿，本函数刻意跳过，
    防止日报再次累加同一事件。净额只读持久化 ``events[].net_pnl``；缺净、缺毛、
    坏 metadata 分开计数，绝不用毛额或 0 冒充完整值。返回的已知合计可展示，
    但调用方须同时展示 ``net_unknown_n`` / ``metadata_errors`` 覆盖缺口。
    """
    known_net: List[float] = []
    known_gross: List[float] = []
    known_fees: List[float] = []
    out: Dict[str, Any] = {
        "event_n": 0, "net_measurable_n": 0, "net_unknown_n": 0,
        "gross_unknown_n": 0, "fees_unknown_n": 0, "metadata_errors": 0,
    }
    for trade in trades:
        if trade.get("exit_time") or (_num(trade.get("exit_price")) or 0) > 0:
            continue  # 最终账本已合并部分腿，禁止双算。
        raw = trade.get("metadata_json")
        try:
            meta = (json.loads(raw) if isinstance(raw, str) and raw.strip()
                    else (raw if isinstance(raw, dict) else {}))
            if not isinstance(meta, dict):
                raise ValueError("metadata is not an object")
        except (TypeError, ValueError):
            out["metadata_errors"] += 1
            continue
        state = meta.get("overnight_gap_budget_canary") or {}
        for event in state.get("events") or []:
            if str(event.get("date_et") or "") != date_et:
                continue
            out["event_n"] += 1
            net = _num(event.get("net_pnl"))
            gross = _num(event.get("gross_pnl"))
            if net is None:
                out["net_unknown_n"] += 1
            else:
                known_net.append(net)
            if gross is None:
                out["gross_unknown_n"] += 1
            else:
                known_gross.append(gross)
            if net is None or gross is None:
                out["fees_unknown_n"] += 1
            else:
                known_fees.append(gross - net)
    out.update({
        "net_measurable_n": len(known_net),
        "net": round(math.fsum(known_net), 6),
        "gross": round(math.fsum(known_gross), 6),
        "fees": round(math.fsum(known_fees), 6),
        "complete": not any(out[key] for key in (
            "net_unknown_n", "gross_unknown_n", "fees_unknown_n", "metadata_errors")),
    })
    return out
