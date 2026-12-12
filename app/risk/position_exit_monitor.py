"""
FTSeek-US 持仓退出监控 (Position Exit Monitor)

从 stoploss_daemon 提取的核心止损/止盈逻辑，合并到主进程内执行。
消除独立 Daemon 的双写入者竞争问题，确保：
  1. 单一写入者 (无 DB 竞争)
  2. 复用主进程 Futu 连接 (不消耗额外槽位)
  3. trail_state 实时更新 (不再全 0.0)
  4. 内存 SSOT (PositionStore → DB 单向同步)

规则 (由 exit_policy.yaml 统一配置):
  0. 防振荡: 同一持仓 60 秒内不重复触发
  1. Flash Exit: 60s 内波动 > flash_multiplier × ATR (优化: 1.0x, 60s扫描)
  1.5. Day Trade Mode: 紧止损(1.5xATR/3%) + 主动止盈(+4%/+8%/+15%) + 时间衰减 (R/R≥1.33)
  2. ATR 动态止损: entry - atr × multiplier (非线性状态机, initial=2.0x)
  2.5. Scale Out 分批止盈: 5%/10%/18% 三层
  3. Chandelier 追踪: 峰值 - atr × trail_mult (盈利≥1.2ATR 激活, regime差异化)
  4. 保本触发: 盈利≥1.0ATR 移至成本价+buffer
  3.5. Pre-Close Exit: 分层退出 + 时间加权 (亏损全平/0~0.5ATR减半/0.5~1ATR减1/4/≥1ATR过夜)
  5. Time Stop: > 72h 持仓

数学期望修正 (P0-2, 2026-04-28):
  - profit_atr 改为有向（signed）：盈利>0，亏损<0
  - 亏损时禁止激活 Chandelier / Breakeven（原 abs() 实现会误触发追踪线上移）
  - 止损定价逻辑下沉到 atr_stop_engine（纯函数，可单测/回测）
  - 接入 cost_buffer：止损线额外让出 k × total_cost_bps 价格空间

优化记录 (2026-05-03):
  - P0: Flash Exit 阈值 0.8→1.0x ATR, 扫描间隔 30→60s (历史2次Flash全部亏损)
  - P1: PRE_CLOSE_EXIT 改为分层退出 + 时间加权, 根因修复 54% 被动强平问题
  - P1: Day Trade Mode 参数全面放宽, 匹配 session-aware 实际波动
  - P1: Chandelier 激活门槛从 2.0ATR 降至 1.2ATR, regime乘数放宽 (给利润更多空间)
  - P2: 分层止盈门槛从 8%/15%/25% 降至 5%/10%/18%
  - P2: Chandelier regime乘数: normal 2.0→2.5, trending 3.0→3.5, volatile 1.5→2.0
"""
import logging
import math
import time
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from pathlib import Path

from app.core.db_utils import safe_sqlite_connect

# ATR 止损定价引擎（纯函数）
from .atr_stop_engine import compute_stop_lines, compute_profit_atr_signed, resolve_trail_multiplier

# Task #19 (2026-05-27): 退出规则模块化 — 各规则已拆分到 exit_rules/
# ExitMonitor 自身只负责编排 (规则调度 + 质量评分 + 执行平仓)
from .exit_rules import (
    ScaleOutRule,
    TrailingStopRule,
    PreCloseExitRule,
    check_scale_out as _impl_scale_out,
    check_trailing_stop as _impl_trailing_stop,
    check_pre_close_exit as _impl_pre_close_exit,
    # Task #48: 优先级注册表 (渐进式引入, 现仅作为辅助入口)
    ExitRuleRegistry,
    ExitRuleContext,
    ExitReason,
)

# 共享内核 — session-aware ATR (P2 2026-05-01)
from app.core.shared_kernel import get_shared_kernel

# C4 修复 (2026-05-13): 全局 EOD 配置 — 主线 + ORB 共享
from app.risk.eod_config import load_eod_config

# 退出质量追踪 (P2 2026-05-01)
try:
    from app.storage.exit_quality_tracker import get_exit_quality_tracker
    _QUALITY_TRACKER_AVAILABLE = True
except Exception:
    get_exit_quality_tracker = None  # type: ignore
    _QUALITY_TRACKER_AVAILABLE = False

# 退出规则质量评分 (P2 2026-05-27): 多规则触发时选最优
try:
    from app.risk.exit_quality_scorer import get_exit_quality_scorer as _get_scorer
    _EXIT_SCORER_AVAILABLE = True
except Exception:
    _get_scorer = None  # type: ignore
    _EXIT_SCORER_AVAILABLE = False

# 成本模型（可选，用于 cost_buffer）
try:
    from app.decision.cost_model import CostModel, CostModelConfig
    _COST_MODEL_AVAILABLE = True
except Exception:
    CostModel = None  # type: ignore
    CostModelConfig = None  # type: ignore
    _COST_MODEL_AVAILABLE = False

BASE_DIR = Path(__file__).resolve().parent.parent
logger = logging.getLogger("ftseek.exit_monitor")

# 美东时区
try:
    from pytz import timezone
    ET = timezone('US/Eastern')
except ImportError:
    ET = None

# P0 修复 (2026-05-31): 统一使用 timezone.py 的 now_et() 作为时间 SSOT
from app.utils.timezone import now_et as _now_et

# ============================================================
#  财报退出链接线状态 (2026-08-28 全链路复查, 一次性探测)
# ============================================================
# None = 未探测 / True = API 在位 / False = API 缺失 (规则结构性空转)
_EARNINGS_EXIT_WIRED: Optional[bool] = None
_EARNINGS_EXIT_LAST_ERR_TS: float = 0.0


def _probe_earnings_exit_api() -> bool:
    """探测 check_earnings_exit_required 是否可导入, 缺失时显性告警 (每进程一次).

    此前该 ImportError 被 logger.debug 吞掉: 日志形态"正常"但 P0 财报强平规则
    自 2026-05-27 起一行判断都没跑过。这里只负责让失效可见 —— 不擅自改接
    EarningsRiskGuard (强制平仓是 P0 资金动作, 且建单侧 blackout 门已在生效),
    真实接线待用户裁决。
    """
    try:
        from app.risk.pre_trade_check import check_earnings_exit_required  # noqa: F401
        return True
    except ImportError as e:
        logger.error(
            "[财报退出] ⚠️ 财报强制退出链未接线: "
            "app.risk.pre_trade_check 无 check_earnings_exit_required "
            f"({e}) — 持仓跨财报日不会被强制平仓 (P0 规则结构性空转, 非偶发失败)。"
            "仍生效的是建单侧 EarningsRiskGuard 财报 blackout 门; 若要接通出场强平, "
            "需先裁决数据源与平仓授权。"
        )
        return False


# ============================================================
#  市场时间工具
# ============================================================

def get_market_hours_us(start_dt, end_dt) -> float:
    """计算美东交易时段内的小时数 (09:30-当日收盘; 跳周末+假日, 半日市 13:00 收).

    [RFC-171 §9 2026-11-28] 与 §6/§7/§8 同源缺陷: 原实现只跳周末 + 固定 16:00 收盘,
    不识别假日/半日 → 假日被当 6.5h 交易日、半日 13:00-16:00 被多计 3h。holding_hours
    (models.py:417 复用本函数) 喂 trade_records/trade_outcomes/trade_attribution 记录、
    observers「止损参数过宽」告警、engine time_stop 预警、pre_entry_gate 历史样本 ——
    全为报表/记录/告警域。**live 出场订单不消费 holding_hours**: playbook exit_engine
    TIME_EXIT/DEAD_SIGNAL/MFE_STALL 用墙钟 held_minutes 或「今日开盘以来分钟」(RFC-064/073),
    MAX_HOLD 按交易日数; position_exit_monitor legacy _check_time_exit 已 enabled=false
    且 held_minutes=(now-entry)/60 墙钟 (:1240)。故本修复属 L1 数据/报表正确性 (§6.5 先例),
    不改任何 live 下单/平仓行为。假日/收盘时刻复用 holiday_calendar (与
    scheduler_triggers.get_market_phase R-8b 同源): is_us_holiday 跳整休 (只读缓存不触网),
    get_us_close_minutes_et 半日返 780(13:00) 否则 960(16:00), 取值失败兜底 960。
    """
    try:
        if ET:
            start = start_dt.astimezone(ET)
            end = end_dt.astimezone(ET)
        else:
            start = start_dt
            end = end_dt

        from app.utils.holiday_calendar import get_holiday_calendar, get_us_close_minutes_et
        _cal = get_holiday_calendar()

        hours = 0.0
        current = start
        while current < end:
            if current.weekday() >= 5:
                days_ahead = 7 - current.weekday()
                current = (current + timedelta(days=days_ahead)).replace(hour=9, minute=30, second=0, microsecond=0)
                continue
            # [RFC-171 §9] 假日整休 → 不计交易小时 (逐日推进, 与周末同处理, 保证收敛)
            try:
                if _cal.is_us_holiday(current.date()):
                    current = (current + timedelta(days=1)).replace(hour=9, minute=30, second=0, microsecond=0)
                    continue
            except Exception as _cal_err:
                # 日历异常降级: 保留原行为(按工作日计), 不阻断报表
                logger.warning("[ExitMonitor] 假日日历查询异常 (降级按工作日计): %s", _cal_err, exc_info=True)
            # [RFC-171 §9] 半日市动态收盘 (13:00), 常规 16:00; 取值失败兜底 960
            _close_mins = 16 * 60
            try:
                _close_mins = int(get_us_close_minutes_et(current.date()))
            except Exception:
                _close_mins = 16 * 60
            day_open = current.replace(hour=9, minute=30, second=0, microsecond=0)
            day_close = current.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=_close_mins)
            session_start = max(current, day_open)
            session_end = min(end, day_close)
            if session_end > session_start:
                hours += (session_end - session_start).total_seconds() / 3600.0
            current = (current + timedelta(days=1)).replace(hour=9, minute=30, second=0, microsecond=0)
            if current > end:
                break
        return hours
    except Exception:
        return (end_dt - start_dt).total_seconds() / 3600.0


def is_us_market_open() -> bool:
    """判断美股是否在交易时段 (美东 09:30-16:00, 含节假日检查)

    P2' 修复 (2026-05-26): 原实现无节假日检查，Memorial Day 等假日会误触发退出逻辑。
    现在统一调用 holiday_calendar，与 scheduler_triggers 保持一致。
    """
    try:
        # 2026-09-21 全链路复查修复 (P1): 原 ET=None fallback 用服务器 CST 墙钟,
        # 09:30-16:00 ET 窗口判断会整体错位 (时区病灶)。统一走 app.utils.timezone
        # 的 now_et() (pytz/zoneinfo/fixed-offset 三级 fallback), 不再裸 datetime.now()。
        now_et = _now_et()
        if now_et.weekday() >= 5:
            return False
        # 节假日检查 — 统一入口
        try:
            from app.utils.holiday_calendar import get_holiday_calendar
            if get_holiday_calendar().is_us_holiday(now_et.date()):
                return False
        except Exception as _silent_e:
            # DEB-20260904 #190: 节假日查询异常 fail-closed (旧逻辑吞异常后继续
            # 走时间窗 → 节假日被当成交易日); 与外层异常分支口径一致
            logger.warning(f"[is_us_market_open] 节假日查询异常, 保守返回False: {_silent_e}")
            return False
        t = now_et.hour * 60 + now_et.minute
        # DEB-20260904 #190: 960=16:00 已收盘, 改为 t<960 不含收盘分钟
        return 570 <= t < 960
    except Exception as e:
        # P0 修复 (2026-05-28): fail-closed 而非 fail-open
        # 旧行为: 异常返回 True(假设市场开) → 周末/假日可能提交退出订单, 面临跳空风险
        # 新行为: 异常返回 False(保守跳过), 记录 WARNING 便于排查
        logger.warning(f"[is_us_market_open] 判断异常, 保守返回False: {e}")
        return False


# ============================================================
#  退出检查器
# ============================================================

class ExitMonitor:
    """
    持仓退出监控器 (单例)

    持仓退出检查逻辑，适配主进程环境：
    - 使用共享 quote_ctx 获取价格/ATR
    - 直接操作 PositionStore (内存)
    - 实时更新 position.trail_state
    """

    SCAN_INTERVAL_SECONDS = 60  # 优化 (2026-05-03 P2): 从 30s 延长到 60s, 降低假触发率
    COOLDOWN_SECONDS = 120  # 防振荡 (从60→120, 防止DIA 63s双重退出复发)

    # P0 (2026-06-16): FLAT_ALL 锁存 — 触发后 30 分钟内不重复触发
    # 根因: 6/15 实盘 FLAT_ALL 触发 95 次 (21:30~23:00), 因平仓失败后每 tick 重触发
    FLAT_ALL_COOLDOWN_SECONDS = 1800  # 30 分钟
    WARN_COOLDOWN_SECONDS = 300  # 5 分钟 — 防止 WARN 级别每 tick 重复告警
    REDUCE_50_COOLDOWN_SECONDS = 300  # 5 分钟 — 防止 REDUCE_50 每 tick 重触发 (与 FLAT_ALL 同构)
    # DEB-20260903 #108: ATR 刷新失败路径的缓存最大年龄 — 超过则不再复用旧值
    #   (原无上限, 持续失败时过期 ATR 被无限期复用 → 止损位偏离实际波动)
    ATR_FAIL_CACHE_MAX_AGE_SECONDS = 3600  # 1 小时

    def __init__(self):
        self._atr_cache: Dict[str, Dict] = {}  # {symbol: {date, value}}
        self._vix_cached: Optional[float] = None  # VIX 缓存 (5min TTL)
        self._vix_ts: float = 0.0
        self._quote_ctx = None
        self._initialized = False
        self._exit_cooldowns: Dict[str, float] = {}  # {symbol: last_exit_timestamp} 类级别冷却，防position对象重建后trail_state丢失
        # P0 (2026-06-16): FLAT_ALL 锁存时间戳
        self._flat_all_last_triggered_ts: float = 0.0
        self._warn_last_triggered_ts: float = 0.0  # 2026-06-30: WARN 冷却
        self._reduce_50_last_triggered_ts: float = 0.0  # REDUCE_50 冷却
        # FLAT_ALL 空仓段去重: tripped 长期存续且 managed 为空时每轮 2 条 CRITICAL 空转
        # (实测 2026-11-24 共 1231 轮), 改为每状态段一条 WARNING
        self._flat_all_empty_episode_notified: bool = False
        # 接近止损预警去重: {symbol: last_alert_ts}
        self._approaching_stop_alerts: Dict[str, float] = {}
        # Task #24 (2026-05-27): 财报退出去重集合，防止同一标的在同一批财报计划下被重复触发
        self._earnings_exit_handled: set = set()
        # 成本模型（可选；注入失败则 cost_bps=0，退化为无 buffer）
        self._cost_model = None
        if _COST_MODEL_AVAILABLE:
            try:
                self._cost_model = CostModel(CostModelConfig())
            except Exception as e:
                logger.debug(f"[ExitMonitor] CostModel 初始化失败，将退化为无 cost_buffer: {e}")
                self._cost_model = None

        # P0 修复 (2026-05-31): Cache exit policy to avoid 300+ instantiations per minute
        try:
            from app.risk.exit_policy_guardian import ExitPolicyGuardian
            self._exit_policy_guardian = ExitPolicyGuardian()
            self._exit_policy_guardian.load()
            self._cached_exit_policy = self._exit_policy_guardian.policy or {}
        except Exception as e:
            logger.debug(f"[ExitMonitor] Failed to load exit policy in __init__: {e}")
            self._cached_exit_policy = {}

        # Phase 3 (2026-05-31): 从 exit_policy.yaml 读取调度参数 (覆盖类常量, 实现外部化)
        self._reload_exit_monitor_params()

        # Phase 3 (2026-05-31): EarningsGuard 注入 (ExitRuleDispatcher shadow 已删除 2026-06-25, use_unified_dispatcher=false)
        self._earnings_guard_phase3 = None
        self._init_phase3_components()

        # Task #19: 初始化退出规则实例 (注入 monitor 引用以复用 ATR/VIX/cost_model)
        # 注意: 顺序决定了规则在 scan_positions 中的遍历顺序;
        #       Pre-Close 仍由编排器单独优先处理 (不参与质量评分竞争)
        self._rule_scale_out = ScaleOutRule(self)
        self._rule_trailing_stop = TrailingStopRule(self)
        self._rule_pre_close = PreCloseExitRule(self)

        # Task #48 (2026-05-28): 退出规则优先级注册表 (渐进式引入)
        # 现阶段作为“辅助入口”使用: scan_positions 的主流程仍走原逐条检查逻辑 +
        # ExitQualityScorer 质量评分; 但优先级与互斥关系已被编码化在 ExitRuleRegistry 中,
        # 后续可逐步将 _check_xxx 包装为 checker 注册进去, 完成全量切换。
        self._rule_registry = ExitRuleRegistry()
        self._rule_registry.register(
            "pre_close",
            lambda pos, md, ts, pg: self._check_pre_close_exit(
                pos, md.get("current_price"), md.get("effective_atr", 0.0),
                ts, md.get("direction"), pg,
            ),
        )
        self._rule_registry.register(
            "trailing_stop",
            lambda pos, md, ts, pg: self._check_trailing_stop(
                pos, md.get("current_price"), md.get("entry_price"),
                md.get("effective_atr", 0.0), md.get("profit_atr_signed", 0.0),
                ts, md.get("now_ts"), md.get("direction"), pg,
            ),
        )
        self._rule_registry.register(
            "scale_out",
            lambda pos, md, ts, pg: self._check_scale_out(
                pos, md.get("current_price"), ts, md.get("direction"), market_data=md,
            ),
        )

        # [P0 2026-06-13] 读取 exit_policy.yaml enabled 字段，禁用 yaml 中标记为 false 的规则
        # ⚠️ 已知不一致 (2026-06-20): trailing_stop 规则在 exit_rules 无对应 yaml key。
        #   - Dispatcher 主路径要求显式 enabled (缺省=禁用) → 跳过 trailing_stop
        #   - Registry 内层路径此处缺省=不禁用 → trailing_stop 仅靠此路径存活
        #   trailing_stop 即 ATR 硬止损 (compute_stop_lines), 故此处保持"缺省=启用"语义
        #   切勿改为"缺省=禁用", 否则会关掉实盘 ATR 止损。根因修复(让 dispatcher 也跑
        #   trailing_stop) 属架构变更, 见 docs/ARCHITECTURE.md 已知问题。
        _exit_rules_cfg = self._cached_exit_policy.get("exit_rules", {}) if hasattr(self, "_cached_exit_policy") else {}
        for _rule_name in list(self._rule_registry._enabled_rules):
            _rule_cfg = _exit_rules_cfg.get(_rule_name, {})
            if not isinstance(_rule_cfg, dict) or "enabled" not in _rule_cfg:
                # missing key = 仍启用 (维持现状), 但显式告警让不一致可观测
                logger.warning(
                    f"[ExitRuleRegistry] {_rule_name} 无 exit_rules.<name>.enabled 配置, "
                    f"按现状保持启用 (注意: 删除其 yaml key 不会禁用此规则)"
                )
                continue
            if _rule_cfg.get("enabled") is False:
                self._rule_registry.disable(_rule_name)
                logger.info(f"[ExitRuleRegistry] {_rule_name} disabled by exit_policy.yaml (enabled=false)")

        logger.info(
            f"\u2705 [ExitRuleRegistry] \u521d\u59cb\u5316\u5b8c\u6210, \u542f\u7528\u89c4\u5219(\u6309\u4f18\u5148\u7ea7): "
            f"{self._rule_registry.list_enabled()}"
        )

        # Task #53 (2026-05-28): Feature Flag 与 ExitRuleContext
        # use_exit_registry=True 时, scan_positions 走新的 Registry 路径;
        # 异常时可自动 fallback 到 _check_via_legacy (逐条检查).
        self._exit_context = ExitRuleContext(
            cooldown_sec=float(self.COOLDOWN_SECONDS),
            min_hold_minutes=float(getattr(self, "_min_hold_minutes_cfg", 10.0)),
        )
        self._use_registry, self._registry_fallback_on_error = self._load_registry_flags()
        logger.info(
            f"\u2705 [ExitMonitor] use_exit_registry={self._use_registry}, "
            f"registry_fallback_on_error={self._registry_fallback_on_error}"
        )

    def _load_registry_flags(self) -> tuple:
        """从配置读取 Registry Feature Flag (Task #53)

        Returns:
            (use_registry, fallback_on_error)
        """
        use_registry = True
        fallback = True
        try:
            from app.core.config_container import get_config
            cfg = get_config()
            if cfg is not None:
                use_registry = bool(cfg.get_dotted("exit_policy.use_exit_registry", True))
                fallback = bool(cfg.get_dotted("exit_policy.registry_fallback_on_error", True))
        except Exception as e:
            # WARNING 而非 DEBUG (2026-08-28 D3): 这两个开关决定全部持仓用哪套退出引擎
            # (Registry vs legacy 逐条, 后者含 Registry 没有的 time_exit)。LOG_LEVEL=INFO
            # 下 debug 永久不可见 ⇒ 配置读取坏掉时会静默按默认值跑, 事后无从判断哪套在生效。
            # 键已于 2026-08-28 在 unified_config.yaml::exit_policy 显式声明 (值=此处默认)。
            logger.warning(f"[ExitMonitor] 读取 Registry Feature Flag 失败, 使用默认: {e}")
        return use_registry, fallback

    # ============================================================
    # Phase 3 (2026-05-31): 退出参数外部化 + ExitRuleDispatcher 影子模式
    # ============================================================

    def _load_exit_policy_dict(self) -> Dict[str, Any]:
        """Return cached exit policy (loaded once in __init__)"""
        return self._cached_exit_policy

    def _reload_exit_monitor_params(self):
        """从 exit_policy.yaml::exit_monitor 读取调度参数 (Phase 3 外部化)"""
        try:
            policy = self._load_exit_policy_dict()
            em_cfg = (policy.get("exit_monitor") or {}) if policy else {}
            scan = float(em_cfg.get("scan_interval_seconds", self.SCAN_INTERVAL_SECONDS))
            cooldown = float(em_cfg.get("cooldown_seconds", self.COOLDOWN_SECONDS))
            min_hold = float(em_cfg.get("min_hold_minutes", 10))
            # 使用实例字段覆盖类常量 (向后兼容, 不修改调用点)
            self.SCAN_INTERVAL_SECONDS = scan
            self.COOLDOWN_SECONDS = cooldown
            self._min_hold_minutes_cfg = min_hold
        except Exception as e:
            logger.debug(f"[ExitMonitor] _reload_exit_monitor_params 失败 (使用默认): {e}")
            self._min_hold_minutes_cfg = 10.0

    def _init_phase3_components(self):
        """初始化 EarningsGuard (Phase 3 ATR 数学保护). ExitRuleDispatcher shadow 已删除."""
        try:
            from app.risk.earnings_guard import get_earnings_guard
            policy = self._load_exit_policy_dict()
            eg_cfg = (policy.get("exit_rules") or {}).get("earnings_guard", {}) or {}
            self._earnings_guard_phase3 = get_earnings_guard(config=eg_cfg)
        except Exception as e:
            logger.debug(f"[ExitMonitor] EarningsGuard (Phase 3) 初始化失败: {e}")
            self._earnings_guard_phase3 = None

    def _has_exit_record(self, symbol: str, exit_reason: str, max_minutes: int = 1440) -> bool:
        """
        P1 修复 (2026-05-01): 检查该标的是否在指定时间内已有相同原因的退出记录
        
        防止因服务重启/状态不一致导致的重复退出和重复交易记录。
        """
        try:
            import sqlite3, os
            from app.core.db_utils import get_main_db
            db_path = str(get_main_db())
            if not os.path.exists(db_path):
                return False
            conn = safe_sqlite_connect(db_path)
            cursor = conn.cursor()
            cutoff = (_now_et() - __import__('datetime', fromlist=['timedelta']).timedelta(minutes=max_minutes)).isoformat()
            cursor.execute(
                "SELECT COUNT(*) FROM trade_records WHERE symbol=? AND exit_reason=? AND exit_time > ?",
                (symbol, exit_reason, cutoff)
            )
            count = cursor.fetchone()[0]
            conn.close()
            return count > 0
        except Exception as e:
            # DEB-20260903 #104: 原 fail-safe=True 导致 DB 写入异常后仓位永远无法重试退出
            # 改为 fail-open (False): 允许重试平仓。若平仓实际已执行, broker 会拒绝重复平仓;
            # 若 DB 恢复, 下次 scan 会通过正常路径检测到退出记录。
            logger.critical(
                f"[exit_monitor] _has_exit_record DB查询异常 (fail-open, 允许重试): {e} — "
                f"若首次平仓未实际执行但 DB 写入失败, 此修改确保仓位不被永久滞留"
            )
            return False

    def initialize(self, quote_ctx=None):
        """初始化工具"""
        if self._initialized:
            return
        self._quote_ctx = quote_ctx
        self._initialized = True
        logger.info("📊 ExitMonitor 已初始化 (ExitMonitor 已就绪)")

        # P0 修复 (2026-05-27): 启动时打印实际生效的止损参数，便于审计配置-代码一致性
        self._log_effective_stop_loss_params()
        # P0 (2026-05-27): R/R ratio 安全校验 — 任何退出规则 R/R<1.0 时告警
        self._validate_rr_ratios()

    def update_quote_ctx(self, quote_ctx):
        """更新行情上下文 (重连后调用)"""
        self._quote_ctx = quote_ctx

    def _log_effective_stop_loss_params(self):
        """P0 (2026-05-27): 启动时打印实际生效的止损参数，便于审计配置-代码一致性"""
        try:
            # 1. exit_policy.yaml 参数 (正股 ATR 止损)
            from app.risk.exit_policy_guardian import ExitPolicyGuardian
            guardian = ExitPolicyGuardian()
            policy = guardian.policy if hasattr(guardian, 'policy') else {}
            rules = policy.get("exit_rules", {})
            atr_stop_cfg = rules.get("atr_stop", {})
            stock_max_loss = atr_stop_cfg.get("max_loss_pct", 15.0)
            short_overrides = policy.get("short_overrides", {})
            short_max_loss = short_overrides.get("max_loss_pct", 10.0)

            # 2. 期权止损参数 (unified_config.yaml)
            try:
                from app.core.config_container import get_config
                opt_cfg = get_config().get_section("options", {})
                option_stop_loss_pct = opt_cfg.get("stop_loss_pct", -0.30)
            except Exception:
                option_stop_loss_pct = -0.30

            # 3. Day Trade Mode 参数
            dt_cfg = policy.get("day_trade_mode", {})
            dt_initial = dt_cfg.get("initial_stop", {})
            dt_max_loss = dt_initial.get("max_loss_pct", 5.0)
            dt_atr_mult = dt_initial.get("atr_multiplier", 1.5)

            logger.info(
                f"✅ [ExitMonitor 止损参数校验] "
                f"正股硬止损: -{stock_max_loss}% | "
                f"做空硬止损: -{short_max_loss}% | "
                f"期权止损: {option_stop_loss_pct*100:.0f}% | "
                f"DayTrade止损: -{dt_max_loss}% (ATR {dt_atr_mult}x)"
            )

            # 一致性警告: 检查代码默认值与配置值是否匹配
            from app.risk.option_risk_monitor import OptionRiskConfig
            code_default = OptionRiskConfig.stop_loss_premium_pct
            config_value = abs(option_stop_loss_pct)
            if abs(code_default - config_value) > 0.01:
                logger.warning(
                    f"⚠️ [止损配置不一致] OptionRiskConfig.stop_loss_premium_pct="
                    f"{code_default:.0%} vs unified_config options.stop_loss_pct="
                    f"{option_stop_loss_pct:.0%}，请检查配置文件"
                )
        except Exception as e:
            logger.warning(f"[ExitMonitor] 止损参数校验失败 (不影响运行): {e}")

    def _validate_rr_ratios(self):
        """P0 (2026-05-27): 退出规则 R/R ratio 安全校验

        遍历所有退出规则, 计算 Reward/Risk ratio。
        如果任何规则的 R/R < 1.0, 打印 WARNING 日志告警。
        负期望值策略在数学上长期必亏 (亏损概率 > 盈利概率)。
        """
        try:
            from app.risk.exit_policy_guardian import ExitPolicyGuardian
            guardian = ExitPolicyGuardian()
            policy = guardian.policy if hasattr(guardian, 'policy') else {}

            checks = []  # [(rule_name, tp_pct, sl_pct, rr_ratio)]

            # 1. Day Trade Mode LONG
            dt_cfg = policy.get("day_trade_mode", {})
            if dt_cfg.get("enabled", True):
                init_stop = dt_cfg.get("initial_stop", {})
                sl_pct = float(init_stop.get("max_loss_pct", 5.0))
                tp_cfg = dt_cfg.get("take_profit", {})
                tp1_pct = float(tp_cfg.get("tier_1", {}).get("profit_pct", 2.0))
                rr = tp1_pct / sl_pct if sl_pct > 0 else 0
                checks.append(("DayTrade_LONG_Tier1", tp1_pct, sl_pct, rr))

                # Day Trade Mode SHORT
                short_cfg = dt_cfg.get("short", {})
                short_sl = float(short_cfg.get("max_loss_pct", 4.0))
                short_tp1 = float(short_cfg.get("take_profit_tier_1", 1.5))
                short_rr = short_tp1 / short_sl if short_sl > 0 else 0
                checks.append(("DayTrade_SHORT_Tier1", short_tp1, short_sl, short_rr))

            # 2. Dynamic Exit (unified_config default)
            try:
                from app.core.config_container import get_config
                dyn_cfg = get_config().get_section("dynamic_exit", {}).get("default", {})
                dyn_sl = abs(float(dyn_cfg.get("stop_loss", -0.045))) * 100
                dyn_tp = abs(float(dyn_cfg.get("take_profit", 0.025))) * 100
                dyn_rr = dyn_tp / dyn_sl if dyn_sl > 0 else 0
                checks.append(("DynamicExit_default", dyn_tp, dyn_sl, dyn_rr))
            except Exception as _silent_e:
                logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")

            # 输出校验结果
            has_warning = False
            for rule_name, tp, sl, rr in checks:
                if rr < 1.0:
                    logger.warning(
                        f"⚠️ WARNING: {rule_name} exit rule R/R={rr:.2f} < 1.0, "
                        f"negative expected value (TP={tp:.1f}%, SL={sl:.1f}%). "
                        f"R/R ratio < 1.0, mathematically unprofitable long-term."
                    )
                    has_warning = True
                else:
                    logger.info(
                        f"✅ [R/R Check] {rule_name}: R/R={rr:.2f} "
                        f"(TP={tp:.1f}%, SL={sl:.1f}%) — OK"
                    )

            if not has_warning:
                logger.info("✅ [R/R Validation] All exit rules have R/R ≥ 1.0 — positive expected value")

        except Exception as e:
            logger.warning(f"[ExitMonitor] R/R ratio 校验失败 (不影响运行): {e}")

    def _check_portfolio_drawdown(self, positions, get_price_fn) -> str:
        """F17 (2026-05-12): 组合层面止损 — 返回 FLAT_ALL / REDUCE_50 / WARN / None"""
        try:
            from app.core.config_container import get_config
            cfg = get_config()
            warn_pct = cfg.get_dotted("risk.portfolio.warn_drawdown_pct", 0.02)
            reduce_pct = cfg.get_dotted("risk.portfolio.reduce_drawdown_pct", 0.025)
            stop_pct = cfg.get_dotted("risk.portfolio.stop_drawdown_pct", 0.03)
        except Exception:
            warn_pct, reduce_pct, stop_pct = 0.02, 0.025, 0.03

        total_pnl = 0.0
        _pnl_errors = 0  # DEB-20260903 #105: 追踪取价异常数, 防止回撤低估
        for p in positions:
            try:
                price = get_price_fn(p.symbol)
                # DEB-20260904 #191: price 0/None 此前静默跳过 → 该仓从回撤中消失,
                # 计入 _pnl_errors 让 #105 的低估告警能触发
                if not (price and price > 0):
                    _pnl_errors += 1
                    logger.critical(
                        f"[退出监控·P0] {p.symbol} 取价无效 ({price}), "
                        f"该仓未计入组合回撤, 回撤可能被低估"
                    )
                    continue
                # DEB-20260904 #191: 方向判定同时兼容 Direction 枚举与纯字符串.
                # 旧写法 getattr(p.direction,'value','LONG') 在 direction 是纯 str
                # 'SHORT' 时取不到 .value → 默认 'LONG' → 空头盈亏方向算反
                _d = getattr(p, 'direction', None)
                _dv = getattr(_d, 'value', _d)
                if str(_dv).upper() == 'SHORT':
                    total_pnl += (p.avg_entry_price - price) * getattr(p, 'size', 0)
                else:
                    total_pnl += (price - p.avg_entry_price) * getattr(p, 'size', 0)
            except Exception as _silent_e:
                _pnl_errors += 1
                logger.critical(f"[退出监控·P0] 组合PnL计算异常，回撤检测可能失效: {_silent_e}", exc_info=True)

        # DEB-20260903 #105: 取价异常时回撤数据不完整, 显性告警
        if _pnl_errors > 0:
            logger.critical(
                f"[退出监控·P0] 组合PnL有 {_pnl_errors}/{len(positions)} 个仓位取价异常, "
                f"回撤检测基于不完整数据, 实际回撤可能被低估"
            )

        # P0 修复 (2026-05-28): 使用账户净值作为回撤分母，而非持仓成本
        # 旧行为: total_cost 作为分母 → 半仓时回撤被放大 2 倍，误触发 REDUCE/FLAT
        # 新行为: 优先用 capital_safety.current_equity; 不可用时降级到 total_cost
        equity = 0.0
        try:
            from app.risk.capital_safety import get_capital_safety_system
            equity = float(get_capital_safety_system()._state.current_equity or 0)
        except Exception:
            pass

        total_cost = sum(getattr(p, 'avg_entry_price', 0) * getattr(p, 'size', 0) for p in positions)
        denominator = equity if equity > 0 else total_cost
        if denominator <= 0:
            return None
        drawdown = -total_pnl / denominator

        # 2026-07-02: 保存 managed-only drawdown (在 broker override 之前)
        # 用于 REDUCE_50/WARN — 只看 managed 仓位, 不受 manual 仓位影响
        _managed_drawdown = drawdown

        # P0 (2026-06-14): 账户级回撤补充检查 — 含手动仓的 broker 真实浮亏
        # 原问题: total_pnl 只算 managed 仓位, 手动大仓位亏损不触发 FLAT_ALL
        # 修复: 额外查 broker unrealized PnL, 如果账户级回撤超限也触发 FLAT_ALL
        # 注意: broker_drawdown 仅用于 FLAT_ALL, 不用于 REDUCE_50 (会死循环)
        _broker_drawdown = 0.0
        try:
            from app.risk.capital_safety import get_capital_safety_system
            _cs = get_capital_safety_system()
            _cs_equity = float(_cs._state.current_equity or 0)
            _cs_peak = float(_cs._state.peak_equity or _cs_equity)
            if _cs_peak > 0 and _cs_equity > 0:
                _broker_drawdown = (_cs_peak - _cs_equity) / _cs_peak
                if _broker_drawdown > drawdown:
                    # 空 managed 集时段内每轮重复, 降为 debug; 有仓时保持 INFO 遥测
                    _bd_log = logger.info if positions else logger.debug
                    _bd_log(
                        f"[组合止损·账户级] broker_drawdown={_broker_drawdown*100:.2f}% "
                        f"> managed_drawdown={_managed_drawdown*100:.2f}%, FLAT_ALL用账户级"
                    )
                    drawdown = _broker_drawdown  # drawdown 用于 FLAT_ALL 判断
        except Exception as _bd_err:
            logger.debug(f"[组合止损·账户级] 检查跳过: {_bd_err}")

        action = None
        if drawdown >= stop_pct:  # FLAT_ALL: 用 max(managed, broker)
            action = "FLAT_ALL"
        elif _managed_drawdown >= reduce_pct:  # REDUCE_50: 只看 managed 仓位
            action = "REDUCE_50"
        elif _managed_drawdown >= warn_pct:  # WARN: 只看 managed 仓位
            action = "WARN"

        # P0-3 (2026-05-19): 触发时打印具体浮亏 + 持仓清单, 便于追溯
        # 空 managed 集的 FLAT_ALL 由执行分支按状态段告警一次, 此处不再每轮重复
        if action is not None and not (action == "FLAT_ALL" and not positions):
            try:
                detail = ", ".join(
                    f"{getattr(p,'symbol','?')}@{getattr(p,'avg_entry_price',0):.2f}×{int(getattr(p,'size',0))}"
                    for p in positions
                )
                logger.warning(
                    f"[组合止损·trigger] action={action} drawdown={drawdown*100:+.2f}% "
                    f"equity=${equity:.0f} total_cost=${total_cost:.0f} total_pnl=${total_pnl:+.0f} positions=[{detail}]"
                )
                # 2026-12-12 UBER 事件修复 C: FLAT_ALL 硬停经 hub 推送 (原仅日志,
                # 用户看不到触发)。kimi 审查修复: hub dedup TTL 仅 60s, 30min 桶 key
                # 不构成真去重 → 实例级 30min 节流 (与冷却锁存同节奏); 异常隔离。
                if action == "FLAT_ALL" and positions:
                    _now_push = time.time()
                    if _now_push - getattr(self, "_flat_all_push_ts", 0.0) >= 1800:
                        self._flat_all_push_ts = _now_push
                        try:
                            from app.push import get_push_hub, PushMessage, Level, Category
                            get_push_hub().push(PushMessage(
                                title="🚨 组合止损 FLAT_ALL 触发",
                                body=(f"回撤 {drawdown*100:+.2f}% | 净值 ${equity:.0f} | "
                                      f"持仓浮亏 ${total_pnl:+.0f}\n全平: {detail}"),
                                level=Level.HIGH, category=Category.RISK_ALERT,
                                dedup_key=f"portfolio:flat_all:{int(_now_push)}"))
                        except Exception as _push_e:
                            logger.warning(f"[组合止损] FLAT_ALL 推送失败 (不影响平仓): {_push_e}", exc_info=True)
            except Exception as _silent_e:
                logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")
        return action

    # ============================================================
    #  仓位归属判定助手 (P0 SSOT 2026-05-28)
    # ============================================================

    @staticmethod
    def _is_orb_position(position) -> bool:
        """判断仓位是否属于 ORB 策略 (由 ORBEngine._monitor_exits 自管退出)

        P0 (2026-06-07): 主线 ExitMonitor 不得干预 ORB 仓位 —
        ORB 有独立的退出栈 (ORBExitStack) 和 5秒轮询 daemon,
        两套退出引擎并行扫同一仓位会导致归因混乱和双重平仓。

        判定: owner_strategy 以 'orb_' 开头 (orb_engine / orb_pipeline)
        """
        try:
            _owner = (getattr(position, 'owner_strategy', '') or '').lower()
            if _owner.startswith('orb_'):
                return True
            meta = getattr(position, 'metadata', None) or {}
            if isinstance(meta, dict):
                if meta.get("source") == "orb" or meta.get("strategy", "").startswith("orb"):
                    return True
        except Exception:
            return False
        return False

    # Broker-first (2026-06-03): broker-synced 仓位统一进入退出监控
    # 双重平仓防护下沉到 _close_position 的持仓校验

    # ============================================================
    #  核心：扫描所有持仓
    # ============================================================

    def scan_positions(self, positions: List, get_price_fn, execute_close_fn, policy_guardian=None, earnings_guard=None) -> List[Dict]:
        """
        扫描所有持仓，检查是否需要平仓

        Args:
            positions: Position 对象列表 (来自 PositionStore.all())
            get_price_fn: (symbol) -> float  获取实时价格
            execute_close_fn: (position, reason_dict) -> bool  执行平仓
            policy_guardian: ExitPolicyGuardian 实例 (可选)
            earnings_guard: EarningsRiskGuard 实例 (可选)

        Returns:
            已平仓的持仓列表
        """
        closed = []
        now_ts = time.time()
        # P0 修复 (2026-05-31): 用美东时间作为日期 key, 避免 CST 跨日错位
        today = _now_et().strftime('%Y-%m-%d')

        # ── 幻方 P2 (2026-05-01): session-aware ATR ──
        # 一个 session_vol_ratio 影响全部 5 条退出规则
        # effective_atr = atr × ratio → 高波动时段 ATR 自动放大, 所有止损自动放宽
        kernel = get_shared_kernel()
        current_session = kernel.get_current_session()
        current_session_ratio = kernel.get_session_vol_ratio(current_session)

        # ── P2 (2026-05-18): 组合止损仅针对系统管理的仓位 ──
        # futu_sync 仓位不参与组合止损计算，避免幽灵仓触发误杀
        # P0-3 修复 (2026-05-19): 双重过滤 (managed AND not protected) + 显式排除 ghost.
        # 5/18 ARM 紊乱: WARN×23 + REDUCE×3 + FLAT_ALL×7 在 PROTECTED 仓位上误触发,
        # 根因是 import fallback `lambda p: True` 一旦触发, 所有 PROTECTED 全进 portfolio.
        try:
            from app.positions import is_strategy_managed, is_protected
        except Exception as _ie:
            logger.error(
                f"[组合止损·安全降级] is_strategy_managed/is_protected 导入失败 ({_ie}), "
                f"为防误杀 PROTECTED 仓位, 本轮 portfolio_drawdown 跳过"
            )
            is_strategy_managed = lambda p: False  # P0-3: 安全侧默认 — 失败时跳过整段, 不误杀
            is_protected = lambda p: True
        managed_positions = []

        # ── R-7c (2026-08-23 DEB-20260823): Playbook 仓在源头剔除 ──
        # 组合层止损 FLAT_ALL(:719)/REDUCE_50(:750) 直接迭代 managed_positions 调
        # execute_close_fn, 而 playbook 排他性闸门 _pb_check_em 在 :882 的逐仓循环里 ——
        # 位于组合层之后, 故那两条路径结构性绕过闸门, 只剩 order_executor._close_position
        # 的兜底 (R-7b 前该兜底还是 fail-open). 此处在源头过滤, 使组合层与逐仓层共享
        # 同一份已剔除 playbook 的集合, 从结构上消除双线管理可能, 而非再加一道拦截.
        _pb_filter_ok = True
        try:
            from app.playbook.pipeline import (
                load_playbook_open_symbols as _pb_load_r7,
                playbook_open_check as _pb_chk_r7,
            )
            _pb_syms_r7 = _pb_load_r7()
        except Exception as _pb_imp_err:
            # 与上方 is_strategy_managed 导入失败的安全降级同构: 宁可整段跳过, 不误杀
            _pb_filter_ok = False
            logger.error(
                f"[组合止损·安全降级] playbook 护栏导入失败 ({_pb_imp_err}), "
                f"为防误平 Playbook 仓, 本轮 portfolio_drawdown 跳过"
            )

        for p in positions:
            try:
                # 显式排除 ghost (Reconciler 标记的 metadata.is_ghost)
                _meta = getattr(p, 'metadata', None) or {}
                if _meta.get('is_ghost'):
                    continue
                # 显式排除待平仓的位置 (避免重复触发)
                if _meta.get('_pending_close'):
                    continue
                # R-7c: Playbook 自管仓不进 managed_positions (组合层/逐仓层统一口径)
                if _pb_filter_ok and _pb_chk_r7(p.symbol, _pb_syms_r7):
                    continue
                # 幽灵仓过滤已由 PositionStore.managed() SSOT 网关统一处理 (2026-06-16)
                # 消费者无需各自过滤 stale_not_in_broker / is_anomalous
                # 源头隔离 (2026-06-11): is_strategy_managed() 基于 metadata.source 判断
                # MANUAL/LEGACY/UNKNOWN → PROTECTED → 自动排除, 无需额外 DB 查询
                if is_strategy_managed(p) and not is_protected(p):
                    managed_positions.append(p)
            except Exception:
                continue  # 单仓位异常不阻断整体扫描

        # ── F17 (2026-05-12): 组合层面止损 ──
        # 在单仓位扫描之前, 先检查组合整体亏损
        # R-7c: 护栏导入失败时整段跳过 (managed_positions 未剔 playbook, 不可交给组合层)
        portfolio_action = self._check_portfolio_drawdown(managed_positions, get_price_fn) \
            if _pb_filter_ok else None
        if portfolio_action == "FLAT_ALL":
            # P0 (2026-06-16): FLAT_ALL 锁存 — 30 分钟内不重复触发
            # 根因: 6/15 实盘 FLAT_ALL 触发 95 次, 平仓失败后每 tick 重触发形成死循环
            _elapsed = time.time() - self._flat_all_last_triggered_ts
            if self._flat_all_last_triggered_ts > 0 and _elapsed < self.FLAT_ALL_COOLDOWN_SECONDS:
                _remaining = int(self.FLAT_ALL_COOLDOWN_SECONDS - _elapsed)
                logger.warning(
                    f"[组合止损·锁存] FLAT_ALL 已在 {_elapsed:.0f}s 前触发, "
                    f"冷却中 (剩余 {_remaining}s), 跳过重复触发"
                )
                portfolio_action = None  # 降级为不执行

        if portfolio_action != "FLAT_ALL":
            self._flat_all_empty_episode_notified = False

        if portfolio_action == "FLAT_ALL":
            if not managed_positions:
                # 账户级回撤超限但无可平的 legacy managed 仓 (Playbook 自管仓经 R-7c 排除)。
                # 平仓/冷却/返回值语义与旧实现一致 (旧实现也是空循环后 return []),
                # 仅把每轮 2 条 CRITICAL 降为每状态段一条 WARNING。
                if not self._flat_all_empty_episode_notified:
                    self._flat_all_empty_episode_notified = True
                    logger.warning(
                        "[组合止损] FLAT_ALL 触发但 managed 持仓为空, 无可平对象 "
                        "(Playbook 自管仓不在本层); 本状态段仅告警一次, "
                        "持仓恢复或回撤解除后重新计段"
                    )
                return closed
            self._flat_all_empty_episode_notified = False
            logger.critical("[组合止损] 触发 FLAT_ALL, 全平所有持仓")
            _flat_fail = 0
            for p in managed_positions:
                try:
                    _cur = get_price_fn(p.symbol)
                    _entry = getattr(p, 'avg_entry_price', 0)
                    _dir = getattr(p, 'direction', None)
                    _dir_str = _dir.value if hasattr(_dir, 'value') else str(_dir) if _dir else 'LONG'
                    _pnl = (_cur - _entry) / _entry if _entry > 0 and isinstance(_cur, (int, float)) else 0.0
                    if _dir_str == 'SHORT': _pnl = -_pnl
                    # DEB-20260904 #192: 只接受显式 True；None/0 不能当成功
                    _ok = execute_close_fn(p, {"reason": "PORTFOLIO_DRAWDOWN_HARD_STOP", "close_ratio": 1.0})
                    if _ok is not True:
                        _flat_fail += 1
                        logger.critical(
                            f"[组合止损] FLAT_ALL 平仓 {p.symbol} 返回失败, "
                            f"不计入已平列表, 下轮将重试"
                        )
                        continue
                    closed.append({"symbol": p.symbol, "reason": "PORTFOLIO_DRAWDOWN_HARD_STOP", "pnl_pct": _pnl})
                except Exception as _e:
                    _flat_fail += 1
                    logger.error(f"[组合止损] 平仓 {p.symbol} 失败: {_e}")
            # DEB-20260904 #192: 冷却锁存改为循环后写入, 且全部失败时不锁存
            # (旧逻辑: 先锁存再平仓 → 全败也被冷却掩盖, 无法重试)
            if managed_positions and _flat_fail == 0 and len(closed) == len(managed_positions):
                self._flat_all_last_triggered_ts = time.time()
            else:
                logger.critical(
                    f"[组合止损] FLAT_ALL {len(managed_positions)} 仓中 "
                    f"{len(closed)} 成功/{_flat_fail} 失败, 不锁存冷却, 下轮继续尝试"
                )
            return closed
        elif portfolio_action == "REDUCE_50":
            # P0 (2026-07-03): REDUCE_50 冷却 — 5 分钟内不重复触发
            # 根因: 7/2 实盘 REDUCE_50 触发 706 次 (22:35~00:07), 每 15s 重触发但仓位未减完
            _reduce_elapsed = time.time() - self._reduce_50_last_triggered_ts
            if self._reduce_50_last_triggered_ts > 0 and _reduce_elapsed < self.REDUCE_50_COOLDOWN_SECONDS:
                _remaining = int(self.REDUCE_50_COOLDOWN_SECONDS - _reduce_elapsed)
                logger.warning(
                    f"[组合止损·锁存] REDUCE_50 已在 {_reduce_elapsed:.0f}s 前触发, "
                    f"冷却中 (剩余 {_remaining}s), 跳过重复触发"
                )
                # 冷却中: 不减仓, 继续执行 per-position 检查 (与 FLAT_ALL 冷却降级一致)
            else:
                logger.warning("[组合止损] 触发 REDUCE_50, 每只减仓 50%")
                # G-07/A7 (2026-09-05 审计): 与 FLAT_ALL (#192 已修版) 对称化。
                #   旧逻辑三处缺陷: ① 先锁存后执行; ② 不检 execute_close_fn 返回值;
                #   ③ 无条件 closed.append。→ 全部减仓失败也记 closed 并被 5min 冷却
                #   掩盖, 下轮不重试 = 组合回撤保护实际失效 (同型代码 #192 只改了 FLAT_ALL)。
                #   修法照抄 FLAT_ALL: 检返回值 (False 不计入) + 锁存移到循环后 + 全败不锁存。
                _reduce_done = 0
                _reduce_fail = 0
                for p in managed_positions:
                    try:
                        # DEB-20260903 #106: 1 股持仓无法减半 (1//2=0, max(1,0)=1 实为全平),
                        #   原 close_qty=1 与 close_ratio=0.5 语义冲突. 明确最小减仓单位:
                        #   size>=2 → 减半(0.5); size==1 → 无法执行 50%, 按全平且 ratio 如实=1.0.
                        _size = getattr(p, 'size', 100)
                        close_qty = max(1, _size // 2)
                        _close_ratio = 0.5 if _size >= 2 else 1.0
                        _cur = get_price_fn(p.symbol)
                        _entry = getattr(p, 'avg_entry_price', 0)
                        _dir = getattr(p, 'direction', None)
                        _dir_str = _dir.value if hasattr(_dir, 'value') else str(_dir) if _dir else 'LONG'
                        _pnl = (_cur - _entry) / _entry if _entry > 0 and isinstance(_cur, (int, float)) else 0.0
                        if _dir_str == 'SHORT': _pnl = -_pnl
                        _ok = execute_close_fn(p, {"reason": "PORTFOLIO_DRAWDOWN_REDUCE", "close_qty": close_qty, "close_ratio": _close_ratio})
                        if _ok is False:
                            _reduce_fail += 1
                            logger.critical(
                                f"[组合止损] REDUCE_50 减仓 {p.symbol} 返回失败, "
                                f"不计入已平列表, 下轮将重试"
                            )
                            continue
                        _reduce_done += 1
                        closed.append({"symbol": p.symbol, "reason": "PORTFOLIO_DRAWDOWN_REDUCE", "pnl_pct": _pnl})
                    except Exception as _e:
                        _reduce_fail += 1
                        logger.error(f"[组合止损] 减仓 {p.symbol} 失败: {_e}")
                # G-07/A7: 锁存改为循环后写入, 且全部失败时不锁存 (与 FLAT_ALL #192 同款)
                if _reduce_done > 0 or _reduce_fail == 0:
                    self._reduce_50_last_triggered_ts = time.time()
                else:
                    logger.critical(
                        f"[组合止损] REDUCE_50 {len(managed_positions)} 仓全部减仓失败, "
                        f"不锁存冷却, 下轮继续尝试"
                    )
                # P0 (2026-06-12): REDUCE_50 后必须 return
                # 根因: 减仓后继续执行 per-position 检查 → 同一标的再触发全平
                # → 两笔卖单同时到达 broker → 可能产生反向仓位 (SNDK 类事故)
                return closed
        elif portfolio_action == "WARN":
            # 2026-06-30: WARN 冷却 — 5分钟内不重复告警 (根因: 每 tick 都WARN, 171次重复)
            _warn_elapsed = time.time() - self._warn_last_triggered_ts
            if self._warn_last_triggered_ts > 0 and _warn_elapsed < self.WARN_COOLDOWN_SECONDS:
                portfolio_action = None  # 降级为不执行
            else:
                self._warn_last_triggered_ts = time.time()
                logger.warning("[组合止损] 触发 WARN 告警")

        # M1 (2026-05-16): 过滤 PROTECTED/FROZEN 仓位 (用户手动仓默认隔离)
        try:
            from app.positions import is_strategy_managed, get_position_source, get_protection_state
            from app.positions.source import PositionSource
        except Exception as _ie:
            # DEB-20260721 C-6: 原 fallback=True 会把手动/保护仓全视为 managed → 可能误平.
            # 对齐 L679 已验证的安全侧模式 (P0-3): 失败时全部跳过, 宁可本轮不管也不误杀.
            logger.error(
                f"[DEM·安全降级] app.positions 导入失败 ({_ie}), "
                f"本轮全部仓位按非托管跳过 (原 fail-open 会误平手动仓)")
            is_strategy_managed = lambda p: False
            get_position_source = lambda p: None
            get_protection_state = lambda p: None
            PositionSource = None

        main_positions = []
        skipped_orb = 0
        skipped_protected = 0
        skipped_broker = 0
        skipped_manual = 0

        _skipped_playbook = 0
        for p in positions:
            # 1. ORB 自管 (P0 2026-06-07: ORBEngine._monitor_exits 独立退出栈)
            if self._is_orb_position(p):
                skipped_orb += 1
                continue
            # 2026-07-09: playbook_sim/live/shadow 仓位由 monitor_playbook_sim_exits 自管退出
            # DEM 不得干预 — 防止 adaptive_pre_close/trailing 等规则双重平仓
            # (position_monitor.py:1272 已跳过 ExitDispatcher 路径, 但 DEM.scan_positions
            #  内部仍有自己的 6 规则 + dispatcher, 必须在此拦截)
            _pb_owner = (getattr(p, 'owner_strategy', '') or '').strip().lower()
            if _pb_owner in ('playbook_sim', 'playbook_live', 'playbook_shadow'):
                _skipped_playbook += 1
                continue
            # Broker-first (2026-06-03): 不再跳过 broker_sync 仓位，全部进入退出监控
            # 双重平仓防护下沉到 _close_position 的执行前持仓校验
            # 2. M1: PROTECTED/FROZEN 由用户管
            try:
                if not is_strategy_managed(p):
                    skipped_protected += 1
                    if PositionSource is not None:
                        _src = get_position_source(p)
                        _ps = get_protection_state(p)
                        logger.info(
                            f"[退出监控·M1·跳过] {p.symbol} source={_src.value if _src else '?'} "
                            f"protection={_ps.value if _ps else '?'} (策略不接管, 用户责任)"
                        )
                    continue
            except Exception:
                # M1 检查异常 → 保守放行 (不阻断)
                pass
            # 3. 源头隔离 (2026-06-11): is_protected() 检查 MANUAL/LEGACY → PROTECTED
            # 替代原来的 DB get_all_manual_symbols() 查询
            if is_protected(p):
                skipped_manual += 1
                continue
            main_positions.append(p)

        if skipped_orb > 0:
            logger.debug(f"[退出监控] 跳过 {skipped_orb} 个 ORB 仓位 (ORBEngine 自管)")
        if skipped_broker > 0:
            logger.info(f"[退出监控·broker_sync] 跳过 {skipped_broker} 个 broker 同步仓位 (防双重平仓)")
        if skipped_protected > 0:
            logger.warning(
                f"[退出监控·M1] 跳过 {skipped_protected} 个 PROTECTED/FROZEN 仓位 "
                f"(默认隔离; takeover 接管: scripts/position_takeover.py)"
            )
        if skipped_manual > 0:
            logger.info(f"[退出监控·manual] 跳过 {skipped_manual} 个 owner=manual 仓位 (web手动/自管)")
        if _skipped_playbook > 0:
            logger.info(f"[退出监控·playbook] 跳过 {_skipped_playbook} 个 playbook 仓位 (monitor_playbook_sim_exits 自管)")

        # P0-2 (2026-05-14): ExitDispatcher 路由 — 按 owner_strategy 选 ExitPolicy
        # Phase A 多数 ExitPolicy 返回 NO_ACTION (兜底走原 6 规则), 但 thesis-driven exit 可在此抢先决断
        try:
            from app.coordinator.exit_dispatcher import get_exit_dispatcher
            _dispatcher = get_exit_dispatcher()
        except Exception:
            _dispatcher = None

        # Phase 1 (2026-05-31): 读取策略隔离 feature flag
        # 开启后，owner_strategy 为空 / 'unknown' 的仓位不会被退出监控处置，
        # 避免跨策略双写入者误平其他策略仓位。
        try:
            from app.core.config_container import get_config
            _strict_owner = bool(get_config().get_dotted(
                "risk.strategy_enforcement.strict_owner_validation", False))
        except Exception:
            _strict_owner = False

        # 2026-08-22 audit: 循环外预载 playbook 未平仓集合 (原逐仓一连接 = N+1)
        # DEB-20260903 #107: 加 try/except 防护, 防止导入/加载异常导致整个退出监控崩溃
        _pb_open_syms = None
        try:
            from app.playbook.pipeline import load_playbook_open_symbols, playbook_open_check as _pb_check_em
            try:
                _pb_open_syms = load_playbook_open_symbols()
            except Exception as _pb_load_e:
                # G-08/A6 (2026-09-05 审计): #193 矫枉过正 — 预载失败即 `return closed`,
                #   跳过**所有**逐仓退出 (含已触硬止损的主线仓), 等于把 fail-open(误平
                #   playbook) 换成 fail-open(漏退主线), 两者都是钱路径上的错误方向。
                #   关键事实: playbook_open_check(symbol, None) 自带降级 — preloaded=None
                #   时逐 symbol 调 is_playbook_open_position, **fail-closed 语义原样保留**
                #   (playbook 仓仍不会被主线误平), 代价仅退回 #107 之前的 N+1 查询。
                #   → 护栏不可用应降级"判定方式", 不该取消"其余仓的退出"。
                #   回滚: 把本内层 except 改回 `return closed` 即恢复 #193 行为。
                logger.error(
                    f"[退出监控·护栏降级] 预载 playbook 未平仓集合异常 ({_pb_load_e}) — "
                    f"降级为逐 symbol 判定 (N+1, fail-closed 语义不变), 其余仓退出照常执行"
                )
                _pb_open_syms = None
        except Exception as _pb_imp_e:
            # 导入级失败 (playbook 模块整体不可用): 此时 monitor_playbook_sim_exits 同源
            #   不可用, 无任何手段判别仓归属 → 保守跳过本轮 (维持 #193 语义), 但升 critical:
            #   这是"全部退出停摆"而非"个别仓降级", 必须可见且可告警 (G-13 同族)。
            logger.critical(
                f"🚨 [退出监控·护栏不可用] playbook 护栏模块导入失败 ({_pb_imp_e}) — "
                f"无法判别仓归属, 本轮逐仓退出整段跳过 (防误平 Playbook 仓); "
                f"⚠️ 主线仓硬止损本轮同样不生效, 需立即人工介入"
            )
            return closed

        for position in main_positions:
            try:
                symbol = position.symbol
                # Phase 1 (2026-05-31): owner_strategy 严格校验 — 防双重执行竞争
                # 修复 (2026-06-02 P1): null/unknown → 默认 "main" 而非跳过, 防止退出检查丢失
                # 2026-07-16 P0 修复 (重启误平 playbook 仓): owner_strategy 兜底 + playbook 护栏。
                #   [持仓恢复] 重启恢复的 playbook 仓 owner_strategy 为空 (line-799 过滤漏网) → 落到此处。
                #   若 trade_records 查实为未平 PLAYBOOK_SIM 仓, 必须跳过主线退出 (由
                #   monitor_playbook_sim_exits 自管); 否则重启瞬间 effective_atr=0 触发 ATR底限 →
                #   误 ATR_STOP 平仓 (胜率杀手)。此护栏独立于 strict_owner 开关, 保证正确性。
                _owner = (getattr(position, "owner_strategy", None) or "").strip().lower()
                # 2026-07-16: 统一用 is_playbook_open_position 替代内联 SQL 查询.
                #   无论 owner_strategy 是空/unknown/main/auto_main, 只要 trade_records
                #   有未平 PLAYBOOK_SIM 仓, 一律跳过主线退出 (monitor_playbook_sim_exits 自管).
                #   消灭 position_sync 漏判 → auto_main → 主线退出误平的整类问题.
                if _pb_check_em(symbol, _pb_open_syms):
                    logger.info(
                        f"[策略隔离·playbook护栏] {symbol} trade_records 有未平 PLAYBOOK_SIM 仓, "
                        f"跳过主线退出 (monitor_playbook_sim_exits 自管)"
                    )
                    continue
                if not _owner or _owner in ("unknown", "none", "null"):
                    if _strict_owner:
                        logger.warning(
                            f"[策略隔离·兜底] {symbol} owner_strategy 为空/未知 ('{_owner}'), "
                            f"默认赋值 'main' 以确保退出检查不丢失"
                        )
                        position.owner_strategy = "main"
                        _owner = "main"
                direction = position.direction.value if hasattr(position.direction, 'value') else str(position.direction)
                entry_price = position.avg_entry_price
                if entry_price <= 0:
                    continue

                # ============================================================
                # Task #24 (2026-05-27): 财报退出强制检查 (P0优先级，优于任何其他退出规则)
                # 仅在开盘后30分钟内主动触发，P0 优先级跳过评分直接执行
                # ============================================================
                _earnings_exit = self._check_earnings_exit(position)
                if _earnings_exit and symbol not in self._earnings_exit_handled:
                    self._earnings_exit_handled.add(symbol)
                    try:
                        _cur_p = get_price_fn(symbol)
                        if not isinstance(_cur_p, (int, float)) or _cur_p <= 0:
                            _cur_p = entry_price
                        _earnings_exit["exit_price"] = _cur_p
                        if direction == "LONG":
                            _ee_pnl = (_cur_p - entry_price) / entry_price if entry_price > 0 else 0.0
                        else:
                            _ee_pnl = (entry_price - _cur_p) / entry_price if entry_price > 0 else 0.0
                        _ee_trail = position.trail_state if position.trail_state else {}
                        self._execute_exit(position, _earnings_exit, execute_close_fn, _ee_trail, now_ts)
                        closed.append({"symbol": symbol, "reason": _earnings_exit["reason"], "pnl_pct": _ee_pnl})
                    except Exception as _ee:
                        logger.error(f"[财报退出] {symbol} 执行异常: {_ee}", exc_info=True)
                    continue

                # P0-2: 先问 ExitDispatcher (Phase B 后逐步替代 6 规则)
                if _dispatcher is not None:
                    owner = getattr(position, "owner_strategy", None) or "main"
                    policy = _dispatcher.policy_for(owner)
                    if policy is not None:
                        try:
                            current_price = get_price_fn(symbol)
                            ctx = {"symbol": symbol, "current_price": current_price,
                                   "session": current_session, "now_ts": now_ts}
                            decision = policy.evaluate(position, ctx)
                            if isinstance(decision, dict) and decision.get("action") == "CLOSE":
                                logger.info(f"[ExitDispatcher] {symbol} owner={owner} → CLOSE: {decision.get('reason')}")
                                execute_close_fn(position, {
                                    "reason": decision.get("reason", "DISPATCHER_CLOSE"),
                                    "close_ratio": float(decision.get("qty_pct", 1.0)),
                                })
                                closed.append({"symbol": symbol, "reason": decision.get("reason", "DISPATCHER_CLOSE")})
                                continue
                        except Exception as _de:
                            logger.debug(f"[ExitDispatcher] {symbol} evaluate 异常 (fallback 走 6 规则): {_de}")
                # 若 dispatcher 返回 NO_ACTION 或异常 → fallback 走原 6 规则

                # P0 修复 (F15 2026-05-12): 提前初始化 trail_state, 避免 NameError
                # 之前: trail_state 在第 268 行才赋值, 但 line 238 就可能引用 → NameError
                trail_state = position.trail_state if position.trail_state else {}

                # P0 修复 (2026-05-29): trail_state 完整性验证
                # 防止进程重启后 highest_price 重置为异常值导致追踪止损失效
                if trail_state.get("highest_price") and trail_state["highest_price"] < entry_price:
                    logger.warning(
                        f"[trail_state] {symbol} highest_price异常："
                        f"{trail_state['highest_price']:.2f} < entry {entry_price:.2f}，重置"
                    )
                    trail_state["highest_price"] = entry_price
                if trail_state.get("lowest_price") and trail_state["lowest_price"] > entry_price:
                    logger.warning(
                        f"[trail_state] {symbol} lowest_price异常："
                        f"{trail_state['lowest_price']:.2f} > entry {entry_price:.2f}，重置"
                    )
                    trail_state["lowest_price"] = entry_price

                # 获取当前价格
                current_price = get_price_fn(symbol)
                # P0 修复 (2026-05-11): 价格类型异常时发送告警 + 使用备用价格继续监控
                # 之前: 仅记录日志并跳过，导致该持仓在监控周期内完全失去止损保护
                if not isinstance(current_price, (int, float)):
                    _prev_price = trail_state.get("prev_scan_price", entry_price)
                    _prev_ts = float(trail_state.get("prev_scan_ts") or 0)
                    # P1-6 补强 (2026-08-16, DEB-fullchain §13.3-2): fallback 陈旧度上限 —
                    #   报价中断 >5min (或无时间戳, 含重启/旧 trail_state) 时备用价已失真,
                    #   继续用它跑退出规则 = 假装在监控。改为跳过本轮 + 告警 (诚实路径)。
                    if _prev_price <= 0 or _prev_ts <= 0 or (time.time() - _prev_ts) > 300:
                        logger.critical(
                            f"[退出监控·P1-6] {symbol} 价格异常且备用价不可用/过旧 "
                            f"(prev_ts_age={time.time() - _prev_ts:.0f}s), 跳过本轮监控"
                        )
                        try:
                            from app.push import push_text_safe as _pts
                            from app.push.message import Level as _Lv, Category as _Ct
                            _pts(
                                f"🚨 [紧急] {symbol} 无有效报价且备用价过旧, 本轮退出监控跳过 "
                                f"(age={time.time() - _prev_ts:.0f}s)",
                                level=_Lv.CRITICAL, category=_Ct.RISK_ALERT,
                            )
                        except Exception as _silent_e:
                            logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")
                        continue
                    _fallback_price = _prev_price
                    logger.critical(
                        f"[退出监控·P0] {symbol} 价格类型异常: type={type(current_price).__name__}, "
                        f"value={current_price!r}, 使用备用价格 ${_fallback_price:.2f} 继续监控"
                    )
                    # 发送紧急告警
                    try:
                        from app.push import push_text_safe as _pts
                        from app.push.message import Level as _Lv, Category as _Ct
                        _pts(
                            f"🚨 [紧急] {symbol} 价格类型异常\n"
                            f"type={type(current_price).__name__}, value={current_price!r}\n"
                            f"已使用备用价格 ${_fallback_price:.2f} 继续监控止损",
                            level=_Lv.CRITICAL, category=_Ct.RISK_ALERT,
                        )
                    except Exception as _silent_e:
                        logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")
                    current_price = _fallback_price

                if current_price is None or current_price <= 0:
                    logger.error(f"[退出监控] {symbol} 价格无效 ({current_price}), 跳过本轮")
                    continue

                # 计算 PnL
                if direction == "LONG":
                    pnl_pct = (current_price - entry_price) / entry_price if entry_price > 0 else 0
                else:
                    pnl_pct = (entry_price - current_price) / entry_price if entry_price > 0 else 0

                # 获取 trail_state
                trail_state = position.trail_state if position.trail_state else {}

                # ── 规则 0: 防振荡 (60s) ──
                last_trigger = trail_state.get("last_trigger_time", 0)
                if last_trigger > 0 and (now_ts - last_trigger) < self.COOLDOWN_SECONDS:
                    continue
                # 类级别冷却：防止 position 对象重建后 trail_state 丢失导致重复退出
                last_exit = self._exit_cooldowns.get(symbol, 0)
                if (now_ts - last_exit) < self.COOLDOWN_SECONDS:
                    logger.debug(f"[退出监控] {symbol} 类级别冷却中 ({now_ts - last_exit:.0f}s < {self.COOLDOWN_SECONDS}s)，跳过")
                    continue

                # ── 获取 ATR (带每日缓存) + session 感知 ──
                atr = self._get_atr(symbol)

                # ── P1-1 修复 (2026-05-01): 入场/退出 session 感知对称 + 边界平滑 ──
                # 1. 入场时记录 session ratio（确保入场止损 = 退出止损标准）
                if "entry_session_ratio" not in trail_state:
                    trail_state["entry_session_ratio"] = current_session_ratio
                    trail_state["entry_session"] = current_session
                    trail_state["entry_time_ts"] = now_ts
                    logger.debug(
                        f"[退出监控] {symbol} 记录入场 session={current_session} "
                        f"vol_ratio={current_session_ratio:.2f}"
                    )

                # 2. 平滑融合：入场 ratio → 当前 ratio（cosine 缓入缓出过渡）
                #    Phase 3 (2026-05-31): 过渡窗口外部化 (session_blend_window_minutes)
                entry_ratio = trail_state.get("entry_session_ratio", current_session_ratio)
                entry_time_ts = trail_state.get("entry_time_ts", now_ts)
                held_minutes = (now_ts - entry_time_ts) / 60.0
                _blend_window = float(
                    (self._load_exit_policy_dict().get("progressive_trailing") or {}).get(
                        "session_blend_window_minutes", 90.0)
                )
                # 融合权重: cosine缓入缓出
                raw_weight = min(held_minutes / _blend_window, 1.0) if _blend_window > 0 else 1.0
                blend_weight = 0.5 * (1 - math.cos(math.pi * raw_weight))
                session_ratio = entry_ratio * (1.0 - blend_weight) + current_session_ratio * blend_weight

                effective_atr = atr * session_ratio
                # P1 修复 (2026-05-29): effective_atr 下限保护
                # session_ratio 在 midday 可能压到 0.6，导致 effective_atr 极小
                # Phase 3 (2026-05-31): 下限系数外部化 (effective_atr_floor_ratio)
                _pt_floor_cfg = {}
                try:
                    _pt_floor_cfg = (self._load_exit_policy_dict().get("progressive_trailing") or {})
                except Exception:
                    _pt_floor_cfg = {}
                _eff_atr_floor_ratio = float(_pt_floor_cfg.get("effective_atr_floor_ratio", 0.35))
                min_effective_atr = atr * _eff_atr_floor_ratio
                effective_atr = max(effective_atr, min_effective_atr)

                # 2026-06-05 根因修复: ATR=0 绝对底限 (price × 0.5%)
                # 场景: broker_reconcile 发现的仓位 (如 PG) 没有 ATR 数据
                # 无 ATR → effective_atr=0 → SL 计算全部失效 → 无保护敞口
                # 2026-07-20: 0.5% 死底限令刚开仓/重启期(ATR=0)止损过紧(~5x). 改优先用入场
                #   SL 距离反推 ATR 代理 (|entry-initial_sl| / 2.0, 2.0=典型 ATR 倍数),
                #   仅当代理 > 0.5% 底限时采用; 无有效 initial_sl 才回落 0.5%.
                _price_atr_floor = entry_price * 0.005  # 0.5% of price
                if effective_atr < _price_atr_floor:
                    _init_sl = float(getattr(position, "initial_sl", 0) or 0)
                    _sl_dist = abs(entry_price - _init_sl) if (_init_sl and entry_price) else 0.0
                    _sl_proxy_atr = _sl_dist / 2.0 if _sl_dist > 0 else 0.0
                    if _sl_proxy_atr > _price_atr_floor:
                        logger.warning(
                            f"[ATR底限] {symbol} effective_atr={effective_atr:.4f} < "
                            f"price_floor=${_price_atr_floor:.2f}, 用入场SL距离反推 "
                            f"atr_proxy=${_sl_proxy_atr:.2f} (|{entry_price:.2f}-{_init_sl:.2f}|/2)"
                        )
                        effective_atr = _sl_proxy_atr
                    else:
                        logger.warning(
                            f"[ATR底限] {symbol} effective_atr={effective_atr:.4f} "
                            f"< price_floor=${_price_atr_floor:.2f} (0.5%×${entry_price:.2f}), "
                            f"无有效initial_sl → 使用0.5%底限值"
                        )
                        effective_atr = _price_atr_floor

                # 日志: session 切换时记录
                if abs(session_ratio - entry_ratio) > 0.1 and blend_weight > 0:
                    logger.debug(
                        f"[退出监控] {symbol} session 融合: entry_ratio={entry_ratio:.2f} "
                        f"→ current={current_session_ratio:.2f} → blended={session_ratio:.2f} "
                        f"(held={held_minutes:.0f}min, blend={blend_weight:.2f})"
                    )

                # P0-2 修正 (2026-04-28): profit_atr 改为有向（signed）
                #   盈利 > 0，亏损 < 0；原 abs() 实现会导致亏损时也激活 Chandelier/保本
                # P2 (2026-05-01): profit_atr 用 effective_atr 计算，高波动时段利润在 ATR 口径下"缩水"
                #   → Chandelier/保本激活门槛更难达到 → 更保守的追踪策略
                profit_atr_signed = compute_profit_atr_signed(direction, entry_price, current_price, effective_atr)
                # 向下兼容：绝对值供 guardian.get_atr_multiplier 的三档分段查询使用
                profit_atr = abs(profit_atr_signed)

                # P5 优化 (2026-05-22): 最小持仓时间检查
                # 数据：<5min 持仓胜率仅 21.7%，过早平仓是亏损主因
                # 策略：持仓 <10min 不触发非硬止损退出（SL_HIT/硬止损除外）
                # held_minutes 已在 L788 从 (now_ts - entry_time_ts) / 60.0 计算

                # M3 (2026-06-03): Grace period 保护 — legacy 路径也需要
                # (原 ExitRuleDispatcher._check_grace_period_block 已于 2026-08-12 删除, 本块为现役实现)
                _grace_minutes = 10.0
                _grace_max_loss = 0.03
                try:
                    _policy = self._load_exit_policy_dict()
                    _ghp = _policy.get("global_hold_protection", {}) or {}
                    if _ghp.get("enabled", True):
                        _grace_minutes = float(_ghp.get("min_hold_minutes_after_entry", 10))
                        _grace_max_loss = float(_ghp.get("max_grace_loss_pct", 0.03))
                except Exception:
                    pass
                # P0 修复 (2026-06-14): Grace period 不应阻断硬止损 (atr_stop/SL_HIT)
                # 旧逻辑: continue 跳过全部退出评估 → 持仓在 grace 期间即使触及 ATR 硬止损也不平
                # 新逻辑: 移除 continue, 让代码 fall through 到 _check_exit_for_position()
                #   - Registry 路径: ExitRuleContext 已有 should_skip_non_hard_exits + is_hard_stop,
                #     只放行 hard_stop_reasons 中的退出 (含 ATR_STOP / SL_HIT)
                #   - Legacy 路径: _check_via_legacy 接收 _in_grace=True, 对 trailing_stop 结果
                #     精确过滤 — 仅保留 ATR_STOP/SL_HIT, 压制 CHANDELIER/BREAKEVEN 等非硬止损
                _in_grace = False
                if held_minutes < _grace_minutes:
                    if pnl_pct > -_grace_max_loss:
                        _in_grace = True
                        logger.debug(
                            f"[M3·grace] {symbol} 持仓 {held_minutes:.1f}min < {_grace_minutes}min, "
                            f"pnl={pnl_pct:.2%} > -{_grace_max_loss:.0%}, 仅允许硬止损 (atr_stop/SL_HIT)"
                        )

                # ============================================================
                # Task #53 (2026-05-28): 退出规则检查路径分发
                #   - use_exit_registry=True  → 走 ExitRuleRegistry (优先级+互斥+上下文)
                #   - use_exit_registry=False → 走 _check_via_legacy (逐条 _check_xxx + ExitQualityScorer)
                #   - Registry 异常且 fallback_on_error=True → 自动降级到 legacy
                # ============================================================
                selected_decision = self._check_exit_for_position(
                    position=position,
                    current_price=current_price,
                    entry_price=entry_price,
                    effective_atr=effective_atr,
                    profit_atr_signed=profit_atr_signed,
                    trail_state=trail_state,
                    now_ts=now_ts,
                    direction=direction,
                    pnl_pct=pnl_pct,
                    held_minutes=held_minutes,
                    policy_guardian=policy_guardian,
                    earnings_guard=earnings_guard,
                    _in_grace=_in_grace,
                )

                if selected_decision:
                    trail_state['effective_atr'] = effective_atr  # ATR观察日志需要
                    self._execute_exit(position, selected_decision, execute_close_fn, trail_state, now_ts)
                    closed.append({"symbol": symbol, "reason": selected_decision["reason"], "pnl_pct": pnl_pct})
                    continue

                # 无规则触发 → 更新 trail_state 后跳到下一个持仓
                self._update_trail_state(
                    position, current_price, trail_state, direction,
                    entry_price, effective_atr, policy_guardian,
                )

                # 接近止损预警 (不干预退出逻辑, 仅通知)
                # trail_state 传入以读取规则本轮写入的 enforcing_stop (执行线单一真源)
                self._check_approaching_stop(
                    position, current_price, effective_atr, entry_price, direction,
                    trail_state,
                )

            except Exception as e:
                logger.error(f"[退出监控] {position.symbol} 检查异常: {e}", exc_info=True)

        return closed

    # ============================================================
    #  Task #53 (2026-05-28): 退出检查路径分发 (Registry vs Legacy)
    # ============================================================

    def _check_exit_for_position(
        self,
        position,
        current_price,
        entry_price,
        effective_atr,
        profit_atr_signed,
        trail_state,
        now_ts,
        direction,
        pnl_pct,
        held_minutes,
        policy_guardian=None,
        earnings_guard=None,
        _in_grace=False,
    ) -> Optional[Dict]:
        """单个持仓的退出检查路径分发 (Registry vs Legacy)

        Args:
            _in_grace: True 表示持仓处于 Grace Period (入场后 <grace_minutes 且浮亏 < max_loss).
                       Registry 路径通过 ExitRuleContext 自行处理 grace;
                       Legacy 路径需要此标志以精确放行 atr_stop/SL_HIT.

        返回:
            退出决策 dict 或 None (None 表示本轮不退出)
        """
        if self._use_registry:
            try:
                return self._check_via_registry(
                    position, current_price, entry_price, effective_atr,
                    profit_atr_signed, trail_state, now_ts, direction, pnl_pct,
                    held_minutes, policy_guardian, earnings_guard,
                    _in_grace_context=_in_grace,
                )
            except Exception as e:
                logger.error(
                    f"[ExitMonitor] Registry 检查异常 ({getattr(position, 'symbol', '?')}): {e}, "
                    f"fallback={self._registry_fallback_on_error}",
                    exc_info=True,
                )
                if self._registry_fallback_on_error:
                    return self._check_via_legacy(
                        position, current_price, entry_price, effective_atr,
                        profit_atr_signed, trail_state, now_ts, direction, pnl_pct,
                        held_minutes, policy_guardian, earnings_guard,
                        _in_grace=_in_grace,
                    )
                return None
        return self._check_via_legacy(
            position, current_price, entry_price, effective_atr,
            profit_atr_signed, trail_state, now_ts, direction, pnl_pct,
            held_minutes, policy_guardian, earnings_guard,
            _in_grace=_in_grace,
        )

    def _check_via_registry(
        self,
        position,
        current_price,
        entry_price,
        effective_atr,
        profit_atr_signed,
        trail_state,
        now_ts,
        direction,
        pnl_pct,
        held_minutes,
        policy_guardian=None,
        earnings_guard=None,
        _in_grace_context=False,
    ) -> Optional[Dict]:
        """通过 ExitRuleRegistry 检查退出 (Task #53 新路径)

        Registry 内部完成:
          - 优先级排序 + 互斥判定
          - 防振荡冷却 + 最小持仓时间 + 硬止损豁免
        Registry 返回后还需要做:
          - pre_close 幂等检查 + close_qty 调整
        """
        market_data = {
            "current_price": current_price,
            "entry_price": entry_price,
            "effective_atr": effective_atr,
            "profit_atr_signed": profit_atr_signed,
            "now_ts": now_ts,
            "direction": direction,
            "pnl_pct": pnl_pct,
            "earnings_guard": earnings_guard,
            "strategy": getattr(position, "owner_strategy", "") or getattr(position, "strategy_id", ""),
        }

        # P1-7 互斥保护: 其他规则锁定时 临时禁用 pre_close (检查后恢复)
        _meta = getattr(position, "metadata", None) or {}

        # ── RFC-061 (2026-06-24): MAX_HOLD_T5 — cohort B 持仓≥5 交易日强制了结 ──
        # 优先于 registry 所有规则 (cohort B 跳过 EOD 后的硬上限).
        try:
            from app.risk.exit_rules.pre_close import check_max_hold_t5
            _max_hold = check_max_hold_t5(position, current_price)
            if _max_hold:
                return _max_hold
        except Exception as _e:
            logger.debug(f"[exit_monitor·registry·RFC-061] MAX_HOLD_T5 异常: {_e}")

        _preclose_locked = bool(_meta.get("_exit_locked", False))
        _preclose_was_enabled = self._rule_registry.is_enabled("pre_close")
        if _preclose_locked and _preclose_was_enabled:
            self._rule_registry.disable("pre_close")
        try:
            result = self._rule_registry.check_all_rules_with_context(
                position, market_data, trail_state,
                context=self._exit_context,
                policy_guardian=policy_guardian,
                held_minutes=held_minutes,
            )
        finally:
            if _preclose_locked and _preclose_was_enabled:
                self._rule_registry.enable("pre_close")

        if not result:
            # 2026-06-21: Registry 未触发 → 检查 time_exit (仅 legacy 路径有)
            # 根因: Registry 只注册了 pre_close/trailing_stop/scale_out,
            # time_exit 是新增规则, 未注册到 Registry.
            if not _in_grace_context:
                _time_result = self._check_time_exit(
                    position, current_price, entry_price, direction, held_minutes, policy_guardian,
                )
                if _time_result:
                    return _time_result
            return None

        symbol = getattr(position, 'symbol', '?')
        logger.info(
            f"EXIT_DECISION: symbol={symbol}, path=registry, "
            f"selected={result.get('reason', 'N/A')}"
        )
        return self._post_process_preclose(position, result)

    def _check_via_legacy(
        self,
        position,
        current_price,
        entry_price,
        effective_atr,
        profit_atr_signed,
        trail_state,
        now_ts,
        direction,
        pnl_pct,
        held_minutes,
        policy_guardian=None,
        earnings_guard=None,
        _in_grace=False,
    ) -> Optional[Dict]:
        """旧的逐条退出检查逻辑 (保留作为永久 fallback, 不删除)

        原逻辑总结:
          1. 最小持仓时间: held_minutes < 10min 跳过非 Pre-Close 规则
          2. 逐条检查 flash/day_trade/scale_out/trailing/time_stop
          3. Pre-Close 优先级最高 (不参与评分)
          4. 多规则触发 → ExitQualityScorer 选最优

        P0 修复 (2026-06-14): _in_grace=True 时, trailing_stop 结果精确过滤:
          - 保留 ATR_STOP / SL_HIT / HARD_STOP (硬止损, 必须始终评估;
            HARD_STOP 于 2026-08-16 补入, DEB-fullchain P0-4)
          - 压制 CHANDELIER_TRAIL / BREAKEVEN_STOP / STOP_LOSS (非硬止损)
        """
        symbol = getattr(position, 'symbol', '?')

        # 最小持仓时间检查 — Phase 3 外部化 (exit_policy.exit_monitor.min_hold_minutes)
        min_hold_minutes = float(getattr(self, "_min_hold_minutes_cfg", 10))
        _skip_non_hard_exits = held_minutes < min_hold_minutes
        if _skip_non_hard_exits:
            logger.debug(
                f"[最小持仓] {symbol} 持仓 {held_minutes:.0f}min < {min_hold_minutes}min, "
                f"仅允许硬止损 / Pre-Close 退出"
            )

        # P0 修复 (2026-06-14): _in_grace 时强制压制所有非硬止损规则
        # 即使 _skip_non_hard_exits=False (min_hold_minutes 已过), grace 期间仍不允许
        _suppress_non_hard = _skip_non_hard_exits or _in_grace

        # ── 收集所有触发的退出建议 ──
        _triggered_exits: List[Dict[str, Any]] = []

        scale_result = self._check_scale_out(
            position, current_price, trail_state, direction,
            market_data={
                "current_price": current_price,
                "atr": effective_atr,
                "direction": direction,
                "strategy": getattr(position, "owner_strategy", "") or getattr(position, "strategy_id", ""),
            },
        )
        if scale_result and not _suppress_non_hard:
            _triggered_exits.append(scale_result)

        stop_result = self._check_trailing_stop(
            position, current_price, entry_price, effective_atr,
            profit_atr_signed, trail_state, now_ts, direction, policy_guardian,
        )
        if stop_result:
            # P0 修复 (2026-06-14): Grace period 精确过滤 trailing_stop 结果
            # 硬止损始终放行; 非硬止损 (CHANDELIER / BREAKEVEN) 被压制
            # P0 修复 (2026-08-16, DEB-fullchain P0-4): 白名单补 HARD_STOP —
            #   atr_stop_engine L403 实际发出 "HARD_STOP", 旧白名单 {ATR_STOP, SL_HIT}
            #   失配 → grace 期 (min_hold 45min) 引擎硬止损被压制, 与 registry 路径
            #   (exit_rule_registry.py hard_stop_reasons 含 HARD_STOP) 行为分裂。
            _GRACE_HARD_STOP_REASONS = {"ATR_STOP", "SL_HIT", "HARD_STOP"}
            _stop_reason = stop_result.get("reason", "")
            if _in_grace:
                if _stop_reason in _GRACE_HARD_STOP_REASONS:
                    _triggered_exits.append(stop_result)
                    logger.info(
                        f"[M3·grace·hard_stop] {symbol} grace 期间硬止损放行: {_stop_reason}"
                    )
                # else: 非硬止损, grace 期间压制 (不 append)
            elif not _skip_non_hard_exits:
                _triggered_exits.append(stop_result)

        # ── 2026-06-21: 时间退出 (1h无进展→保本退出) ──
        # 数据: 1-4h持仓 59笔 -$9,508 (47.5%WR), 入场后1h无进展=信号失效
        # 仅在非grace期间检查 (grace已通过上面的_skip_non_hard_exits过滤)
        if not _suppress_non_hard:
            _time_result = self._check_time_exit(
                position, current_price, entry_price, direction, held_minutes, policy_guardian,
            )
            if _time_result:
                _triggered_exits.append(_time_result)

        # Pre-Close (P1-7 互斥保护)
        _meta = getattr(position, "metadata", None) or {}
        _preclose_locked = _meta.get("_exit_locked", False)

        # ── RFC-061 (2026-06-24): MAX_HOLD_T5 — cohort B 持仓≥5 交易日强制了结 ──
        # 优先于 pre_close (cohort B 跳过 EOD 后的硬上限). ATR_STOP 独立引擎并行生效.
        try:
            from app.risk.exit_rules.pre_close import check_max_hold_t5
            _max_hold = check_max_hold_t5(position, current_price)
            if _max_hold:
                return self._post_process_preclose(position, _max_hold)
        except Exception as _e:
            logger.debug(f"[exit_monitor·RFC-061] MAX_HOLD_T5 检查异常: {_e}")

        preclose_result = None
        if not _preclose_locked:
            preclose_result = self._check_pre_close_exit(
                position, current_price, effective_atr, trail_state, direction, policy_guardian,
            )

        # ── Pre-Close 优先级最高，直接返回（不参与评分竞争）──
        if preclose_result:
            return self._post_process_preclose(position, preclose_result)

        if not _triggered_exits:
            return None

        # ── P0 (2026-06-07): scale_out 互斥 — 压制 trailing_stop ──
        # 根因: scale_out 平50%锁利+SL移成本, trailing 同时触发会100%全平
        # 当 SCALE_OUT 在触发列表中时, 移除所有 trailing_stop/ATR_STOP 类退出
        _has_scale_out = any(
            e.get("reason", "") in ("SCALE_OUT", "SCALE_OUT_TIER1", "SCALE_OUT_TIER2")
            for e in _triggered_exits
        )
        if _has_scale_out and len(_triggered_exits) > 1:
            _trail_reasons = {"ATR_STOP", "CHANDELIER_TRAIL", "SL_HIT", "BREAKEVEN_STOP", "STOP_LOSS"}
            _before = len(_triggered_exits)
            _triggered_exits = [
                e for e in _triggered_exits
                if e.get("reason", "") not in _trail_reasons
            ]
            if len(_triggered_exits) < _before:
                logger.info(
                    f"[互斥·scale_out] {symbol} scale_out 触发, 压制 trailing_stop "
                    f"(剩余 {len(_triggered_exits)} 条规则竞争)"
                )

        # ── 单规则触发 → 直接返回 ──
        if len(_triggered_exits) == 1:
            _selected = _triggered_exits[0]
            logger.info(
                f"EXIT_DECISION: symbol={symbol}, path=legacy, triggered_rules="
                f"[{{{_selected['reason']}: N/A}}], selected={_selected['reason']}(score=N/A)"
            )
            return _selected

        # ── 多规则触发 → 质量评分选最优 ──
        if _EXIT_SCORER_AVAILABLE:
            scorer = _get_scorer()
            _scored_exits = []
            for _exit in _triggered_exits:
                _score = scorer.score(
                    exit_result=_exit,
                    position=position,
                    current_price=current_price,
                    atr=effective_atr,
                    pnl_pct=pnl_pct,
                    held_minutes=held_minutes,
                    direction=direction,
                )
                _scored_exits.append((_exit, _score))
            _scored_exits.sort(key=lambda x: x[1], reverse=True)
            _selected, _best_score = _scored_exits[0]
            _rules_log = [{e["reason"]: round(s, 1)} for e, s in _scored_exits]
            logger.info(
                f"EXIT_DECISION: symbol={symbol}, path=legacy, triggered_rules={_rules_log}, "
                f"selected={_selected['reason']}(score={_best_score:.1f})"
            )
            return _selected

        # Scorer 不可用 → 取第一个 (向后兼容)
        _selected = _triggered_exits[0]
        _rules_log = [e["reason"] for e in _triggered_exits]
        logger.info(
            f"EXIT_DECISION: symbol={symbol}, path=legacy, triggered_rules={_rules_log}, "
            f"selected={_selected['reason']}(score=FALLBACK, scorer unavailable)"
        )
        return _selected

    def _post_process_preclose(self, position, result: Dict) -> Optional[Dict]:
        """Pre-Close 后处理 (幂等检查 + close_qty 调整)

        Registry / Legacy 两路径共用。
        如果不是 Pre-Close 则原样返回; 如果是则:
          - 幂等命中 → 返回 None (跳过本轮退出)
          - close_ratio<1 → 计算 close_qty
        """
        if not isinstance(result, dict):
            return result
        reason = str(result.get("reason", ""))
        if "PRE_CLOSE" not in reason.upper():
            return result

        # P1 幂等检查
        if self._has_exit_record(position.symbol, reason, max_minutes=1440):
            logger.debug(f"[盘末退出·幂等] {position.symbol} 已有 {reason} 记录，跳过")
            return None

        # close_ratio<1 计算 close_qty
        close_ratio = result.get("close_ratio")
        if close_ratio and close_ratio < 1.0:
            orig_size = getattr(position, 'size', 0)
            close_qty = max(1, int(orig_size * close_ratio)) if orig_size else 0
            if orig_size and close_qty >= orig_size:
                logger.info(
                    f"[盘末减仓·跳过] {position.symbol} 持仓过小({orig_size}股), "
                    f"减仓={close_qty}股 >= 全仓, 改为全平退出"
                )
                result["close_ratio"] = 1.0
                result.pop("close_qty", None)
            elif orig_size:
                result["close_qty"] = close_qty
                logger.info(
                    f"[盘末减仓] {position.symbol} {result.get('reason_cn', '')}, "
                    f"计划平仓 {close_qty}/{orig_size} 股"
                )
        return result

    # ============================================================
    #  Task #24 (2026-05-27): 财报退出强制检查
    # ============================================================

    def _check_earnings_exit(self, position) -> Optional[Dict]:
        """
        检查该持仓是否需要财报退出 (P0 优先级，不可被其他规则覆盖)

        设计原则:
        - 财报退出是风控硬约束, 优先级高于所有技术性退出规则
        - 仅在开盘后30分钟内主动触发 (09:30-10:00 ET, 给足出场时间)
        - P0 退出会跳过 ExitQualityScorer 评分直接执行
        - P1 优先级仅记录警告不强制执行

        接线状态 (2026-08-28 全链路复查): 依赖的 check_earnings_exit_required 在
        app.risk.pre_trade_check 中不存在, 原 ImportError 被 logger.debug 吞掉 →
        本规则自 2026-05-27 起从未执行过一行判断。现改为一次性显性告警。
        """
        global _EARNINGS_EXIT_WIRED, _EARNINGS_EXIT_LAST_ERR_TS
        if _EARNINGS_EXIT_WIRED is None:
            _EARNINGS_EXIT_WIRED = _probe_earnings_exit_api()
        if not _EARNINGS_EXIT_WIRED:
            return None

        try:
            from app.risk.pre_trade_check import check_earnings_exit_required
            from app.core.scheduler_triggers import ET as _ET

            now_et = datetime.now(_ET) if _ET else datetime.now()
            # 仅在开盘后30分钟内触发 (09:30-10:00 ET, 含边界)
            in_window = (
                (now_et.hour == 9 and now_et.minute >= 30)
                or (now_et.hour == 10 and now_et.minute == 0)
            )
            if not in_window:
                return None

            result = check_earnings_exit_required(position.symbol)
            if not result:
                return None

            priority = str(result.get("priority", "P1")).upper()
            if priority == "P0":
                logger.warning(
                    f"[财报退出] 🚨 {position.symbol} P0 强制退出: {result.get('reason', '')}"
                )
                return {
                    "reason": "earnings_exit_p0",
                    "reason_cn": "财报前强制退出(P0)",
                    "description": result.get("reason", "财报退出"),
                    "exit_price": 0,  # 市价退出, 由上层填充
                    "close_ratio": 1.0,
                    "priority": "P0",
                    "skip_scorer": True,  # 跳过 ExitQualityScorer
                    "deadline": result.get("deadline", ""),
                }
            else:
                # P1: 仅记录警告, 不强制退出
                logger.warning(
                    f"[财报退出] ⚠️ {position.symbol} P1 建议退出: "
                    f"{result.get('reason', '')} (仅警告, 不强制)"
                )
                return None
        except Exception as e:
            # 2026-08-28: 原 logger.debug → 300s 节流 WARNING. 财报退出是 P0 硬约束,
            # 检查失败 (=不退出) 必须在日志可见, 否则再次伪装成"规则在跑"。
            _now = time.time()
            if _now - _EARNINGS_EXIT_LAST_ERR_TS >= 300.0:
                _EARNINGS_EXIT_LAST_ERR_TS = _now
                logger.warning(
                    f"[财报退出] ⚠️ 检查异常, 本轮不强制退出 (fail-open): {e}",
                    exc_info=True,
                )
        return None

    # ============================================================
    #  规则 1: Flash Exit — 已删除 (2026-06-20), 规则代码+接线移除
    # ============================================================

    def _check_scale_out(self, position, current_price, trail_state, direction, market_data=None):
        """分批止盈委托 (实现在 exit_rules/scale_out.py)"""
        return _impl_scale_out(position, current_price, trail_state, direction, market_data=market_data)

    # ============================================================
    #  规则 3: Time Stop
    # ============================================================

    # ============================================================
    #  规则 3.5: Pre-Close Exit 盘末强制退出
    # ============================================================

    def _check_pre_close_exit(self, position, current_price, atr, trail_state, direction, policy_guardian=None):
        """Pre-Close Exit 委托 (实现在 exit_rules/pre_close.py)"""
        return _impl_pre_close_exit(position, current_price, atr, trail_state, direction, policy_guardian)

    # ============================================================
    #  规则 2: 统一跟踪止损
    # ============================================================

    def _check_trailing_stop(self, position, current_price, entry_price, atr, profit_atr_signed, trail_state, now_ts, direction, policy):
        """Trailing Stop 委托 (实现在 exit_rules/trailing_stop.py)"""
        return _impl_trailing_stop(self, position, current_price, entry_price, atr,
                                    profit_atr_signed, trail_state, now_ts, direction, policy)

    # ============================================================
    #  规则 1.5: Time Exit — 持仓超时且无进展 → 保本退出 (2026-06-21)
    # ============================================================

    def _check_time_exit(self, position, current_price, entry_price, direction, held_minutes, policy_guardian=None):
        """时间退出: 持仓>1h 且 盈利<0.3% → 保本退出

        数据依据: 1-4h持仓 59笔 -$9,508 (47.5%WR)
        逻辑: 入场后1h无进展=信号失效, 保本退出释放资金
        """
        try:
            _policy = {}
            if policy_guardian is not None and hasattr(policy_guardian, "policy"):
                _policy = policy_guardian.policy or {}
            _te_cfg = (_policy.get("exit_rules", {})).get("time_exit", {})
            if not _te_cfg.get("enabled", False):
                return None

            _holding_hours = float(_te_cfg.get("holding_hours", 1.0))
            _max_profit_pct = float(_te_cfg.get("max_profit_pct", 0.3))

            # held_minutes → hours
            _held_hours = held_minutes / 60.0
            if _held_hours < _holding_hours:
                return None

            # 计算盈利百分比
            if entry_price <= 0 or current_price <= 0:
                return None
            if direction == "LONG":
                _profit_pct = (current_price - entry_price) / entry_price * 100
            else:
                _profit_pct = (entry_price - current_price) / entry_price * 100

            # 盈利 >= max_profit_pct → 信号在发展, 不退出
            if _profit_pct >= _max_profit_pct:
                return None

            # 触发: 持仓>1h 且 盈利<0.3%
            _symbol = getattr(position, "symbol", "?")
            logger.info(
                f"[TIME_EXIT] {_symbol} 持仓{_held_hours:.1f}h 盈利{_profit_pct:.2f}% "
                f"< {_max_profit_pct}% → 保本退出"
            )
            return {
                "reason": "TIME_EXIT",
                "reason_cn": f"时间退出: {_held_hours:.1f}h无进展(盈利{_profit_pct:.2f}%)",
                "exit_price": current_price,
                "pnl_pct": _profit_pct / 100.0,
                "stop_price": entry_price,
                "description": (
                    f"持仓{_held_hours:.1f}h ≥ {_holding_hours}h 且 "
                    f"盈利{_profit_pct:.2f}% < {_max_profit_pct}%"
                ),
            }
        except Exception as e:
            logger.debug(f"[time_exit] 检查失败 {getattr(position, 'symbol', '?')}: {e}")
            return None

    # ============================================================
    #  trail_state 更新
    # ============================================================

    def _update_trail_state(self, position, current_price, trail_state, direction, entry_price, atr, policy_guardian=None):
        """更新持仓的 trail_state (即使未触发也需更新 peak/prev)

        P0-3 修正 (2026-04-29): 使用 exit_policy 配置的 regime 差异化 trail_mult，
        不再硬编码 1.5/2.0。调用 atr_stop_engine.resolve_trail_multiplier 保证与触发逻辑一致。
        """
        if direction == "LONG":
            highest = trail_state.get("highest_price", entry_price)
            if current_price > highest:
                trail_state["highest_price"] = current_price
        else:
            lowest = trail_state.get("lowest_price", entry_price)
            if current_price < lowest:
                trail_state["lowest_price"] = current_price

        # P1-6 修复 (2026-08-16, DEB-fullchain): 写入 prev_scan_price —
        #   docstring 声称"即使未触发也需更新 peak/prev"但 prev 从未写入,
        #   导致报价异常 fallback 永远是开仓价 (pnl=0, 所有退出规则判"无风险", 空转)。
        #   补写后 fallback = 最后有效报价, 退出规则在报价中断期仍能基于最诚实的价格工作。
        #   prev_scan_ts 供 fallback 陈旧度上限判定 (>5min 视为不可用, 见监控主循环)。
        trail_state["prev_scan_price"] = current_price
        trail_state["prev_scan_ts"] = time.time()

        position.trail_state = trail_state

        if atr > 0:
            profit_atr_signed = compute_profit_atr_signed(direction, entry_price, current_price, atr)
            policy_dict = {}
            if policy_guardian is not None and hasattr(policy_guardian, "policy"):
                policy_dict = policy_guardian.policy or {}

            # ── 根因修复 (2026-06-05): progressive_trailing.enabled 检查 ──
            _pt_cfg = (policy_dict.get("progressive_trailing") or {}) if policy_dict else {}
            _pt_enabled = bool(_pt_cfg.get("enabled", False))

            if not _pt_enabled:
                # progressive_trailing 禁用 → 仅使用 atr_stop 固定止损, 不移动 SL
                # SL 由 atr_stop 规则管理, trail_state 只更新 peak
                _old_sl = float(getattr(position, "current_sl", 0) or 0)
                # ── SL 契约 (2026-06-06): initial_sl 是绝对地板, 退出永远不能放宽 ──
                _floor_sl = float(getattr(position, "initial_sl", 0) or 0)
                # 2026-06-30 DEB: 按波动率桶动态选择 atr_mult
                atr_mult_val = 2.0  # 默认medium
                _atr_pct = (atr / entry_price) if entry_price > 0 and atr > 0 else 0
                vol_buckets = (policy_dict or {}).get("exit_rules", {}).get("atr_stop", {}).get("vol_bucket_multipliers", {})
                if _atr_pct > 0 and vol_buckets:
                    for _bname in ['low', 'medium', 'high', 'extreme']:
                        _bcfg = vol_buckets.get(_bname, {})
                        if _atr_pct < float(_bcfg.get("atr_pct_max", 999.0)):
                            atr_mult_val = float(_bcfg.get("atr_multiplier", 2.0))
                            break
                else:
                    atr_mult_val = float(
                        (policy_dict.get("exit_rules", {}).get("atr_stop", {}).get(
                            "multiplier_by_profit", {}).get("initial", 2.0) if policy_dict else 2.0)
                    )
                if direction == "LONG":
                    _fixed_sl = entry_price - atr * atr_mult_val
                    # SL 契约: 不得低于 initial_sl (入场的精心推理不被一刀切覆盖)
                    if _floor_sl > 0:
                        _fixed_sl = max(_fixed_sl, _floor_sl)
                    # SL 只升不降 (单调保护)
                    if _old_sl > 0:
                        position.current_sl = max(_old_sl, _fixed_sl)
                    else:
                        position.current_sl = _fixed_sl
                else:  # SHORT
                    # 2026-06-05 根因修复: SHORT SL 统一使用 atr_stop.initial (4.0x)
                    # 原用 short_overrides.atr_multiplier (2.0x), 与 atr_stop 不一致
                    tier1_mult = float(
                        (policy_dict.get("exit_rules", {}).get("atr_stop", {}).get(
                            "multiplier_by_profit", {}).get("initial", 2.0) if policy_dict else 2.0)
                    )
                    _fixed_sl = entry_price + atr * tier1_mult
                    # SHORT SL 地板: 不得紧于 atr_stop initial
                    _short_sl_floor = entry_price + atr * tier1_mult
                    _fixed_sl = max(_fixed_sl, _short_sl_floor)
                    # SL 契约: 不得高于 initial_sl (SHORT 方向 ceiling)
                    if _floor_sl > 0:
                        _fixed_sl = min(_fixed_sl, _floor_sl)
                    if _old_sl > 0:
                        position.current_sl = min(_old_sl, _fixed_sl)
                    else:
                        position.current_sl = _fixed_sl
                # SL 契约生效日志
                if _floor_sl > 0 and _fixed_sl == _floor_sl:
                    logger.debug(
                        f"[SL·契约] {position.symbol} {direction} floor applied: "
                        f"initial_sl=${_floor_sl:.2f} 阻止放宽到 "
                        f"entry±{atr_mult_val}×ATR=${entry_price - atr * atr_mult_val:.2f}"
                    )
                return  # progressive_trailing 已禁用 (2026-06-14), current_sl 无人读取
                        # 唯一活跃止损: atr_stop (entry ± 4×ATR), 由 trailing_stop.py 独立计算

        else:
            # 兜底: atr <= 0 时使用固定百分比止损
            _pt_cfg = {}
            try:
                _pt_cfg = self._load_exit_policy_dict().get("progressive_trailing") or {}
            except Exception:
                _pt_cfg = {}
            _fb_long = float(_pt_cfg.get("fallback_long_sl_pct", 0.92))
            _fb_short = float(_pt_cfg.get("fallback_short_sl_pct", 1.08))
            _old_sl = float(getattr(position, "current_sl", 0) or 0)
            if direction == "LONG":
                _new_sl = entry_price * _fb_long
                position.current_sl = max(_old_sl, _new_sl) if _old_sl > 0 else _new_sl
            else:
                _new_sl = entry_price * _fb_short
                position.current_sl = min(_old_sl, _new_sl) if _old_sl > 0 else _new_sl

        # ── P0 (2026-06-14): 持久化 trail_state + current_sl 到 trail_state_store ──
        # 原问题: current_sl 是 Position 属性，不在 trail_state dict 中，
        #   save_trail_state 只存 highest/lowest/prev_scan → 重启后 current_sl=0
        # 修复: 将 current_sl + initial_sl 注入 trail_state dict 后再持久化
        #   重启时 position restore 从 trail_state 恢复 current_sl
        trail_state["current_sl"] = float(getattr(position, "current_sl", 0) or 0)
        trail_state["initial_sl"] = float(getattr(position, "initial_sl", 0) or 0)
        try:
            import time as _time_mod
            from app.risk.trail_state_store import save_trail_state
            _persist_ok = False
            for _retry_i in range(3):
                if save_trail_state(position.symbol, trail_state):
                    _persist_ok = True
                    break
                if _retry_i < 2:
                    _time_mod.sleep(0.1)
            if not _persist_ok:
                logger.warning(
                    f"[trail_state] {position.symbol} 持久化失败(重试3次均失败)，"
                    f"重启可能导致 peak_price/current_sl 重置"
                )
        except Exception as _persist_err:
            logger.warning(f"[trail_state] {position.symbol} 持久化异常: {_persist_err}")

    # ============================================================
    #  执行退出
    # ============================================================

    def _execute_exit(self, position, reason, execute_close_fn, trail_state, now_ts):
        """执行平仓 + 记录 + 退出质量追踪"""
        # 覆盖 exit_price 为当前价格 (Time Stop 等场景)
        if reason.get("exit_price", 0) <= 0:
            reason["exit_price"] = position.avg_entry_price  # fallback

        trail_state["last_trigger_time"] = now_ts
        # Phase 1 (2026-05-31): close_trigger_time 写入 snapshot 表 (仅 best-effort)
        try:
            from app.risk.trail_state_store import get_trail_state_store
            _store = get_trail_state_store()
            _pid = getattr(position, "position_id", None) or position.symbol
            _trigger_iso = _now_et().isoformat()
            trail_state["close_trigger_time"] = _trigger_iso
            _store.mark_close_triggered(str(_pid), _trigger_iso)
        except Exception as _silent_e:
            logger.debug(f"[trail_snapshot] mark_close_triggered 失败: {_silent_e}")
        position.trail_state = trail_state
        # 类级别冷却记录：防止position对象重建后丢失trail_state导致重复退出
        self._exit_cooldowns[position.symbol] = now_ts

        # ============================================================
        # Task #15 (2026-05-27): 退出链路 trace_id 传递
        #   - entry_trace_id: 从 position 读取（信号生成时创建的 trace）
        #   - exit_trace_id : 退出执行时新生成的唯一ID
        # 写入 position.metadata + reason，供下游 _close_position / save_trade 读取。
        # ============================================================
        entry_trace_id = getattr(position, 'trace_id', '') or ''
        exit_trace_id = f"EXIT-{position.symbol}-{_now_et().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
        try:
            if not isinstance(getattr(position, 'metadata', None), dict):
                position.metadata = {}
            position.metadata["entry_trace_id"] = entry_trace_id
            position.metadata["exit_trace_id"] = exit_trace_id
            position.metadata["trace_id"] = entry_trace_id  # 统一 key, 下游按需取用
        except Exception as _silent_e:
            logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")
        try:
            reason["entry_trace_id"] = entry_trace_id
            reason["exit_trace_id"] = exit_trace_id
            reason["trace_id"] = entry_trace_id
        except Exception as _silent_e:
            logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")

        _trace_pair = f"[trace:{entry_trace_id or 'NONE'}\u2192{exit_trace_id}]"
        logger.warning(
            f"[EXIT]{_trace_pair} Position closed for {position.symbol} | "
            f"{position.direction.value if hasattr(position.direction, 'value') else position.direction} | "
            f"reason={reason.get('reason_cn', reason.get('reason'))} | "
            f"description={reason.get('description', '')}"
        )

        # ── 计算退出指标 (供质量追踪 + 记忆存储复用) ──
        direction_str = position.direction.value if hasattr(position.direction, 'value') else str(position.direction)
        entry_price = position.avg_entry_price
        exit_price = reason.get("exit_price", entry_price)
        if direction_str == "LONG":
            pnl_pct = (exit_price - entry_price) / entry_price if entry_price > 0 else 0.0
        else:
            pnl_pct = (entry_price - exit_price) / entry_price if entry_price > 0 else 0.0

        # ── 幻方 P2 (2026-05-01): 退出质量追踪 ──
        if _QUALITY_TRACKER_AVAILABLE:
            try:
                tracker = get_exit_quality_tracker()
                session = get_shared_kernel().get_current_session()
                tracker.record_exit(
                    symbol=position.symbol,
                    exit_reason=reason.get("reason", "UNKNOWN"),
                    exit_price=exit_price,
                    session=session,
                    direction=direction_str,
                    pnl_pct=round(pnl_pct, 4),
                )
            except Exception as e:
                logger.debug("[退出质量] 记录失败 (不影响主流程): %s", e)

        # 2026-08-27 退役⑦: C5 归因记账已删 (attribution_daily.jsonl 死管线, 见 scheduler_core 同批注释).
        # 顺带修正: 原 except 把归因记账失败误标为"幽灵交易 CRITICAL" — 该记账与交易持久化无关.

        # ── P3 G14: 退出时写入标签化记忆 ──
        try:
            from app.llm.agent_bridge import get_agent_bridge
            bridge = get_agent_bridge()
            session = get_shared_kernel().get_current_session()
            outcome = "win" if pnl_pct > 0 else "loss"
            tags = [
                f"symbol:{position.symbol}",
                f"session:{session}",
                f"outcome:{outcome}",
                f"exit_reason:{reason.get('reason', 'UNKNOWN')}",
                f"direction:{direction_str}",
            ]
            bridge.add_tagged_lesson(
                lesson=f"{position.symbol} {direction_str} exited via {reason.get('reason', 'UNKNOWN')} "
                       f"at {exit_price} with PnL {pnl_pct*100:.1f}%",
                tags=tags,
                session=session,
                symbol=position.symbol,
                outcome=outcome,
                quality=abs(pnl_pct),
            )
        except Exception as e:
            logger.debug("[记忆] 标签记忆写入失败 (不影响主流程): %s", e)

        success = execute_close_fn(position, reason)
        if success:
            logger.info(f"[EXIT]{_trace_pair} ✅ Close confirmed: {position.symbol} | {reason.get('reason', '')}")
            # ATR观察日志: 退出决策关键参数 (2026-05-30)
            try:
                _hold_minutes = getattr(position, 'holding_hours', 0) * 60
                _effective_atr = reason.get('effective_atr', trail_state.get('effective_atr', 0.0))
                _pnl = pnl_pct * 100
                _profit_atr = (exit_price - entry_price) / _effective_atr if _effective_atr > 0 and direction_str == 'LONG' else \
                              (entry_price - exit_price) / _effective_atr if _effective_atr > 0 else 0.0
                logger.info(
                    f"[ATR_EXIT] symbol={position.symbol} exit_reason={reason.get('reason', 'UNKNOWN')} "
                    f"hold_time={_hold_minutes:.0f}min pnl={_pnl:.2f}% "
                    f"profit_atr={_profit_atr:.2f}x effective_atr={_effective_atr:.4f}"
                )
            except Exception:
                pass  # 日志增强不影响核心逻辑
            # ── P0 Fix: 写入 trade_attribution 归因记录 ──
            # position_exit_monitor 是主要退出路径, 之前从未调用 _update_trade_attribution,
            # 导致所有通过此路径退出的交易无归因记录 (8 次 EXIT 全部缺失)
            try:
                from app.pipeline.order_executor import _update_trade_attribution
                meta = getattr(position, 'metadata', {}) or {}
                trace_id = entry_trace_id or getattr(position, 'position_id', '')
                pnl = (exit_price - entry_price) * position.size if direction_str == "LONG" else (entry_price - exit_price) * position.size
                _update_trade_attribution(
                    trace_id=trace_id,
                    symbol=position.symbol,
                    pnl=pnl,
                    pnl_pct=pnl_pct,
                    exit_reason=reason.get("reason", "UNKNOWN"),
                    holding_hours=position.holding_hours,
                    signal_strength=meta.get("signal_strength", 0),
                    signal_confidence=meta.get("signal_confidence", 0.0),
                    max_drawdown=meta.get("max_drawdown", 0.0),
                )
            except Exception as e:
                logger.debug("[归因] trade_attribution 更新失败 (不影响退出): %s", e)

            # WebSocket 实时通知 Dashboard
            try:
                from app.web_dashboard.routes.ws import publish_event_sync
                publish_event_sync("position_update", {
                    "action": "exit",
                    "symbol": position.symbol,
                    "direction": direction_str,
                    "reason": reason.get("reason", "UNKNOWN"),
                    "reason_cn": reason.get("reason_cn", ""),
                    "pnl_pct": round(pnl_pct * 100, 2),
                    "exit_price": exit_price,
                })
            except Exception:
                pass
        else:
            logger.error(f"[EXIT]{_trace_pair} ❌ Close failed: {position.symbol} | {reason.get('reason', '')}")

    # ============================================================
    #  接近止损预警 (Dashboard + Push 通知)
    # ============================================================

    def _check_approaching_stop(
        self, position, current_price: float, effective_atr: float,
        entry_price: float, direction: str,
        trail_state: Optional[Dict[str, Any]] = None,
    ) -> None:
        """接近止损预警 — 当价格距**实际生效**止损线 < 1.5 ATR 时发出告警

        不干预退出逻辑, 仅发送通知到:
          - WebSocket risk_alert (Dashboard 实时展示)
          - PushHub RISK_ALERT (DingTalk/飞书)

        2026-11-20 (DEB-20261120 §R2): 止损线改为优先读 trailing_stop 规则本轮写入的
          `trail_state["enforcing_stop"]` (= compute_stop_lines 的 final_stop, 已含
          hard_stop 帽 / 成本缓冲 / initial_sl 地板)。原实现自行推算
          `entry − effective_atr × atr_mult`, 与执行线不同源: 实测 US.MU 告警显示
          669.47 (距 3.2%) 而执行线是 690.587 (距 0.71%), 接近程度被低估约 4.5×;
          且当 ATR 走 `|entry-initial_sl|/2` 代理时, 该公式循环恒等于 initial_sl。
          规则本轮未产出线时 (如 profit_atr<=0 且无 guardian 提前 return None) 才回退
          旧公式, 并显式标注 line=fallback, 不再冒充执行线。
        """
        if effective_atr <= 0 or entry_price <= 0:
            return

        symbol = getattr(position, 'symbol', '?')

        # 优先: 规则本轮算出的生效线 (单一真源, 不在此处重算公式)
        atr_stop = None
        line_source = "fallback"
        if isinstance(trail_state, dict):
            _enforcing = trail_state.get("enforcing_stop")
            if isinstance(_enforcing, (int, float)) and _enforcing > 0:
                atr_stop = float(_enforcing)
                line_source = "enforcing"

        if atr_stop is None:
            # 回退: 规则本轮未产出生效线。此线**不是**执行线, 仅作近似预警。
            atr_mult = 4.0
            try:
                _policy = self._load_exit_policy_dict()
                atr_mult = float(
                    _policy.get("exit_rules", {}).get("atr_stop", {}).get(
                        "multiplier_by_profit", {}).get("initial", 2.0)
                )
            except Exception:
                pass
            atr_stop = (entry_price - effective_atr * atr_mult if direction == "LONG"
                        else entry_price + effective_atr * atr_mult)
            logger.debug(
                f"[接近止损] {symbol} 无 enforcing_stop, 回退 entry±{atr_mult}×ATR 近似线 "
                f"${atr_stop:.2f} (非执行线)"
            )

        if direction == "LONG":
            sl_distance = current_price - atr_stop  # 正=安全, 负=已穿
        else:
            sl_distance = atr_stop - current_price  # 正=安全, 负=已穿

        sl_distance_atr = sl_distance / effective_atr if effective_atr > 0 else 99.0
        sl_distance_pct = sl_distance / current_price * 100 if current_price > 0 else 99.0

        # 阈值: < 1.5 ATR 触发预警
        if sl_distance_atr >= 1.5:
            return

        # 分级
        severity = "CRITICAL" if sl_distance_atr < 0.5 else "WARNING"

        # 去重: 300s cooldown per symbol
        now = time.time()
        last_alert = self._approaching_stop_alerts.get(symbol, 0)
        if (now - last_alert) < 300:
            return
        self._approaching_stop_alerts[symbol] = now

        logger.warning(
            f"[接近止损] {symbol} {direction} "
            f"current=${current_price:.2f} atr_stop=${atr_stop:.2f} "
            f"distance={sl_distance_atr:.1f}ATR ({sl_distance_pct:.1f}%) "
            f"severity={severity} line={line_source}"
        )

        # 通知 1: WebSocket → Dashboard 实时展示
        try:
            from app.web_dashboard.routes.ws import publish_event_sync
            publish_event_sync("risk_alert", {
                "level": severity,
                "symbol": symbol,
                "direction": direction,
                "message": f"距止损 {sl_distance_pct:.1f}% ({sl_distance_atr:.1f}×ATR)",
                "current_price": round(current_price, 2),
                "atr_stop": round(atr_stop, 2),
                "sl_distance_atr": round(sl_distance_atr, 2),
                "stop_line_source": line_source,
            })
        except Exception:
            pass

        # 通知 2: PushHub → DingTalk/飞书
        try:
            from app.push import get_push_hub, approaching_stop
            msg = approaching_stop(
                symbol=symbol,
                direction=direction,
                sl_distance_pct=sl_distance_pct,
                sl_distance_atr=sl_distance_atr,
                severity=severity,
            )
            get_push_hub().push(msg)
        except Exception as _push_err:
            logger.debug(f"[接近止损] PushHub 推送失败: {_push_err}")

    # ============================================================
    #  ATR 获取 (复用主进程 quote_ctx)
    # ============================================================

    def _get_atr(self, symbol: str) -> float:
        """动态 ATR: 日K基线 + VIX缩放 + 日内波动底限 (2026-06-07)

        修复: 原实现按日缓存, 今天开盘用昨天波动率 → 大波动日被过早止损.
        新实现:
          1. 日K ATR-14 作为基线 (5分钟刷新, 不再按日缓存)
          2. VIX 缩放: VIX/20 作为波动放大因子 (VIX=30 → 1.5×)
          3. 日内波动底限: 取当日 5min K 线的 high-low 作为 real-time TR
        """
        now = time.time()
        cached = self._atr_cache.get(symbol)
        # 5 分钟刷新 (原来按日缓存, 现在动态更新)
        if cached and (now - cached.get('ts', 0)) < 300:
            return cached.get('value', 0.0)

        # 1. 日K ATR 基线
        daily_atr = 0.0
        try:
            daily_atr = self._calc_atr_from_kline(symbol)
        except Exception as e:
            self._warn_atr_failure(symbol, f"ATR 获取异常 {type(e).__name__}: {e}")

        if daily_atr <= 0:
            if cached:
                # DEB-20260903 #108: 失败路径缓存设最大年龄 — 原不检查缓存时间戳,
                #   ATR 持续获取失败时过期缓存被无限期复用, 止损位偏离实际波动.
                #   超过最大年龄返回 0 (保守) 并告警数据源异常.
                _age = now - cached.get('ts', 0)
                if _age < self.ATR_FAIL_CACHE_MAX_AGE_SECONDS:
                    return cached.get('value', 0.0)
                logger.warning(
                    f"[ATR] {symbol} 数据源持续异常, 缓存已 {_age:.0f}s "
                    f"(> {self.ATR_FAIL_CACHE_MAX_AGE_SECONDS}s) 不再复用, 返回 0 保守处理")
            return 0.0

        # 2. VIX 缩放 (VIX=20 为基线, VIX 越高 ATR 越大)
        vix = self._get_vix()
        if not vix or vix <= 0:
            # 与旧 `vix = self._get_vix() or 20.0` 数值等价 (基线 20 ⇒ 不放大),
            # 但把"静默用基线"变成可见告警: 极端波动期缺 VIX 会让止损按平静市宽度算。
            logger.warning("[ATR] VIX 不可用, 使用基线 20.0 (不做波动放大, 止损可能偏窄)")
            vix = 20.0
        vix_baseline = 20.0
        vix_factor = max(1.0, vix / vix_baseline)
        # 限制: 最多放大 2.5×, 防止 VIX 极端值过度放大
        vix_factor = min(vix_factor, 2.5)
        atr = daily_atr * vix_factor

        # 3. 日内波动底限 (取当日 5min K 的 high-low 作为实时 TR 代理)
        try:
            intraday_range = self._get_intraday_range(symbol)
            if intraday_range > 0:
                # 日内底限 = 当日极差的 50% (保守估计, 不要求覆盖全天)
                atr = max(atr, intraday_range * 0.5)
        except Exception:
            pass

        self._atr_cache[symbol] = {'ts': now, 'value': atr}

        # 持久化 ATR 到 DB (供 protection_monitor cron 读取)
        self._persist_atr_to_db(symbol, atr)

        # 首次或 VIX 变化时打日志
        if not cached or abs(cached.get('value', 0) - atr) / max(cached.get('value', 1), 0.01) > 0.1:
            logger.debug(
                f"[ATR动态] {symbol}: daily={daily_atr:.3f} × vix_factor={vix_factor:.2f} "
                f"(VIX={vix:.1f}) = {atr:.3f}"
            )

        return atr

    def _get_vix(self) -> Optional[float]:
        """获取当前 VIX 现货指数 (缓存 5 分钟)

        优先级 (2026-06-14 修复: VIXY → ^VIX 现货):
          1. AlphaVantage ^VIX 现货指数 (精确值, 5min 缓存)
          2. Futu US.VIXY (VIX 期货 ETF, 有期限结构偏移, 仅作为降级)
          3. 旧缓存
        """
        now = time.time()
        if self._vix_cached and (now - self._vix_ts) < 300:
            return self._vix_cached

        # ── 优先: AlphaVantage ^VIX 现货 (精确值) ──
        try:
            # 2026-11-03 性能批: 原每次 new AlphaVantageProvider() → 每轮一条
            #   requests.Session + 新的日配额计数器 (实测一个时段 137 次初始化)。
            #   改共享单例; 本方法自身 300s 缓存语义不变。
            from app.data.alphavantage_provider import get_alpha_vantage_provider
            provider = get_alpha_vantage_provider()
            # 2026-11-09 (RFC-190 第三轮): 原来调 get_vix() —— 它在失败时返回**兜底 20.0**
            #   (truthy), 于是一次取数失败会把 20.0 当作真值缓存 5 分钟, 而 ATR 用 VIX/20
            #   做波动放大 ⇒ 高波动期静默"不放大止损"。改用 get_vix_or_none(), 拿不到就
            #   走 VIXY 降级腿, 而不是把 20.0 当真值。
            vix = provider.get_vix_or_none()
            if vix and vix > 0:
                self._vix_cached = float(vix)
                self._vix_ts = now
                return self._vix_cached
        except Exception as _av_err:
            logger.debug(f"[VIX] AlphaVantage 获取失败: {_av_err}")

        # ── 降级: Futu VIXY (期货 ETF, 有 contango/backwardation 偏移) ──
        try:
            if self._quote_ctx:
                from futu import KLType, AuType
                from datetime import date as _d, timedelta as _td
                # DEB-20260904 #194: 日K窗口端点用 ET 日期 — 服务器本地 date.today()
                # 在 CST 午后已是"明天", 美股日K窗口错位一天
                from app.utils.timezone import now_et as _now_et_d
                _today_et = _now_et_d().date()
                _end_v = _today_et.isoformat()
                _start_v = (_today_et - _td(days=10)).isoformat()
                ret, data, _ = self._quote_ctx.request_history_kline(
                    "US.VIXY", ktype=KLType.K_DAY, max_count=10,
                    start=_start_v, end=_end_v
                )
                if ret == 0 and data is not None and len(data) > 0:
                    vixy_close = float(data["close"].values[-1])
                    # 2026-11-09 (RFC-190 第三轮): 此处原用 `* 1.05` —— 与全仓单一真源
                    #   `vix_source.VIXY_CONTANGO_FACTOR=0.85` **方向相反** (1.05 会把 VIX
                    #   算得比 VIXY 还高, 而 VIXY 是 VIX 期货 ETF, 正常应高于现货)。
                    #   同一标的两个系数 ⇒ 口径漂移 (vix_source 立项要消灭的正是这类复制)。
                    from app.data.vix_source import vixy_to_vix
                    vix_estimated = vixy_to_vix(vixy_close)
                    if vix_estimated is None:
                        raise ValueError(f"VIXY close invalid: {vixy_close}")
                    logger.debug(
                        f"[VIX] VIXY=${vixy_close:.2f} → 估计 VIX≈{vix_estimated:.2f} "
                        f"(降级源, 精度有限)"
                    )
                    self._vix_cached = vix_estimated
                    self._vix_ts = now
                    return self._vix_cached
        except Exception as _silent_e:
            logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")

        return self._vix_cached  # 返回旧缓存或 None

    def _warn_atr_failure(self, symbol: str, detail: str) -> None:
        """ATR 取数失败可见化 (2026-11-20, DEB-20261120 §R3) — 每标的 300s 节流。

        原实现失败只落 DEBUG 或静默 `return 0.0` ⇒ 根因不可见: 实测 US.MU 单日 1408 次
        `[ATR底限]` 告警, 却查不到任何一次取数失败的原因; 而进程外用同一条 API 路径实调
        `ret=0 rows=277 ATR14=64.17` 完好, 共享日K缓存也有该标的 276 根 ⇒ 失败发生在
        进程内且被吞掉。本函数**只加可见性, 不改任何 ATR 取值与止损行为**。
        节流窗与 `_get_atr` 的 300s 缓存对齐, 避免每 15s 一轮的告警风暴。
        """
        now = time.time()
        if not hasattr(self, "_atr_fail_warn_ts"):
            self._atr_fail_warn_ts = {}
        if now - self._atr_fail_warn_ts.get(symbol, 0) < 300:
            return
        self._atr_fail_warn_ts[symbol] = now
        logger.warning(
            f"[ATR取数失败] {symbol}: {detail} → ATR=0, 止损将走底限代理 "
            f"(300s 内同标的不重复告警)"
        )

    def _calc_atr_from_kline(self, symbol: str) -> float:
        """从日 K 线计算 ATR (14 周期) + 中位 TR 底限"""
        if not self._quote_ctx:
            self._warn_atr_failure(symbol, "quote_ctx 未就绪 (None/False)")
            self._atr_source_shadow(symbol, 0.0, 0)
            return 0.0

        try:
            from futu import KLType, AuType
            from datetime import date as _d, timedelta as _td
            # DEB-20260904 #194: 同上 — ATR 日K窗口端点用 ET 日期
            from app.utils.timezone import now_et as _now_et_a
            _today_et_a = _now_et_a().date()
            _end_a = _today_et_a.isoformat()
            _start_a = (_today_et_a - _td(days=400)).isoformat()
            ret, data, _ = self._quote_ctx.request_history_kline(
                symbol, ktype=KLType.K_DAY, max_count=320,
                start=_start_a, end=_end_a
            )

            if ret == 0 and data is not None and len(data) >= 15:
                data_raw = data  # D1 额度止血 (2026-12-11, 用户授权): 原第二次同参请求复用首次数据
                data = data.copy()
                data['prev_close'] = data['close'].shift(1)
                data['tr1'] = data['high'] - data['low']
                data['tr2'] = abs(data['high'] - data['prev_close'])
                data['tr3'] = abs(data['low'] - data['prev_close'])
                data['tr'] = data[['tr1', 'tr2', 'tr3']].max(axis=1)
                atr = float(data['tr'].rolling(window=14).mean().iloc[-1])

                # Volatility Floor
                try:
                    # 原为同参第二次 request_history_kline (每持仓每轮烧 2 槽);
                    # 同参同窗返回等价, 复用首次原始数据逐值等价且免半截 bar 时点漂移
                    if data_raw is not None and len(data_raw) > 2:
                        data200 = data_raw.copy()
                        data200['prev_close'] = data200['close'].shift(1)
                        data200['tr'] = data200[['high', 'low', 'prev_close']].apply(
                            lambda r: max(r['high'] - r['low'],
                                         abs(r['high'] - r['prev_close']),
                                         abs(r['low'] - r['prev_close'])), axis=1
                        )
                        median_tr = float(data200['tr'].dropna().median())
                        # P1 修复 (2026-05-29): floor系数0.7→0.85，防止极端缩水
                        # Phase 3 (2026-05-31): 系数外部化 (atr_floor_coef)
                        try:
                            _floor_coef = float(
                                (self._load_exit_policy_dict().get("progressive_trailing") or {}).get(
                                    "atr_floor_coef", 0.85)
                            )
                        except Exception:
                            _floor_coef = 0.85
                        atr = max(atr, median_tr * _floor_coef)
                except Exception as _silent_e:
                    logger.warning(f"[silent_except:position_exit_monitor.py] {_silent_e}")

                _last_bar = data.iloc[-1]
                _sdk_last_bar = str(_last_bar.get("time_key", _last_bar.get("time", "")))[:10]
                self._atr_source_shadow(symbol, atr, len(data), sdk_last_bar=_sdk_last_bar)
                return atr

            self._warn_atr_failure(
                symbol,
                f"日K未达可用条件 ret={ret} rows={0 if data is None else len(data)} "
                f"msg={getattr(data, 'msg', None)} (需 ret=0 且 rows>=15)"
            )
            _failed_last_bar = ""
            if data is not None and len(data):
                _last_failed = data.iloc[-1]
                _failed_last_bar = str(_last_failed.get("time_key", _last_failed.get("time", "")))[:10]
            self._atr_source_shadow(symbol, 0.0, len(data) if data is not None else 0,
                                    sdk_last_bar=_failed_last_bar)
        except Exception as e:
            self._warn_atr_failure(symbol, f"日K请求异常 {type(e).__name__}: {e}")
            self._atr_source_shadow(symbol, 0.0, 0)

        return 0.0

    def _atr_source_shadow(self, symbol: str, atr_sdk: float, n_sdk: int,
                           _out_path=None, sdk_last_bar=None) -> None:
        """D1 后半影子仪器 (2026-12-11, DEB-20261210-netcap-speedup §5.2 D1, record-only).

        EXIT_MONITOR_ATR_SOURCE_SHADOW=1 时对照 router 共享日K路径计算的 ATR 与
        现行 SDK 直连值, 落 jsonl 供复权/窗口等价窗结算; 默认关=零变更。
        每标的 300s 节流。OK/ERROR 均落行，防止只留成功样本造成覆盖率假绿；
        任何异常只影响影子，不影响主判定。切换数据源须等价窗过门后另批 + 用户裁。
        """
        import os
        if os.environ.get("EXIT_MONITOR_ATR_SOURCE_SHADOW") != "1":
            return
        now = time.time()
        if not hasattr(self, "_atr_src_shadow_ts"):
            self._atr_src_shadow_ts = {}
        if now - self._atr_src_shadow_ts.get(symbol, 0.0) < 300.0:
            return
        self._atr_src_shadow_ts[symbol] = now
        rec = {"ts": now, "symbol": symbol, "status": "ERROR",
               "last_bar_sdk": str(sdk_last_bar or "")[:10]}
        try:
            from app.data.market_data_router import get_market_data_router
            bars = get_market_data_router().get_daily_bars(symbol, count=320)
            if not bars or len(bars) < 15:
                raise ValueError(f"共享日K不足: rows={0 if not bars else len(bars)}")
            import pandas as pd
            df = pd.DataFrame(bars)
            df['prev_close'] = df['close'].shift(1)
            tr = pd.concat([df['high'] - df['low'],
                            (df['high'] - df['prev_close']).abs(),
                            (df['low'] - df['prev_close']).abs()], axis=1).max(axis=1)
            atr_shared = float(tr.rolling(window=14).mean().iloc[-1])
            median_tr = float(tr.dropna().median())
            try:
                _coef = float((self._load_exit_policy_dict().get("progressive_trailing") or {}).get(
                    "atr_floor_coef", 0.85))
            except Exception as exc:
                logger.warning(f"[ATR双源影子] floor系数读取失败，使用0.85: {exc}", exc_info=True)
                _coef = 0.85
            atr_shared = max(atr_shared, median_tr * _coef)
            diff_bps = (round((atr_shared - atr_sdk) / atr_sdk * 10000, 3)
                        if atr_sdk > 0 else None)
            last_shared = str(bars[-1].get("time", bars[-1].get("time_key", "")))[:10]
            rec.update({
                "status": "OK", "atr_sdk": round(atr_sdk, 6),
                "atr_shared": round(atr_shared, 6), "diff_bps": diff_bps,
                "n_sdk": n_sdk, "n_shared": len(bars),
                "last_bar_shared": last_shared,
                "same_last_bar": bool(rec["last_bar_sdk"] and rec["last_bar_sdk"] == last_shared),
                "same_bar_count": n_sdk == len(bars),
            })
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"
            logger.warning(f"[ATR双源影子] {symbol} 采集失败: {exc}", exc_info=True)

        try:
            if _out_path:
                out = Path(_out_path)
            else:
                from app.core.paths import get_data_dir
                out = get_data_dir() / "shadow" / "exit_monitor_atr_source_shadow.jsonl"
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("a", encoding="utf-8") as f:
                import json as _json
                f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as exc:
            logger.warning(f"[ATR双源影子] {symbol} 写盘失败: {exc}", exc_info=True)

    def _get_intraday_range(self, symbol: str) -> float:
        """获取当日盘中极差 (high - low), 用作实时波动底限 (2026-06-07)

        从 Futu 1min K 线取今日数据, 计算 high - low.
        开盘前/无数据时返回 0.
        """
        if not self._quote_ctx:
            return 0.0
        try:
            from futu import KLType, AuType
            today_et = _now_et().strftime('%Y-%m-%d')
            ret, data, _ = self._quote_ctx.request_history_kline(
                symbol, ktype=KLType.K_1M, max_count=390, autype=AuType.QFQ,
                start=today_et, end=f"{today_et} 23:59:59",
            )
            if ret == 0 and data is not None and len(data) >= 2:
                today_high = float(data['high'].max())
                today_low = float(data['low'].min())
                return max(0.0, today_high - today_low)
        except Exception:
            pass
        return 0.0

    def _persist_atr_to_db(self, symbol: str, atr: float) -> None:
        """持久化 ATR 到 SQLite (供 protection_monitor cron 读取)

        DB: data/atr_cache.db, 表: atr_cache (symbol PK, atr, ts)
        """
        try:
            db_path = str(BASE_DIR / "data" / "atr_cache.db")
            conn = safe_sqlite_connect(db_path, timeout=5)
            conn.execute(
                "CREATE TABLE IF NOT EXISTS atr_cache "
                "(symbol TEXT PRIMARY KEY, atr REAL, ts REAL)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO atr_cache (symbol, atr, ts) VALUES (?, ?, ?)",
                (symbol, atr, time.time()),
            )
            conn.commit()
            conn.close()
        except Exception as _atr_db_err:
            logger.debug(f"[ATR缓存] {symbol} 写入失败: {_atr_db_err}")

    # ============================================================
    #  辅助: 清理 trail_state 脏数据
    # ============================================================

    @staticmethod
    def clean_trail_state(db_path: str, active_symbols: List[str]) -> int:
        """清理 trail_state 中已平仓的脏记录"""
        try:
            conn = safe_sqlite_connect(db_path, timeout=10)
            cursor = conn.cursor()
            cursor.execute("SELECT symbol FROM trail_state")
            all_symbols = [row[0] for row in cursor.fetchall()]
            dirty = [s for s in all_symbols if s not in active_symbols]
            for sym in dirty:
                cursor.execute("DELETE FROM trail_state WHERE symbol = ?", (sym,))
                logger.info(f"🧹 清理 trail_state 脏记录: {sym}")
            conn.commit()
            conn.close()
            return len(dirty)
        except Exception as e:
            logger.error(f"清理 trail_state 失败: {e}")
            return 0


# 全局单例
_exit_monitor: Optional[ExitMonitor] = None


def get_exit_monitor() -> ExitMonitor:
    """获取 ExitMonitor 单例"""
    global _exit_monitor
    if _exit_monitor is None:
        _exit_monitor = ExitMonitor()
    return _exit_monitor


def get_cached_atr(symbol: str) -> float:
    """暴露 ATR 缓存供 Dashboard 等外部模块使用

    返回 ExitMonitor 最近计算的 ATR 值 (含 VIX 缩放 + 日内底限).
    缓存未命中或 ExitMonitor 未初始化时返回 0.0.
    """
    if _exit_monitor is not None:
        cached = _exit_monitor._atr_cache.get(symbol)
        if cached:
            return float(cached.get('value', 0.0))
    return 0.0
