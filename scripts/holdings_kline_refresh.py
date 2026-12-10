#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""当前持仓日K刷新 (P2, DEB-20261208-sim-acceleration §9.3/§9.7, 用户 2026-12-08「批准」) —— 数据服务, 零交易行为.

病灶 (F3, 已核)
----------------
`data/cache/daily_kline_v1.json` 的日刷新是 `backfill_forward_returns.py` cron 的**副产物**,
其 cohort = 待回填前瞻收益快照 (realized<3) 标的。持仓快照一旦填满即掉出 cohort ⇒
ASML 5 条快照全 realized=3 ⇒ 缓存自 11-27 无刷新 (最后 bar 11-25), B4 逐夜 coverage_gap、
简报 §3 只能用 lane_median 兜底。**当前持仓 ≠ 回填 cohort**, 这是刷新覆盖缺口而非数据错误。

机制 (镜像 backfill, 不编辑任何 WIP 文件)
----------------------------------------
1. 读当前 open PLAYBOOK_SIM 持仓 (SSOT = playbook_event_risk_shadow.OPEN_SIM_SQL, 含 closed-twin 排除)。
2. 逐标的 `MarketDataRouter.get_daily_bars(symbol, count=60)` → Futu LV3 历史日K (盘后可用);
   provider 相位感知缓存 (RFC-171 daily_cache_acceptable) 命中则**零 API 调用**。
3. provider 成功取数后自带 flock 跨进程合并落盘 (per-symbol fetched_at 较新者胜, 半截当日 bar 不落盘)。
4. 末尾 `_daily_disk_save(force=True)` 一次: 30s 节流对短命进程会吞掉尾部 symbol 的落盘,
   force 走的是 provider 既有合并写临界区 (不是新写盘路径), 保证 1–3 只持仓全部持久化。

硬边界
------
- 交易库 `file:...?mode=ro` + PRAGMA query_only=ON; 日K缓存只读回读 (写盘由 provider 既有路径完成)。
- **零下单/零交易DB写/零推送/零模型调用**; 不触碰退出链/Gate/仓位/生产参数。
- 唯一外部调用 = router 历史日K (用户批准的 P2 数据服务): 配额 ≤ 持仓数/轮 (当前 3),
  缓存命中=0; 走 provider 60次/30s 配额门闸 —— 刻意不学 refresh_daily_bars 自建
  OpenD 原生行情上下文绕过限速的旧病灶 (DEB-20260910 §1: 配额风暴根因)。
- 开关 HOLDINGS_KLINE_REFRESH (缺省 false, 每轮现读 .env.us/环境); 关闭 ⇒ DISABLED 零访问。
- 不改生产尺寸/止损/隔夜规则; SIM 新仓继续 (RFC-223 项1/2 否决沿用)。

产物
----
  data/shadow/holdings_kline_refresh/latest.json  每轮原子覆盖 (before/after 缓存状态 + errors)
  stdout (cron 重定向 logs/holdings_kline_refresh.log)

跑法: cron `35 5 * * 2-6` (Asia/Shanghai = ET 16:35, backfill 05:30 之后 / B4 05:40 之前),
     flock -n + timeout 300。--dry 只诊断缓存陈旧度, 零 API/零写盘。
回滚 = 注释 cron 行 + HOLDINGS_KLINE_REFRESH=0 (每轮现读, 无需重启)。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import shadow_runtime  # noqa: E402
from scripts.ext_event_risk_shadow import _open_ro  # noqa: E402
from scripts.playbook_event_risk_shadow import load_open_sim_positions  # noqa: E402

SCHEMA = "holdings_kline_refresh.v1"
ENV_FLAG = "HOLDINGS_KLINE_REFRESH"

DEFAULT_TRADE_DB = ROOT / "data" / "ftseek_us.db"
DEFAULT_KLINE = ROOT / "data" / "cache" / "daily_kline_v1.json"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "shadow" / "holdings_kline_refresh"
# 2026-12-10: provider cache 刷新 cohort 扩到活池 POSITION+MANUAL (不只当前持仓)。
#   D5 required cohort 对 MANUAL 非持仓票要求 provider cache 新鲜, 但原先无调度写入
#   (12-09 实测 BIDU replay 12-09 而 cache 12-07)。pool_path=None 时**不扩围**,
#   便于 hermetic 测试; 生产 cron 由 main 传入默认路径 (只读, 不触交易库/不下单)。
DEFAULT_ACTIVE_POOL = ROOT / "data" / "daily_active_pool.json"

FETCH_COUNT = 60  # 与 router _COUNT_FLOOR 对齐: 一次取够, 多消费者共享

INTERPRETATION_GUARD = (
    "数据服务 (非影子实验, 无样本门): 只把当前 SIM 持仓 + 活池 POSITION/MANUAL 的日K"
    "缓存刷到最新已收盘 session, 消除 B4/简报的 coverage_gap 兜底。不产生任何交易授权, "
    "不改任何生产行为; 缓存写盘全部经 FutuLV3Provider 既有 flock 合并路径 (RFC-171), "
    "本脚本不新写盘。"
)


def _load_env_file() -> None:
    """加载 .env.us → 环境变量 (router/provider 从 env 读 key), 与 backfill 同模式。"""
    env_file = ROOT / ".env.us"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _build_router():
    """懒加载 MarketDataRouter, kwargs 与 backfill_forward_returns._get_data_router 逐字同口径。"""
    from app.data.market_data_router import MarketDataRouter
    return MarketDataRouter(
        twelvedata_api_key=os.environ.get("TWELVEDATA_API_KEY"),
        finnhub_api_key=os.environ.get("FINNHUB_API_KEY"),
        alphavantage_api_key=os.environ.get("ALPHAVANTAGE_API_KEY"),
        cache_ttl_seconds=900,
        futu_opend_host=os.environ.get("FUTU_OPEND_HOST", "127.0.0.1"),
        futu_opend_port=int(os.environ.get("FUTU_OPEND_PORT", "11111")),
        enable_futu_lv3=os.environ.get("ENABLE_FUTU_LV3", "true").lower() in ("true", "1", "yes"),
    )


def _cache_state(kline_path: Path, symbols: List[str]) -> Dict[str, Any]:
    """只读回读日K缓存: {symbol: {last_bar, fetched_at, n_bars}}; 缺文件/缺标的 ⇒ None 字段。"""
    try:
        payload = json.loads(kline_path.read_text(encoding="utf-8"))
        entries = payload.get("symbols") or {}
    except (OSError, ValueError):
        entries = {}
    state: Dict[str, Any] = {}
    for sym in symbols:
        entry = entries.get(sym) or {}
        bars = entry.get("bars") or []
        last_bar = str(bars[-1].get("time", ""))[:10] if bars else None
        fetched_at = entry.get("fetched_at")
        state[sym] = {
            "last_bar": last_bar,
            "fetched_at": float(fetched_at) if fetched_at else None,
            "fetched_at_iso": (
                datetime.fromtimestamp(float(fetched_at)).isoformat(timespec="seconds")
                if fetched_at else None
            ),
            "n_bars": len(bars),
        }
    return state


def _open_symbols(trade_db: Path) -> List[str]:
    """当前 open PLAYBOOK_SIM 持仓标的 (去重, 保持 id 序)。只读。"""
    conn = _open_ro(trade_db)
    try:
        rows = load_open_sim_positions(conn)
    finally:
        conn.close()
    seen: Dict[str, None] = {}
    for r in rows:
        sym = str(r.get("symbol") or "").strip()
        if sym:
            seen.setdefault(sym, None)
    return list(seen.keys())


def _active_pool_symbols(pool_path: Optional[Path]) -> Tuple[List[str], Optional[str]]:
    """活池 POSITION(rank0)+MANUAL(rank1) 标的; None=不扩围。纯 JSON 只读。

    显式传 None (测试/函数直调默认) ⇒ 返回空, 不读真实池。生产 main 传默认路径。
    池不可读 ⇒ 返回空 + 错误串 (不阻断持仓刷新; 由 active_pool_error 可见)。
    """
    if pool_path is None:
        return [], None
    try:
        from app.data.daily_bar_cohort import active_bar_cohort
        cohort = active_bar_cohort(Path(pool_path))
    except Exception as exc:
        return [], f"active_pool_unreadable:{exc}"
    return sorted(s for s, rank in cohort.items() if rank <= 1), None


def _latest_expected_session(now: Optional[datetime] = None) -> str:
    """最近一个**完整**日K会话 (ET)。cron 16:35 ET 跑 ⇒ 当天；盘中/假日回退上一交易日。

    只读本地硬编码假日表 (holiday_calendar.is_us_holiday 不发网络), 不碰 OpenD。
    """
    now = now or datetime.now(ZoneInfo("America/New_York"))
    d = now.date()

    def _non_trading(dd: date) -> bool:
        try:
            from app.utils.holiday_calendar import get_holiday_calendar
            return get_holiday_calendar().is_us_holiday(dd)
        except Exception:
            return dd.weekday() >= 5

    # 与 refresh/watchdog 同相位: 收盘 (16:00) 后才把当天视为完整会话。
    if now.hour < 16 or _non_trading(d):
        d -= timedelta(days=1)
        for _ in range(10):
            if not _non_trading(d):
                break
            d -= timedelta(days=1)
    return d.isoformat()


def _cache_evidence(before: Dict[str, Any], after: Dict[str, Any],
                    expected: str) -> Tuple[bool, str]:
    """回读证据: advanced(新 bar/fetched_at) | already_current(已是期望会话) | stale。

    quota 回退的 stale cache 两个字段都不前进且 bar < 期望会话 → stale_cache_fallback;
    已由其它进程刷到期望会话的 cache 不算 stale (provider 缓存命中不落盘是正常路径)。
    """
    b_bar = (before or {}).get("last_bar")
    a_bar = (after or {}).get("last_bar")
    b_ts = (before or {}).get("fetched_at")
    a_ts = (after or {}).get("fetched_at")
    if a_bar and (not b_bar or a_bar > b_bar):
        return True, "advanced_last_bar"
    if a_ts and (not b_ts or a_ts > b_ts):
        return True, "advanced_fetched_at"
    if a_bar and a_bar >= expected:
        return True, "already_current"
    return False, "no_new_evidence"


def refresh_holdings_kline(
    trade_db: Path = DEFAULT_TRADE_DB,
    kline_path: Path = DEFAULT_KLINE,
    *,
    dry: bool = False,
    pool_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """主流程: 读持仓(+可选活池 POSITION/MANUAL) → 逐标的刷新 → force flush →
    回读验证 (last_bar/fetched_at 有新增证据才计 fetched) → 报告。

    pool_path=None (函数直调默认) ⇒ 不读真实池, 便于 hermetic 测试;
    生产 main 显式传 DEFAULT_ACTIVE_POOL。
    """
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    holdings = _open_symbols(trade_db)
    pool_syms, pool_err = _active_pool_symbols(pool_path)
    symbols = list(dict.fromkeys([*holdings, *pool_syms]))
    before = _cache_state(kline_path, symbols)
    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": generated_at,
        "dry": bool(dry),
        "symbols": symbols,
        "symbols_holdings": holdings,
        "symbols_active_pool": pool_syms,
        "active_pool_error": pool_err,
        "symbols_total": len(symbols),
        "cache_before": before,
        "cache_after": before if dry else {},
        "fetched": [],
        "stale_cache_fallback": [],
        "fetch_failed": [],
        "flushed": False,
        "production_write": False,
        "orders_placed": 0,
        # 池不可读 ⇒ MANUAL 未被纳入 provider cache 刷新, 不能静默 OK:
        #   与 fetch_failed/force_flush 一样进 errors → PARTIAL/ERROR。
        "errors": [pool_err] if pool_err else [],
        "interpretation_guard": INTERPRETATION_GUARD,
    }
    if dry or not symbols:
        report["status"] = "DRY" if dry else "NO_HOLDINGS"
        return report

    router = None
    try:
        router = _build_router()
    except Exception as exc:  # router 建不起来 ⇒ 全量失败可见, 不静默
        report["errors"].append(f"router_init_failed: {exc}")
        report["status"] = "ERROR"
        return report

    routed: Dict[str, Any] = {}
    try:
        for sym in symbols:
            try:
                bars = router.get_daily_bars(sym, count=FETCH_COUNT)
                if bars:
                    routed[sym] = {
                        "router_n_bars": len(bars),
                        "router_last_bar": str(bars[-1].get("time", ""))[:10],
                    }
                else:
                    report["fetch_failed"].append({"symbol": sym, "reason": "no_bars"})
            except Exception as exc:  # 单票失败隔离, 其余继续
                report["fetch_failed"].append({"symbol": sym, "reason": str(exc)})

        # 短命进程尾部落盘: provider 30s 节流会吞掉第 2..N 只的 inline save,
        # force=True 走其既有 flock 合并临界区 (per-symbol 较新者胜, 不覆盖外部新条目)。
        try:
            futu = getattr(router, "futu", None)
            if futu is not None and hasattr(futu, "_daily_disk_save"):
                futu._daily_disk_save(force=True)
                report["flushed"] = True
            else:
                report["errors"].append("force_flush_unavailable: router.futu 缺失或无 _daily_disk_save")
        except Exception as exc:
            report["errors"].append(f"force_flush_failed: {exc}")
    finally:
        try:
            router.close()
        except Exception:
            pass

    report["cache_after"] = _cache_state(kline_path, symbols)
    expected = _latest_expected_session()
    for sym, info in routed.items():
        b = report["cache_before"].get(sym) or {}
        a = report["cache_after"].get(sym) or {}
        ok, evidence = _cache_evidence(b, a, expected)
        item = {
            "symbol": sym,
            "n_bars": a.get("n_bars", 0),
            "last_bar": a.get("last_bar"),
            "router_last_bar": info["router_last_bar"],
            "evidence": evidence,
        }
        if ok:
            report["fetched"].append(item)
        else:
            # 2026-12-10: provider quota 失败会回退**旧缓存**且不落盘; 以前直接
            #   `if bars: fetched` 把它记成成功 (12-10 实测 PDD 末 bar 12-07 仍报
            #   fetched=3/OK)。回读无新增证据 ⇒ 单列 stale_cache_fallback, 不再 OK。
            report["stale_cache_fallback"].append(item)

    if report["fetch_failed"] or report["errors"] or report["stale_cache_fallback"]:
        report["status"] = "PARTIAL" if report["fetched"] else "ERROR"
    else:
        report["status"] = "OK"
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="当前 SIM 持仓日K刷新 (P2, record-only 数据服务)")
    ap.add_argument("--dry", action="store_true", help="只诊断缓存陈旧度, 零 API/零写盘")
    ap.add_argument("--trade-db", type=Path, default=DEFAULT_TRADE_DB)
    ap.add_argument("--kline", type=Path, default=DEFAULT_KLINE)
    ap.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    ap.add_argument("--active-pool", type=Path, default=DEFAULT_ACTIVE_POOL,
                    help="活池路径 (POSITION+MANUAL 纳入 provider cache 刷新); "
                         "测试可指临时/不存在路径")
    args = ap.parse_args(argv)

    if not shadow_runtime.env_flag(ENV_FLAG):
        print(f"{SCHEMA}: DISABLED ({ENV_FLAG} 缺省/置0, 零访问)")
        return 0

    _load_env_file()
    report = refresh_holdings_kline(args.trade_db, args.kline, dry=args.dry,
                                    pool_path=args.active_pool)

    if not args.dry:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        shadow_runtime.atomic_write_json(args.output_dir / "latest.json", report)

    print(json.dumps({
        "schema": SCHEMA,
        "status": report["status"],
        "dry": report["dry"],
        "symbols_total": report["symbols_total"],
        "symbols_holdings": len(report["symbols_holdings"]),
        "symbols_active_pool": len(report["symbols_active_pool"]),
        "active_pool_error": report["active_pool_error"],
        "fetched": len(report["fetched"]),
        "stale_cache_fallback": len(report["stale_cache_fallback"]),
        "fetch_failed": len(report["fetch_failed"]),
        "flushed": report["flushed"],
        "errors": report["errors"],
        "cache_after": report["cache_after"],
    }, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
