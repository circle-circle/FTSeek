"""
Playbook Feishu Push — 盘前指令推送 + 盘后追踪推送

推送时机:
  1. 08:30 ET 盘前: 今日交易指令 + 市场环境
  2. 16:30 ET 盘后: 今日追踪结果

Usage:
  from app.playbook.feishu_push import PlaybookPusher

  pusher = PlaybookPusher()
  pusher.push_morning_instructions("2026-06-18")
  pusher.push_evening_tracking("2026-06-18")
"""
import logging
import json
from typing import Dict, List, Optional
from datetime import date

from app.utils.timezone import _et_trade_date, now_et

from app.playbook.db import PlaybookDB
from app.playbook.shadow_tracker import is_trading_day

logger = logging.getLogger(__name__)


# ── DEB-20261202 C1: 盘后归因分列 (报告层修尺子, 零交易行为变更) ──────────────
# 真相已在 metadata_json.terminal_block_reason (shadow_tracker 2026-10-17 机制),
# 旧报告只读 EOD 兜底 skip_reason 字面 → 把"数据故障零评估"/"保护闸拦截"误标成
# "未触发(价格未到)"或"错失"。本批只在展示层读真相分列人群, 不动 skip_reason 字面
# (6+ 消费方按字面解析)、不动 shadow_tracker、不动任何交易/闸门代码。
_DATA_STARVED_REASON = "deferred_entry_data_unavailable"
_CHASE_PROTECT_REASONS = frozenset({"extreme_gap", "runaway_up", "runaway_down"})
# 触发后保护闸 skip_reason 前缀 (startswith 匹配)。未知原因**保守留在"错失"桶**,
# 宁可把保护闸误报成错失, 也不把真实执行失败掩盖成保护闸 (fail-safe 方向)。
_PROTECTIVE_TRIGGER_SKIP_PREFIXES = (
    "chase_cap_enforced", "knife_gate_blocked", "vwap_gate_blocked",
    "falsification_slope_blocked", "stale_quote_gate", "thesis_drift_invalidate",
    "entry_confirm_reversed", "admission:", "liquidity_gate", "borrow_pool_gate",
    "low_atr_block", "streak_ban", "extreme_gap", "earnings_blackout",
    "sl_crossed", "reanchored", "before_open_blackout", "runaway_up", "runaway_down",
)
# EOD 兜底通用字面 (无区分度), 展示时省略, 只留具体拒因。
_GENERIC_SKIP_PREFIXES = ("未触发 (no_trigger", "已触发未执行 (trigger_no_execution")


def _instruction_meta(inst: Dict) -> Dict:
    """metadata_json 防御解析: DB 原始 JSON 字符串与测试 dict 均兼容。"""
    raw = inst.get("metadata_json")
    if raw is None:
        raw = inst.get("metadata")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def _float_or_none(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_quantity(value: float):
    return int(value) if value.is_integer() else value


def _actual_fill_quantity(inst: Dict) -> float:
    """实际成交股数优先; 无 fill 证据的旧行回退 position_size (计划/reprice 值)。"""
    meta = _instruction_meta(inst)
    risk = meta.get("execution_risk")
    if isinstance(risk, dict):
        value = _float_or_none(risk.get("fill_quantity"))
        if value is not None:
            return _format_quantity(value)
    fill = meta.get("entry_fill")
    if isinstance(fill, dict):
        for key in ("observed_qty", "dealt_qty", "requested_qty"):
            value = _float_or_none(fill.get(key))
            if value is not None:
                return _format_quantity(value)
    value = _float_or_none(inst.get("position_size") or 0)
    return _format_quantity(value) if value is not None else 0


def _actual_risk_amount(inst: Dict) -> float:
    """实际成交风险优先; 未成交/旧记录继续使用 instruction.risk_amount。"""
    risk = _instruction_meta(inst).get("execution_risk")
    if isinstance(risk, dict):
        value = _float_or_none(risk.get("risk_amount_at_fill"))
        if value is not None:
            return value
    value = _float_or_none(inst.get("risk_amount") or 0)
    return value if value is not None else 0


def _planned_entry(inst: Dict) -> float:
    """只读 DA 原始 planned_entry; 缺失不拿 reprice/fill 冒充计划锚。"""
    raw = inst.get("raw_instruction_json") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return 0
    if not isinstance(raw, dict):
        return 0
    try:
        return float(raw.get("planned_entry") or 0)
    except (TypeError, ValueError):
        return 0


def _terminal_block_info(inst: Dict):
    """读 terminal_block_reason(+counts) → (primary, counts); 失败回退旧标签。"""
    meta = _instruction_meta(inst)
    primary = meta.get("terminal_block_reason")
    if not isinstance(primary, str) or not primary:
        primary = None
    counts = meta.get("terminal_block_reasons")
    if not isinstance(counts, dict):
        counts = {}
    counts = {k: v for k, v in counts.items() if isinstance(v, (int, float))}
    return primary, counts


def _is_protective_trigger_skip(reason) -> bool:
    r = str(reason or "").strip()
    return bool(r) and r.startswith(_PROTECTIVE_TRIGGER_SKIP_PREFIXES)


def _specific_skip(reason) -> str:
    """去掉 EOD 兜底通用字面, 只留具体拒因 (通用前缀/空 → "")。"""
    r = str(reason or "").strip()
    if not r or r.startswith(_GENERIC_SKIP_PREFIXES):
        return ""
    return r


class PlaybookPusher:
    """Playbook 飞书推送"""

    def __init__(self, playbook_db: PlaybookDB = None):
        self.db = playbook_db or PlaybookDB()

    def push_morning_instructions(self, trade_date: str = None, sync: bool = False) -> bool:
        """
        盘前推送: 今日交易指令 + 市场环境

        格式 (spec 7.2):
        📋 今日交易指令 (2026-06-18)
        环境: 🟢 RISK_ON (VIX 18.5, SPY $542 MA20上方)
        ━━━━━━━━━━━━━━━━━━━━━━━
        #1 US.NTES BUY LONG ✅ 72%
           入场 $119.50 → 止损 $114.80 → 止盈 $128.00
           50股 | R:R 1.8:1 | 风险 $235
           条件: insider_cluster_buy + pe_below_industry
        跳过: META(财报3天内)
        """
        if trade_date is None:
            trade_date = _et_trade_date(now_et())

        if not is_trading_day(date.fromisoformat(trade_date)):
            logger.info(f"{trade_date} not a trading day, skip morning push")
            return False

        instructions = self.db.get_instructions_by_date(trade_date)
        if not instructions:
            logger.info(f"No instructions for {trade_date}, skip morning push")
            return False

        # 获取 regime: 优先实时评估 (regime_log 由已休眠的 in-app 生成任务写, DA 链不写 → 易陈旧;
        # assess() 已在调度环每轮运行, 取当前真值), 失败再回退到 (已过滤标记的) regime_log 缓存。
        regime_info = {}
        try:
            from app.playbook.market_regime import MarketRegimeGate
            _ctx = MarketRegimeGate().assess()
            regime_info = {
                "regime": _ctx.regime.value,
                "vix": _ctx.vix,
                "spy_price": _ctx.spy_price,
            }
        except Exception as _re:
            logger.debug(f"[playbook] 实时 regime 评估失败, 回退 regime_log 缓存: {_re}")
            regime_log = self.db.get_regime_log(days=1)
            regime_info = regime_log[0] if regime_log else {}

        # 构建消息
        message = self._format_morning_message(trade_date, instructions, regime_info)

        return self._send(message, dedup_key=f"playbook:morning:{trade_date}", sync=sync)

    def push_evening_tracking(self, trade_date: str = None) -> Optional[bool]:
        """
        盘后推送: 今日追踪结果

        格式 (spec 7.2):
        📊 今日指令追踪 (2026-06-18)
        ━━━━━━━━━━━━━━━━━━━━━━━
        #1 NTES BUY LONG
           ✅ 执行 $120.10 | 持仓中 | 浮盈 +$30
           MFE +$135 | MAE -$45
        今日总结: 执行 2/3, 浮盈 +$110
        返回: True=通道确认送达；False=发送失败；None=非交易日/无内容（无需补发）。
        """
        if trade_date is None:
            trade_date = _et_trade_date(now_et())

        if not is_trading_day(date.fromisoformat(trade_date)):
            return None

        instructions = self.db.get_instructions_by_date(trade_date)
        if not instructions:
            return None

        message = self._format_evening_message(trade_date, instructions)
        return self._send(message, dedup_key=f"playbook:evening:{trade_date}",
                          title="📊 Playbook 盘后追踪", sync=True)

    # ========== 格式化 ==========

    @staticmethod
    def _format_money(value: float) -> str:
        if value >= 0:
            return f"+${value:.0f}"
        return f"-${abs(value):.0f}"

    @staticmethod
    def _gross_pnl(instruction: Dict) -> Optional[float]:
        direction = str(instruction.get("direction", "")).upper()
        exit_price = float(instruction.get("exit_price", 0) or 0)
        execution_price = float(instruction.get("execution_price", 0) or 0)
        position_size = float(_actual_fill_quantity(instruction) or 0)
        if exit_price <= 0 or execution_price <= 0 or position_size <= 0:
            return None
        if direction == "BUY":
            gross_pnl = (exit_price - execution_price) * position_size
        else:
            gross_pnl = (execution_price - exit_price) * position_size
        return round(gross_pnl, 2)

    @staticmethod
    def _capture_rate(pnl: float, mfe: float) -> Optional[float]:
        if pnl <= 0 or mfe <= 0:
            return None
        return pnl / mfe * 100

    @staticmethod
    def _median(values: List[float]) -> Optional[float]:
        if not values:
            return None
        ordered = sorted(values)
        count = len(ordered)
        if count % 2:
            return ordered[count // 2]
        return (ordered[count // 2 - 1] + ordered[count // 2]) / 2

    def _format_morning_message(
        self, trade_date: str, instructions: List[Dict], regime_info: Dict
    ) -> str:
        """格式化盘前推送消息"""
        # 环境描述
        regime = str(regime_info.get("regime", "未知")).upper()  # 库里存小写 risk_on, 统一大写以匹配 emoji 表
        # or 0: .get(k,0) 仅挡键缺失, 挡不住键存在但值为 NULL/None (会令 {x:.1f} 崩溃)
        vix = regime_info.get("vix", 0) or 0
        spy = regime_info.get("spy_price", 0) or 0
        regime_emoji = {
            "RISK_ON": "🟢", "CAUTIOUS": "🟡",
            "RISK_OFF": "🔴", "NO_TRADE": "⛔",
        }.get(regime, "❓")

        lines = [
            f"今日交易指令 ({trade_date})",
            f"环境: {regime_emoji} {regime}" + (f" (VIX {vix:.1f}, SPY ${spy:.0f})" if vix else ""),
            "━" * 20,
            "",
        ]

        # 2026-08-21 (盲区B最小版): 隔夜敞口清单 — W_WEEK 水下仓持满5交易日后,
        # 隔夜跳空暴露×5, 风险必须可见. 盘前推送列出跨夜持仓 (entry 早于今日),
        # 含名义敞口与已持仓天数. 异常静默降级 (不阻断推送).
        try:
            import sqlite3 as _on_sql
            from datetime import date as _on_date
            from app.core.db_utils import get_main_db as _on_main_db
            _on_conn = _on_sql.connect(str(_on_main_db()), timeout=3)
            try:
                _on_conn.row_factory = _on_sql.Row
                _on_rows = _on_conn.execute(
                    "SELECT symbol, direction, size, avg_entry_price, entry_time "
                    "FROM open_positions WHERE size > 0"
                ).fetchall()
            finally:
                _on_conn.close()
            _overnight = []
            # 2026-08-21 (Qoder §56.2-4): 持仓天数改交易日计数 — 日历天口径周五→周一
            # 显示"3天"与 W_WEEK 5交易日豁免倒数脱节. fail-open: 日历异常回退日历天.
            # 2026-09-08 根治: 原 import 名 `HolidayCalendar` 不存在 (真名
            # TradingHolidayCalendar, 入口是 get_holiday_calendar) → 每日 ImportError 被
            # 下方 except 静默吞掉 → 交易日修复自 8/21 起**从未执行过**, 一直显示日历天
            # (9/8 实锤: UBER/RIVN 显示 5天, 真实 2 交易日). 同日补 R5 留痕: 回退必须
            # warn, 否则"显示口径错"与"守卫根本没跑"不可区分.
            try:
                from app.utils.holiday_calendar import get_holiday_calendar as _get_hc
                _hc = _get_hc()
                def _tdays(d0, d1):
                    n = 0
                    d = d0
                    from datetime import timedelta as _td
                    while d < d1:
                        d = d + _td(days=1)
                        if _hc.is_trading_day("US", d):
                            n += 1
                    return n
            except Exception as _hc_err:
                logger.warning(
                    f"[playbook推送] 交易日历不可用, 持仓天数回退日历天口径 "
                    f"(与 W_WEEK 5交易日豁免窗脱节): {_hc_err}")
                _hc = None
            for _r in _on_rows:
                _et_str = str(_r["entry_time"] or "")[:10]
                if not _et_str or _et_str >= trade_date:
                    continue  # 当日入场, 非隔夜
                try:
                    _d0 = _on_date.fromisoformat(_et_str)
                    _d1 = _on_date.fromisoformat(trade_date)
                    _held = _tdays(_d0, _d1) if _hc else (_d1 - _d0).days
                except ValueError:
                    _held = 0
                _notional = float(_r["size"]) * float(_r["avg_entry_price"] or 0)
                _overnight.append(
                    f"{_r['symbol']}({'空' if _r['direction'] == 'SHORT' else '多'}) "
                    f"{_held}天 ${_notional:,.0f}"
                )
            if _overnight:
                lines.append(f"🌙 隔夜敞口 ({len(_overnight)}仓): " + " | ".join(_overnight))
                lines.append("")
        except Exception:
            pass  # 敞口清单缺失不阻断盘前推送

        # 活跃指令 (非 SKIP)
        active = [i for i in instructions if i.get("direction") != "SKIP"]
        skipped = [i for i in instructions if i.get("direction") == "SKIP"]

        for idx, inst in enumerate(active, 1):
            sym = inst.get("symbol", "?")
            direction = inst.get("direction", "?")
            entry = inst.get("entry_price", 0) or 0
            sl = inst.get("stop_loss", 0) or 0
            tp = inst.get("take_profit", 0) or 0
            pos = _actual_fill_quantity(inst)
            rr = inst.get("risk_reward", 0) or 0
            risk = _actual_risk_amount(inst)
            conditions = self._parse_conditions(inst.get("conditions_json"))
            horizon = inst.get("horizon") or "short"  # 2026-07-14: or guard for NULL horizon
            horizon_emoji = {"short": "⚡", "long": "🌙"}.get(horizon, "❓")

            # 2026-08-01 (显示层消误导): conf 阈值图标 (≥70✅/≥50⚠️/<50❌) 断供校准断言 —
            #   成交口径 conf 无区分度 (弃权35: 45.5% vs 无标记50: 45.2% T+1), ❌ 满屏误导为"差信号".
            #   改展示辩论语义标签 (conf 数值的来历, 事实), conf 值保留 (仓位加权事实).
            # 2026-08-21 (A方案): conf 伪概率数字一并移除 — 回放实锤 (data/conf_divergence_replay_20260821.json):
            #   同日截面市场调整后 conf 各桶超额归零 (±0.05~0.09%, t<0.2), 且 conf 不参与 sizing/admission
            #   (零决策权重), 唯一危害=误导阅读者把'一致0.7'读成'高置信'. 只留辩论语义标签.
            _raw = inst.get("raw_instruction_json") or {}
            _oc = _raw.get("debate_outcome", "") if isinstance(_raw, dict) else ""
            if "2模型一致" in _oc:
                conf_tag = "✅ 一致"
            elif "一方弃权" in _oc:
                conf_tag = "➖ 弃权"
            elif "真反向" in _oc or "方向分歧" in _oc:
                conf_tag = "⚠️ 分歧"
            else:
                conf_tag = "🎚"  # UE/topup 等非辩论源: 无语义, 只展示数值
            dir_text = "BUY LONG" if direction == "BUY" else "SELL SHORT"

            lines.append(f"#{idx} {sym} {dir_text} {conf_tag} [{horizon_emoji} {horizon}]")
            if entry:
                lines.append(f"   入场 ${entry:.2f} → 止损 ${sl:.2f} → 止盈 ${tp:.2f}")
                # [2026-11-06 显示修正] position_size/risk_amount 为 None 表示"尺寸待执行时定"，
                #   原渲染成 "0股 | 风险 $0" 会被读成"这条不做" (11-06 实证: 两条存活指令
                #   全显示 0 股/风险$0, 与"待触发"语义相反)。缺值必须显式写成待算。
                _pos_txt = f"{pos}股" if pos else "股数待算"
                _risk_txt = f"风险 ${risk:.0f}" if risk else "风险待算"
                lines.append(f"   {_pos_txt} | R:R {rr:.1f}:1 | {_risk_txt}")
            if conditions:
                lines.append(f"   条件: {' + '.join(conditions[:4])}")
            lines.append("")

        # 跳过的 — 按原因聚合压缩, 优化信噪比 (2026-10-19 用户: 建议部分重复太多)
        # 此前逐只打印 "symbol(reason)", 占位候选(非当前通道候选)一次几十只会刷屏成一条超长行.
        # 现按原因类聚合: 同类 >=8 只只给计数(不列明细); <8 只(多为真实门拦截)列 symbol.
        if skipped:
            _groups: Dict[str, Dict] = {}
            for _i in skipped:
                _raw = str(_i.get("skip_reason", "N/A") or "N/A").strip() or "N/A"
                _key = _raw.split("(")[0].strip() or _raw  # 归并 门名(详细参数) → 门名
                _g = _groups.setdefault(_key, {"n": 0, "syms": []})
                _g["n"] += 1
                _g["syms"].append(str(_i.get("symbol", "?")))
            _ordered = sorted(_groups.items(), key=lambda kv: kv[1]["n"], reverse=True)
            lines.append(f"跳过 {len(skipped)} 只（按原因）:")
            for _key, _g in _ordered:
                if _g["n"] >= 8:
                    lines.append(f"  • {_key} ×{_g['n']}")
                else:
                    lines.append(f"  • {_key} ×{_g['n']}: {', '.join(_g['syms'])}")

        return "\n".join(lines)

    def _format_evening_message(self, trade_date: str, instructions: List[Dict]) -> str:
        """格式化盘后追踪消息"""
        lines = [
            f"📊 今日指令追踪 ({trade_date})",
            "━" * 20,
            "",
        ]

        active_instructions = [
            instruction for instruction in instructions
            if instruction.get("direction") != "SKIP"
        ]
        skip_count = len(instructions) - len(active_instructions)
        # 2026-11-03 台账口径: 幻影行 (broker 已有同向持仓 → 本系统未下单) 单列,
        #   既不算 "已执行" 也不算 "错失" (11-03 LMT/MRK 实锤: 旧 Push 报 8/16)。
        from app.playbook.db import is_phantom_execution as _is_phantom_row
        _phantom_count = sum(
            1 for _i in active_instructions if _is_phantom_row(_i))
        _exec_denominator = max(len(active_instructions) - _phantom_count, 0)
        executed_count = 0
        closed_net_pnl = 0.0
        holding_pnl = 0.0

        # DEB-20261202 C1: 六桶归因计数 (报告层), 供总结分列。phantom/真实成交不计入。
        _attr = {k: {"n": 0, "pnl": 0.0} for k in (
            "starved", "protect", "gate", "no_trigger", "trigger_gate", "trigger_missed")}

        for idx, inst in enumerate(instructions, 1):
            if inst.get("direction") == "SKIP":
                continue

            sym = inst.get("symbol", "?")
            direction = inst.get("direction", "?")
            outcome = inst.get("outcome", "")
            # 2026-11-03 台账口径: 幻影行 (broker 已有持仓 → 本系统未下单) 不是 "已执行",
            #   否则 Push 末尾 "执行 N/M" 会把被防重复规则跳过的指令算成成交
            #   (11-03 实锤: 报 8/16, 实际 6 笔)。
            from app.playbook.db import is_phantom_execution as _is_phantom
            executed = inst.get("executed", 0) and not _is_phantom(inst)
            pnl = inst.get("pnl", 0)
            mfe = inst.get("max_favorable_excursion", 0)
            mae = inst.get("max_adverse_excursion", 0)
            horizon = inst.get("horizon") or "short"  # 2026-07-14: or guard for NULL horizon
            horizon_emoji = {"short": "⚡", "long": "🌙"}.get(horizon, "❓")

            dir_text = "BUY LONG" if direction == "BUY" else "SELL SHORT"
            lines.append(f"#{idx} {sym} {dir_text} [{horizon_emoji} {horizon}]")

            if executed:
                executed_count += 1
                if outcome in ("win", "loss"):
                    closed_net_pnl += pnl or 0
                elif outcome == "holding":
                    holding_pnl += pnl or 0
                exec_price = inst.get("execution_price", 0) or 0  # 2026-07-14: or guard for NULL
                status = "持仓中" if outcome == "holding" else outcome
                gross_pnl = self._gross_pnl(inst)
                if gross_pnl is not None:
                    fees = gross_pnl - (pnl or 0)
                    pnl_text = (
                        f"净 {self._format_money(pnl or 0)} | "
                        f"毛 {self._format_money(gross_pnl)} | "
                        f"费 ${fees:.0f}"
                    )
                elif outcome == "holding":
                    pnl_text = f"浮盈亏 {self._format_money(pnl or 0)}(未实现)"
                else:
                    pnl_text = f"净 {self._format_money(pnl or 0)}"
                lines.append(f"   ✅ 执行 ${exec_price:.2f} | {status} | {pnl_text}")
                _planned = _planned_entry(inst)
                _reprice = float(inst.get("entry_price", 0) or 0)
                if _planned > 0 and _reprice > 0 and exec_price > 0 and (
                    abs(_planned - _reprice) > 1e-9 or abs(_reprice - exec_price) > 1e-9
                ):
                    lines.append(
                        f"   价格锚: 计划 ${_planned:.2f} → 重定价 ${_reprice:.2f} → "
                        f"成交 ${exec_price:.2f}"
                    )
                if mfe or mae:
                    lines.append(f"   MFE(bar) +${mfe:.0f} | MAE ${mae:.0f}")
            else:
                shadow = inst.get("shadow_pnl") or 0
                _sign = '+' if shadow >= 0 else ''
                if _is_phantom(inst):
                    # broker 已有同向持仓 → 按防重复规则跳过; 本系统没下单, 既不是成交
                    # 也不是 "未触发"
                    lines.append("   ⏭ 已有持仓跳过(防重复下单) | 本系统未下单")
                elif inst.get("triggered"):
                    _skip = inst.get("skip_reason") or ""
                    if _is_protective_trigger_skip(_skip):
                        # 触发后被保护闸拦截 (chase_cap/knife/vwap/falsification/stale/thesis…)
                        # ≠ 执行失败; shadow 为反事实参考, 非真实错失 (DEB-20261202 C1)。
                        _attr["trigger_gate"]["n"] += 1
                        _attr["trigger_gate"]["pnl"] += shadow
                        lines.append(
                            f"   🛡 触发后保护闸拦截 | {_skip} | "
                            f"反事实: {_sign}${shadow:.0f}")
                    else:
                        # 真正错失: 已触发但未执行 (资金/时段/执行失败/未知原因保守归此)
                        _attr["trigger_missed"]["n"] += 1
                        _attr["trigger_missed"]["pnl"] += shadow
                        _spec = _specific_skip(_skip)
                        _tail = f" | {_spec}" if _spec else ""
                        lines.append(
                            f"   ❌ 触发未执行 | 错失: {_sign}${shadow:.0f}{_tail}")
                else:
                    # 未触发: 读 terminal_block_reason 分列四类人群 (DEB-20261202 C1)。
                    _primary, _counts = _terminal_block_info(inst)
                    _n = _counts.get(_primary, 0) if _primary else 0
                    _total = sum(_counts.values()) if _counts else 0
                    _spec = _specific_skip(inst.get("skip_reason"))
                    if _primary == _DATA_STARVED_REASON:
                        # 全天入场取数不可用 → 零评估, shadow 为未观测反事实, 不可归因。
                        _attr["starved"]["n"] += 1
                        _attr["starved"]["pnl"] += shadow
                        _all = "全天" if (_n == _total and _total > 0) else ""
                        lines.append(
                            f"   ⚠️ {_all}未评估(入场取数不可用×{_n}) | "
                            f"理论(参考·不可归因): {_sign}${shadow:.0f}")
                    elif _primary in _CHASE_PROTECT_REASONS:
                        # 保护性拒追 (极端跳空/runaway) — 设计内拦截, 非"价格未到"。
                        _attr["protect"]["n"] += 1
                        _attr["protect"]["pnl"] += shadow
                        lines.append(
                            f"   🛡 保护性拒追({_primary}×{_n}) | "
                            f"理论(参考·反事实): {_sign}${shadow:.0f}")
                    elif _primary and _primary != "after_cutoff":
                        # 评估过且被门拦截 (vol/vwap/falsification/low_atr/streak…)。
                        _attr["gate"]["n"] += 1
                        _attr["gate"]["pnl"] += shadow
                        _tail = f" | {_spec}" if _spec else ""
                        lines.append(
                            f"   🛡 评估后拦截({_primary}×{_n}){_tail} | "
                            f"理论(参考): {_sign}${shadow:.0f}")
                    else:
                        # after_cutoff (到截止都没触发) 或无遥测 → 诚实"未触发", 保留旧标签。
                        _attr["no_trigger"]["n"] += 1
                        _attr["no_trigger"]["pnl"] += shadow
                        untriggered_reason = (
                            inst.get("skip_reason") or "未满足盘中触发条件"
                        )
                        lines.append(
                            f"   ⏸ 未触发(未满足触发条件) | {untriggered_reason} | "
                            f"理论(参考): {_sign}${shadow:.0f}"
                        )
            lines.append("")

        # ── 退出质量段 (2026-07-18): 捕获率 = 落袋pnl / MFE, 评估退出是否及时 ──
        #   MFE/MAE 均为美元金额 (与列语义一致). 只统计已平仓 (outcome win/loss) 且 MFE>0 的单.
        _closed = [
            i for i in instructions
            if i.get("direction") != "SKIP" and i.get("executed")
            and i.get("outcome") in ("win", "loss")
            and (i.get("max_favorable_excursion") or 0) > 0
        ]
        if _closed:
            lines.append("─" * 20)
            lines.append("📈 退出质量 (毛/净捕获率 = 毛/净利 ÷ bar MFE; 亏损单不适用)")
            gross_capture_rates = []
            net_capture_rates = []
            for i in _closed:
                _sym = i.get("symbol", "?")
                _mfe = i.get("max_favorable_excursion") or 0
                _mae = abs(i.get("max_adverse_excursion") or 0)
                _pnl = i.get("pnl") or 0
                _gross = self._gross_pnl(i)
                _gross_cap = self._capture_rate(_gross or 0.0, _mfe)
                _net_cap = self._capture_rate(_pnl, _mfe)
                if _gross_cap is not None:
                    gross_capture_rates.append(_gross_cap)
                if _net_cap is not None:
                    net_capture_rates.append(_net_cap)
                if _gross_cap is None and _net_cap is None:
                    _capture_text = "N/A(亏损单)"
                else:
                    _gross_text = f"{_gross_cap:.0f}%" if _gross_cap is not None else "N/A"
                    _net_text = f"{_net_cap:.0f}%" if _net_cap is not None else "N/A"
                    _capture_text = f"毛{_gross_text} / 净{_net_text}"
                # 逆势重、从未落袋 → 退出偏晚/方向存疑 (MAE 取幅度, 兼容两种符号约定)
                _flag = " ⚠️逆势重" if (_mae > _mfe and _pnl <= 0) else ""
                lines.append(
                    f"   {_sym}: {_capture_text} (净{self._format_money(_pnl)}"
                    f" / 峰值{self._format_money(_mfe)} | MAE ${_mae:.0f}){_flag}"
                )
            gross_median = self._median(gross_capture_rates)
            net_median = self._median(net_capture_rates)
            if gross_median is not None or net_median is not None:
                _gross_median_text = (
                    f"{gross_median:.0f}%" if gross_median is not None else "N/A"
                )
                _net_median_text = (
                    f"{net_median:.0f}%" if net_median is not None else "N/A"
                )
                lines.append(
                    f"   中位捕获率: 毛{_gross_median_text} / 净{_net_median_text} "
                    f"(毛正{len(gross_capture_rates)}笔, 净正{len(net_capture_rates)}笔)"
                )
            lines.append("")

        # ── 入场质量预警段 (2026-07-18): "入场即套牢" 检测 ──
        #   口径: 已平仓单中, 峰值浮盈(MFE$) 连来回手续费都没覆盖 → 建仓后几乎从未浮盈,
        #   说明入场时机差(追在高点/做反方向). 与退出质量互补: 退出段看"锁没锁住利润",
        #   本段看"入场后有没有过利润". MCK(7/17)即典型: peak=entry, MFE≈0, 死扛4h亏损。
        # TZ-3 (DEB-20260830-timezone-duplication-audit): 三处兜底 0.15→0.4 对齐
        #   yaml 真值 (unified_config.yaml playbook.execution_parameters)。0.15 是
        #   2026-08 前 yaml 旧值的过期拷贝; 生产读到 yaml 时无行为变化, 修的是
        #   yaml 缺键降级路径的阈值漂移 (与第13轮前批 UE 默认值对齐同款病)。
        # 2026-09-09 (行动项C): 两处 0.4 兜底收敛 BE_FALLBACK_FEE_CUSHION_PCT — 旧值与
        #   slip 0.2 叠加=0.6>be0.4 破几何; 单一真源防再漂移。
        from app.playbook.config import BE_FALLBACK_FEE_CUSHION_PCT as _BE_FEE_FB
        try:
            from app.playbook.config import get_playbook_config
            _cushion_pct = float(get_playbook_config().get("breakeven_fee_cushion_pct", _BE_FEE_FB) or _BE_FEE_FB)
        except Exception:
            _cushion_pct = _BE_FEE_FB
        _trapped = []
        for i in instructions:
            if i.get("direction") == "SKIP" or not i.get("executed"):
                continue
            if i.get("outcome") not in ("win", "loss"):
                continue
            _mfe = i.get("max_favorable_excursion") or 0
            _exec = i.get("execution_price") or 0
            _size = _actual_fill_quantity(i)
            _notional = _exec * _size
            if _notional <= 0:
                continue
            _fee_floor = _notional * _cushion_pct / 100.0
            if _mfe <= _fee_floor:
                _trapped.append((i.get("symbol", "?"), _mfe, i.get("pnl") or 0, _fee_floor))
        if _trapped:
            lines.append("─" * 20)
            lines.append(f"⚠️ 入场即套牢 (峰值浮盈未覆盖手续费, 阈值 {_cushion_pct:.2f}%)")
            for _sym, _mfe, _pnl, _floor in _trapped:
                lines.append(
                    f"   {_sym}: 峰值仅 ${_mfe:.0f} (<手续费线 ${_floor:.0f}) | "
                    f"落袋 {'+' if _pnl >= 0 else ''}${_pnl:.0f} — 入场后几乎从未浮盈"
                )
            lines.append("   → 入场时机差(追高/做反), 观察: 低conf或VWAP逆侧是否应更严")
            lines.append("")

        # 2026-11-05: 幻影段仅在 >0 时出现 — 零值不占位 ("执行 2/2 (SKIP 1)" 而非
        #   "执行 2/2 (已有持仓跳过 0, SKIP 1)"), 与 11-03 前的旧格式保持兼容。
        _summary_parts = []
        if _phantom_count:
            _summary_parts.append(f"已有持仓跳过 {_phantom_count}")
        _summary_parts.append(f"SKIP {skip_count}")
        lines.append(
            f"今日总结: 执行 {executed_count}/{_exec_denominator} "
            f"({', '.join(_summary_parts)})"
        )
        pnl_parts = []
        if any(instruction.get("outcome") in ("win", "loss") for instruction in instructions):
            pnl_parts.append(f"已平净利 {self._format_money(closed_net_pnl)}")
        if any(
            instruction.get("direction") != "SKIP"
            and instruction.get("executed")
            and instruction.get("outcome") == "holding"
            for instruction in instructions
        ):
            pnl_parts.append(f"持仓浮盈亏 {self._format_money(holding_pnl)}(未实现)")
        if pnl_parts:
            pnl_parts.append(
                f"合计 {self._format_money(closed_net_pnl + holding_pnl)}"
            )
            lines.append("   " + " | ".join(pnl_parts))

        # 2026-07-21 语义修正 + DEB-20261202 C1 归因分列: 未执行拆六桶, 避免把数据故障/
        #   保护闸误读为真实错失。错失=触发后执行失败/未知; 保护闸拦截单列(反事实);
        #   理论参考=未触发四桶之和, 其中零评估票标注"不可归因"。新桶为零时字面与旧版逐字一致。
        _missed_real = _attr["trigger_missed"]["pnl"]
        _missed_gate = _attr["trigger_gate"]["pnl"]
        _missed_hypo = sum(_attr[k]["pnl"] for k in ("starved", "protect", "gate", "no_trigger"))
        _starved_pnl = _attr["starved"]["pnl"]
        if _missed_real or _missed_hypo or _missed_gate:
            _line = (
                f"   错失(触发未执行): {'+' if _missed_real >= 0 else ''}${_missed_real:.0f}"
            )
            if _missed_gate:
                _line += (
                    f" | 保护闸拦截(反事实): {'+' if _missed_gate >= 0 else ''}${_missed_gate:.0f}"
                )
            _line += (
                f" | 理论参考(未触发,非真实错失): {'+' if _missed_hypo >= 0 else ''}${_missed_hypo:.0f}"
            )
            if _starved_pnl:
                _line += (
                    f" [其中 {'+' if _starved_pnl >= 0 else ''}${_starved_pnl:.0f} 来自未评估票·不可归因]"
                )
            lines.append(_line)
        # 归因计数行 (仅非零桶), 让读者一眼分清人群。
        _attr_labels = (
            ("starved", "未评估(数据)"), ("protect", "保护性拒追"), ("gate", "评估后拦截"),
            ("no_trigger", "未触发"), ("trigger_gate", "触发后保护闸"), ("trigger_missed", "触发未执行"),
        )
        _attr_parts = [f"{lab} {_attr[k]['n']}" for k, lab in _attr_labels if _attr[k]["n"]]
        if _attr_parts:
            lines.append("   归因: " + " | ".join(_attr_parts))

        return "\n".join(lines)

    # ========== 内部方法 ==========

    def _send(self, message: str, dedup_key: str = None, sync: bool = False,
              title: str = "📋 Playbook 交易指令") -> bool:
        """发送飞书消息"""
        try:
            # 优先使用 PushHub
            from app.push import get_push_hub, PushMessage, Level, Category
            msg = PushMessage(
                title=title,
                body=message,
                level=Level.NORMAL,
                category=Category.PLAN_PREMARKET,
                dedup_key=dedup_key or f"playbook:{_et_trade_date(now_et())}",
            )
            ok = get_push_hub().push(msg, sync=sync)
            logger.info(f"Playbook push via PushHub: sent={ok} sync={sync}")
            return ok
        except ImportError:
            pass

        try:
            # 回退到 FeishuNotifier
            from app.notifier.feishu import send_text
            result = send_text(message)
            logger.info(f"Playbook push sent via FeishuNotifier: {result}")
            return result
        except ImportError:
            logger.warning("No push channel available for playbook")
            return False

    @staticmethod
    def _parse_conditions(val) -> List[str]:
        """解析 conditions_json"""
        if not val:
            return []
        if isinstance(val, list):
            return val
        try:
            import json
            return json.loads(val)
        except (ValueError, TypeError):
            return []
