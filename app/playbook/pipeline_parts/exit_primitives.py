"""Playbook 退出测量/归因原语（从 pipeline.py 逐字迁移，零行为变更）。

仅承载纯测量、文本提取与兜底归因；pipeline.py 继续 re-export，外部 import、
monkeypatch 和 exit_monitor_flow 的依赖注入面不变。
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Dict

logger = logging.getLogger(__name__)

# 与 pipeline.py 原模块级计时器共享同一对象：re-export 后状态不分裂。
_BAR_STALL_SINCE: Dict[str, float] = {}


def _extract_invalidation_price(text: str, direction: str, entry_price: float):
    """A-lite shadow (DEB-20260723): 从 DA invalidation 自然语言提取首个方向合理的证伪价.

    取 $123.45 / 跌破578 样式的价格, 方向合理性夹逼防误取无关数字:
      LONG : 证伪价 ∈ [entry*0.5, entry)   (跌破证伪)
      SHORT: 证伪价 ∈ (entry, entry*1.5]   (升破证伪)
    无命中返回 None (落 meta 占位, 避免监控轮重复解析). record-only, 不参与退出决策.
    """
    if not text or not entry_price or entry_price <= 0:
        return None
    try:
        prices = [float(m) for m in re.findall(r"\$\s*(\d+(?:\.\d+)?)", text)]
        if not prices:  # 兼容 "跌破578美元" / "跌破 578" 样式
            prices = [float(m) for m in re.findall(
                r"(?:跌破|升破|突破|跌至|回落至)\s*(\d+(?:\.\d+)?)", text)]
        for p in prices:
            if direction == "LONG" and entry_price * 0.5 <= p < entry_price:
                return round(p, 4)
            if direction == "SHORT" and entry_price < p <= entry_price * 1.5:
                return round(p, 4)
    except Exception as exc:
        logger.warning("[A-lite证伪价] 解析失败: %s", exc, exc_info=True)
    return None


def _track_bar_peak_trough(meta, data_router, symbol, entry_time_str, direction="LONG") -> bool:
    """#3 (2026-07-20, record-only): 1min bar 高低点并行采集 peak_price_bar/trough_price_bar.

    背景: peak/trough 现用每轮 last quote 采样, 轮询间隙的真实高/低点全部丢失 →
    MFE 系统性低估 (实证 SL_TRAIL_LOCK 批次 MFE 1.48% 仅捕获一半), trailing 判分失真,
    exit_shadow 反事实也吃同一个失真 peak → 影子判分被污染.

    本函数用 1min K线 high/low 做并行测量 (仅落 metadata, **不参与任何退出决策**).
    周度对比 bar 版 vs quote 版差距, 再决定是否切换决策输入
    (切换=显式行为变更, 需开新 config_version 窗口, 另行批准).
    K线来源: futu LV3 get_kline (60s 缓存, 缺失时由单 worker 后台刷新).
    已知噪声: 入场分钟的 bar 含入场前 tick, 峰谷可能微量高估 (可接受, 判分时知晓).

    方向语义 (与 quote 版 peak_price/trough_price 对齐):
      LONG:  peak_price_bar = max(highs)  最有利; trough_price_bar = min(lows)  最不利
      SHORT: peak_price_bar = min(lows)   最有利; trough_price_bar = max(highs) 最不利

    Args:
        direction: "LONG"/"SHORT" (与 monitor 循环的 direction 变量一致)

    Returns: metadata 是否有更新.
    """
    try:
        _futu = getattr(data_router, "futu", None)
        if _futu is None or not hasattr(_futu, "get_kline"):
            return False
        try:
            _edt = datetime.fromisoformat(entry_time_str)
            # 2026-07-28 (DEB-bar-ruler F1① 复核确证): futu K_1M time_key 是分钟末标签
            #   (bar "09:36" 覆盖 09:35:00-59; 开盘量签名实证: 首根 09:31 带开盘巨量、无
            #   09:30 bar)。旧版按首标签过滤把入场前一分钟整分钟混入 (SOLS trough_bar
            #   60.777 实为入场前低点)。末标签口径: 入场分钟的 bar 标签 = 入场分钟+1min。
            _entry_key = (_edt + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:00")
        except Exception:
            return False
        # 2026-07-20: count=800 — HTTP 冷路径 start=T-1 时 OpenD 返回"最旧N根",
        #   count 小于范围总数(~780)会拿到纯 T-1 bar → 入场后过滤恒空 → 采集失效.
        # 2026-07-28 (F2): autype=NONE — 本尺子与原始成交价对比, 不得用前复权 bar
        #   (除息日附近会错位 ~0.3-0.5%)。技术指标侧仍用缺省 QFQ, 互不影响。
        # 缺缓存时后台刷新; 不兼容签名由外层降级, 不回退同步/QFQ。
        bars = _futu.get_kline(
            symbol, ktype="K_1M", count=800, autype="NONE", latency_sensitive=True,
        ) or []
        if not bars:
            return False
        highs, lows = [], []
        _max_key = ""
        for b in bars:
            _t = str(b.get("time") or b.get("time_key") or "")
            if _t > _max_key:
                _max_key = _t
            if not _t or _t < _entry_key:
                continue
            _h = float(b.get("high", 0) or 0)
            _l = float(b.get("low", 0) or 0)
            if _h > 0:
                highs.append(_h)
            if _l > 0:
                lows.append(_l)
        changed = False
        # 2026-07-28 (F1②③): 覆盖可观测 + 冻结告警 — 07-27 实锤 bar 峰值锁死第一根
        #   (真峰 61.695 全程未采), 降级链无声。bar_covered_until 使判分端可识别冻结;
        #   连续 5 轮不前进 WARNING 一次 (静默退化军规)。冻结真因 (TTL 短路/配额/订阅)
        #   由本可观测性上线后用真数据裁决 — 起案"配额打爆"假设未获日志证实, 存疑。
        if _max_key:
            _prev_covered = str(meta.get("bar_covered_until") or "")
            if _max_key > _prev_covered:
                meta["bar_covered_until"] = _max_key
                _BAR_STALL_SINCE.pop(symbol, None)
            else:
                # 2026-08-05 修复 (A1 轮询 10s 后误报): 原"5 轮"阈值与轮询间隔耦合 —
                #   K_1M 持久缓存 60s TTL 下 bar 最快每 6 轮才前进一次, 5 轮阈值每 60s 必误报.
                #   改时间制 (模块级计时, 不依赖 meta 写回): 覆盖 ≥180s 未前进才 WARNING.
                _since = _BAR_STALL_SINCE.get(symbol)
                if not _since:
                    _BAR_STALL_SINCE[symbol] = time.time()
                elif time.time() - _since >= 180:
                    logger.warning(
                        f"[bar遥测·冻结] {symbol} bar 覆盖停在 {_max_key} 已 "
                        f"{int(time.time() - _since)}s 未前进 "
                        f"(缓存/配额/订阅链降级?) — bar 峰谷可能失真"
                    )
                    _BAR_STALL_SINCE[symbol] = time.time()  # 告警后重计时, 防每轮刷屏
        _is_short = direction.upper() in ("SHORT", "SELL_SHORT")
        if not _is_short:
            # LONG: peak = max(highs) 最有利, trough = min(lows) 最不利
            if highs:
                _old_pk = float(meta.get("peak_price_bar", 0) or 0)
                _new_pk = max(highs)
                if _new_pk > _old_pk:
                    meta["peak_price_bar"] = round(_new_pk, 4)
                    changed = True
            if lows:
                _old_tr = float(meta.get("trough_price_bar", 0) or 0)
                _new_tr = min(lows)
                if _new_tr > 0 and (_old_tr <= 0 or _new_tr < _old_tr):
                    meta["trough_price_bar"] = round(_new_tr, 4)
                    changed = True
        else:
            # SHORT: peak = min(lows) 最有利, trough = max(highs) 最不利
            if lows:
                _old_pk = float(meta.get("peak_price_bar", 0) or 0)
                _new_pk = min(lows)
                if _new_pk > 0 and (_old_pk <= 0 or _new_pk < _old_pk):
                    meta["peak_price_bar"] = round(_new_pk, 4)
                    changed = True
            if highs:
                _old_tr = float(meta.get("trough_price_bar", 0) or 0)
                _new_tr = max(highs)
                if _new_tr > _old_tr:
                    meta["trough_price_bar"] = round(_new_tr, 4)
                    changed = True
        return changed
    except Exception:
        return False


def _sl_fallback_exit_reason(pnl_pct: float, entry_time_str: str, horizon: str,
                             *, attribution=None) -> str:
    """止损兜底平仓的 exit_reason 归因 (2026-08-28 全链路复查).

    SL 兜底跑在 _check_playbook_exit_rules 规则2 之前, 跳空打穿 SL 的隔夜仓因此全部
    被记成 SL_INITIAL, OVERNIGHT_GAP_STOP 桶全史 0 笔 → 持夜风险被归因给"止损纪律",
    并沿 pattern-mining 变成标的档案里的 "LONG+SL_INITIAL 亏钱模式" 教训。
    这里用与规则2 相同的尺子重贴标签: 隔夜仓 且 亏损幅度已达该 horizon 的
    overnight_gap_stop_pct → OVERNIGHT_GAP_STOP; 其余 (含任何异常) 保持 SL_INITIAL。

    ⚠️ 2026-09-24 勘误: 本判据**没有 gap 校验** (只是"持仓过夜 + 亏损≥3%"), 所以该桶混着
    真开盘跳空与纯盘中触发两类 (实测 9/23 桶内 5 笔: GAP/UBER 在开盘 09:30 出场, CRM 09:49 /
    RIVN 10:23 是盘中触发)。归因只到"隔夜仓尾部"这一层, 不得当成 gap 事件读, metadata 里
    也没有 gap% 字段可查。

    只影响记账归因, 不影响平仓动作; 两值同在 intraday_reentry._HARD_STOP_REASONS,
    再入场门行为中性。
    """
    try:
        # 与 pipeline.py 原懒加载一致，避免 facade 与新原语模块循环 import。
        from app.playbook.pipeline import _is_overnight_position, _load_horizon_config
        if attribution is None:
            _gap_stop_pct = float(_load_horizon_config(horizon).get("overnight_gap_stop_pct", 3.0))
            overnight = _is_overnight_position(entry_time_str)
        else:
            _gap_stop_pct = float(attribution["gap_stop_pct"])
            overnight = attribution["overnight"]
        if float(pnl_pct) <= -_gap_stop_pct and overnight:
            return "OVERNIGHT_GAP_STOP"
    except Exception as e:
        logger.warning(f"[playbook sim] 跳空归因判定失败 (按 SL_INITIAL 记账): {e}", exc_info=True)
    return "SL_INITIAL"
