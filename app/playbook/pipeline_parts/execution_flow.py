"""auto_execute 装配域 (阶段 9 迁自 app/playbook/pipeline.py)。"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple


def _day_shift(day: str, days: int) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _entry_date_et(entry_time: Any, today: str) -> Optional[str]:
    """入场时间对应的 ET 日期；naive 按仓内约定视为北京时区，解析失败保守返回 today。"""
    if not entry_time:
        return today
    try:
        from datetime import datetime
        from app.utils.timezone import to_et
        return to_et(datetime.fromisoformat(str(entry_time))).date().isoformat()
    except (TypeError, ValueError):
        return today


def load_budget_and_guardrails(
    today: str,
    *,
    resolve_sizing_base: Callable,
    logger,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """返回 (执行上下文, 终止结果); DB 日帽查询失败保持 fail-close。"""
    max_deploy = 0.0
    try:
        from app.core.db_utils import safe_sqlite_connect
        from app.core.paths import get_trade_records_db_for_arm
        connection = safe_sqlite_connect(
            get_trade_records_db_for_arm("sim"), timeout=5
        )
        row = connection.execute(
            "SELECT COALESCE(SUM(entry_price * quantity), 0) FROM trade_records "
            "WHERE source_type='PLAYBOOK_SIM' AND (exit_time IS NULL OR exit_time = '')"
        ).fetchone()
        connection.close()
        max_deploy = row[0] if row else 0.0
    except Exception as error:
        max_deploy = float("inf")
        logger.error(
            f"[playbook] R1b 预算查询失败 → fail-close 拦后续开仓: {error}"
        )

    from app.playbook.config import get_playbook_config
    from app.risk.capital_safety import get_capital_safety_system
    playbook_config = get_playbook_config()

    budget_limit = 0.0
    budget_source = "unavailable"
    budget_status = "unknown"
    budget_detail = {}
    try:
        capital_safety = get_capital_safety_system()
        # 首批B (2026-12-04): 优先读结构化状态, 区分"已确认耗尽 / 未知 / bootstrap / 正预算".
        _status_fn = getattr(capital_safety, "get_auto_budget_status", None)
        if callable(_status_fn):
            _budget_state = _status_fn()
            budget_limit = float(_budget_state.get("budget") or 0.0)
            budget_status = str(_budget_state.get("status") or "unknown")
            budget_detail = _budget_state
        else:
            # 兼容旧实现/桩: 只有 float 口时, 0 视为 unknown (保持既有 fallback 契约).
            budget_limit = capital_safety.get_available_budget_for_auto()
            budget_status = "ok" if budget_limit > 0 else "unknown"
        budget_source = "capital_safety_auto_budget"
    except Exception as error:
        logger.warning(
            f"[playbook] capital_safety auto_budget 读取失败: {error}"
        )
    # 首批B: 已确认耗尽 ≠ 未知. 账户已刷新且 broker 上报 bp<=0 ⇒ 本轮拒绝新仓,
    #   不得按权益×80% 回填 (病灶: $100k 权益/零购买力 → $80k 本地预算, $6k 候选过预检).
    #   unknown/bootstrap 仍走下方既有安全契约; 本终止不触碰退出/撤单/对账链路.
    if budget_status == "exhausted":
        logger.warning(
            "[playbook] 券商购买力已确认耗尽 (账户已刷新, bp<=0) → 本轮拒绝新仓, 不用权益回填"
        )
        return None, {
            "date": today,
            "executed": 0,
            "skipped": 0,
            "reason": "broker_buying_power_exhausted",
            "detail": (
                f"buying_power={budget_detail.get('buying_power')}, "
                f"refreshed={budget_detail.get('refreshed')}, status=exhausted"
            ),
        }
    if budget_limit <= 0:
        risk_base = resolve_sizing_base(playbook_config)
        budget_limit = risk_base * 0.8
        budget_source = f"fallback_{risk_base:.0f}×80%"
    logger.info(
        f"[playbook] 预算上限: ${budget_limit:,.0f} "
        f"(来源={budget_source}), 已部署=${max_deploy:,.0f}"
    )

    risk_base_capital = resolve_sizing_base(playbook_config)
    daily_notional_cap_pct = float(
        playbook_config.get("daily_notional_cap_pct", 0.80)
    )
    daily_notional_cap = risk_base_capital * daily_notional_cap_pct
    max_daily_positions = int(
        playbook_config.get("max_daily_positions", 16)
    )
    max_new_per_cycle = int(
        playbook_config.get("max_new_positions_per_cycle", 3)
    )
    max_open_positions = int(playbook_config.get("max_open_positions", 999))

    today_opened_notional = 0.0
    today_opened_count = 0
    open_positions_count = 0
    try:
        from app.core.db_utils import safe_sqlite_connect
        from app.core.paths import get_trade_records_db
        connection = safe_sqlite_connect(get_trade_records_db(), timeout=5)
        try:
            # DA 基线分配统计排除 X1；上方 max_deploy 与 sim_entry_budget 的
            # 全局账户风险仍包含 X1，防止借隔离绕过总敞口/回撤约束。
            # 2027-01-02: 不再用 substr(entry_time,1,10) 当 ET 日 —— 历史行混存
            # naive/+08:00/-04:00/-05:00，直接截日期会把其他时区的墙钟算进当日额度。
            # 先按字符串粗筛近 4 天，再逐行换算 ET 日；无法解析的行保守计入当日。
            rows = connection.execute(
                "SELECT entry_time, COALESCE(entry_price * quantity, 0) "
                "FROM trade_records WHERE substr(entry_time,1,10) >= ? "
                "AND source_type IN ('PLAYBOOK_SIM','PLAYBOOK_LIVE') "
                "AND (NOT json_valid(COALESCE(metadata_json,'')) "
                "OR COALESCE(json_extract(metadata_json,'$.experiment_arm'),'') <> 'EXT_X1')",
                (_day_shift(today, -4),)
            ).fetchall()
            for entry_time, notional in rows:
                if _entry_date_et(entry_time, today) == today:
                    today_opened_notional += float(notional or 0)
                    today_opened_count += 1
            open_row = connection.execute(
                "SELECT COUNT(*) FROM trade_records "
                "WHERE source_type IN ('PLAYBOOK_SIM','PLAYBOOK_LIVE') "
                "AND (exit_time IS NULL OR exit_time = '') "
                "AND (NOT json_valid(COALESCE(metadata_json,'')) "
                "OR COALESCE(json_extract(metadata_json,'$.experiment_arm'),'') <> 'EXT_X1')"
            ).fetchone()
            open_positions_count = int(open_row[0] or 0)
        finally:
            connection.close()
    except Exception as error:
        logger.error(
            f"[playbook] 查询当日已开仓失败, fail-close 拦截本轮: {error}"
        )
        return None, {
            "date": today,
            "executed": 0,
            "skipped": 0,
            "reason": "daily_guardrail_query_failed",
            "detail": str(error),
        }

    logger.info(
        f"[playbook] 单日 guardrail: notional_cap=${daily_notional_cap:,.0f} "
        f"({daily_notional_cap_pct*100:.0f}% of ${risk_base_capital:,.0f}), "
        f"max_daily_positions={max_daily_positions}, "
        f"已开仓: ${today_opened_notional:,.0f}/{today_opened_count}笔, "
        f"在仓标的={open_positions_count}/{max_open_positions}"
    )

    return {
        "max_deploy": max_deploy,
        "playbook_config": playbook_config,
        "budget_limit": budget_limit,
        "risk_base_capital": risk_base_capital,
        "daily_notional_cap": daily_notional_cap,
        "daily_notional_cap_pct": daily_notional_cap_pct,
        "max_daily_positions": max_daily_positions,
        "max_new_per_cycle": max_new_per_cycle,
        "max_open_positions": max_open_positions,
        "today_opened_notional": today_opened_notional,
        "today_opened_count": today_opened_count,
        "open_positions_count": open_positions_count,
    }, None
