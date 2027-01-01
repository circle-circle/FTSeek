"""
FTSeek-US 核心调度器 - 触发器

包含:
- 市场时段判断 (交易中/盘前/盘后夜盘/周末休市)
- 信号冷却管理
- 每日复盘触发
- 每周复盘触发
- 每月复盘触发
"""
import logging
import os
import time
import threading
import json
import fcntl
from datetime import datetime, date, timedelta
from pathlib import Path
from app.utils.timezone import now_et
from typing import TYPE_CHECKING, Callable
from enum import Enum
from app.core.paths import get_decisions_db, get_project_root
from app.review.net_basis import resolve_net_pnl

import pytz

if TYPE_CHECKING:
    from .scheduler_core import TradingScheduler

logger = logging.getLogger(__name__)

# 美东时区
ET = pytz.timezone("America/New_York")

# 周报跨重启幂等：scheduler._last_weekly_review 仅进程内有效，60s Hub dedup 也覆盖不了重启。
_WEEKLY_REVIEW_PUSH_STATE = get_project_root() / "data" / "weekly_review_push_state.json"
_MONTHLY_REVIEW_PUSH_STATE = get_project_root() / "data" / "monthly_review_push_state.json"
_LEGACY_MONTHLY_REVIEW_SENTINEL = get_project_root() / "data" / ".last_monthly_review"
_DAILY_REVIEW_PUSH_STATE = get_project_root() / "data" / "daily_review_push_state.json"


def _daily_review_receipt(report_date: str) -> dict:
    try:
        state = json.loads(_DAILY_REVIEW_PUSH_STATE.read_text(encoding="utf-8"))
        return state if state.get("report_date") == report_date else {}
    except (OSError, ValueError, TypeError):
        return {}


def _daily_review_already_sent(report_date: str, content_sha256: str = None) -> bool:
    """按日期+内容版本判断送达；旧日期回执仅在首次迁移时作兼容基线。"""
    state = _daily_review_receipt(report_date)
    if not state.get("pushed_at"):
        return False
    if content_sha256 is None:
        return True
    previous = state.get("content_sha256")
    return not previous or previous == content_sha256


def _daily_review_mark_sent(report_date: str, content_sha256: str = None,
                            snapshot_seq: int = 0) -> None:
    from app.utils.atomic_write import atomic_write_json

    previous = _daily_review_receipt(report_date)
    previous_sha256 = previous.get("content_sha256")
    is_correction = bool(
        content_sha256 and previous_sha256 and previous_sha256 != content_sha256)
    atomic_write_json(_DAILY_REVIEW_PUSH_STATE, {
        "report_date": report_date,
        "pushed_at": datetime.now(ET).isoformat(timespec="seconds"),
        "category": "REVIEW_DAILY",
        "content_sha256": content_sha256 or previous_sha256,
        "snapshot_seq": int(snapshot_seq or previous.get("snapshot_seq") or time.time_ns()),
        "supersedes_sha256": (
            previous_sha256
            if content_sha256 and previous_sha256 and previous_sha256 != content_sha256
            else None
        ),
        "correction_count": int(previous.get("correction_count") or 0)
        + (1 if is_correction else 0),
        "legacy_receipt_adopted": bool(previous and not previous_sha256 and content_sha256),
    })


def _weekly_review_receipt(week_end: str) -> dict:
    try:
        state = json.loads(_WEEKLY_REVIEW_PUSH_STATE.read_text(encoding="utf-8"))
        return state if state.get("week_end") == week_end else {}
    except (OSError, ValueError, TypeError):
        return {}


def _weekly_review_already_sent(week_end: str, content_sha256: str = None) -> bool:
    try:
        state = _weekly_review_receipt(week_end)
        if not state.get("pushed_at"):
            return False
        if content_sha256 is None:
            return True
        previous = state.get("content_sha256")
        return not previous or previous == content_sha256
    except (OSError, ValueError, TypeError):
        return False  # 状态缺失/损坏宁可重推一次，不丢周报


def _weekly_review_mark_sent(week_end: str, content_sha256: str = None) -> None:
    try:
        previous = _weekly_review_receipt(week_end)
        previous_sha256 = previous.get("content_sha256")
        is_correction = bool(
            content_sha256 and previous_sha256 and previous_sha256 != content_sha256)
        path = Path(_WEEKLY_REVIEW_PUSH_STATE)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "week_end": week_end,
            "pushed_at": datetime.now(ET).isoformat(timespec="seconds"),
            "content_sha256": content_sha256 or previous_sha256,
            "supersedes_sha256": (
                previous_sha256
                if content_sha256 and previous_sha256 and previous_sha256 != content_sha256
                else None
            ),
            "correction_count": int(previous.get("correction_count") or 0)
            + (1 if is_correction else 0),
            "legacy_receipt_adopted": bool(previous and not previous_sha256 and content_sha256),
        }, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        logger.warning("[周报] 跨重启幂等状态写入失败（下轮可能重推）", exc_info=True)


# 报告订正版限流 (RFC-235 周报 / RFC-236 推广到日报·月报): 根因修复是正文只放
#   已冻结的真值, 这里是第二道闸 —— 同一报告期最多 3 次订正且两次间隔 ≥30 分钟;
#   超限只告警不推送, 防「每 tick 一条订正版」刷屏。首次投递不受限。
_REVIEW_MAX_CORRECTIONS = 3
_REVIEW_CORRECTION_COOLDOWN = timedelta(minutes=30)
# 兼容既有引用/测试 (RFC-235 周报命名)
_WEEKLY_REVIEW_MAX_CORRECTIONS = _REVIEW_MAX_CORRECTIONS
_WEEKLY_REVIEW_CORRECTION_COOLDOWN = _REVIEW_CORRECTION_COOLDOWN


def _review_correction_block_reason(receipt: dict, now: datetime = None,
                                    max_corrections: int = None,
                                    cooldown: timedelta = None):
    """订正版限流判定: None=允许, "cap"=次数用尽(本期不再推), "cooldown"=冷却中(稍后重试)."""
    if max_corrections is None:
        max_corrections = _REVIEW_MAX_CORRECTIONS
    if cooldown is None:
        cooldown = _REVIEW_CORRECTION_COOLDOWN
    if int(receipt.get("correction_count") or 0) >= max_corrections:
        return "cap"
    pushed_at = receipt.get("pushed_at")
    if not pushed_at:
        return None
    try:
        last = datetime.fromisoformat(str(pushed_at))
    except (TypeError, ValueError):
        return None
    if last.tzinfo is None:
        try:
            last = ET.localize(last)
        except Exception:
            return None
    if (now or datetime.now(ET)) - last < cooldown:
        return "cooldown"
    return None


def _weekly_review_correction_block_reason(receipt: dict, now: datetime = None):
    """周报订正版限流 (RFC-235); 常量保留独立名以兼容既有调用/测试。"""
    return _review_correction_block_reason(
        receipt, now=now,
        max_corrections=_WEEKLY_REVIEW_MAX_CORRECTIONS,
        cooldown=_WEEKLY_REVIEW_CORRECTION_COOLDOWN)


# Task #30 系统性问题周度归纳 kill switch (2026-09-03, DEB-20260903-trade-attribution-
# zombie-watch 方案A, 用户裁"按建议执行"): analyze_weekly 唯一数据源 trade_attribution 表
# 止于 2026-07-14 (ADR-015 策略隔离), 周五触发只会对着空表静默无操作. 恢复条件: playbook 链
# 重接归因写入后置 True (与 review_loop 退役⑦ 恢复条件一致).
_TASK30_SYSTEMIC_ANALYZER_ENABLED = False

# Task #16 周频参数优化已退役 (2026-10-03, DEB-20261003 方案A, 用户裁「A」):
# weekly_optimizer.py + live_backtest_comparison.py 整体删除 (原 kill switch
# _TASK16_WEEKLY_OPTIMIZER_ENABLED 随之删除 — 模块已不存在, 留 flag = 装饰性配置)。
# 退役理由/证据/职责归宿见 check_weekly_review 内 Task #16 注释块与
# docs/debates/DEB-20261003-weekly-optimizer-p26-rebuild.md。
# 复活禁止: tests/test_weekly_optimizer_contracts.py 墓碑测试钉住
# (模块不得复活 + scheduler 不得再引用 + LIVE_CURRENT_PARAMS 虚构基线不得再生)。



def _get_contract_multiplier(symbol: str) -> int:
    """获取合约乘数: 美股期权=100, 股票=1"""
    parts = symbol.split(".")
    if len(parts) >= 2:
        ticker_part = parts[-1]
        if len(ticker_part) >= 15:
            return 100 if ("P" in ticker_part[6:10] or "C" in ticker_part[6:10]) else 1
    return 1


class MarketPhase(Enum):
    """市场运行阶段"""
    TRADING = "trading"           # 交易中 (09:30-16:00 ET, 工作日)
    PRE_MARKET = "pre_market"     # 盘前 (04:00-09:30 ET, 工作日)
    AFTER_HOURS = "after_hours"   # 盘后夜盘 (16:00-20:00 ET, 工作日)
    OVERNIGHT = "overnight"       # 深夜休市 (20:00-04:00 ET, 工作日)
    WEEKEND = "weekend"           # 周末/假日 (全天)


def get_market_phase() -> MarketPhase:
    """
    获取当前市场运行阶段

    时段划分 (美东时间):
    - 周末/假日 → WEEKEND (完全休眠，不请求任何 API)
    - 工作日 04:00-09:30 → PRE_MARKET (关注新闻，不轮询行情)
    - 工作日 09:30-16:00 → TRADING (完整轮询 + 策略执行)
    - 工作日 16:00-20:00 → AFTER_HOURS (关注新闻 + LLM 推荐)
    - 工作日 20:00-04:00 → OVERNIGHT (深度休眠，仅最低频率新闻)

    P0-D1 (2026-05-14): 接入 holiday_calendar — 节假日 (含半日市) 当作 WEEKEND
    """
    now_et = datetime.now(ET)
    weekday = now_et.weekday()  # 0=周一, 6=周日

    # 周末
    if weekday >= 5:
        return MarketPhase.WEEKEND

    # P0-D1: 节假日 (Memorial Day / July 4 / Thanksgiving / Christmas / etc.)
    try:
        from app.utils.holiday_calendar import get_holiday_calendar
        if get_holiday_calendar().is_us_holiday(now_et.date()):
            return MarketPhase.WEEKEND
    except Exception as _silent_e:
        logger.debug(f"[silent_except:scheduler_triggers.py] {_silent_e}")

    hour = now_et.hour
    minute = now_et.minute
    _mins = hour * 60 + minute

    # ── R-8b (2026-08-23 DEB-20260823): 半日市动态收盘 ──
    # 原实现硬编码 `hour < 16`, 不处理提前收盘日。holiday_calendar 已有
    # US_EARLY_CLOSE_DATES (含 2026-11-27 感恩节次日 13:00 收) + get_us_close_minutes_et,
    # 但本函数 —— 主调度的市场时段 SSOT (消费方: signal_pipeline:161 / llm_pipeline:172 /
    # scheduler_core._is_market_open / position_monitor / market_data_stage / signal_stage)
    # —— 从未使用它。后果: 半日市当天 ET 13:00-16:00 被判 TRADING, 3 小时向已闭市市场
    # 生成信号并提交单 (playbook 入场触发窗截止 14:00, 故 13:00-14:00 真会下单)。
    # 取值失败兜底 960 (16:00), 与 get_us_close_minutes_et docstring 约定一致。
    _close_mins = 16 * 60
    try:
        from app.utils.holiday_calendar import get_us_close_minutes_et
        _close_mins = int(get_us_close_minutes_et(now_et.date()))
    except Exception as _ec_err:
        logger.debug(f"[market_phase] 收盘时刻取值失败, 兜底 16:00: {_ec_err}")

    # 盘中: 09:30 - 当日收盘 (常规 16:00 / 半日市 13:00)
    if 570 <= _mins < _close_mins:
        return MarketPhase.TRADING

    # 盘前: 04:00 - 09:30
    if 240 <= _mins < 570:
        return MarketPhase.PRE_MARKET

    # 盘后夜盘: 当日收盘 - 20:00 (半日市从 13:00 起即为盘后)
    if _close_mins <= _mins < 20 * 60:
        return MarketPhase.AFTER_HOURS

    # 深夜休市: 20:00 - 04:00
    return MarketPhase.OVERNIGHT


def is_market_open() -> bool:
    """
    判断美东交易时间（09:30 - 16:00 周一到周五）

    Returns:
        bool: 是否在交易时间内
    """
    return get_market_phase() == MarketPhase.TRADING


def sleep_if_market_closed(
    interval_seconds: int,
    running_check: "Callable[[], bool] | None" = None,
) -> bool:
    """
    统一假日/休市守卫 — 所有后台循环的单一入口 (2026-06-19)

    根因: 之前每个循环单独检查 get_market_phase()，新增循环容易遗漏，
    导致假日/周末空跑 (Juneteenth 当天 ORB 1221 ticks, News 1864 次, VIX 761 次)。

    修复: 提供统一守卫函数，任何循环只需一行:
        if sleep_if_market_closed(60, lambda: self.running): continue

    这是唯一被允许的循环休眠方式。直接用 time.sleep() 或 for+sleep 是反模式。

    Args:
        interval_seconds: 休眠时长 (秒)
        running_check: 检查循环是否仍在运行的 callable (默认始终 True)

    Returns:
        True = 市场关闭，已休眠，调用方应 continue
        False = 市场开放，调用方应继续执行
    """
    phase = get_market_phase()
    if phase != MarketPhase.WEEKEND:
        return False

    # 市场关闭 — 休眠 interval_seconds (可中断)
    _check = running_check or (lambda: True)
    for _ in range(int(interval_seconds)):
        if not _check():
            break
        time.sleep(1)
    return True


def interruptible_sleep(
    seconds: int,
    running_check: "Callable[[], bool] | None" = None,
) -> bool:
    """
    统一的可中断休眠 — 所有后台循环的 sleep 原语 (2026-06-19)

    这是唯一被允许的循环休眠方式。替代:
      ❌ for _ in range(N): time.sleep(1)
      ❌ time.sleep(N)
      ✅ interruptible_sleep(N, lambda: self.running)

    自动包含假日/周末守卫: 市场关闭时不消耗 CPU，直接跳过。

    Args:
        seconds: 休眠时长 (秒)
        running_check: 检查循环是否仍在运行的 callable (默认始终 True)

    Returns:
        True = 被中断 (running_check 返回 False)，调用方应 return/break
        False = 正常休眠完成，调用方应继续下一轮
    """
    _check = running_check or (lambda: True)

    # 假日/周末: 直接跳过，不消耗任何资源
    if get_market_phase() == MarketPhase.WEEKEND:
        return False

    # 正常休眠: 可中断
    for _ in range(int(seconds)):
        if not _check():
            return True  # 被中断
        time.sleep(1)
    return False


class MarketClosedError(Exception):
    """当市场关闭时抛出，用于提前退出循环体"""
    pass


def assert_market_open():
    """
    断言市场当前开放。如果关闭则抛出 MarketClosedError。

    用于循环体开头的守卫:
        while self.running:
            try:
                assert_market_open()
                # ... 交易逻辑 ...
            except MarketClosedError:
                interruptible_sleep(300, lambda: self.running)
    """
    if get_market_phase() == MarketPhase.WEEKEND:
        raise MarketClosedError("Market is closed (weekend/holiday)")


def is_in_cooldown(scheduler: 'TradingScheduler', symbol: str) -> bool:
    """
    检查信号冷却

    P1 修复 (2026-05-04): 使用 scheduler._open_position_lock 保护，
    防止 signal_pipeline 和 force_scan 线程并发读写 _signal_cooldown 导致竞态。
    H4 (2026-06-03): 顺带清理过期条目, 防止内存泄漏
    """
    with scheduler._open_position_lock:
        # H4: 清理过期条目 (每 10 次调用清理一次, 降低开销)
        _cd = scheduler._signal_cooldown
        if len(_cd) > 50 and hash(symbol) % 10 == 0:
            _cutoff = now_et() - __import__('datetime').timedelta(minutes=scheduler.SIGNAL_COOLDOWN_MINUTES * 2)
            _expired = [s for s, t in _cd.items() if t < _cutoff]
            for s in _expired:
                del _cd[s]

        if symbol not in _cd:
            return False
        elapsed = (now_et() - _cd[symbol]).total_seconds() / 60
        return elapsed < scheduler.SIGNAL_COOLDOWN_MINUTES


def set_cooldown(scheduler: 'TradingScheduler', symbol: str):
    """
    设置信号冷却

    P1 修复 (2026-05-04): 使用 scheduler._open_position_lock 保护写入。
    """
    with scheduler._open_position_lock:
        scheduler._signal_cooldown[symbol] = now_et()


def _check_recommendation_accuracy(scheduler):
    """
    16:30+ ET 生成并推送推荐准确率报告 (Task #40, 2026-05-28)

    判定条件:
    - hour >= 16 且 minute >= 30  (避免与 16:00 复盘抢跡)
    - 当日未执行过 (日期级幂等性)
    - recommendations.accuracy_tracking.enabled = true

    该函数不报错, 任何异常需被调用方 try-except 包裹。
    """
    try:
        now_et = datetime.now(ET)
        # 16:30+ ET 门控
        if not (now_et.hour > 16 or (now_et.hour == 16 and now_et.minute >= 30)):
            return
        # 幂等性: 当日仅运行一次
        if getattr(scheduler, "_recommendation_accuracy_date", None) == now_et.date():
            return

        from app.core.config_container import get_config
        cfg = get_config()
        if not cfg.get_dotted("recommendations.accuracy_tracking.enabled", False):
            return

        from app.recommendations.accuracy_tracker import AccuracyTracker
        from app.recommendations.push_trigger import PremarketPushTrigger

        tracker = AccuracyTracker()
        report = tracker.verify_yesterday()

        # 注入滚动准确率到报告
        rolling = tracker.get_rolling_accuracy()
        if rolling:
            report["rolling_accuracy"] = rolling

        if report and report.get("total", 0) > 0:
            trigger = PremarketPushTrigger()
            trigger.send_accuracy_report(report)
            logger.info(
                f"[Recommendations] 准确率报告已推送: "
                f"{report.get('accuracy_pct', 0):.1f}% (n={report.get('total', 0)})"
            )
        else:
            logger.info("[Recommendations] 准确率报告: 当日无可评估推荐")

        # 设置幂等标记 (无论是否有数据, 当日不重复运行)
        scheduler._recommendation_accuracy_date = now_et.date()
    except ImportError as ie:
        logger.debug(f"[Recommendations] 准确率模块未就绪 (跳过): {ie}")
    except Exception as e:
        logger.warning(f"[Recommendations] 准确率评估异常: {e}", exc_info=True)


def _trigger_eod_agent_review(scheduler, review: dict):
    """已退役的 EOD 异步队列入口（DEB-20261212-simplification §7.4）。

    requests 每日增长而 responses 自 2026-06-13 停更，且 search_lessons 返回值
    从未消费。保留 agent_bridge 其他活路径、queue DB 与历史证据，不再收集
    全量数据、写 generate_eod_review 或启动 600s 死响应线程。
    """
    return None


def check_daily_review(scheduler: 'TradingScheduler'):
    """
    每日 16:00+ ET 触发复盘推送 (放宽窗口，避免 10 分钟扫描间隔错过 16:05)
    
    2026-04-24 修复: 原逻辑要求 exactly minute=5，但扫描间隔 10 分钟，
    如果扫描在 16:00 运行，下次是 16:10，16:05 被永久错过。
    改为: hour >= 16 且日期未执行过 → 触发。
    
    2026-05-02 升级: 集成 review_loop 改进闭环 (IssueDetector + ActionExecutor)
    
    Args:
        scheduler: TradingScheduler 实例
    """
    now_et = datetime.now(ET)
    # 放宽条件: 16:00 之后任何时间都可以触发 (只要当天未执行过)
    if now_et.hour >= 16:
        # Task #40 (2026-05-28): 16:30+ ET 推荐准确率报告触发
        # 独立于日复盘的幂等门（拥有自己的 _recommendation_accuracy_date 标记）
        # 这样无论日复盘是否已运行, 16:30 准确率报告都能独立触发
        try:
            _check_recommendation_accuracy(scheduler)
        except Exception as _rae:
            logger.debug(f"[Recommendations] 准确率触发异常（不影响主流程）: {_rae}")

        # 生成与投递分离：`.last_daily_review` 只是生成哨兵；独立内容版本回执
        # 只在同步通道确认成功后写入。发送重试读取已保存 JSON，不重跑模型/教训副作用。
        from pathlib import Path as _RP
        from app.push.reporting import report_content_sha256
        _review_marker = _RP("data/.last_daily_review")
        _report_date = now_et.date().isoformat()
        snapshot_seq = time.time_ns()
        try:
            from app.review.daily_review import DailyReviewGenerator
            generator = DailyReviewGenerator()
            try:
                review = generator.get_report(_report_date)
            except (OSError, ValueError) as load_err:
                logger.warning(f"[日报] 已存报告读取失败，将重新生成: {load_err}")
                review = None
            generated_now = review is None
            if generated_now:
                review = generator.generate(_report_date)
                # 只有生成并保存成功后才写生成哨兵；失败时下轮仍可重试。
                try:
                    _review_marker.write_text(_report_date)
                except OSError:
                    logger.warning("[日报] 生成哨兵写入失败", exc_info=True)
            review_text = _format_daily_review(report=review)
            content_sha256 = report_content_sha256(review_text)
            if (getattr(scheduler, '_last_review_date', None) == now_et.date()
                    and getattr(scheduler, '_last_review_content_sha256', None) == content_sha256):
                return
            lock_path = _DAILY_REVIEW_PUSH_STATE.with_suffix(".lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a+", encoding="utf-8") as lock_file:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    # 锁内再查：并发生成只允许较新的快照进入投递。
                    if (getattr(scheduler, '_last_review_date', None) == now_et.date()
                            and getattr(scheduler, '_last_review_content_sha256', None) == content_sha256):
                        return
                    previous_receipt = _daily_review_receipt(_report_date)
                    previous_sha256 = previous_receipt.get("content_sha256")
                    previous_seq = int(previous_receipt.get("snapshot_seq") or 0)
                    memory_sha256 = getattr(scheduler, '_last_review_content_sha256', None)
                    memory_seq = int(getattr(scheduler, '_last_review_snapshot_seq', 0) or 0)
                    if (getattr(scheduler, '_last_review_date', None) == now_et.date()
                            and memory_sha256 and memory_sha256 != content_sha256
                            and (not previous_sha256 or memory_seq >= previous_seq)):
                        # 回执写盘失败时，进程内最后成功版本仍是订正关系的真源。
                        # 仅限同一交易日 — 否则跨日会把昨日哈希误标成「同日订正」。
                        previous_sha256 = memory_sha256
                        previous_seq = max(previous_seq, memory_seq)
                    if previous_seq and snapshot_seq < previous_seq:
                        logger.warning("[日报] 丢弃过旧快照，禁止覆盖新版本: %s < %s",
                                       snapshot_seq, previous_seq)
                        return
                    if previous_seq and snapshot_seq == previous_seq and previous_sha256 != content_sha256:
                        logger.error("[日报] 同序快照内容冲突，停止自动投递: %s", content_sha256[:12])
                        return
                    _done = _daily_review_already_sent(_report_date, content_sha256)
                    if not _done and previous_sha256 and previous_sha256 != content_sha256:
                        _block = _review_correction_block_reason(previous_receipt)
                        if _block == "cap":
                            scheduler._last_review_date = now_et.date()
                            scheduler._last_review_content_sha256 = content_sha256
                            logger.warning(
                                "[日报] 订正版已达上限 %d 次/日，内容再变不再推送：%s / %s (已推 %s)",
                                _REVIEW_MAX_CORRECTIONS, _report_date,
                                content_sha256[:12], previous_sha256[:12])
                            return
                        if _block == "cooldown":
                            logger.info(
                                "[日报] 订正版冷却中(间隔≥%d分钟)，暂缓推送：%s / %s",
                                int(_REVIEW_CORRECTION_COOLDOWN.total_seconds() // 60),
                                _report_date, content_sha256[:12])
                            return
                    if not _done:
                        pushed = _push_review_text(
                            scheduler, review_text, "日报",
                            content_sha256=content_sha256,
                            supersedes_sha256=(
                                previous_sha256 if previous_sha256 != content_sha256 else None),
                        )
                    else:
                        pushed = True
                    if pushed:
                        scheduler._last_review_date = now_et.date()
                        scheduler._last_review_content_sha256 = content_sha256
                        scheduler._last_review_snapshot_seq = snapshot_seq
                        if previous_sha256 != content_sha256 or not previous_receipt.get("pushed_at"):
                            try:
                                _daily_review_mark_sent(
                                    _report_date, content_sha256, snapshot_seq=snapshot_seq)
                            except OSError:
                                logger.warning("[日报] 送达回执写入失败；进程内版本守卫继续防重", exc_info=True)
                        logger.info(f"[日报] 复盘已确认投递：{_report_date} / {content_sha256[:12]}")
                    else:
                        logger.warning(f"[日报] 投递未确认，保留待重试状态：{_report_date}")
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            # 已存报告的补发只负责投递；后置分析/教训写入仅随新生成执行一次。
            if not generated_now:
                return
            if generated_now:
                # P3 (2026-05-03): Review Orchestrator — 辩论增强复盘 + LLM Issue 注入
                # 2026-05-05 升级: 移到 run_review_loop 之前, 将 LLM 辩论提取的 Issue 注入 review dict
                # 使 IssueDetector 能检测 LLM 提取的 Issue, ActionExecutor 能自动修复
                try:
                    from app.review.review_orchestrator import get_review_orchestrator
                    orchestrator = get_review_orchestrator(
                        notifier=scheduler.notifier,
                        agent_bridge=scheduler.agent_bridge,
                    )
                    # P0 (2026-10-18 推送治理): 日报已由 _push_review_text 发出,
                    #   Orchestrator 只做增强分析, 不再独立推一份「盘后复盘报告」。
                    orch_result = orchestrator.run_daily(
                        now_et.date().isoformat(), push_report=False)
                    
                    # 注入 LLM 辩论提取的 Issue 到 review dict
                    llm_issues = orch_result.get("llm_issues", [])
                    if llm_issues:
                        review["llm_issues"] = llm_issues
                        logger.info(f"[Orchestrator] 注入 {len(llm_issues)} 个 LLM Issue 到 review")
                    
                    logger.info(
                        f"[Orchestrator] 日复盘增强完成: "
                        f"mode={orch_result.get('analysis_mode')} | "
                        f"lessons={orch_result.get('lessons_extracted', 0)} | "
                        f"llm_issues={len(llm_issues)}"
                    )
                except Exception as oe:
                    logger.debug(f"[Orchestrator] 日复盘增强失败 (不影响主流程): {oe}")
                # ── LLM Issue 注入结束 ──
                # ── 2026-05-02: 新增改进闭环 ──
                try:
                    from app.core.review_loop import run_review_loop
                    loop_context = {}
                    # 从 config 获取当前参数作为修复基准
                    try:
                        # Task #46 (2026-05-28): 从 SSOT 路径读取, 避免硬编码
                        from app.core.config_container import get_config
                        from app.core.config_keys import ConfigKeys
                        cfg = get_config()
                        if cfg is not None:
                            loop_context["MIN_CONFIDENCE"] = float(
                                cfg.get_dotted(ConfigKeys.MIN_CONFIDENCE.value, 0.70)
                            )
                            loop_context["SIGNAL_MIN_SCORE"] = int(
                                cfg.get_dotted(ConfigKeys.MIN_EFFECTIVE_STRENGTH.value, 50)
                            )
                            loop_context["MAX_POSITION_PER_SYMBOL"] = float(
                                # [DEB-fullchain #19] 回退值与 yaml SSOT 0.08 同步 (原 0.25)
                                cfg.get_dotted("risk.position.max_per_symbol", 0.08)
                            )
                        else:
                            loop_context["MIN_CONFIDENCE"] = 0.70
                            loop_context["SIGNAL_MIN_SCORE"] = 50
                            loop_context["MAX_POSITION_PER_SYMBOL"] = 0.08
                    except Exception as e:
                        logger.debug(f"[ReviewLoop] 配置加载失败，使用默认值: {e}")
                        pass
                    
                    loop_result = run_review_loop(review, notifier=scheduler.notifier, context=loop_context)
                    logger.info(f"[ReviewLoop] 改进闭环完成: {loop_result['issues_detected']} 问题, {loop_result['actions_taken']} 修复")
                    
                    # P0 修复 (2026-05-09): 仅在日复盘时发送次日提示，避免周报/盘中复盘重复
                    # 2026-10-18 推送治理: 内容指纹未变不推 — 77 条活跃教训本身每天重复,
                    #   只有 top_risk/避免时段/谨慎标的真正变化时才值得一条推送。
                    exp = loop_result.get("experience_result", {})
                    if scheduler.notifier and exp.get("lesson_count", 0) > 0:
                        hints = exp.get("next_day_hints", {})
                        if _has_actionable_review_hint(hints):
                            _fp = _daily_hint_fingerprint(hints)
                            if _review_hint_push_needed(_fp):
                                hint_msg = f"📋 次日交易提示 ({exp['lesson_count']} 条活跃教训)\n"
                                if hints.get("top_risk"):
                                    hint_msg += f"\n⚠️ {hints['top_risk']}"
                                if hints.get("avoid_sessions"):
                                    hint_msg += f"\n🚫 避免时段: {', '.join(hints['avoid_sessions'])}"
                                if hints.get("caution_symbols"):
                                    hint_msg += f"\n🔍 谨慎标的: {', '.join(hints['caution_symbols'][:5])}"
                                scheduler.notifier.send_text(hint_msg)
                                _mark_review_hint_pushed(_fp)
                            else:
                                logger.info("[ReviewLoop] 次日提示内容未变化, 跳过重复推送")
                except Exception as loop_err:
                    logger.debug(f"[ReviewLoop] 改进闭环失败 (不影响主流程): {loop_err}")
                # ── 改进闭环结束 ──
                

                
                # P0-fix 2026-05-02: 教训验证 — 检查活跃教训的有效性并自动调整置信度
                try:
                    from app.review.lesson_injector import LessonInjector
                    li = getattr(scheduler, 'lesson_injector', None)
                    if li is None:
                        li = LessonInjector()
                    # 获取今日交易记录用于验证
                    today_trades = review.get('summary', {}).get('trades', [])
                    validation_result = li.validate_lessons(today_trades)
                    logger.info(
                        f"[教训验证] 验证完成: "
                        f"有效={validation_result.get('validated', 0)}, "
                        f"无效={validation_result.get('invalidated', 0)}, "
                        f"更新={validation_result.get('updated', 0)}"
                    )
                    if scheduler.notifier and validation_result.get('updated', 0) > 0:
                        scheduler.notifier.send_text(
                            f"📋 [教训验证] 今日更新 {validation_result['updated']} 条教训: "
                            f"✅ 验证 {validation_result.get('validated', 0)} 条, "
                            f"❌ 失效 {validation_result.get('invalidated', 0)} 条"
                        )
                except Exception as ve:
                    logger.debug(f"[教训验证] 失败 (不影响主流程): {ve}")
                
                # ── LLM 逐笔归因 — 已下线 (2026-11-01, 死门拆除) ──
                # 死因: `hasattr(recorder, 'get_trades_by_date')` — TradeRecorder 只有
                #   `get_records_by_date` (8 个公开方法实测), 该方法**从不存在** ⇒ hasattr 恒 False
                #   ⇒ today_trades 恒 [] ⇒ 循环体一次没跑过, 且整块包在 except→logger.debug 里
                #   (LOG_LEVEL=INFO 不可见) = 典型的"零调用 + 零告警"。
                # 取证: trade_attribution 223 行, llm_model / key_decision_factor /
                #   root_cause_category 填充均为 **0**; 表内行全部来自 order_executor 的下单期
                #   阶段性归因 (INSERT OR REPLACE, app/pipeline/order_executor.py:2970),
                #   与本块无关。本块从未写入过一行。
                # 连带 (只登记, 本批不动): weekly_proposer._get_systemic_issues 读
                #   `is_systemic_issue=1` + key_decision_factor ⇒ 该表无一行带 LLM 标签 ⇒ 恒 []。
                # 另: app/llm/attribution_engine 本身仍有活调用方 (weekly_proposer), 故只删本块。
                # 恢复本块前必须先做三件事, 否则等于白烧 LLM 费用:
                #   ①改用真实方法名 recorder.get_records_by_date ②按"每笔已平仓一次 LLM 调用"
                #   预注册费用预算 ③打开后首日核对 trade_attribution.llm_model 有非空行。
                # ── LLM 逐笔归因结束 ──

                # ── Task #12 (2026-05-27): 信号质量追踪与反馈闭环 ──
                # 生成 confidence -> 胜率映射、策略表现、因子贡献度、阈值调整建议
                # 仅输出建议, 不自动修改配置
                try:
                    from app.analysis.signal_quality_tracker import run_signal_quality_daily
                    sq_summary = run_signal_quality_daily(as_of=now_et.date())
                    if sq_summary:
                        recs = sq_summary.get("threshold_recommendations", {})
                        actions = recs.get("strategy_actions", []) or []
                        logger.info(
                            "[SignalQuality] 每日反馈完成 | trades=%d | 推荐 min_conf=%s | 高危策略=%d",
                            sq_summary.get("total_closed_trades", 0),
                            recs.get("suggested_min_signal_confidence"),
                            len(actions),
                        )
                        # 高危策略告警推送 (近 10 笔胜率 < 20%)
                        if scheduler.notifier and actions:
                            lines = ["⚠️ [信号质量] 高危策略告警"]
                            for a in actions:
                                lines.append(
                                    f"  - {a['category']}: 近{a['recent_trades']}笔胜率 "
                                    f"{a['recent_win_rate']:.1%} → {a['recommendation']}"
                                )
                            if recs.get("anomalies"):
                                lines.append("异常: " + "; ".join(recs["anomalies"]))
                            try:
                                scheduler.notifier.send_text("\n".join(lines))
                            except Exception as _silent_e:
                                logger.debug(f"[silent_except:scheduler_triggers.py] {_silent_e}")
                except Exception as sqe:
                    logger.debug(f"[SignalQuality] 每日反馈失败 (不影响主流程): {sqe}")
                # ── 信号质量追踪结束 ──

                # ── Playbook 指令命中率追踪 ──
                # 对标当日 Playbook 指令 vs 实际交易, 输出 hit_rate / traded_rate / unplanned_count
                try:
                    from app.analysis.plan_effectiveness import PlanEffectivenessTracker
                    tracker = PlanEffectivenessTracker()
                    plan_report = tracker.evaluate_daily_plan(now_et.date().isoformat())
                    if plan_report and plan_report.get("plan_available"):
                        hit_rate = plan_report.get("hit_rate", 0) or 0
                        traded_rate = plan_report.get("traded_rate", 0) or 0
                        # 2026-10-18 推送治理: 不再单独推送 — 同一指标已包含在
                        #   05:00 CST Hermes「计划 vs 执行」综合复盘; 日推纯重复。
                        logger.info(
                            f"[计划效果] Playbook 指令效果: 命中率 {hit_rate:.0%}, "
                            f"执行率 {traded_rate:.0%} (只落日志, 不单独推送)")
                except Exception as pe:
                    logger.debug(f"[计划效果] 评估失败: {pe}")
                # ── 盘前计划命中率追踪结束 ──

                # ── Factor Pipeline 收盘反馈闭环 — 已下线 (2026-08-28 过期链路清理) ──
                # 原每日调用 app.plan/plan_feedback.py:run_feedback, 三条输入全部已死:
                #   ① data/factor_screen_latest.json 文件不存在 (f4abf2c0 已定性为死文件,
                #      _load_factor_screen 缺失→降级, factor_ic 恒 {});
                #   ② data/daily_battle_plan_us.json 冻结在 date=2026-07-31 (ADR-012 旧作战
                #      计划轨道下线) → _load_plan 日期不匹配恒 None, plan_effectiveness 恒 {'count': 0};
                #   ③ match_plan_trades 一旦可达必崩: SQL 引用不存在的列 close_time/strategy,
                #      且 DB_PATH 误指 ftseek_us_live.db (该库现为 LIVE 臂账本),
                #      trade_mode!='simulate' 又排除 718/726 行 (当前轨道全部 simulate)。
                # 产物实锤: feedback_2026-08-06…27 恒 186 字节全空 → 推送分支 (count>0) 从未触发,
                # 失败仅 logger.debug (LOG_LEVEL=INFO 不可见) — 典型"降级不报警"。
                # 指令命中率反馈由上方 PlanEffectivenessTracker (playbook_instructions 轨道) 承担。
                # 恢复: git revert 本块 + 先修 plan_feedback 三条输入。

                # Phase 5: 通过 Agent 桥接触发盘后全链路归因
                if hasattr(scheduler, 'agent_bridge') and scheduler.agent_bridge:
                    try:
                        _trigger_eod_agent_review(scheduler, review)
                    except Exception as ae:
                        logger.debug(f"[Agent] 触发盘后归因失败 (不影响主流程): {ae}")
                
                # Phase 6: REMOVED (2026-06-19) — ShadowTracker 变体测试不再使用
                # 改用 Playbook shadow 模式做策略验证
                
                # Phase 7: REMOVED (2026-06-19) — Shadow EOD 批量关闭不再需要
                # shadow_trades 表已无数据，Playbook shadow 走独立生命周期


        except Exception as e:
            logger.error(f"[日报] 复盘推送失败：{e}", exc_info=True)


def _weekly_review_due_window(now_et: datetime):
    """返回最近一个已到实际收盘点的交易周 ``(week_start, week_end)``。

    ``week_end`` 固定为该 ISO 周周五，供跨重启去重；触发日则是本周最后
    一个交易日。正常周五收盘前返回上一周，周五休市时可由周四半日市、
    周五休市扫描或下周一补偿触发。仅使用本地交易日历，不请求行情。
    """
    today = now_et.date()
    current_monday = today - timedelta(days=today.weekday())
    try:
        from app.utils.holiday_calendar import get_holiday_calendar
        calendar = get_holiday_calendar()
        is_holiday = calendar.is_us_holiday
    except Exception as exc:
        logger.warning("[周报] 交易日历不可用，按周一至周五兜底: %s", exc, exc_info=True)
        is_holiday = lambda _day: False

    def trading_days(monday):
        return [monday + timedelta(days=offset) for offset in range(5)
                if not is_holiday(monday + timedelta(days=offset))]

    current_days = trading_days(current_monday)
    due_monday = current_monday - timedelta(days=7)
    if current_days:
        last_day = current_days[-1]
        try:
            from app.utils.holiday_calendar import get_us_close_minutes_et
            close_minutes = int(get_us_close_minutes_et(last_day))
            if close_minutes <= 0 or close_minutes > 24 * 60:
                raise ValueError(f"invalid close minutes: {close_minutes}")
        except Exception as exc:
            logger.warning("[周报] 收盘时刻不可用，按16:00 ET兜底: %s", exc, exc_info=True)
            close_minutes = 16 * 60
        now_minutes = now_et.hour * 60 + now_et.minute
        if today > last_day or (today == last_day and now_minutes >= close_minutes):
            due_monday = current_monday

    # 整周休市不生成伪交易周；向前找最近一个有交易日的已完成周。
    for _ in range(8):
        if trading_days(due_monday):
            return (due_monday.isoformat(), (due_monday + timedelta(days=4)).isoformat())
        due_monday -= timedelta(days=7)
    return None


def check_weekly_review(scheduler: 'TradingScheduler'):
    """
    本周最后交易日实际收盘后触发，支持半日市、节假日、重启与跨日补偿。
    跨重启幂等键仍为该 ISO 周周五，避免不同触发日重复投递。
    """
    now_et = datetime.now(ET)
    due_window = _weekly_review_due_window(now_et)
    if due_window is not None:
        week_start, week_end = due_window

        if not hasattr(scheduler, '_last_weekly_review'):
            scheduler._last_weekly_review = None

        try:
            from app.review.weekly_review import generate_weekly_review
            from app.push.reporting import report_content_sha256
            report = generate_weekly_review(week_start, week_end)
            review_text = _format_weekly_review(report=report)
            content_sha256 = report_content_sha256(review_text)
            previous_receipt = _weekly_review_receipt(week_end)
            previous_sha256 = previous_receipt.get("content_sha256")
            if (getattr(scheduler, "_last_weekly_review", None) == week_end
                    and getattr(scheduler, "_last_weekly_review_content_sha256", None) == content_sha256):
                return
            if _weekly_review_already_sent(week_end, content_sha256):
                scheduler._last_weekly_review = week_end
                scheduler._last_weekly_review_content_sha256 = content_sha256
                if previous_sha256 is None and previous_receipt:
                    _weekly_review_mark_sent(week_end, content_sha256)
                return
            if previous_sha256 and previous_sha256 != content_sha256:
                block = _weekly_review_correction_block_reason(previous_receipt)
                if block == "cap":
                    scheduler._last_weekly_review = week_end
                    scheduler._last_weekly_review_content_sha256 = content_sha256
                    logger.warning(
                        "[周报] 订正版已达上限 %d 次/周，内容再变不再推送：%s 至 %s / %s (已推 %s)",
                        _WEEKLY_REVIEW_MAX_CORRECTIONS, week_start, week_end,
                        content_sha256[:12], previous_sha256[:12])
                    return
                if block == "cooldown":
                    logger.info(
                        "[周报] 订正版冷却中(间隔≥%d分钟)，暂缓推送：%s 至 %s / %s",
                        int(_WEEKLY_REVIEW_CORRECTION_COOLDOWN.total_seconds() // 60),
                        week_start, week_end, content_sha256[:12])
                    return
            if _push_review_text(
                    scheduler, review_text, "周报", content_sha256=content_sha256,
                    supersedes_sha256=(previous_sha256 if previous_sha256 != content_sha256 else None)):
                scheduler._last_weekly_review = week_end
                scheduler._last_weekly_review_content_sha256 = content_sha256
                _weekly_review_mark_sent(week_end, content_sha256)
                logger.info(f"[周报] 复盘已确认投递：{week_start} 至 {week_end} / {content_sha256[:12]}")
            else:
                logger.warning(f"[周报] 投递未确认，保留待重试：{week_start} 至 {week_end}")
                return
                
                # 2026-05-02: 接入完整 review_loop 闭环 (替代已废弃的 AutoTuner)
                try:
                    from app.core.review_loop import run_review_loop
                    loop_result = run_review_loop(report, notifier=scheduler.notifier)
                    
                    # 周度特有问题检测
                    p0_count = len([
                        a for a in loop_result.get("actions", [])
                        if "P0" in str(a.get("details", ""))
                    ])
                    if p0_count > 0:
                        logger.warning(f"[WeeklyReview] 检测到 {p0_count} 个 P0 问题")
                    
                    logger.info(
                        f"[ReviewLoop] 周度闭环完成: {loop_result['issues_detected']} 问题, "
                        f"{loop_result['actions_taken']} 修复"
                    )
                except Exception as loop_err:
                    logger.debug(f"[ReviewLoop] 周度闭环失败 (不影响主流程): {loop_err}")
                
                # P3 (2026-05-03): Review Orchestrator 周度增强
                try:
                    from app.review.review_orchestrator import get_review_orchestrator
                    orchestrator = get_review_orchestrator(
                        notifier=scheduler.notifier,
                        agent_bridge=scheduler.agent_bridge,
                    )
                    # P0 (2026-10-18): 周报已由 _push_review_text 发出, 不再重复推。
                    orch_result = orchestrator.run_weekly(
                        week_start, week_end, push_report=False)
                    logger.info(
                        f"[Orchestrator] 周复盘增强完成: "
                        f"mode={orch_result.get('analysis_mode')} | "
                        f"trades={orch_result.get('trades', 0)}"
                    )
                except Exception as oe:
                    logger.debug(f"[Orchestrator] 周复盘增强失败 (不影响主流程): {oe}")

                # ── Task #16 (2026-05-27): 周频参数优化 — ⛔ 已退役 (2026-10-03) ──
                # DEB-20261003 方案A (用户裁「A」= 退役收敛): weekly_optimizer.py (957行) +
                # live_backtest_comparison.py (394行) 整体删除。根因: _replay_trade 是与生产
                # 退出链零共享代码的 4 参数近似回放 (列名 bug ⇒ SL 反事实从未触发, 头条
                # sl=-0.4 = tie-break 伪影连续 7 周常量; LIVE_CURRENT_PARAMS 虚构基线三值
                # 生产配置零命中; 4 参数中 2 个不属于被测链), 它优化的从来不是真实策略。
                # 退出参数评估职责收敛到既有资产: ①实弹影子 exit_param_shadow +
                # exit_shadow_graduation 预注册三门 (9/26 裁决留痕) ②官方回放引擎
                # scripts/exit_replay_backtest.py (复用生产 SSOT _compute_dynamic_effective_sl,
                # reason_match<0.80 冻结门 + era 分层) ③真源 config/playbook_horizon.yaml。
                # 周报展示面 = weekly_scorecard_carrier 第三块 exit_shadow_report (真实参数
                # vs 影子参数对比, 2026-10-03 已落地)。守卫: tests/test_weekly_optimizer_contracts.py
                # 已由绊线测试转墓碑测试 (钉模块不得复活 + scheduler 不得再引用)。
                # 历史报告留档 data/optimization_reports/ (零消费者, 仅作伪影证据)。
                # 详见 docs/debates/DEB-20261003-weekly-optimizer-p26-rebuild.md。

                # ── Task #30 (2026-05-27): 系统性问题周度归纳 ──
                # 从 trade_attribution 聚合本周系统性问题, 按 systemic_pattern 聚类
                # 然后推送 Top-3 高优先修复项。于周五 16:00+ ET 触发
                # (避免依赖周末 scheduler 运行)。
                # 2026-09-03 DEB-20260903 方案A 退役 (用户裁"按建议执行"): 数据源死表,
                # 恢复条件见 _TASK30_SYSTEMIC_ANALYZER_ENABLED 注释。
                try:
                    if not _TASK30_SYSTEMIC_ANALYZER_ENABLED:
                        raise RuntimeError(
                            "Task#30 SystemicIssueAnalyzer 已退役 "
                            "(DEB-20260903-trade-attribution-zombie-watch: "
                            "trade_attribution 表止于 2026-07-14)"
                        )
                    from app.analysis.systemic_issue_analyzer import SystemicIssueAnalyzer
                    analyzer = SystemicIssueAnalyzer()
                    weekly_report = analyzer.analyze_weekly()
                    if weekly_report and weekly_report.get("total_systemic_issues", 0) > 0:
                        patterns = weekly_report.get("patterns", {})
                        top_issues = sorted(
                            patterns.items(),
                            key=lambda x: x[1].get("total_loss", 0),
                        )[:3]
                        msg_lines = [
                            f"📋 周度系统性问题报告 ({weekly_report['week']})",
                            f"共 {weekly_report['total_systemic_issues']} 个系统性问题",
                        ]
                        for pattern, data in top_issues:
                            msg_lines.append(
                                f"  • {pattern}: {data['count']}次, "
                                f"损失 ${abs(data.get('total_loss', 0)):.0f}, "
                                f"严重度={data.get('severity', 'low')}"
                            )
                        if scheduler.notifier:
                            try:
                                scheduler.notifier.send_text("\n".join(msg_lines))
                            except Exception as _silent_e:
                                logger.debug(f"[silent_except:scheduler_triggers.py] {_silent_e}")
                        logger.info(
                            f"[系统性问题] 周报生成: {weekly_report['week']}, "
                            f"issues={weekly_report['total_systemic_issues']}, "
                            f"patterns={len(patterns)}"
                        )
                    else:
                        logger.info(f"[系统性问题] 本周无系统性问题 ({weekly_report.get('week') if weekly_report else ''})")
                except Exception as sie:
                    logger.debug(f"[系统性问题] 周度分析失败: {sie}")
                # ── Task #30 结束 ──
        except Exception as e:
            logger.error(f"[周报] 复盘推送失败：{e}", exc_info=True)
            
            # ── LLM 周度假设生成 (角色重定位 2026-05-13) ──
            # 每周五盘后调 LLM 生成 1-3 个参数调整提议
            # 2026-07-31 议题⑧ (用户裁"不看"): 默认关停 — 提议推送无人消费, 冻结期纯 LLM 成本
            if scheduler._last_weekly_review == week_end:  # 只在周报复盘成功后触发
                try:
                    from app.core.config_container import get_config as _wp_gc
                    if not bool(_wp_gc().get_dotted("llm_pushes.weekly_proposer_enabled", False)):
                        raise RuntimeError("weekly_proposer 已关停 (llm_pushes.weekly_proposer_enabled=false)")
                    from app.llm.weekly_proposer import get_weekly_proposer
                    from app.evolution.improvement_pipeline import get_pipeline
                    
                    proposer = get_weekly_proposer()
                    proposals = proposer.generate_weekly_proposals(days=7)
                    
                    if proposals:
                        pipeline = get_pipeline()
                        for p in proposals:
                            pid = pipeline.submit(p)
                            logger.info(
                                f"[周度假设] 提议已提交: {pid} | "
                                f"{p.target_param} {p.current_value} → {p.proposed_value}"
                            )
                        
                        if scheduler.notifier:
                            summary = "\n".join(
                                f"• {p.target_param}: {p.current_value} → {p.proposed_value} ({p.rationale[:50]})"
                                for p in proposals
                            )
                            scheduler.notifier.send_text(
                                f"📊 [周度假设] 本周生成 {len(proposals)} 个参数调整提议:\n{summary}"
                            )
                    else:
                        logger.info("[周度假设] 本周交易不足或无有效提议")
                except Exception as wpe:
                    logger.debug(f"[周度假设] 失败 (不影响主流程): {wpe}")
            # ── LLM 周度假设生成结束 ──


def _monthly_review_receipt(review_key: str) -> dict:
    try:
        state = json.loads(_MONTHLY_REVIEW_PUSH_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        state = {}
    if state.get("review_key") == review_key:
        return state
    try:
        legacy = _LEGACY_MONTHLY_REVIEW_SENTINEL.read_text(encoding="utf-8").strip()
    except OSError:
        legacy = ""
    if legacy == review_key:
        return {"review_key": review_key, "pushed_at": "legacy"}
    return {}


def _monthly_review_mark_sent(review_key: str, content_sha256: str) -> None:
    from app.utils.atomic_write import atomic_write_json
    previous = _monthly_review_receipt(review_key)
    previous_sha256 = previous.get("content_sha256")
    is_correction = bool(
        previous_sha256 and previous_sha256 != content_sha256)
    atomic_write_json(_MONTHLY_REVIEW_PUSH_STATE, {
        "review_key": review_key,
        "pushed_at": datetime.now(ET).isoformat(timespec="seconds"),
        "category": "REVIEW_MONTHLY",
        "content_sha256": content_sha256,
        "supersedes_sha256": (
            previous_sha256 if previous_sha256 and previous_sha256 != content_sha256 else None),
        "correction_count": int(previous.get("correction_count") or 0)
        + (1 if is_correction else 0),
        "legacy_receipt_adopted": bool(previous and not previous_sha256),
    })


def check_monthly_review(scheduler: 'TradingScheduler'):
    """
    每月 1 日 10:00+ ET 触发月报推送
    2026-04-24: 原逻辑要求 minute==0，易错过扫描间隔
    2026-05-02: 放宽触发条件 (hour>=10)，接入 review_loop 闭环
    2026-08-01: 哨兵文件幂等 (内存标记重启即丢, 1日窗口内重启会重复推送)
    """
    now_et = datetime.now(ET)
    # 放宽条件: 1 日 10:00+ ET
    if now_et.day == 1 and now_et.hour >= 10:
        # 计算上个月
        if now_et.month == 1:
            year = now_et.year - 1
            month = 12
        else:
            year = now_et.year
            month = now_et.month - 1
        
        review_key = f"{year}-{month:02d}"
        if getattr(scheduler, '_last_monthly_review', None) == review_key:
            # 内存只作快速跳过；内容版本仍以持久回执为准。
            if getattr(scheduler, '_last_monthly_review_content_sha256', None):
                previous_receipt = _monthly_review_receipt(review_key)
                if previous_receipt.get("content_sha256") == getattr(
                        scheduler, '_last_monthly_review_content_sha256'):
                    return
        try:
            from app.review.monthly_review import generate_monthly_review
            from app.push.reporting import report_content_sha256
            report = generate_monthly_review(year, month)
            review_text = _format_monthly_review(report=report)
            content_sha256 = report_content_sha256(review_text)
            previous_receipt = _monthly_review_receipt(review_key)
            previous_sha256 = previous_receipt.get("content_sha256")
            if previous_receipt and (not previous_sha256 or previous_sha256 == content_sha256):
                scheduler._last_monthly_review = review_key
                scheduler._last_monthly_review_content_sha256 = content_sha256
                if previous_sha256 is None:
                    _monthly_review_mark_sent(review_key, content_sha256)
                return
            if previous_sha256 and previous_sha256 != content_sha256:
                _block = _review_correction_block_reason(previous_receipt)
                if _block == "cap":
                    scheduler._last_monthly_review = review_key
                    scheduler._last_monthly_review_content_sha256 = content_sha256
                    logger.warning(
                        "[月报] 订正版已达上限 %d 次/期，内容再变不再推送：%s年%s月 / %s (已推 %s)",
                        _REVIEW_MAX_CORRECTIONS, year, month,
                        content_sha256[:12], previous_sha256[:12])
                    return
                if _block == "cooldown":
                    logger.info(
                        "[月报] 订正版冷却中(间隔≥%d分钟)，暂缓推送：%s年%s月 / %s",
                        int(_REVIEW_CORRECTION_COOLDOWN.total_seconds() // 60),
                        year, month, content_sha256[:12])
                    return
            pushed = _push_review_text(
                scheduler, review_text, "月报", content_sha256=content_sha256,
                supersedes_sha256=(previous_sha256 if previous_sha256 != content_sha256 else None))
            if not pushed:
                logger.warning(f"[月报] 投递未确认，保留待重试：{year}年{month}月")
                return
            scheduler._last_monthly_review = review_key
            scheduler._last_monthly_review_content_sha256 = content_sha256
            _monthly_review_mark_sent(review_key, content_sha256)
            logger.info(f"[月报] 复盘已确认投递：{year}年{month}月 / {content_sha256[:12]}")
            
            # 2026-05-02: 接入 review_loop 闭环
            try:
                from app.core.review_loop import run_review_loop
                loop_result = run_review_loop(report, notifier=scheduler.notifier)
                logger.info(
                    f"[ReviewLoop] 月度闭环完成: {loop_result['issues_detected']} 问题, "
                    f"{loop_result['actions_taken']} 修复"
                )
            except Exception as loop_err:
                logger.debug(f"[ReviewLoop] 月度闭环失败 (不影响主流程): {loop_err}")
        except Exception as e:
            logger.error(f"[月报] 复盘推送失败：{e}", exc_info=True)


def check_position_snapshot(scheduler: 'TradingScheduler'):
    """
    持仓快照任务
    
    - 每小时整点：hourly 快照
    - 15:55 ET：pre_close 快照
    - 16:05 ET：post_close 快照
    
    P0 修复 (2026-04-25): 从行情源实时获取 current_price,
    之前用 getattr(pos, 'current_price', 0) 始终返回 0.
    
    P0 修复 (2026-04-25): 非交易时间完全跳过，不调用行情API。
    """
    from app.core.scheduler_triggers import get_market_phase, MarketPhase
    phase = get_market_phase()
    
    # 优化 (2026-04-27): 盘前阶段也跳过快照，避免触发无效的 API 请求
    # Pre-Market 期间行情数据稀薄且不可靠，且不需要高频更新 PnL
    # 根因修复 (2026-06-10): AFTER_HOURS 也必须跳过 — 盘后无实时行情，
    # get_full_market_context 级联产生 ~8500 条/天的噪音 WARNING
    if phase in (MarketPhase.WEEKEND, MarketPhase.OVERNIGHT, MarketPhase.PRE_MARKET, MarketPhase.AFTER_HOURS):
        return
    
    now_et = datetime.now(ET)
    
    # 只有在有持仓时才记录
    if scheduler.position_store.count() == 0:
        return
    
    try:
        from app.storage.position_snapshot import get_position_snapshotter

        snapshotter = get_position_snapshotter()
        
        # 获取当前持仓信息
        positions = []
        for pos in scheduler.position_store.all():
            # P0 修复: 实时获取当前价格 (Position 对象没有 current_price 属性)
            current_price = 0.0
            try:
                if hasattr(scheduler, 'data_router') and scheduler.data_router:
                    ctx = scheduler.data_router.get_full_market_context(pos.symbol)
                    if ctx and ctx.get("price", 0) > 0:
                        current_price = ctx["price"]
            except Exception as e:
                logger.debug(f"[快照] {pos.symbol} 价格获取失败: {e}")
            
            # 如果有实时价格，计算盈亏
            if current_price > 0 and pos.avg_entry_price > 0:
                multiplier = _get_contract_multiplier(pos.symbol)
                if pos.direction.value == "LONG":
                    unrealized_pnl = (current_price - pos.avg_entry_price) * pos.size * multiplier
                    pnl_pct = (current_price - pos.avg_entry_price) / pos.avg_entry_price * 100
                else:
                    unrealized_pnl = (pos.avg_entry_price - current_price) * pos.size * multiplier
                    pnl_pct = (pos.avg_entry_price - current_price) / pos.avg_entry_price * 100
                market_value = pos.size * current_price
            else:
                unrealized_pnl = 0
                pnl_pct = 0
                market_value = 0
            
            meta = getattr(pos, "metadata", {}) or {}
            positions.append({
                "symbol": pos.symbol,
                "direction": pos.direction.value if hasattr(pos.direction, 'value') else str(pos.direction),
                "quantity": pos.size,
                "avg_cost": pos.avg_entry_price,
                "current_price": current_price,
                "market_value": market_value,
                "unrealized_pnl": round(unrealized_pnl, 2),
                "pnl_pct": round(pnl_pct, 4),
                "stop_loss": pos.current_sl,
                "take_profit": pos.take_profit_levels[0]['price'] if pos.take_profit_levels else 0,
                "signal_strength": meta.get("signal_strength", 0),
                "signal_confidence": meta.get("signal_confidence", 0),
                "holding_hours": pos.holding_hours,
            })
        
        # 每小时整点记录
        if now_et.minute == 0:
            snapshotter.take_snapshot(positions, "hourly")
        
        # 收盘前快照 (15:55 ET)
        if now_et.hour == 15 and now_et.minute == 55:
            snapshotter.take_snapshot(positions, "pre_close")
        
        # 收盘后快照 (16:05 ET)
        if now_et.hour == 16 and now_et.minute == 5:
            snapshotter.take_snapshot(positions, "post_close")
            
    except Exception as e:
        logger.error(f"[快照] 记录失败：{e}", exc_info=True)


# 2026-10-18 推送治理 P0: 次日提示只在「真正可行动内容变化」时推。
#   状态文件与调度器进程解耦 (重启不重推); 内容不含 lesson_count —
#   活跃教训数每天变化不应触发推送。
_REVIEW_HINT_STATE = get_project_root() / "data" / ".last_review_hint.json"


def _has_actionable_review_hint(hints: dict) -> bool:
    return bool(
        hints.get("top_risk")
        or hints.get("avoid_sessions")
        or hints.get("caution_symbols")
    )


def _daily_hint_fingerprint(hints: dict) -> str:
    import hashlib
    import json
    payload = {
        "top_risk": hints.get("top_risk") or "",
        "avoid_sessions": sorted(hints.get("avoid_sessions") or []),
        "caution_symbols": sorted(hints.get("caution_symbols") or []),
    }
    return hashlib.md5(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _review_hint_push_needed(fp: str) -> bool:
    try:
        import json
        state = json.loads(_REVIEW_HINT_STATE.read_text(encoding="utf-8"))
        return state.get("fingerprint") != fp
    except Exception:
        return True


def _mark_review_hint_pushed(fp: str) -> None:
    try:
        import json
        _REVIEW_HINT_STATE.parent.mkdir(parents=True, exist_ok=True)
        _REVIEW_HINT_STATE.write_text(
            json.dumps({"fingerprint": fp,
                        "pushed_at": datetime.now().isoformat(timespec="seconds")},
                       ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as e:
        logger.warning(f"[ReviewLoop] 次日提示去重状态写失败 (下轮可能重推一次): {e}")


def _push_review_text(scheduler, text: str, label: str,
                      content_sha256: str = None,
                      supersedes_sha256: str = None) -> bool:
    """复盘报告推送；日报可带内容版本，周/月报保持原调用语义。"""
    rendered_text = text
    try:
        from app.push import get_push_hub, PushMessage, Level, Category
        first_nl = text.find("\n")
        title = text[:first_nl] if first_nl > 0 else text[:60]
        body = text[first_nl + 1:] if first_nl > 0 else ""
        if content_sha256:
            from app.push.reporting import versioned_report_text
            title, body = versioned_report_text(
                title, body, content_sha256, supersedes_sha256)
        rendered_text = f"{title}\n{body}"
        dedup_suffix = f":{content_sha256[:16]}" if content_sha256 else ""
        ok = get_push_hub().push(PushMessage(
            title=title, body=body, level=Level.NORMAL, category=Category.SYSTEM,
            dedup_key=f"review:{label}:{title}{dedup_suffix}",
        ), sync=True)
        if not ok:
            logger.warning(f"[{label}] PushHub 全通道失败 (已落盘 push_failures.jsonl)")
        return bool(ok)
    except Exception as e:
        logger.warning(f"[{label}] PushHub 异常 ({e}), 退化单通道")
        if scheduler.notifier:
            return bool(scheduler.notifier.send_text(rendered_text))
        return False


def _format_trade_net(row: dict) -> str:
    value = resolve_net_pnl(row)
    if value is None:
        return "⚪ 净盈亏: N/A（费用待核）"
    emoji = "🟢" if value > 0 else "🔴" if value < 0 else "⚪"
    return f"{emoji} 净盈亏: ${value:+,.2f}"


def _format_daily_review(report: dict) -> str:
    """格式化日报为手机短摘要：结算、执行去向、风险与行动项；技术细节仅归档。"""
    date_str = report.get('report_date', '')
    summary = report.get('summary', {})
    total = summary.get('total_trades') or 0
    closed = summary.get('closed_trades') or 0
    pnl = summary.get('total_pnl') or 0
    win_rate = summary.get('win_rate') or 0
    
    pnl_sign = "+" if pnl >= 0 else ""
    pnl_emoji = "🟢" if pnl > 0 else "🔴" if pnl < 0 else "⚪"
    
    # 信号漏斗 (2026-08-01: 数据源已改 playbook_instructions, 标签随源)
    funnel = report.get('signal_funnel', {})
    _dec_label = "指令数" if funnel.get('source') == 'playbook_instructions' else "决策数"
    funnel_text = f"• {_dec_label}: {funnel.get('total_decisions', 0)} 条"
    _bd = funnel.get('by_direction_strength') or {}
    if _bd:
        funnel_text += " (" + ", ".join(f"{k}:{v}" for k, v in sorted(_bd.items())) + ")"
    _source_breakdown = funnel.get('by_source_direction') or {}
    if _source_breakdown:
        _ranked_sources = sorted(_source_breakdown.items(), key=lambda kv: (-kv[1], kv[0]))
        _source_text = ", ".join(f"{source}:{count}" for source, count in _ranked_sources[:3])
        if len(_ranked_sources) > 3:
            _source_text += f", 其他:{sum(count for _, count in _ranked_sources[3:])}"
        funnel_text += "\n• 来源: " + _source_text
    
    # 资金状态
    capital = report.get('capital_state', {})
    cap_text = ""
    if capital and 'current_equity' in capital:
        cap_text = (
            f"\n💰 资金状态\n"
            f"• 净值: ${capital['current_equity']:,.0f}\n"
            f"• 现金: ${capital['cash']:,.0f}\n"
            f"• 回撤: {capital['drawdown_pct']:.2f}%\n"
            f"• 水位: {capital['water_level']}"
        )
    
    # v2.0: 计划对比 (2026-08-01: 基准=当日 playbook 指令)
    plan_text = ""
    pva = report.get('plan_vs_actual', {})
    if pva.get('plan_available') or pva.get('ext_independent_count') or pva.get('attribution_pending_count'):
        executed = len(pva.get('executed_targets', []))
        missed = len(pva.get('missed_opportunities', []))
        abandoned = pva.get('abandoned_count', 0) or 0
        ext = pva.get('ext_independent_count', 0) or 0
        pending = pva.get('attribution_pending_count', 0) or 0
        planned = pva.get('planned_count', len(pva.get('planned_targets', [])))
        rate = pva.get('execution_rate')
        plan_text = (
            f"\n📋 DA 交易计划：{planned} 个\n"
            f"• 已成交: {executed} | 确认后主动放弃: {abandoned} | 其他未成交: {missed}"
            + (f" | 执行率: {rate*100:.0f}%" if rate is not None else "")
            + f"\n• EXT 独立策略成交: {ext} 笔 | 交易归属待核: {pending} 笔"
            + (" ⚠️待核≠越权，需查关联证据" if pending else "")
        )
    
    suggestions = report.get('improvement_suggestions') or []
    if total == 0 and closed == 0:
        suggestions = []  # 无交易不是需要每日提醒的异常，不推"系统正常/等待信号"套话。
    realized_known = summary.get('realized_known_net')
    if realized_known is None:
        realized_known = summary.get('total_pnl_net')
    if realized_known is not None and realized_known < 0:
        suggestions = [
            f"合计已实现可核 {realized_known:+.2f}，先核查净亏损来源，不因高胜率放宽策略",
            *[s for s in suggestions if '执行正常' not in str(s) and '胜率达标' not in str(s)],
        ]
    elif realized_known is not None and realized_known > 0:
        suggestions = [
            f"合计已实现可核 {realized_known:+.2f}，按既定策略继续" if '执行正常' in str(s) else s
            for s in suggestions
        ]
    suggestions_text = chr(10).join(['• ' + str(s) for s in suggestions[:3]])
    action_text = f"\n📝 下一步\n{suggestions_text}" if suggestions_text else ""
    funnel_section = f"\n📈 指令与来源\n{funnel_text}" if (
        funnel.get('total_decisions', 0) or funnel.get('by_source_direction')) else ""

    # 净口径头部 (2026-08-01, DEB-20260730 D1): 毛/费/净三列 + 净胜率 + 假盈利
    # 旧 JSON 无净字段 → 回退毛口径渲染
    pnl_net = summary.get('total_pnl_net')
    net_measurable = summary.get('net_measurable_n')
    if net_measurable is None:
        net_measurable = closed - (summary.get('net_unknown_count') or 0)
    net_unknown = summary.get('net_unknown_count') or 0
    if pnl_net is not None:
        _fees = summary.get('fees_total') or 0
        _wr_net = (summary.get('win_rate_net') or 0) * 100
        _fake = summary.get('fake_wins', 0)
        _gross = summary.get('total_pnl_gross')
        header_emoji = "🟠" if net_unknown else (
            "🟢" if summary.get('realized_known_net', pnl_net) > 0 else
            "🔴" if summary.get('realized_known_net', pnl_net) < 0 else "⚪")
        if _gross is None:
            # 旧 JSON (2026-11-04 前生成) 无 total_pnl_gross, 而 total_pnl 语义为净额
            #   ⇒ 不得把净额顶替"毛"打印 (2026-11-03 日报实见 "毛 -188.58 | 费 42.92 | 净 -188.58")
            _money = f"• 总盈亏：净 ${pnl_net:+.2f} | 费 ${_fees:.2f}（旧 JSON 无毛额, 不回填）"
        else:
            _money = f"• 总盈亏：毛 ${_gross:+.2f} | 费 ${_fees:.2f} | 全平净 ${pnl_net:+.2f}"
        _partial_n = summary.get('partial_reduction_count') or 0
        _partial_unknown = (summary.get('partial_net_unknown_count') or 0) + (
            summary.get('partial_metadata_errors') or 0)
        _partial_tail = ""
        if _partial_n or _partial_unknown:
            _partial_tail = (
                f"\n• 部分减仓已实现：{float(summary.get('partial_realized_net') or 0):+.2f}"
                f"（{_partial_n} 腿" + (f"，{_partial_unknown} 腿未知" if _partial_unknown else "") + "）"
                f"\n• 合计已实现可核：{float(summary.get('realized_known_net') or 0):+.2f}"
            )
        # RFC-218 §22 (P1-A): 未知净额披露 — 净额/净胜率只覆盖可测样本; unknown>0 时
        #   毛-费≠净 是覆盖差不是矛盾, 必须明示 (旧 JSON 无 net_unknown_count 键 → 不打印)。
        _net_unknown = net_unknown
        if _net_unknown:
            _money += f"（{_net_unknown} 笔净额未知, 未计入净额/净胜率）"
        # 跨夜分账 (2026-11-04): overnight_risk 早已由 daily_review._analyze_overnight_risk 产出,
        #   但此前只写 Obsidian 笔记, 推送里看不到 ⇒ 一次隔夜跳空会把当日净额整体拉负却无解释。
        _ov = report.get('overnight_risk') or {}
        _ov_n = _ov.get('legacy_exit_count') or 0
        _ov_tail = ""
        if _ov_n:
            _ov_tail = f"\n• 跨夜 {_ov_n} 笔：净 ${float(_ov.get('legacy_exit_net_pnl') or 0):+.2f}"
            _gap_n = _ov.get('overnight_gap_stop_count') or 0
            if _gap_n:
                _ov_tail += (f"（含 OVERNIGHT_GAP_STOP {_gap_n} 笔 "
                             f"${float(_ov.get('overnight_gap_stop_net_pnl') or 0):+.2f}")
                if _ov.get('worst_legacy_symbol'):
                    _ov_tail += f"，最差 {_ov['worst_legacy_symbol']} ${float(_ov.get('worst_legacy_net_pnl') or 0):+.2f}"
                _ov_tail += "）"
        # 事实陈述 (2026-11-04 P3): 只披露, 不加门/不改评分。两条各自独立出现:
        #   ① 单笔主导 — 最大单笔 |净| ≥ |当日净| ⇒ 当日符号由 1 笔决定 (n≥3 才判, 避免单笔假象)
        #   ② 费吃毛利 — 毛利为正但费用占毛利 ≥50% ⇒ "赚的是账面粉色"
        _facts = ""
        _share = summary.get('single_trade_share_abs')
        if closed >= 3 and _share is not None and _share >= 1.0:
            _facts += (f"\n• 集中度：最大单笔 {summary.get('max_single_symbol') or 'n/a'} "
                       f"${float(summary.get('max_single_net_pnl') or 0):+.2f} = 当日净额的 {_share*100:.0f}%"
                       "（单笔决定当日符号）")
        if _gross is not None and _gross > 0 and _fees > 0 and (_fees / _gross) >= 0.5:
            _facts += f"\n• 费占毛利 {(_fees / _gross) * 100:.0f}%（费 ${_fees:.2f} / 毛 ${_gross:+.2f}）"
        _wr_net_text = f"{_wr_net:.1f}%" if net_measurable else "N/A"
        pnl_lines = (
            f"• 可核胜率：{_wr_net_text}（{net_measurable} 笔可核样本"
            + (f", 假盈利 {_fake} 笔" if _fake else "") + ")\n"
            + _money + _partial_tail + _ov_tail + _facts
        )
    elif net_unknown or summary.get('net_measurable_n') is not None:
        # 当前 JSON 的 None 表示净额不可核，不是旧 JSON 缺字段；不得回退毛收益冒充最终净额。
        header_emoji = "🟠"
        pnl_lines = (
            f"• 可核胜率：N/A（{net_measurable} 笔可核样本）\n"
            f"• 全平净：N/A（{net_unknown} 笔净额未知，先补齐费用/成交证据）"
        )
    else:
        header_emoji = pnl_emoji
        pnl_lines = f"• 胜率：{win_rate*100:.1f}%\n• 总盈亏：${pnl_sign}{pnl:.2f}（旧 JSON 毛口径）"

    return f"""📊 FTSeek-US 每日复盘 ({date_str})

{header_emoji} 今日结算
• 总交易：{total} 笔 | 已平仓：{closed} 笔（可核 {net_measurable} / 待核 {net_unknown}）
{pnl_lines}{cap_text}{plan_text}{funnel_section}{action_text}

⏰ 生成时间：{datetime.now(ET).strftime('%Y-%m-%d %H:%M')} ET
"""


def _format_weekly_review(report: dict) -> str:
    """格式化周报为手机短摘要；旧实验与技术研究轴仅在详细归档保留。"""
    period_start = report.get('period_start', '')
    period_end = report.get('period_end', '')
    summary = report.get('summary', {})
    
    total = summary.get('total_trades') or 0
    closed = summary.get('closed_trades') or 0
    pnl = summary.get('total_pnl') or 0
    win_rate = summary.get('win_rate') or 0
    
    pnl_sign = "+" if pnl >= 0 else ""
    pnl_emoji = "🟢" if pnl > 0 else "🔴" if pnl < 0 else "⚪"
    
    # 资金曲线
    capital = report.get('capital_curve', {})
    cap_text = ""
    if capital and 'start_equity' in capital:
        cap_text = (
            f"\n💰 账户快照（与已实现净额口径不同）\n"
            f"• 期初: ${capital['start_equity']:,.0f} → 期末: ${capital['end_equity']:,.0f}\n"
            f"• 快照变动: ${pnl_sign}{capital.get('weekly_pnl', 0):,.2f} ({capital.get('weekly_return_pct', 0):.2f}%)\n"
            f"• 最大回撤: {capital.get('max_drawdown_pct', 0):.2f}%"
        )
    
    # 信号漏斗 (2026-08-01: 数据源已改 playbook_instructions, 标签随源)
    funnel = report.get('signal_funnel', {})
    _wdec_label = "周指令数" if funnel.get('source') == 'playbook_instructions' else "周决策数"
    funnel_text = f"• {_wdec_label}: {funnel.get('total_decisions', 0)} 条"
    _wsource_breakdown = funnel.get('by_source_direction') or {}
    if _wsource_breakdown:
        _wranked_sources = sorted(_wsource_breakdown.items(), key=lambda kv: (-kv[1], kv[0]))
        _wsource_text = ", ".join(f"{source}:{count}" for source, count in _wranked_sources[:3])
        if len(_wranked_sources) > 3:
            _wsource_text += f", 其他:{sum(count for _, count in _wranked_sources[3:])}"
        funnel_text += "\n• 来源: " + _wsource_text
    
    # 逐日对比
    daily_comp = report.get('daily_comparison', {})
    daily_text = ""
    if daily_comp.get('daily_stats'):
        daily_text = "\n📅 逐日统计"
        for day, stats in sorted(daily_comp['daily_stats'].items()):
            day_pnl = stats.get('pnl') or 0
            day_sign = "+" if day_pnl >= 0 else ""
            daily_text += f"\n  {day}: {stats['trades']} 笔, 盈亏 {day_sign}${day_pnl:,.2f}"
        best = daily_comp.get('best_day')
        if best:
            daily_text += f"\n  👑 最佳: {best}"
    
    # 策略表现
    strategy_text = ""
    strategies = report.get('strategy_performance', {}).get('strategy_breakdown', {})
    strategies = {k: v for k, v in strategies.items() if k and k.lower() != 'unknown'}
    if strategies:
        strategy_text = "\n📈 策略表现（毛口径）"
        for k, v in list(strategies.items())[:3]:
            strategy_text += f"\n  {k}: {v.get('trades', 0)} 笔, 胜率 {v.get('win_rate', 0)*100:.1f}%, 盈亏 ${v.get('pnl', 0):,.2f}"
    
    # 改进计划
    plan_items = report.get('improvement_plan', [])
    if len(plan_items) == 1 and '本周交易执行正常' in str(plan_items[0].get('action', '')):
        _week_net = summary.get('total_pnl_net')
        if _week_net is not None:
            _pending_text = f"，另有 {summary.get('net_unknown_count') or 0} 笔待核" if summary.get('net_unknown_count') else ""
            plan_items = [{'action': f"本周可核净收益 {_week_net:+.2f}{_pending_text}，按既定策略继续",
                           'priority': 'low'}]
    if (summary.get('total_pnl_net') or 0) < 0 and not any(
            '净收益' in str(p.get('action', '')) for p in plan_items):
        # 兼容旧 JSON：净亏损时不得继续照抄"执行正常/胜率达标"的陈旧套话。
        plan_items = [{'action': f"本周净收益 {summary['total_pnl_net']:+.2f}，先核查净亏损来源",
                       'priority': 'high'}] + [
            p for p in plan_items if '本周交易执行正常' not in str(p.get('action', ''))]
    plan_text = chr(10).join([f"• {p.get('action', '')} [{p.get('priority', 'low')}]" for p in plan_items]) or '继续执行当前策略'

    # 净口径头部 (2026-08-01, DEB-20260730 D1), 旧 JSON 无净字段回退毛口径
    _wpnl_net = summary.get('total_pnl_net')
    _wmeasurable = summary.get('net_measurable_n')
    _wunknown = summary.get('net_unknown_count') or 0
    if _wmeasurable is None:
        _wmeasurable = max(0, closed - _wunknown)
    if _wpnl_net is not None:
        _wfees = summary.get('fees_total') or 0
        _wwr_net = (summary.get('win_rate_net') or 0) * 100
        _wfake = summary.get('fake_wins', 0)
        header_emoji = "🟠" if _wunknown else ("🟢" if _wpnl_net > 0 else "🔴" if _wpnl_net < 0 else "⚪")
        pnl_lines = (
            f"• 胜率：毛 {win_rate*100:.1f}% | 可核净 {_wwr_net:.1f}%"
            + (f", 假盈利 {_wfake} 笔" if _wfake else "") + "\n"
            f"• 总盈亏：毛 ${pnl:+,.2f} | 已记录费用 ${_wfees:,.2f} | 全平净 ${_wpnl_net:+,.2f}"
            + (f"（{_wunknown} 笔待核）" if _wunknown else "") + "\n"
            f"• 平均每笔: 毛 ${summary.get('avg_pnl_per_trade', 0):+,.2f} | 可核净 ${(_wpnl_net / _wmeasurable if _wmeasurable else 0):+,.2f}"
        )
    elif _wunknown or summary.get('net_measurable_n') is not None:
        header_emoji = "🟠"
        pnl_lines = (
            f"• 总交易：{total} 笔 (已平仓 {closed})\n"
            f"• 可核净胜率：N/A（{_wmeasurable} 笔可核样本）\n"
            f"• 全平净：N/A（{_wunknown} 笔净额未知；毛 ${pnl:+,.2f} 不作最终收益）"
        )
    else:
        header_emoji = pnl_emoji
        pnl_lines = (f"• 胜率：{win_rate*100:.1f}%\n• 总盈亏：${pnl_sign}{pnl:,.2f}（旧 JSON 毛口径）\n"
                     f"• 平均每笔: ${summary.get('avg_pnl_per_trade', 0):,.2f}")

    weekly_funnel_section = f"\n📈 指令与来源\n{funnel_text}" if (
        funnel.get('total_decisions', 0) or funnel.get('by_source_direction')) else ""
    return f"""📊 FTSeek-US 每周复盘

📅 周期：{period_start} 至 {period_end}

{header_emoji} 周度统计
• 总交易：{total} 笔 (已平仓 {closed})
{pnl_lines}
{cap_text}
{weekly_funnel_section}
{daily_text}
{strategy_text}

📋 下周计划
{plan_text}

⏰ 生成时间：{datetime.now(ET).strftime('%Y-%m-%d %H:%M')} ET
"""


def _format_monthly_review(report: dict) -> str:
    """格式化月报为文本

    2026-11-01: 收益段改「毛 | 费 | 净」三列 (对齐周报 _format_weekly_review / DEB-20260730 D1),
    并拆掉恒 100% 的伪「止损执行率」(trade_records 无对应列, 见 monthly_review._calculate_risk_metrics)。
    旧 JSON 无净字段 → 回退毛口径渲染, 不伪造净额。
    """
    year = report.get('year', '')
    month = report.get('month', '')
    perf = report.get('performance', {})
    risk = report.get('risk_metrics', {})
    
    total = perf.get('total_trades', 0)
    closed = perf.get('closed_trades') or 0
    win_rate = perf.get('win_rate', 0)
    pnl = perf.get('total_pnl', 0)
    sharpe = perf.get('sharpe_ratio', 0)
    profit_factor = perf.get('profit_factor', 0)
    
    pnl_sign = "+" if pnl >= 0 else ""
    pnl_emoji = "🟢" if pnl > 0 else "🔴" if pnl < 0 else "⚪"

    # 净口径头部 (旧 JSON 无 total_pnl_net → 回退毛口径)
    pnl_net = perf.get('total_pnl_net')
    net_measurable = perf.get('net_measurable_n')
    net_unknown = perf.get('net_unknown_count') or 0
    if net_measurable is None:
        net_measurable = max(0, closed - net_unknown)
    if pnl_net is not None:
        _fees = perf.get('fees_total') or 0
        _wr_net = (perf.get('win_rate_net') or 0) * 100
        _fake = perf.get('fake_wins', 0)
        header_emoji = "🟠" if net_unknown else ("🟢" if pnl_net > 0 else "🔴" if pnl_net < 0 else "⚪")
        pnl_lines = (
            f"• 总交易：{total} 笔 (已平仓 {closed})\n"
            f"• 胜率：毛 {win_rate*100:.1f}% | 可核净 {_wr_net:.1f}%"
            + (f", 假盈利 {_fake} 笔" if _fake else "") + "\n"
            f"• 总盈亏：毛 ${pnl:+,.2f} | 已记录费用 ${_fees:,.2f} | 全平净 ${pnl_net:+,.2f}"
            + (f"（{net_unknown} 笔待核）" if net_unknown else "") + "\n"
            f"• 平均每笔: 毛 ${(pnl / closed if closed else 0):+,.2f} "
            f"| 可核净 ${(pnl_net / net_measurable if net_measurable else 0):+,.2f}"
        )
    elif net_unknown or perf.get('net_measurable_n') is not None:
        header_emoji = "🟠"
        pnl_lines = (
            f"• 总交易：{total} 笔 (已平仓 {closed})\n"
            f"• 可核净胜率：N/A（{net_measurable} 笔可核样本）\n"
            f"• 全平净：N/A（{net_unknown} 笔净额未知；毛 ${pnl:+,.2f} 不作最终收益）"
        )
    else:
        header_emoji = pnl_emoji
        pnl_lines = (
            f"• 总交易：{total} 笔\n"
            f"• 胜率：{win_rate*100:.1f}%\n"
            f"• 总盈亏：${pnl_sign}{pnl:,.2f}（旧 JSON 毛口径）"
        )

    from app.review.monthly_review import build_next_month_plan
    next_plan_text = chr(10).join(['• ' + p for p in build_next_month_plan(perf)])
    return f"""📊 FTSeek-US 每月复盘

📅 周期：{year}年{month}月

{header_emoji} 月度收益
{pnl_lines}
• 夏普比率：{sharpe:.2f}
• 盈利因子：{profit_factor:.2f} (毛口径)

⚠️ 风险指标
• 最大单笔亏损：${risk.get('max_single_loss', 0):.2f}
• 最大回撤：${risk.get('max_drawdown', 0):.2f}

📋 下月计划
{next_plan_text}

⏰ 生成时间：{datetime.now(ET).strftime('%Y-%m-%d %H:%M')} ET
"""


# ============================================================================
# Task #49 (2026-05-28): 每日 09:30 ET 持仓对账任务
# ============================================================================
def check_position_reconcile(scheduler: 'TradingScheduler'):
    """每日 09:30 ET 执行持仓对账 (内存 vs DB 一致性检测)

    触发条件:
      - 美东时间 09:30 ≤ hh:mm ≤ 09:45 (宽窗口避免扫描间隔跳过)
      - 当日未执行过 (日级幂等: scheduler._last_reconcile_date)

    调用 USPositionSync.daily_reconcile():
      - 内存/DB 一致 → logger.info
      - 不一致 → logger.critical + 飞书告警
      - 异常 → logger.error (不中断主流程)

    Args:
        scheduler: TradingScheduler 实例 (提供 _last_reconcile_date 幂等状态)
    """
    now_et = datetime.now(ET)
    # 窗口: 09:30 ~ 09:45 ET
    if not (now_et.hour == 9 and 30 <= now_et.minute <= 45):
        return
    # 日级幂等
    if getattr(scheduler, '_last_reconcile_date', None) == now_et.date():
        return
    scheduler._last_reconcile_date = now_et.date()

    try:
        from app.core.position_sync import get_us_position_sync
        sync = get_us_position_sync()
        if sync:
            futu_pos = sync.query_broker_positions()
            sync._verify_and_sync_capital(futu_pos or {})
            logger.info(f"[定时对账] 持仓一致性检查完成: {now_et.strftime('%Y-%m-%d %H:%M')} ET")
    except Exception as e:
        logger.error(f"[定时对账] 执行异常: {e}", exc_info=True)
        # 不中断主流程
