"""
风控路由 — 风控状态 + PnL 历史 + 策略状态

/api/risk/status 保留向后兼容, 内部使用 DataService 共享缓存
"""
import asyncio
import logging
from datetime import datetime
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from app.web_dashboard.data_service import get_data_service, safe_float, et_today, et_days_ago
from app.web_dashboard.api_response import api_ok, api_error, err_broker_unavailable

logger = logging.getLogger("ftseek_us.routes.risk")
router = APIRouter()

_EMERGENCY_TARGET_ENV = "REAL"
# 未识别状态一律按未决处理；不能用未知字符串推定安全终态。
_TERMINAL_ORDER_STATUSES = {
    "FILLED", "FILLED_ALL", "CANCELLED", "CANCELLED_ALL", "CANCELLED_PART",
    "FAILED", "SUBMIT_FAILED", "TIMEOUT", "DISABLED", "DELETED", "REJECTED",
}


def _nonnegative_qty(value):
    try:
        parsed = int(abs(float(value)))
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _close_execution_receipt(symbol: str, requested_qty: int, result: dict) -> dict:
    """保留旧 success=已受理，另输出实际成交证据；缺证据只报 unknown。"""
    execution = result.get("execution") or {}
    order = result.get("order") or {}
    accepted_value = execution.get("accepted", result.get("success", False))
    accepted = None if accepted_value is None else bool(accepted_value)
    filled_qty = _nonnegative_qty(execution.get("filled_qty", 0))
    remaining_qty = _nonnegative_qty(execution.get("remaining_qty")) if execution else None
    unfilled_qty = _nonnegative_qty(execution.get("unfilled_qty")) if execution else None
    outcome = str(execution.get("outcome") or ("accepted_pending" if accepted else "rejected"))
    return {
        "symbol": symbol,
        "requested_qty": requested_qty,
        "accepted": accepted,
        "outcome": outcome,
        "filled_qty": filled_qty,
        "unfilled_qty": unfilled_qty,
        "remaining_qty": remaining_qty,
        "verified_remaining_qty": None,
        "order_id": str(execution.get("order_id") or order.get("order_id") or ""),
        "order_status": str(execution.get("order_status") or order.get("status") or "UNKNOWN"),
        "residual_order_status": str(execution.get("residual_order_status") or "unknown"),
        "protection_rebuild_status": str(execution.get("protection_rebuild_status") or "unknown"),
        "error": result.get("error") or order.get("error_msg") or None,
    }


def _apply_emergency_verification(outcomes, skipped_playbook, initial_symbols,
                                  position_snapshot, order_snapshot):
    """以同账户最新券商仓位和订单终态计算 fully_flat，不使用缓存/DB 降级。"""
    remaining_positions = []
    final_qty_by_symbol = {}
    unknown_qty_symbols = set()
    positions_authoritative = bool(
        position_snapshot.get("authoritative")
        and position_snapshot.get("trd_env") == _EMERGENCY_TARGET_ENV
    )
    if positions_authoritative:
        for row in position_snapshot.get("positions") or []:
            symbol = str(row.get("code", ""))
            qty = _nonnegative_qty(row.get("qty"))
            if qty is None:
                unknown_qty_symbols.add(symbol)
                remaining_positions.append({"symbol": symbol, "qty": None, "status": "unknown"})
            else:
                final_qty_by_symbol[symbol] = qty
                if qty > 0:
                    remaining_positions.append({"symbol": symbol, "qty": qty, "status": "remaining"})

    for outcome in outcomes:
        if not positions_authoritative:
            continue
        if outcome["symbol"] in unknown_qty_symbols:
            outcome["verified_remaining_qty"] = None
            outcome["outcome"] = "unknown"
            continue
        verified = final_qty_by_symbol.get(outcome["symbol"], 0)
        outcome["verified_remaining_qty"] = verified
        if verified == 0 and outcome["accepted"] and outcome["outcome"] == "filled":
            outcome["outcome"] = "closed"
        elif verified > 0 and (outcome["filled_qty"] or 0) > 0:
            outcome["outcome"] = "partial"
        elif verified > 0 and outcome["outcome"] != "rejected":
            outcome["outcome"] = "unknown"

    unresolved_orders = []
    orders_authoritative = bool(
        order_snapshot.get("broker_ok")
        and order_snapshot.get("trd_env") == _EMERGENCY_TARGET_ENV
    )
    if orders_authoritative:
        orders = order_snapshot.get("orders") or []
        by_id = {str(order.get("order_id", "")): order for order in orders}
        target_symbols = set(initial_symbols)
        for order in orders:
            status = str(order.get("order_status", "UNKNOWN")).upper()
            code = str(order.get("code", ""))
            # 初始即零持仓时，任何活跃美股订单都可能重新建仓；有目标仓时
            # 只核请求标的及本批委托，避免把无关订单混入目标范围。
            in_scope = not target_symbols or code in target_symbols
            if in_scope and status not in _TERMINAL_ORDER_STATUSES:
                unresolved_orders.append(order)
        for outcome in outcomes:
            if not outcome["accepted"]:
                continue
            order_id = outcome["order_id"]
            if not order_id:
                unresolved_orders.append({"symbol": outcome["symbol"], "status": "ORDER_ID_MISSING"})
                continue
            order = by_id.get(order_id)
            if order is None:
                unresolved_orders.append({"symbol": outcome["symbol"], "order_id": order_id,
                                          "status": "NOT_RETURNED_BY_BROKER"})
            elif str(order.get("order_status", "UNKNOWN")).upper() not in _TERMINAL_ORDER_STATUSES:
                if all(str(item.get("order_id", "")) != order_id for item in unresolved_orders):
                    unresolved_orders.append(order)

    fully_flat = bool(
        positions_authoritative and orders_authoritative
        and all(item["accepted"] and item["outcome"] == "closed" for item in outcomes)
        and not remaining_positions and not unresolved_orders and not skipped_playbook
    )
    return {
        "fully_flat": fully_flat,
        "flat_verified": fully_flat,
        "verification_status": "verified" if positions_authoritative and orders_authoritative else "unknown",
        "remaining_positions": remaining_positions,
        "unresolved_orders": unresolved_orders,
        "position_verification": {
            "authoritative": positions_authoritative,
            "source": position_snapshot.get("source"),
            "as_of": position_snapshot.get("as_of"),
            "error": position_snapshot.get("error"),
        },
        "order_verification": {
            "authoritative": orders_authoritative,
            "source": order_snapshot.get("source"),
            "as_of": order_snapshot.get("as_of"),
            "error": order_snapshot.get("error"),
            "history_window_days": order_snapshot.get("history_window_days"),
            "coverage": order_snapshot.get("coverage"),
        },
    }


def register(app, templates):
    @router.get("/risk")
    async def risk_page():
        return RedirectResponse(url="/", status_code=301)

    @router.get("/api/risk/status")
    async def risk_status():
        """风控状态 — 使用 DataService 共享缓存 (向后兼容)"""
        ds = get_data_service()
        cached = ds.cache.get("risk_status_v2")
        if cached is not None:
            return cached

        svc = ds.svc()
        is_live = svc._is_live() if svc._connected else False
        mode = svc._get_mode_label() if svc._connected else "simulate"

        # 并行获取数据 (DataService 有 TTL cache, 与 snapshot 共享)
        acc_raw, pos_raw = await asyncio.gather(
            ds.get_account_raw(),
            ds.get_positions_raw(),
        )

        from app.web_dashboard.routes.dashboard import (
            _parse_account, _parse_positions, _calc_margin,
            _calc_exposure, _calc_pnl, _calc_stop_distances, _parse_risk_level,
        )

        account = _parse_account(acc_raw)
        positions = await _parse_positions(ds, pos_raw)
        margin = _calc_margin(account)
        exposure = _calc_exposure(account)
        pnl = await _calc_pnl(ds, positions)
        stop_distances = await _calc_stop_distances(ds, positions, is_live)
        futu_risk = _parse_risk_level(account)

        result = {
            "mode": mode,
            "is_live": is_live,
            "account": account,
            "margin": margin,
            "exposure": exposure,
            "pnl": pnl,
            "stop_distances": stop_distances,
            "futu_risk": futu_risk,
        }
        ds.cache.set("risk_status_v2", result, ttl=10)
        return result

    @router.get("/api/risk/pnl-history")
    async def risk_pnl_history(days: int = 30):
        ds = get_data_service()
        start_date = et_days_ago(days)
        rows = await ds.db_query(
            "SELECT trade_date, COALESCE(SUM(realized_pnl), 0) as daily_pnl, "
            "COUNT(*) as trades, "
            "SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) as wins "
            "FROM trade_records WHERE trade_date >= ? "
            "AND source_type NOT IN ('PLAYBOOK_SHADOW','SCALPING') AND COALESCE(exit_reason,'') NOT IN ('PHANTOM_RECONCILE_VOID','ORPHAN_CLEANUP') "
            "GROUP BY trade_date ORDER BY trade_date",
            (start_date,),
        )

        history = []
        # M2: 从 capital_state 获取实际起始资金，而非硬编码 $100K
        starting_equity = 100000  # 默认值
        try:
            first_cap = await ds.db_query_one(
                "SELECT current_equity FROM capital_state ORDER BY rowid LIMIT 1"
            )
            if first_cap:
                starting_equity = float(first_cap["current_equity"])
        except Exception:
            pass
        cumulative = starting_equity
        for row in rows:
            daily_pnl = float(row.get("daily_pnl", 0))
            cumulative += daily_pnl
            trades = int(row.get("trades", 0))
            wins = int(row.get("wins", 0))
            history.append({
                "date": row["trade_date"],
                "daily_pnl": round(daily_pnl, 2),
                "total_assets": round(cumulative, 2),
                "trades": trades,
                "win_rate": round(wins / trades * 100, 1) if trades > 0 else 0,
            })

        return {"equity_history": history}

    @router.get("/api/strategy/status")
    async def strategy_status():
        ds = get_data_service()
        today = et_today()
        result = {"strategies": [], "orb": {}, "signals": {}, "service": {}}

        # 1. 服务状态 (H2: non-blocking)
        try:
            import asyncio as _aio
            _proc = await _aio.create_subprocess_exec(
                "systemctl", "is-active", "ftseek-us",
                stdout=_aio.subprocess.PIPE, stderr=_aio.subprocess.PIPE,
            )
            _out, _ = await _aio.wait_for(_proc.communicate(), timeout=5)
            result["service"]["ftseek_us"] = _out.decode().strip()
        except Exception:
            result["service"]["ftseek_us"] = "unknown"

        # 2. 按策略统计
        strat_rows = await ds.db_query("""
            SELECT COALESCE(strategy_id, 'unknown') as strategy,
                   COUNT(*) as trades,
                   SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) as wins,
                   ROUND(SUM(realized_pnl), 2) as pnl,
                   ROUND(AVG(realized_pnl), 2) as avg_pnl
            FROM trade_records
            WHERE trade_date = (SELECT MAX(trade_date) FROM trade_records)
              AND source_type NOT IN ('PLAYBOOK_SHADOW','SCALPING') AND COALESCE(exit_reason,'') NOT IN ('PHANTOM_RECONCILE_VOID','ORPHAN_CLEANUP')
            GROUP BY strategy_id ORDER BY pnl DESC
        """)
        for r in strat_rows:
            trades = r["trades"]
            wins = r.get("wins", 0) or 0
            result["strategies"].append({
                "name": r["strategy"],
                "trades": trades,
                "wins": wins,
                "win_rate": round(wins / trades * 100, 1) if trades > 0 else 0,
                "pnl": float(r.get("pnl") or 0),
                "avg_pnl": float(r.get("avg_pnl") or 0),
            })

        # 3. 最近7天
        weekly = await ds.db_query("""
            SELECT COALESCE(strategy_id, 'unknown') as strategy,
                   COUNT(*) as trades,
                   SUM(CASE WHEN realized_pnl > 0 THEN 1 ELSE 0 END) as wins,
                   ROUND(SUM(realized_pnl), 2) as pnl
            FROM trade_records WHERE trade_date >= ?
              AND source_type NOT IN ('PLAYBOOK_SHADOW','SCALPING') AND COALESCE(exit_reason,'') NOT IN ('PHANTOM_RECONCILE_VOID','ORPHAN_CLEANUP')
            GROUP BY strategy_id ORDER BY pnl DESC
        """, (et_days_ago(7),))
        result["weekly"] = [{
            "name": r["strategy"],
            "trades": r["trades"],
            "wins": r.get("wins", 0) or 0,
            "win_rate": round((r.get("wins", 0) or 0) / r["trades"] * 100, 1) if r["trades"] > 0 else 0,
            "pnl": float(r.get("pnl") or 0),
        } for r in weekly]

        # 4. 今日信号统计 (signal_lifecycle + rejections)
        try:
            sig_row = await ds.db_query_one(
                "SELECT COUNT(*) as executed FROM signal_lifecycle WHERE trade_date = ?",
                (today,),
            )
            from app.core.paths import get_rejections_db
            _rej_db = str(get_rejections_db())
            rej_row = await ds.db_query_one(
                "SELECT COUNT(*) as rejected FROM rejections WHERE date(timestamp) = ?",
                (today,),
                db_path=_rej_db,
            )
            executed = (sig_row.get("executed", 0) or 0) if sig_row else 0
            rejected = (rej_row.get("rejected", 0) or 0) if rej_row else 0
            result["signals"] = {
                "total": executed + rejected,
                "accepted": executed,
                "rejected": rejected,
            }
        except Exception:
            pass

        # 5. 最近信号明细 (signal_lifecycle 表)
        recent = await ds.db_query(
            "SELECT symbol, signal_direction, signal_confidence, signal_strength, "
            "source_type, substr(created_at, 12, 8) as time "
            "FROM signal_lifecycle WHERE trade_date = ? "
            "ORDER BY created_at DESC LIMIT 10",
            (today,),
        )
        result["recent_signals"] = [{
            "symbol": r["symbol"],
            "direction": r.get("signal_direction", ""),
            "confidence": round(float(r.get("signal_confidence") or 0), 3),
            "strength": int(r.get("signal_strength") or 0),
            "status": r.get("source_type", ""),
            "time": r.get("time", ""),
        } for r in recent]

        return result

    # ═══════════════════════════════════════════════════════
    #  Risk Command Panel (风控中心)
    # ═══════════════════════════════════════════════════════

    @router.get("/api/risk/command")
    async def risk_command():
        """聚合风控数据: 保证金 + VIX + Kill Switch + 财报 + 建议"""
        ds = get_data_service()
        cached = ds.cache.get("risk_command")
        if cached is not None:
            return cached

        # 并行获取数据
        acc_raw, pos_raw, vix, vix_detail = await asyncio.gather(
            ds.get_account_raw(),
            ds.get_positions_raw(),
            ds.get_vix(),
            ds.get_vix_detail(),
        )

        from app.web_dashboard.routes.dashboard import _parse_account, _parse_positions, _calc_margin

        account = _parse_account(acc_raw)
        margin = _calc_margin(account)
        margin_pct = margin.get("usage_pct", 0)

        # Kill switch 状态
        kill_switch_active = False
        try:
            from app.us_pipeline.emergency_interceptor import check_kill_switch
            kill_switch_active = check_kill_switch()
        except Exception:
            # Fallback: 直接检查 flag 文件
            from pathlib import Path
            flag = Path(__file__).parent.parent.parent.parent / "data" / "KILL_SWITCH.flag"
            kill_switch_active = flag.exists()

        # 财报预警 (持仓中有财报的)
        earnings_count = 0
        try:
            from app.web_dashboard.routes.dashboard import _get_position_earnings
            positions = await _parse_positions(ds, pos_raw)
            earnings = _get_position_earnings(positions)
            earnings_count = len(earnings) if earnings else 0
        except Exception:
            pass

        # 生成建议
        suggestions = []
        if margin_pct > 50:
            suggestions.append(f"保证金使用率 {margin_pct:.1f}% 偏高，建议减仓降压")
        if vix and vix >= 25:
            suggestions.append(f"VIX {vix:.1f} 处于高波动区，建议收紧止损或减少新开仓")
        if kill_switch_active:
            suggestions.append("紧急制动已激活，一切扫描和下单已停止")
        if earnings_count > 0:
            suggestions.append(f"{earnings_count} 只持仓近期有财报，注意事件风险")

        result = {
            "margin_pct": round(margin_pct, 1),
            "vix": round(vix, 2) if vix else 0,
            "vix_detail": vix_detail or {},
            "kill_switch_active": kill_switch_active,
            "earnings_count": earnings_count,
            "suggestions": suggestions,
        }
        ds.cache.set("risk_command", result, ttl=15)
        return result

    @router.post("/api/risk/pause-trading")
    async def pause_trading():
        """激活 Kill Switch；持久化与异步通知请求分别报告。"""
        try:
            from app.us_pipeline.emergency_interceptor import activate_kill_switch_result
            result = activate_kill_switch_result("Dashboard manual pause")
            if not result.get("persisted"):
                return api_error(
                    "KILL_SWITCH_PERSIST_ERROR", "暂停标记未能持久化，不能报告已暂停",
                    502, retryable=True, data={**result, "fully_flat": False},
                )
            ds = get_data_service()
            ds.invalidate_cache("risk_command")
            notification_failed = result.get("notification_status") == "request_failed"
            logger.warning(
                "[RiskCmd] Kill Switch 已持久化 (Dashboard), notification=%s",
                result.get("notification_status"),
            )
            return api_ok({
                **result,
                "message": "暂停标记已持久化；执行端确认范围以各消费端为准",
                "warning": "标记已生效，但紧急通知请求失败" if notification_failed else None,
            })
        except Exception as e:
            logger.error(f"[RiskCmd] 暂停失败: {e}")
            return api_error("INTERNAL_ERROR", "操作失败，请稍后重试", 500)

    @router.post("/api/risk/resume-trading")
    async def resume_trading():
        """解除 Kill Switch；文件确认不存在才返回成功。"""
        try:
            from app.us_pipeline.emergency_interceptor import deactivate_kill_switch_result
            result = deactivate_kill_switch_result()
            if not result.get("persisted"):
                return api_error(
                    "KILL_SWITCH_PERSIST_ERROR", "暂停标记未能删除，不能报告已恢复",
                    502, retryable=True, data=result,
                )
            ds = get_data_service()
            ds.invalidate_cache("risk_command")
            logger.info("[RiskCmd] Kill Switch 已删除 (Dashboard)")
            return api_ok({**result, "message": "暂停标记已删除；执行端恢复以各消费端为准"})
        except Exception as e:
            logger.error(f"[RiskCmd] 恢复失败: {e}")
            return api_error("INTERNAL_ERROR", "操作失败，请稍后重试", 500)

    @router.post("/api/risk/emergency-close")
    async def emergency_close(request: Request):
        """全部平仓 — 需要 CONFIRM 确认"""
        try:
            body = await request.json()
        except Exception:
            return api_error("BAD_REQUEST", "请求无效", 400)

        if body.get("confirm") != "CONFIRM":
            return api_error("BAD_REQUEST", "需要 CONFIRM 确认", 400)

        # P0-2 修复 (2026-06-12): 二次密钥校验, 防止 CSRF / 误点导致一键全平
        # 在 .env.us 配置 EMERGENCY_CONFIRM_TOKEN=<随机字符串>, 调用方需在 body 中提供 token 字段
        try:
            from app.web_dashboard.auth import _read_env
            expected_token = _read_env("EMERGENCY_CONFIRM_TOKEN", "")
        except Exception:
            expected_token = ""
        if expected_token:
            user_token = str(body.get("token", ""))
            import hmac as _hmac
            if not user_token or not _hmac.compare_digest(user_token, expected_token):
                logger.warning("[RiskCmd] 紧急平仓拒绝: EMERGENCY_CONFIRM_TOKEN 校验失败")
                return api_error("FORBIDDEN", "EMERGENCY_CONFIRM_TOKEN 校验失败", 403)
        else:
            # P0 2026-06-15: 未配置 token 时拒绝执行, 防止误触/CSRF 一键全平
            logger.error("[RiskCmd] 紧急平仓被拒绝: 未配置 EMERGENCY_CONFIRM_TOKEN")
            return api_error("CONFIG_ERROR", "紧急平仓需要先在 .env.us 配置 EMERGENCY_CONFIRM_TOKEN", 503)

        ds = get_data_service()
        initial_snapshot = await ds.get_positions_snapshot_uncached()
        if not (initial_snapshot.get("authoritative")
                and initial_snapshot.get("trd_env") == _EMERGENCY_TARGET_ENV):
            return api_error(
                "POSITIONS_NOT_AUTHORITATIVE",
                "无法取得 REAL 账户权威持仓，拒绝按降级/空数据执行紧急全平",
                503, retryable=True,
                data={"target_env": _EMERGENCY_TARGET_ENV, "fully_flat": False,
                      "flat_verified": False, "position_verification": initial_snapshot},
            )
        pos_raw = initial_snapshot.get("positions") or []
        initial_symbols = [str(p.get("code", "")) for p in pos_raw if p.get("code")]

        # R-9: 默认跳过 Playbook 并显式报告；opt-in 时先确认暂停标记持久化。
        _include_pb = bool(body.get("include_playbook", False))
        _pb_symbols = set()
        try:
            from app.playbook.pipeline import load_playbook_open_symbols, playbook_open_check
            _pre = load_playbook_open_symbols()
            for _p in pos_raw:
                _s = str(_p.get("code", ""))
                if _s and playbook_open_check(_s, _pre):
                    _pb_symbols.add(_s)
        except Exception as _pb_err:
            logger.error(f"[RiskCmd] playbook 仓判定异常，保守要求显式确认: {_pb_err}")
            _pb_symbols = {str(p.get("code", "")) for p in pos_raw if p.get("code")}

        kill_switch_result = None
        warnings = []
        if _pb_symbols and _include_pb:
            try:
                from app.us_pipeline.emergency_interceptor import activate_kill_switch_result
                kill_switch_result = activate_kill_switch_result(
                    "R-9 紧急全平含 Playbook 仓, 阻断重新入场"
                )
            except Exception as _ae:
                kill_switch_result = {"persisted": False, "error": str(_ae)}
            if not kill_switch_result.get("persisted"):
                return api_error(
                    "KILL_SWITCH_PERSIST_ERROR",
                    "暂停标记未持久化，已中止包含 Playbook 仓的全平请求",
                    502, retryable=True,
                    data={"target_env": _EMERGENCY_TARGET_ENV, "fully_flat": False,
                          "kill_switch": kill_switch_result, "closed": 0, "outcomes": []},
                )
            if kill_switch_result.get("notification_status") == "request_failed":
                warnings.append("Kill Switch 已持久化，但紧急通知请求失败")
            logger.critical("[RiskCmd] 紧急全平含 Playbook 仓 → Kill Switch 已持久化")

        errors = []
        skipped_playbook = []
        outcomes = []
        from app.web_dashboard.manual_order_service import get_manual_order_service
        svc = get_manual_order_service()

        for pos in pos_raw:
            symbol = str(pos.get("code", ""))
            qty = _nonnegative_qty(pos.get("qty"))
            if qty is None:
                errors.append(f"{symbol}: 持仓数量不可解析")
                outcomes.append(_close_execution_receipt(symbol, 0, {
                    "success": False, "error": "持仓数量不可解析",
                }))
                continue
            if qty <= 0:
                continue
            if symbol in _pb_symbols and not _include_pb:
                skipped_playbook.append(symbol)
                logger.warning(f"[RiskCmd] 紧急全平跳过 Playbook 自管仓 {symbol}")
                continue
            try:
                result = svc.close_position(symbol=symbol, reason="紧急平仓(Dashboard)", close_qty=qty)
                receipt = _close_execution_receipt(symbol, qty, result)
                outcomes.append(receipt)
                if not receipt["accepted"]:
                    errors.append(f"{symbol}: {receipt['error'] or '订单未受理'}")
            except Exception as e:
                errors.append(f"{symbol}: {e}")
                outcomes.append(_close_execution_receipt(symbol, qty, {
                    "success": False, "error": str(e),
                }))

        ds.invalidate_cache()
        # 最终核验绕缓存且不接受 DB fallback；查询失败只报 unknown，不自动重发。
        final_snapshot = await ds.get_positions_snapshot_uncached()
        order_snapshot = svc.get_open_orders_with_status()
        verification = _apply_emergency_verification(
            outcomes, skipped_playbook, initial_symbols, final_snapshot, order_snapshot,
        )
        closed = sum(item["outcome"] == "closed" for item in outcomes)
        accepted = sum(item["accepted"] is True for item in outcomes)
        accepted_unknown = sum(item["accepted"] is None for item in outcomes)
        msg = (
            f"券商核验全平 {closed} 只 / 受理 {accepted} 只"
            f"；提交状态未知 {accepted_unknown} 只"
            f"；剩余持仓 {len(verification['remaining_positions'])} 只"
            f"；未决订单 {len(verification['unresolved_orders'])} 条"
            f"；核验={verification['verification_status']}"
        )
        if skipped_playbook:
            msg += f"；跳过 Playbook {len(skipped_playbook)} 只"
        if errors:
            msg += f"；错误 {len(errors)} 条"
        logger.warning("[RiskCmd] 紧急全平回执: %s", msg)
        return api_ok({
            "message": msg,
            "target_env": _EMERGENCY_TARGET_ENV,
            "requested_qty_total": sum(item["requested_qty"] for item in outcomes),
            "filled_qty_total": sum(item["filled_qty"] or 0 for item in outcomes),
            "accepted": accepted,
            "accepted_unknown": accepted_unknown,
            "closed": closed,
            "errors": errors,
            "warnings": warnings,
            "skipped_playbook": skipped_playbook,
            "outcomes": outcomes,
            "kill_switch": kill_switch_result,
            **verification,
        })

    app.include_router(router)
