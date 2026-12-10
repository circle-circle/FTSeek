"""
Centralized SQLite connection manager for FTSeek-US.

Replaces scattered sqlite3.connect() calls with safe context managers.
Prevents connection leaks, ensures proper cleanup on exceptions.

Usage:
    from app.core.db_utils import db_connect, get_main_db, get_trade_records_db

    # Context manager (preferred - auto-closes)
    with db_connect(get_main_db()) as conn:
        rows = conn.execute("SELECT ...").fetchall()

    # For class __init__ (long-lived connections)
    self._conn = db_connect_long(get_main_db())

Global Safety Hook (2026-06-16):
    All sqlite3.connect() calls are automatically patched with WAL + busy_timeout.
    This ensures 211+ raw calls across 90+ files get safe defaults without changes.
"""

import os
import sqlite3
import logging
import threading
from pathlib import Path
from contextlib import contextmanager
from typing import Optional

logger = logging.getLogger(__name__)

# Default paths
# ══════════════════════════════════════════════════════════════════════════
# A9 首跑测试批口径 (SSOT, 2026-09-25 接线 — 判据 2026-09-20 用户裁「同意」)
# ══════════════════════════════════════════════════════════════════════════
# docs/ADJUDICATED-CRITERIA.md A9: trade_records 1521/1522/1524/1526 (9/17 盘前
# 延长时段入场首跑批, 含 CTNT $0.072 / GIPR $0.431 仙股) 已标
# metadata_json.exclusion_reason='first_run_test_2026-09-17'。
#
# 判据要求: **表现类**读数 (净均值/胜率/IC/expectancy/回放基线) 必须排除, 且
# 并列「含/不含」两口径; **费用/成本标定不得剔除** (CTNT 9.15% 费用率是低价带
# 唯一实测样本)。
#
# 死门实证 (2026-09-25): 判据落档后全库 238 个 `FROM trade_records` 查询中
# 排除方命中 **0** 个 ⇒ 周报/盘后审计/OKR 一直在含污染口径上报数。影响量级:
# 9 月净利 −$476 (含) vs +$173 (不含) —— **月度结论符号翻转**; 全库净
# −$2,843 (含) vs −$2,194 (不含), 差 −$648.86 = 29.6%。
#
# 用法 (拼进 WHERE, 已含前导 AND):
#     db.execute(f"SELECT ... FROM trade_records WHERE exit_price>0 {A9_CLEAN_PERFORMANCE_WHERE}")
# 需要「含污染」对照口径时不要拼本常量, 另算一遍并显式标注。
#
# ⚠️ json_valid 守卫是必需的, 不是防御性冗余: 裸 `json_extract(metadata_json, …)` 遇到
# 空串或非 JSON 文本会抛 `sqlite3.OperationalError: malformed JSON` ⇒ **整张报表崩掉**
# (2026-09-25 接线时测试实证; 生产库当时 134 行 NULL + 770 行合法 JSON, 未踩雷属侥幸)。
# NULL 本身安全 (json_extract(NULL,…) = NULL → COALESCE → '' → 保留)。
# 语义 = fail-open: 元数据损坏的行**保留**在表现口径里 (宁漏排除一笔测试批, 不可让
# 报表因一行脏数据崩掉, 也不可误杀正常交易)。
A9_CLEAN_PERFORMANCE_WHERE = (
    "AND (NOT json_valid(COALESCE(metadata_json,'')) "
    "OR COALESCE(json_extract(metadata_json,'$.exclusion_reason'),'') = '')"
)

def a9_clean_where(conn) -> str:
    """返回可直接拼进 WHERE 的 A9 排除谓词; 表无 metadata_json 列时返回空串。

    fail-open 语义 (与 A9_CLEAN_PERFORMANCE_WHERE 的 json_valid 守卫同一取舍):
    宁漏排除测试批, 不可让报表因 schema 差异整张崩掉 (2026-09-26 实证: 接线后
    4 个盘后审计用例因 fixture schema 无该列报 `no such column: metadata_json`;
    旧库/异构载体同样会踩)。

    不缓存: PRAGMA table_info 开销 <1ms, 而按 id(conn) 缓存有对象回收后 id 复用
    ⇒ 跨载体串味的正确性风险。调用方每连接取一次即可 (报表脚本量级完全无感)。
    """
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trade_records)")}
    except Exception:  # pragma: no cover - 载体不可读时不崩报表
        cols = set()
    return A9_CLEAN_PERFORMANCE_WHERE if "metadata_json" in cols else ""

# ══════════════════════════════════════════════════════════════════════════
# A10 现役时代口径 (SSOT, 2026-10-14 用户裁「后续统计和数据筛选过滤旧数据」)
# ══════════════════════════════════════════════════════════════════════════
# 现役自动化系统 2026-07 起 (playbook 时代, ~10万资金, 单笔名义 p50≈$5.5k)。
# 2026-04~06 为 1M 资金旧时代 (MAIN_PIPELINE/SCALPING, 单笔名义 $17k~$1.14M),
# 含人工在富途 APP 平的 legacy 单 (ORCL 4/24 净 +$17,843 = 全库头条净益 +$12,526
# 的 142%; XLF 6/2 direction_mismatch +$8,544)。
#
# 混时代读数会翻符号 (2026-10-14 实测, RFC-143): 全库净 +$12,526 vs 现役时代
# −$1,455; 方向腿结论同样翻 (混时代「SHORT 两腿皆负」是旧时代人工 SHORT 单的
# 伪影, 现役口径 SHORT +$90≈0 / LONG −$1,544, 原「SHORT 证伪」结论已撤回)。
#
# 判据 (docs/ADJUDICATED-CRITERIA.md A10): **表现类**读数 (净/胜率/RR/IC/方向腿/
# 回放基线) 默认拼本谓词; 账户级资金对账 (钱真的动了) 与费用/成本标定豁免 —
# 豁免的消费方须在代码注释显式留痕 (与 A9 豁免同律)。改边界 = 重新裁决。
#
# 边界 2026-07-01 与 scripts/long_expectancy_ledger.py ERA_START (DEB-20260816
# §九9.4 口径 SSOT) 一致; 不取 6/27 playbook 分界是因 6/24-26 的 PLAYBOOK_SIM
# 行仍按旧资金量级下单 (~$30k/笔), 7/1 起名义额才稳定在 $3-6k 带。
#
# 用法 (拼进 WHERE, 已含前导 AND):
#     conn.execute(f"SELECT ... FROM trade_records WHERE exit_price>0 {ERA_CLEAN_PERFORMANCE_WHERE}")
# 需要「含旧时代」对照口径时不要拼本常量, 另算一遍并显式标注。
CURRENT_ERA_START = "2026-07-01"
ERA_CLEAN_PERFORMANCE_WHERE = (
    "AND trade_date >= '" + CURRENT_ERA_START + "' "
    "AND COALESCE(data_quality,'') IN ('clean','real') "
    "AND COALESCE(source_type,'') NOT IN ('POSITION_SYNC','MANUAL')"
)


def era_clean_where(conn) -> str:
    """返回现役时代+数据质量谓词; 表缺任一列时返回空串 (fail-open, 同 a9_clean_where).

    取舍与 A9 一致: 宁漏排除旧时代行, 不可让报表因旧库/异构 fixture 的 schema
    差异整张崩掉。data_quality 为 NULL 的行按 IN ('clean','real') 排除 — 与
    scripts/expectancy_ic_backtest.py 既定清洗口径一致 (2026-10-14 实测全库 0 行 NULL)。
    """
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trade_records)")}
    except Exception:  # pragma: no cover - 载体不可读时不崩报表
        cols = set()
    if {"trade_date", "data_quality", "source_type"} <= cols:
        return ERA_CLEAN_PERFORMANCE_WHERE
    return ""


def perf_where(conn, alias: str = "") -> str:
    """era+A9 表现口径唯一组合入口 (A2 批0, DEB-20261211-arch-batch §2.2)。

    返回可直接拼进 WHERE 的谓词 (含前导 AND); 缺列 fail-open 语义继承两个子谓词。
    alias 供 JOIN 查询限定列名 (如 "tr")——仅替换谓词内列名, 不改字面值。
    """
    era = era_clean_where(conn)
    a9 = a9_clean_where(conn)
    if alias:
        p = alias + "."
        for col in ("trade_date", "data_quality", "source_type"):
            era = era.replace(col, p + col)
        a9 = a9.replace("metadata_json", p + "metadata_json")
    return era + a9


_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_DATA_DIR = _PROJECT_ROOT / "data"


# ═══════════════════════════════════════════════════════════════════
#  Global Safety Hook — monkey-patch sqlite3.connect
#  All sqlite3.connect() calls automatically get WAL + busy_timeout
# ═══════════════════════════════════════════════════════════════════

_original_connect = sqlite3.connect


def _safe_connect(*args, **kwargs):
    """Wraps sqlite3.connect to apply WAL + busy_timeout on every connection."""
    conn = _original_connect(*args, **kwargs)
    try:
        db_path = str(args[0]) if args else ""
        # Skip pragmas for in-memory databases
        if ":memory:" not in db_path:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
    except Exception:
        pass  # Pragmas are best-effort; never block connection
    return conn


sqlite3.connect = _safe_connect


def _parse_trade_env_from_file() -> bool:
    """从 .env.us 解析 TRADE_ENV (0=live 库, 1=sim 库). 无文件则回落环境变量."""
    env_file = _PROJECT_ROOT / ".env.us"
    if env_file.exists():
        try:
            with open(env_file) as f:
                for line in f:
                    if line.strip().startswith("TRADE_ENV="):
                        return line.strip().split("=", 1)[1].strip() == "0"
        except OSError:
            pass
    return os.getenv("TRADE_ENV", "1").strip() == "0"


# ── R-3 (2026-08-23 DEB-20260823): 进程内固化 ──
# 原实现每次调用重读 .env.us (docstring 自述"无需重启进程"), 而 broker 路由用
# os.getenv("AUTO_TRADE_ACCOUNT") (position_sync.py:576) 需重启 → 两者不同源。
# 历史后果: 运行期把 .env.us 的 TRADE_ENV 改成 0 会使旧单库监控路径失明。
# RFC-131 后 monitor_playbook_exits 按 explicit arm 双库扫描, SIM 不随 TRADE_ENV
# 漂移; 该注释仅保留事故背景, 不再描述当前退出扫描行为。
_LIVE_MODE_CACHE: Optional[bool] = None
_LIVE_MODE_LOCK = threading.Lock()


def _assert_env_routing_consistent(is_live_db: bool) -> None:
    """DB 路由与 broker 路由一致性断言.

    只告警不抛异常 — 大量只读脚本/测试会 import 本模块, 启动期硬失败会误伤它们;
    真正的硬阻断放在下单路径 (playbook_service 的三态门) 更合适。
    """
    _acct = os.getenv("AUTO_TRADE_ACCOUNT", "sim").strip().lower()
    _broker_is_real = (_acct == "real")
    if is_live_db != _broker_is_real:
        logger.critical(
            "🚨 [ENV_ROUTING_MISMATCH] DB 路由与 broker 路由不一致: "
            "TRADE_ENV→%s 库, AUTO_TRADE_ACCOUNT=%s→%s 账户。"
            "此状态下账本与实际成交账户分离, 退出监控可能查不到在仓持仓 (裸仓风险)。"
            "请统一 .env.us 两处后重启 ftseek-us。",
            "live" if is_live_db else "sim", _acct,
            "REAL" if _broker_is_real else "SIMULATE",
        )


def is_live_mode() -> bool:
    """判断是否为实盘模式 (R-3: 进程内固化, 首次调用后不再重读文件).

    如确需运行时切换 (仅测试/迁移场景), 设 FTSEEK_ALLOW_RUNTIME_TRADE_ENV_SWITCH=1。
    """
    global _LIVE_MODE_CACHE
    if os.getenv("FTSEEK_ALLOW_RUNTIME_TRADE_ENV_SWITCH", "").strip() == "1":
        return _parse_trade_env_from_file()
    if _LIVE_MODE_CACHE is None:
        with _LIVE_MODE_LOCK:
            if _LIVE_MODE_CACHE is None:
                _resolved = _parse_trade_env_from_file()
                _assert_env_routing_consistent(_resolved)
                _LIVE_MODE_CACHE = _resolved
    return _LIVE_MODE_CACHE


def get_main_db() -> Path:
    """Get path to main ftseek_us.db (live: ftseek_us_live.db)"""
    if is_live_mode():
        return _DATA_DIR / "ftseek_us_live.db"
    return _DATA_DIR / "ftseek_us.db"


def get_trade_records_db() -> Path:
    """Get path to trade_records.db (alias for main db in US, live: ftseek_us_live.db)"""
    if is_live_mode():
        return _DATA_DIR / "ftseek_us_live.db"
    return _DATA_DIR / "ftseek_us.db"


# ── RFC-078 (2026-09-08): 看板(手动实盘台)专属库路由 ──────────────────
# 病灶: 看板券商侧**恒 REAL** (manual_order_service._is_live() 硬编码 return True, 2026-06-24
# 三态共存 Phase 0), 而 DB 侧由 TRADE_ENV 路由。现网 TRADE_ENV=1 ⇒ 真钱实盘手动单的账本
# 写进了 sim 数据收集仓 (实证 2026-09-08: sim 库 manual_order_audit 有 64 行
# mode='live_conservative' 一直写到 2026-09-04, 而 live 库同 mode 止于 2026-06-22;
# sim 库 trade_records 795 行里只有 3 行 trade_mode='live', live 库 17 行止于 07-02)。
# _assert_env_routing_consistent() 对此**不告警** —— 它比的是 TRADE_ENV vs
# AUTO_TRADE_ACCOUNT (都是 sim, 自洽), 而看板手动链路绕开了这条比较 ⇒ 一致性断言有盲区。
#
# 为什么不直接翻全局 TRADE_ENV=0: get_main_db() 是全仓 90+ 文件共用的解析点, 翻它会把
# **自动 sim 数据收集管线** (现役 ≈200 笔/月, 喂 IC / OKR / exit_scorecard / KR2 cohort)
# 一并灌进 live 库 ⇒ 用"污染实盘库"换"隔离看板", 方向相反。且 open_positions 的
# PRIMARY KEY 是 symbol ⇒ 同标的的实盘手动仓与 sim 收集仓物理上无法共存于一张表,
# 隔离只能落在**库文件级**。
#
# 故: 看板 → live 库 (本解析器, 与 TRADE_ENV 解耦); 自动管线 → 保持 TRADE_ENV 路由。
# 切换硬前提已由 scripts/env_separation_shadow.py 2026-09-08 复跑验证: 阻塞缺口 0,
# live 侧 8 条失败全部 sim 侧同败 (现役缺陷, 非切换缺口) ⇒ READY_TO_SWITCH。
# 回滚: .env.us 置 FTSEEK_DASHBOARD_DB_ISOLATION=0 + 重启 ⇒ 回落 get_main_db(), 零代码回滚。
_DASHBOARD_ISOLATION_CACHE: Optional[bool] = None
_DASHBOARD_ISOLATION_LOCK = threading.Lock()


def _parse_dashboard_isolation_from_file() -> bool:
    """从 .env.us 解析 FTSEEK_DASHBOARD_DB_ISOLATION (默认 1=开). 无文件则回落环境变量."""
    env_file = _PROJECT_ROOT / ".env.us"
    if env_file.exists():
        try:
            with open(env_file) as f:
                for line in f:
                    if line.strip().startswith("FTSEEK_DASHBOARD_DB_ISOLATION="):
                        return line.strip().split("=", 1)[1].strip() != "0"
        except OSError as exc:
            # 必须留痕 (R5): 读不到开关就静默回落默认值 = "看板可能写错库"这件事无人知晓
            logger.warning("[RFC-078] 读取 .env.us 的 FTSEEK_DASHBOARD_DB_ISOLATION 失败, "
                           "回落环境变量/默认值(隔离开): %s", exc)
    return os.getenv("FTSEEK_DASHBOARD_DB_ISOLATION", "1").strip() != "0"


def dashboard_db_isolation_enabled() -> bool:
    """看板库级隔离开关是否开启 (默认开; 与 is_live_mode 同法进程内固化, 改文件须重启).

    固化而非每次重读: 运行期半路改路由会让同一进程内前后两次写落到不同库文件,
    产生"半本账在 sim 半本在 live"的撕裂账本 —— 与 R-3 固化 TRADE_ENV 同理。
    """
    global _DASHBOARD_ISOLATION_CACHE
    if os.getenv("FTSEEK_ALLOW_RUNTIME_TRADE_ENV_SWITCH", "").strip() == "1":
        return _parse_dashboard_isolation_from_file()
    if _DASHBOARD_ISOLATION_CACHE is None:
        with _DASHBOARD_ISOLATION_LOCK:
            if _DASHBOARD_ISOLATION_CACHE is None:
                _DASHBOARD_ISOLATION_CACHE = _parse_dashboard_isolation_from_file()
    return _DASHBOARD_ISOLATION_CACHE


def get_dashboard_db() -> Path:
    """看板(手动实盘台)主库 — 隔离开启时**恒 live 库**, 与 TRADE_ENV 解耦 (RFC-078).

    看板内一律用本解析器, 不得用 get_main_db() (后者随 TRADE_ENV 漂到 sim 库),
    也不得硬编码库文件路径 (tests/test_env_separation_shadow.py 有钉桩门)。
    """
    if dashboard_db_isolation_enabled():
        return _DATA_DIR / "ftseek_us_live.db"
    return get_main_db()


def get_dashboard_trade_records_db() -> Path:
    """看板成交台账库 (RFC-078) — 与 get_dashboard_db 同源, 保持两者永不分裂."""
    if dashboard_db_isolation_enabled():
        return _DATA_DIR / "ftseek_us_live.db"
    return get_trade_records_db()


def get_rejections_db() -> Path:
    """Get path to rejections.db"""
    return _DATA_DIR / "rejections.db"


def get_llm_audit_db() -> Path:
    """Get path to llm_audit.db (R-3 2026-08-30: 收敛到 db_pool 单一定义)"""
    from app.storage.db_pool import get_db_path
    return get_db_path("llm_audit")


@contextmanager
def db_connect(db_path: Optional[Path] = None, timeout: float = 10.0):
    """
    Safe SQLite connection context manager.

    - Auto-closes on exit (even on exceptions)
    - Sets WAL mode for better concurrent access
    - Enables foreign keys
    - Sets row_factory to sqlite3.Row for dict-like access

    Usage:
        with db_connect(get_main_db()) as conn:
            rows = conn.execute("SELECT ...").fetchall()
    """
    if db_path is None:
        db_path = get_main_db()

    conn = sqlite3.connect(str(db_path), timeout=timeout)
    conn.row_factory = sqlite3.Row
    try:
        # WAL mode for concurrent read/write
        conn.execute("PRAGMA journal_mode=WAL")
        # Critical #3 (2026-06-02): 语句级锁等待, 避免 "database is locked"
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def db_connect_long(db_path: Optional[Path] = None, timeout: float = 10.0):
    """
    Create a long-lived SQLite connection (for class __init__).

    Caller is responsible for calling conn.close() in __del__ or cleanup method.
    Sets same pragmas as db_connect().

    Usage:
        class MyClass:
            def __init__(self):
                self._conn = db_connect_long(get_main_db())

            def __del__(self):
                if hasattr(self, '_conn') and self._conn:
                    self._conn.close()
    """
    if db_path is None:
        db_path = get_main_db()

    conn = sqlite3.connect(str(db_path), timeout=timeout, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    # Critical #3 (2026-06-02): 语句级锁等待, 避免 "database is locked"
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def safe_sqlite_connect(db_path: Optional[Path] = None, timeout: float = 10.0):
    """Alias for db_connect_long() — 统一推荐名."""
    return db_connect_long(db_path, timeout=timeout)


def safe_query(db_path: Path, sql: str, params: tuple = (), fetchone: bool = False):
    """
    One-shot query helper - connect, execute, return, close.

    For simple read-only queries where you don't need a persistent connection.

    Usage:
        row = safe_query(get_main_db(), "SELECT * FROM positions WHERE symbol=?", ("AAPL",), fetchone=True)
        rows = safe_query(get_main_db(), "SELECT * FROM positions")
    """
    with db_connect(db_path) as conn:
        if fetchone:
            return conn.execute(sql, params).fetchone()
        return conn.execute(sql, params).fetchall()


def safe_execute(db_path: Path, sql: str, params: tuple = ()) -> int:
    """
    One-shot execute helper - connect, execute, commit, return rowcount.

    Usage:
        rows_affected = safe_execute(get_main_db(), "DELETE FROM positions WHERE symbol=?", ("AAPL",))
    """
    with db_connect(db_path) as conn:
        cursor = conn.execute(sql, params)
        return cursor.rowcount
