"""
Playbook Database Layer — 表创建 + CRUD 操作

Tables (spec 6.1):
  1. playbook_instructions — 交易指令 (Layer 1 产出)
  2. playbook_factor_stats — 因子统计 (双层分析)
  3. playbook_patterns — 精确组合 (高频)
  4. playbook_user_feedback — 用户反馈
  5. playbook_regime_log — 市场环境日志

Usage:
  from app.playbook.db import PlaybookDB

  db = PlaybookDB()
  db.ensure_tables()  # 首次调用创建表

  # 写入指令
  db.save_instruction(instruction_dict)

  # 读取今日指令
  instructions = db.get_instructions_by_date("2026-06-18")
"""
import json
import logging
import os
import re
import sqlite3
from typing import Dict, List, Optional, Any
from datetime import datetime

from app.playbook.instruction_geometry import (
    GEOMETRY_INVALID,
    evaluate_instruction_geometry,
)
from app.storage.db_pool import get_db
from app.utils.symbol_utils import normalize_symbol
from app.utils.timezone import now_utc

logger = logging.getLogger(__name__)


# ── 行类型 row_kind [DEB-20261027 B] ─────────────────────────────────────────
#   playbook_instructions 混着两类行: 真指令 与 "供给占位行" (被筛过但 DA bridge
#   未提名的候选, direction='SKIP' / skip_reason 前缀「非当前通道候选」/
#   model_used='deterministic' / entry_price=0)。占位行是漏斗审计的证据, 不是指令。
#   读数面统一用下面这个 SQL 片段排除, 别再靠 direction='SKIP' (会误伤真跳过)
#   或 skip_reason 前缀 (那是文案契约, observe_nightly_supply.py:109 在用)。
ROW_KIND_INSTRUCTION = "instruction"
ROW_KIND_SUPPLY_PLACEHOLDER = "supply_placeholder"
ROW_KIND_EXCLUDE_PLACEHOLDER_SQL = (
    "COALESCE(row_kind, 'instruction') <> 'supply_placeholder'")

# EXT 只复用指令表留痕，不进入 DA 的生成、执行、恢复或统计母体。
# decision_id 是既有权威车道标识；无需新增列或新的 row_kind 枚举。
EXT_INSTRUCTION_EXCLUDE_SQL = "COALESCE(decision_id, '') NOT LIKE 'EXT-%'"


# ── [2026-11-03 台账口径] broker 已有持仓 ⇒ 本系统未下单 (幻影行) ─────────────
#   根因 (11-03 LMT/MRK 实锤, 同型可回溯至 8 月): auto_execute 的 already_held 分支
#   为防重试写 executed=1, 却**不写 execution_state** (它不在 _TRACKING_FIELDS 白名单),
#   行停在 PENDING ⇒ 下次启动 _backfill_execution_state 把 executed=1 且
#   outcome='already_held' 的行映射成 'BOOKED'。
#   BOOKED 是 broker 镜像状态机的终态 "已成交且已入账"; 幻影行没有 broker_order_id、
#   execution_price=0、trade_records 里没有对应成交 ⇒ 台账/日报/看板/Push 把
#   "按防重复规则跳过的指令" 读成 "已成交" (11-03 Push 报 "执行 8/16", 实际 6 笔)。
#   处置: ①写入面改用 mark_instruction_existing_position() 直写本状态;
#         ②回填把 already_held 幻影行单独归类; ③读数面用 is_phantom_execution()。
#   注: executed=1 保留 —— 它是 save_instruction 覆盖仲裁的 "已认领/不得重写" 闩,
#   与 "是否真的有单" 是两件事。判 "有没有成交" 一律走 is_phantom_execution()。
EXISTING_POSITION_STATE = "SKIPPED_EXISTING_POSITION"
USER_SKIPPED_STATE = "SKIPPED_BY_USER"
ALREADY_HELD_OUTCOME = "already_held"
REAL_EXECUTION_SQL = f"COALESCE(outcome, '') <> '{ALREADY_HELD_OUTCOME}'"


def is_phantom_execution(row) -> bool:
    """executed=1 但从未下单的幻影行 (broker 已有持仓 → 跳过)。

    判据 = outcome='already_held' 且 execution_price<=0 (与
    scripts/entry_gate_daily_report.py::_is_filled 同口径)。
    兼容 dict 与 sqlite3.Row: Row 没有 .get(), 一律按列名取并吞 KeyError/IndexError
    (缺失列 ⇒ 非幻影, 保持既有 "executed 即成交" 语义, 不因缺列改变统计)。
    """
    def _cell(name, default):
        try:
            value = row[name]
        except (KeyError, IndexError, TypeError):
            return default
        return default if value is None else value

    if str(_cell("outcome", "") or "").strip() != ALREADY_HELD_OUTCOME:
        return False
    try:
        return not float(_cell("execution_price", 0) or 0) > 0
    except (TypeError, ValueError):
        return False


# ── [DEB-20260902-stale-bridge P1-② 2026-09-02] 陈旧 decision_id 覆盖守卫 ────────
#   RFC-066 覆盖仲裁按源类分级 (DA-/universe_expansion/intraday_reentry=3), 对
#   decision_id 内嵌的决策日期无感 → 同 prio "同源类替换" 允许 T-1 决策覆盖当日决策。
#   9/1 实锤: DA skill 19:27 直写 LLY/META did=DA-202609011* 被服务侧 21:04 陈旧批
#   did=DA-202608311* 原地覆盖 (model_used 同步退化为 deterministic), 当日 DA 门对
#   BABA/BWXT 的 BLOCK 因此被绕过。历史面: 8/1 起 274 条 DA- 指令仅这 5 行 (全 9/1)
#   did 日期 ≠ date 列 → 守卫零误报史。
_DA_DID_RE = re.compile(r"^DA-(\d{4})(\d{2})(\d{2})")


def _did_trade_date(did: Any) -> str:
    """从 DA-YYYYMMDDHHMMSS-<symbol>-<hash> 取决策日 (YYYY-MM-DD); 非 DA 源/不可解析 → ''。"""
    m = _DA_DID_RE.match(str(did or ""))
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def _stale_did_guard_enabled() -> bool:
    """守卫开关 (默认开)。配置读失败 → 保持开启 (完整性保护优先, R5 warn 留痕)。"""
    try:
        from app.core.config_container import get_config as _gc_sd
        return bool(_gc_sd().get_dotted("playbook.stale_did_overwrite_guard_enabled", True))
    except Exception as _sd_e:
        logger.warning(f"[save_instruction] 陈旧did守卫开关读取失败 (保持开启): {_sd_e}", exc_info=True)
        return True


def _estimate_admission_qty(inst: Dict[str, Any]) -> Optional[int]:
    """估算指令仓位 (2026-08-07 grilling Q2, admission record-only 预判用).

    生成时 position_size 未定 (None) → admission 判据 notional=0 全空转。
    此函数用保守默认乘数估算 qty: risk_base×risk_pct / |entry−stop|,
    与 instruction_generator.compute_position_size 同构 (regime/water/conf=1.0,
    含 max_position_pct 截断)。
    仅用于预判审计, 不参与任何真实 sizing; 估算失败 → None。
    """
    try:
        entry = float(inst.get("entry_price") or 0)
        stop = float(inst.get("stop_loss") or 0)
        if entry <= 0 or stop <= 0:
            return None
        from app.playbook.config import get_playbook_config as _gpc_est
        _est_pb = _gpc_est()
        # risk 参数在 playbook.risk_parameters 段 (扁平合并后同键可取);
        # risk_pct 为百分数 (0.5 = 0.5%), 与 instruction_generator 同口径 (/100)
        # 2026-08-07 复核修复: 兑底默认 0.02 → 1.0 (与 PlaybookConfig.DEFAULTS 对齐;
        #   原 0.02 在 yaml 缺键时会高估 qty 50 倍) + 补 max_position_pct 截断
        #   (原缺失 → 高价股/紧止损场景 notional 系统性偏大, fee_bps 偏小, 预判偏宽松;
        #   实测样例 entry=150/stop=147 估算 136 股 vs 截断后 32 股)。
        _risk_pct = float(_est_pb.get("risk_pct", 1.0) or 1.0)
        _risk_base = float(_est_pb.get("risk_base_capital", 82000.0) or 82000.0)
        _qty = int(_risk_base * (_risk_pct / 100.0) / abs(entry - stop))
        # max_position_pct 截断与 compute_position_size 完全同构:
        #   默认对齐 DEFAULTS=0.08; 显式 0/None → 不截断 (or 0.0 而非 or 默认)
        _max_pct = float(_est_pb.get("max_position_pct", 0.08) or 0.0)
        if _max_pct > 0 and _qty * entry > _risk_base * _max_pct:
            _qty = max(1, int(_risk_base * _max_pct / entry))
        return max(_qty, 0)
    except Exception:
        return None


class PlaybookDB:
    """Playbook 指令库 (唯一下单指令的持久化入口).

    ── 行类型 row_kind [DEB-20261027 B] ─────────────────────────────────────
    `playbook_instructions` 里混着两类行:
      · `instruction`        —— 真指令 (可执行), 默认值;
      · `supply_placeholder` —— **供给占位行**: 被筛过但 DA bridge 未提名的候选
        (direction='SKIP' / skip_reason 前缀「非当前通道候选」/ model_used='deterministic'
        / entry_price=0)。它们是漏斗审计的证据, 但**不是指令**。

    读数面请用 `ROW_KIND_EXCLUDE_PLACEHOLDER_SQL` 过滤, 不要靠
    `direction='SKIP'` 或 skip_reason 前缀 (前者会误伤真跳过, 后者是文案契约)。
    """
    """Playbook 数据库操作"""

    def __init__(self, db_name: str = "ftseek_research", conn: sqlite3.Connection = None):
        """
        Args:
            db_name: 数据库池名称 (生产用)
            conn: 直接传入连接 (测试用, 跳过连接池)
        """
        self.db_name = db_name
        self._direct_conn = conn
        self._tables_created = False

    def _conn(self):
        """获取连接 (必须把 db_name 传到底 — 池方法不吃外层参数).

        [P0 lane 隔离 2026-10-06] 原写法 `get_db(self.db_name).connection()`:
          - `get_db(name)` 只 `return get_pool()`, name 从未被使用;
          - `connection(name="ftseek_us")` 又用默认值.
        ⇒ SIM/LIVE 两条 lane 都落到 data/ftseek_us.db, `route_playbook_db("real")`
        的 "isolated live lane" 承诺落空 (实证: 两 lane PRAGMA database_list 同文件).
        后果: LIVE 镜像行写进 SIM 库, 撞 (date,symbol) 唯一约束覆盖原 BUY 指令
        (2026-10-05 US.GEO/US.ORCL: direction 被 admission 改成 SKIP、
         position_size 被强设 1、skip_reason=NOTIONAL_TOO_SMALL(33<2500)),
        随后 `_find_instruction_by_id` 因 `WHERE direction != 'SKIP'` 查不到
        → execute_instruction 返回"指令不存在"。
        """
        if self._direct_conn is not None:
            return self._direct_conn
        return get_db(self.db_name).connection(self.db_name)

    def ensure_tables(self):
        """创建所有 playbook 表 (IF NOT EXISTS) + 列迁移"""
        conn = self._conn()
        try:
            conn.executescript(_SCHEMA_SQL)
            conn.executescript(_CREATE_SIGNAL_CONTEXT_SQL)
            # 2026-06-23 修复 (OKR P0): CREATE TABLE IF NOT EXISTS 不会给已存在的表加新列.
            # fwd_return_t1/t3/t5 在 schema 里定义但旧 DB 未迁移, 导致 ic_tracker 写入
            # 因列不存在而失败 (被 except 吞 → IC 永远 0). 显式 ALTER 补列.
            self._migrate_instruction_columns(conn)
            # [RFC-196 2026-11-10] 生成完成标记的来源列 (老库 CREATE IF NOT EXISTS 不会补列)
            try:
                _gs_cols = {
                    r[1] for r in conn.execute(
                        "PRAGMA table_info(playbook_generate_state)"
                    ).fetchall()
                }
                if "source" not in _gs_cols:
                    conn.execute("ALTER TABLE playbook_generate_state ADD COLUMN source TEXT")
                    logger.info("[playbook] 迁移: 已补列 playbook_generate_state.source")
            except Exception as _gs_e:
                logger.warning(f"[playbook] 迁移: 补列 playbook_generate_state.source 失败: {_gs_e}")
            # RFC-066 (2026-08-25): 存量表移除 UNIQUE(date, symbol) — 多轮指令共存前提.
            self._migrate_drop_date_symbol_unique(conn)
            self._backfill_execution_state(conn)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_playbook_instructions_execution_state "
                "ON playbook_instructions(execution_state, updated_at, id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_playbook_instructions_decision_id "
                "ON playbook_instructions(decision_id)"
            )
            conn.commit()
            self._tables_created = True
            logger.debug("Playbook tables ensured")  # 2026-07-31 降噪: INFO→DEBUG (每 ensure 都打, 23条/11h)
        except Exception as e:
            logger.error(f"Failed to create playbook tables: {e}")
            raise

    def _migrate_drop_date_symbol_unique(self, conn):
        """RFC-066: 移除存量表的 UNIQUE(date, symbol) 约束 (SQLite 无 DROP CONSTRAINT → 重建).

        幂等: 表 sql 已无该约束则跳过。行 id 保持 (id 是 trade_records 的
        外键关联键, 绝不能变)。

        事务性 (Python 3.8 陷阱): 池连接是 legacy 隔离级别, DDL 会被隐式
        COMMIT → "INSERT 拷贝→DROP→RENAME" 无法原子化, 崩溃窗口可能留下
        孤儿表。故迁移用**专用连接** (isolation_level=None + 显式
        BEGIN IMMEDIATE/COMMIT), 全程单事务, 失败即整体回滚。
        另做崩溃恢复: 上次迁移半途崩溃留下的 __rfc066 孤儿表, 主表在则
        丢弃孤儿, 主表不在则孤儿转正 (数据不丢)。
        """
        def _exists(name):
            return conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
            ).fetchone() is not None

        TMP = "playbook_instructions__rfc066"
        # ── 崩溃恢复 (上次迁移半途崩溃的残留处理) ──
        if _exists(TMP):
            if _exists("playbook_instructions"):
                conn.execute(f"DROP TABLE {TMP}")
                conn.commit()
                logger.warning("[playbook] RFC-066 迁移残留: 孤儿表已清理, 重新迁移")
            else:
                conn.execute(f"ALTER TABLE {TMP} RENAME TO playbook_instructions")
                conn.commit()
                logger.warning("[playbook] RFC-066 迁移崩溃恢复: 孤儿表转正为主表")

        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='playbook_instructions'"
        ).fetchone()
        if row is None:
            return  # 表不存在 (刚建的新库无约束)
        if "UNIQUE(date, symbol)" not in (row[0] or ""):
            return  # 已迁移或新建表, 无需处理

        # 专用连接 + 显式事务 (见函数 docstring 的 Python 3.8 说明)
        _main_path = None
        for _r in conn.execute("PRAGMA database_list").fetchall():
            if _r[1] == "main":
                _main_path = _r[2]
                break
        _in_memory = not _main_path  # :memory: 测试库 — 回退到同连接直执 (无崩溃原子性需求)
        if _in_memory:
            mig = conn
        else:
            mig = sqlite3.connect(_main_path, isolation_level=None, timeout=30.0)
        _own_conn = not _in_memory
        cols = [r[1] for r in conn.execute("PRAGMA table_info(playbook_instructions)").fetchall()]
        col_list = ", ".join(cols)

        try:
            mig.execute("BEGIN IMMEDIATE")
            mig.execute("""
                CREATE TABLE playbook_instructions__rfc066 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    skip_reason TEXT,
                    entry_price REAL, stop_loss REAL, take_profit REAL,
                    position_size INTEGER, risk_amount REAL, risk_reward REAL, confidence INTEGER,
                    conditions_json TEXT, thesis TEXT, sector TEXT, risks_json TEXT,
                    market_regime TEXT, vix_at_generation REAL, spy_trend_at_generation TEXT,
                    data_quality_json TEXT, ok_dimensions INTEGER,
                    matched_patterns_json TEXT, pattern_verdict TEXT,
                    triggered INTEGER DEFAULT 0, executed INTEGER DEFAULT 0,
                    execution_price REAL, execution_time TEXT,
                    exit_price REAL, exit_time TEXT, exit_reason TEXT, holding_period_hours REAL,
                    pnl REAL DEFAULT 0, pnl_pct REAL DEFAULT 0,
                    max_favorable_excursion REAL, max_adverse_excursion REAL, mfe_analysis TEXT,
                    horizon TEXT DEFAULT 'short', horizon_confidence REAL, horizon_reasoning TEXT,
                    vol_bucket TEXT, atr_pct REAL,
                    outcome TEXT, shadow_pnl REAL,
                    fwd_return_intraday REAL, fwd_return_t1 REAL, fwd_return_t3 REAL, fwd_return_t5 REAL,
                    lesson TEXT,
                    raw_instruction_json TEXT,
                    decision_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL, updated_at TEXT,
                    execution_state TEXT NOT NULL DEFAULT 'PENDING',
                    execution_attempt INTEGER NOT NULL DEFAULT 0,
                    broker_order_id TEXT,
                    broker_env TEXT,
                    broker_order_status TEXT,
                    config_version TEXT DEFAULT 'v1', invalidation TEXT,
                    fwd_return_intraday_open REAL, fwd_return_t1_open REAL, fwd_return_t3_open REAL,
                    entry_low REAL, entry_high REAL, fwd_proxy INTEGER, anchor_dev_pct REAL,
                    model_used TEXT, is_ab_test INTEGER, metadata_json TEXT, decision_conf REAL,
                    fwd_return_t1_adj REAL, fwd_return_t3_adj REAL, fwd_return_t5_adj REAL,
                    -- [DEB-20261027 B] 行类型: 'instruction' | 'supply_placeholder'
                    row_kind TEXT NOT NULL DEFAULT 'instruction'
                )
            """)
            # 列集合校验: 现有表列必须全部在新表中 (缺列 → 中止, 防数据丢失)
            _new_cols = {r[1] for r in mig.execute(
                "PRAGMA table_info(playbook_instructions__rfc066)").fetchall()}
            missing = [c for c in cols if c not in _new_cols]
            if missing:
                raise RuntimeError(f"RFC-066 迁移中止: 新表缺列 {missing} (防数据丢失)")
            mig.execute(
                f"INSERT INTO playbook_instructions__rfc066 ({col_list}) "
                f"SELECT {col_list} FROM playbook_instructions"
            )
            n_old = mig.execute("SELECT COUNT(*) FROM playbook_instructions").fetchone()[0]
            n_new = mig.execute(
                "SELECT COUNT(*) FROM playbook_instructions__rfc066").fetchone()[0]
            if n_old != n_new:
                raise RuntimeError(f"RFC-066 迁移中止: 行数不一致 old={n_old} new={n_new}")
            mig.execute("DROP TABLE playbook_instructions")
            mig.execute(
                "ALTER TABLE playbook_instructions__rfc066 RENAME TO playbook_instructions")
            mig.execute(
                "CREATE INDEX IF NOT EXISTS idx_playbook_instructions_date "
                "ON playbook_instructions(date)"
            )
            mig.execute(
                "CREATE INDEX IF NOT EXISTS idx_playbook_instructions_outcome "
                "ON playbook_instructions(outcome)"
            )
            mig.execute(
                "CREATE INDEX IF NOT EXISTS idx_playbook_instructions_date_symbol "
                "ON playbook_instructions(date, symbol)"
            )
            mig.execute(
                "CREATE INDEX IF NOT EXISTS idx_playbook_instructions_execution_state "
                "ON playbook_instructions(execution_state, updated_at, id)"
            )
            mig.execute("COMMIT")
            logger.info(
                f"[playbook] RFC-066 迁移完成: playbook_instructions 移除 UNIQUE(date,symbol), "
                f"{n_new} 行无损迁移, 多轮指令共存已启用"
            )
        except Exception:
            try:
                mig.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            if _own_conn:
                mig.close()
        # 池连接清缓存: 迁移后主表已被替换 (rootpage 变化), 避免陈旧句柄问题
        try:
            conn.commit()  # 结束池连接上任何遗留事务
        except Exception:
            pass

    def _migrate_instruction_columns(self, conn):
        """为已存在的 playbook_instructions 表补缺失列 (SQLite 无 ADD COLUMN IF NOT EXISTS)."""
        # name → type, 仅列 schema 定义但可能未迁移的列
        needed = {
            "decision_id": "TEXT DEFAULT ''",
            "fwd_return_intraday": "REAL",
            "fwd_return_t1": "REAL",
            "fwd_return_t3": "REAL",
            "fwd_return_t5": "REAL",
            "horizon": "TEXT",
            "horizon_confidence": "REAL",
            "horizon_reasoning": "TEXT",
            "config_version": "TEXT",
            "invalidation": "TEXT",
            "entry_low": "REAL",
            "entry_high": "REAL",
            "vol_bucket": "TEXT",
            "atr_pct": "REAL",
            # 2026-07-19 (DEB-round3 #11): IC 代理回填标记 — fwd_return_* 用当日 open
            #   代理 (未触发指令无 entry_price) 时置 1, 供 IC 统计区分真实/代理样本.
            "fwd_proxy": "INTEGER",
            # 2026-07-31 (DEB-feedback-loop F1): 锚偏离度 — entry 锚 vs 生成时刻市价 (%).
            #   DA=LLM entry vs 分析时刻快照价; UE=inject 现价 vs scan 浮现价 (锚时滞).
            "anchor_dev_pct": "REAL",
            # 2026-08-01 (用户裁"同意"四议题方案): open 基准前瞻收益 — 与 entry 基准成对落库.
            #   根因: 未执行桶"edge"经 open 基准检验≈100%基准幻觉 (limit 价不可成交),
            #   任何 hit-rate 必须标注价格基准 (新口径戒律). ic_tracker 回填时同柱计算.
            "fwd_return_intraday_open": "REAL",
            "fwd_return_t1_open": "REAL",
            "fwd_return_t3_open": "REAL",
            # 2026-08-03 (改进批 任务#3): 模型归因 — deepseek A/B 污染复盘暴露"指令无模型字段",
            #   scorecard 无法按模型分层. model_used=生成模型 (DA skill 写 config.LLM_MODEL);
            #   is_ab_test=1 标记实验写入; metadata_json 通用标注 blob (如污染注记).
            "model_used": "TEXT",
            "is_ab_test": "INTEGER",
            "metadata_json": "TEXT",
            # 2026-08-14 (DEB-20260814 P6 口径对齐): gate 校准后 decision_conf (0-1) 独立落库.
            #   根因 (Qoder §9.1-修正2 实测): 顶层 confidence 列写的是 LLM 语义 conf 或被
            #   WARN 降权后的值, 同 tier 落库 conf 不一致 → 下游按 confidence 分桶有测量误差.
            #   新增独立列承接 gate decision_conf (辩论一致度校准值), confidence 列语义不动
            #   (下游 conf<50=模型分歧代理等逻辑依赖), 消除测量误差且不破坏既有消费方.
            "decision_conf": "REAL",
            # 2026-08-22 (用户裁"落 T+N 影子字段"): 机制调整前瞻收益影子口径 —
            #   现有 fwd_return_t{N} 用纯 T+N 收盘价, 是"傻等到收盘"的悲观下界;
            #   本组影子列模拟"若按当前锁利(peak回撤0.8%)/净保本(+0.4%)/SL(-5%)机制
            #   逐日盯市, T+N 收盘前实际能拿到的收益". 日K OHLC 回放, 参数读 config 实值.
            #   用途: 收益类报告/锁利参数优化裁决用 _adj 口径; 方向 IC 仍用 fwd_return_t{N}.
            #   影子(record-only): 零消费方, 不动任何现有统计. 单位与 fwd_return_t{N} 一致(小数).
            "fwd_return_t1_adj": "REAL",
            "fwd_return_t3_adj": "REAL",
            "fwd_return_t5_adj": "REAL",
            # B1-lite: broker 提交与本地簿记分离的持久状态机。
            "execution_state": "TEXT NOT NULL DEFAULT 'PENDING'",
            "execution_attempt": "INTEGER NOT NULL DEFAULT 0",
            "broker_order_id": "TEXT",
            "broker_env": "TEXT",
            "broker_order_status": "TEXT",
            # [DEB-20261027 B] 行类型: 区分"真指令"与"供给占位行"。
            #   病灶: 生成轮每天写 ~50-70 行 direction='SKIP' / skip_reason 前缀
            #   「非当前通道候选」/ model_used='deterministic' / entry_price=0 的**占位行**
            #   (含义=被筛过但 DA bridge 未提名)。它们与真指令混在同一张表里, 靠
            #   **字符串前缀**识别 ⇒ ① 12+ 个读数面把占位行当真指令/真跳过计数
            #   (周报 total_decisions ×4、pre_market_check 报"当日指令 72 条"实为 17、
            #   dashboard 跳过段、decision_view 每天 55-70 条 decision_id='' 幽灵条目、
            #   get_stats 的 conf 分布被 OTHER 桶摧毁); ② 任何"按 direction='SKIP' 一刀切"
            #   的读数要么漏过滤要么误过滤。
            #   处置: 把"占位"从**文案**变成**结构** —— 新增 row_kind 列, 读数方按列过滤。
            #   枚举: 'instruction' (真指令, 默认) / 'supply_placeholder' (供给占位行)。
            #   ⚠ skip_reason 文本**逐字保留** (observe_nightly_supply.py:109 与
            #   deb20261007_fee_gap_forward.py:73 按 startswith/子串判定, 改了会静默失配);
            #   本列只做**增量**结构化, 不改任何既有语义。
            #   量纲: 枚举字符串 (无量纲)。
            "row_kind": "TEXT NOT NULL DEFAULT 'instruction'",
        }
        safety_columns = {
            "execution_state", "execution_attempt", "broker_order_id",
            "broker_env", "broker_order_status",
        }
        try:
            existing = {row[1] for row in conn.execute("PRAGMA table_info(playbook_instructions)").fetchall()}
        except Exception as e:
            raise RuntimeError("无法确认 playbook 执行安全列") from e
        for col, col_type in needed.items():
            if col not in existing:
                try:
                    conn.execute(f"ALTER TABLE playbook_instructions ADD COLUMN {col} {col_type}")
                    logger.info(f"[playbook] 迁移: 已补列 playbook_instructions.{col} ({col_type})")
                except Exception as e:
                    if col in safety_columns:
                        raise RuntimeError(f"playbook 执行安全列迁移失败: {col}") from e
                    logger.warning(f"[playbook] 迁移: 补列 {col} 失败: {e}")
        migrated = {
            row[1] for row in conn.execute("PRAGMA table_info(playbook_instructions)").fetchall()
        }
        missing_safety = safety_columns - migrated
        if missing_safety:
            raise RuntimeError(
                f"playbook 执行安全列缺失: {sorted(missing_safety)}"
            )
        conn.commit()

    def _backfill_execution_state(self, conn) -> None:
        """安全回填旧行：历史 executed 行绝不因加列默认值变回可重试。

        2026-11-03: already_held 幻影行 (executed=1 / price=0 / 无 broker_order_id /
        trade_records 无对应成交) 不再映射成 'BOOKED' —— 见本文件顶部
        EXISTING_POSITION_STATE 注记。state 的 "绝不回到可重试" 语义不变:
        新状态同样是非 PENDING 的终态, 循环/抢占都不认它。
        """
        conn.execute(
            "UPDATE playbook_instructions SET execution_state = CASE "
            f"WHEN COALESCE(executed, 0) = 0 THEN 'PENDING' "
            f"WHEN COALESCE(outcome, '') = '{ALREADY_HELD_OUTCOME}' "
            "  AND COALESCE(execution_price, 0) <= 0 "
            "  AND COALESCE(broker_order_id, '') = '' "
            f"THEN '{EXISTING_POSITION_STATE}' "
            "WHEN COALESCE(execution_price, 0) > 0 "
            "  OR COALESCE(outcome, '') IN ('holding', 'win', 'loss', 'void') "
            "THEN 'BOOKED' ELSE 'LEGACY_LOCKED' END "
            "WHERE execution_state IS NULL OR execution_state = '' "
            "OR (execution_state = 'PENDING' AND COALESCE(executed, 0) = 1 "
            "    AND COALESCE(execution_attempt, 0) = 0)"
        )
        # 存量纠正 (幂等): 旧 CASE 已把已存在的幻影行标成 BOOKED ⇒ 上面的 WHERE 不再覆盖。
        # 只动 "无单号 + 无成交价 + outcome=already_held" 的行, 真正的 BOOKED 行
        # (有 order_id / 有价) 逐字不动; 不改 updated_at (不伪造最近活动时间)。
        conn.execute(
            "UPDATE playbook_instructions "
            f"SET execution_state = '{EXISTING_POSITION_STATE}' "
            f"WHERE execution_state = 'BOOKED' "
            f"  AND COALESCE(outcome, '') = '{ALREADY_HELD_OUTCOME}' "
            "  AND COALESCE(execution_price, 0) <= 0 "
            "  AND COALESCE(broker_order_id, '') = ''"
        )
        conn.execute(
            "UPDATE playbook_instructions SET execution_attempt = 0 "
            "WHERE execution_attempt IS NULL"
        )
        # 用户主动跳过是执行终态，不是仍可供自动执行器认领的 PENDING。
        # 只迁移有交易方向的用户撤销行；AI 原生 direction=SKIP 不属于用户撤销。
        conn.execute(
            "UPDATE playbook_instructions SET execution_state = ? "
            "WHERE execution_state = 'PENDING' AND COALESCE(executed, 0) = 0 "
            "AND COALESCE(outcome, '') = 'skipped' AND COALESCE(direction, '') <> 'SKIP'",
            (USER_SKIPPED_STATE,),
        )
        conn.commit()


    # ========== playbook_instructions ==========

    # [DEB-20261027 N4-C, 2026-10-27] record-only: 写库被覆盖仲裁拒绝的留痕。
    #   病灶: 生成轮打印 `confidence < 门槛 → SKIP`, 但 DA 行由 bridge 先写且优先级更高,
    #   save_instruction 直接拒绝写入并返回现存行 —— 门"判了"却"没生效", 日志上看不出,
    #   复盘会把装饰门当成真拦截 (2026-10-26 实测: 6 条 conf SKIP / 7 条仲裁拒绝 / 8 行存活)。
    #   本埋点只追加 jsonl: 不改返回值、不改仲裁阶梯、不改任何判据; 写失败仅 debug, 绝不影响入库。
    _ARBITRATION_SHADOW = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "data", "shadow", "instruction_arbitration.jsonl")

    @classmethod
    def _emit_arbitration(cls, trade_date, symbol, attempted, kept, reason):
        try:
            def _brief(row):
                if row is None:
                    return None
                if isinstance(row, dict):
                    return {"id": row.get("id"), "did": row.get("decision_id"),
                            "direction": row.get("direction"),
                            "confidence": row.get("confidence"),
                            "skip_reason": row.get("skip_reason")}
                # tuple/Row: (id, decision_id, executed, outcome, direction,
                #             skip_reason, entry, sl, tp, confidence)
                return {"id": row[0], "did": row[1], "executed": row[2],
                        "direction": row[4], "skip_reason": row[5],
                        "confidence": row[9]}
            rec = {"ts": now_utc().isoformat(), "date": trade_date,
                   "symbol": symbol, "stage": "save_instruction",
                   "write_outcome": "rejected_kept_existing", "reason": reason,
                   "attempted": _brief(attempted), "kept": _brief(kept)}
            os.makedirs(os.path.dirname(cls._ARBITRATION_SHADOW), exist_ok=True)
            with open(cls._ARBITRATION_SHADOW, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as exc:  # 审计降级: 绝不影响写入
            # 2026-10-28 W4 清剿: 原 logger.debug 在 LOG_LEVEL=INFO 下完全不可见,
            # 留痕失败会被静默吞掉 (守卫 test_w456_log_hygiene_ratchet 报 new_file)。
            logger.warning(f"[save_instruction] 仲裁留痕失败 (忽略): {exc}", exc_info=True)

    def save_instruction(self, inst: Dict[str, Any]) -> int:
        """
        写入/更新一条交易指令 (UPSERT by date+symbol)

        Args:
            inst: 指令 dict, 必须包含 date, symbol, direction

        Returns:
            row id (覆盖被仲裁拒绝时返回现存行 id)

        覆盖仲裁 (2026-08-17 DA覆盖事故根源修复, DEB-long-expectancy §十六):
            ON CONFLICT DO UPDATE WHERE 原子优先级阶梯 — 覆盖现在与未来全部写入方
            (取代散在 generate/topup 调用方的先读后写守卫, 消除 TOCTOU 窗口):
              优先级: DA-/universe_expansion*/intraday_reentry- = 3 (深度供给/重武装),
                      其他非空 decision_id (TFB-/SNAP-/DEC-) = 1, 空 (SKIP票) = 0。
              规则: 新行优先级 >= 现存行才允许覆盖; 另加深度语义 — UE 浅指令永远
              不得覆盖 DA 深度内容 (与 llm_universe_scan._is_da_priority_skip 同源,
              该调用方守卫保留作快路径跳过+精确计数, 本 SQL 为权威兜底);
              intraday_reentry- 重武装无条件放行 (合法重武装, 覆盖前自归档原行)。
            8/17 事故回放: 64 条空 decision_id SKIP 票 (prio 0) 覆盖 17 条 DA 行
            (prio 3) → 0>=3 拒绝, 事故在 SQL 层不可能再发生。
            回滚: 删除 WHERE 块即恢复旧无条件 UPSERT。
        """
        # 写入侧规范化: 折叠 US.US. 双前缀 + 归并别名(GOOGL->GOOG), 防数据割裂
        inst["symbol"] = normalize_symbol(inst.get("symbol"))

        # 数据正确性终闸: 只把明确非法的几何转既有 SKIP 形态；缺字段/不可解析
        # 保持 NOT_EVALUABLE 并交回既有流程，合法指令逐字不改。
        _geometry = evaluate_instruction_geometry(
            inst.get("direction"), inst.get("entry_price"),
            inst.get("stop_loss"), inst.get("take_profit"),
        )
        if _geometry.status == GEOMETRY_INVALID:
            _geometry_original_direction = inst.get("direction")
            _geometry_reason = f"INVALID_INSTRUCTION_GEOMETRY: {_geometry.reason}"
            inst["direction"] = "SKIP"
            inst["skip_reason"] = _geometry_reason
            _geometry_raw = inst.get("raw_instruction")
            if isinstance(_geometry_raw, dict):
                _geometry_raw.setdefault("original_direction", _geometry_original_direction)
                _geometry_raw["instruction_geometry"] = {
                    "blocked": True,
                    "original_direction": _geometry_original_direction,
                    "reason": _geometry.reason,
                }
            logger.warning(
                f"[INSTRUCTION_GEOMETRY] 写库转 SKIP: {inst.get('symbol')} "
                f"原方向={_geometry_original_direction} reason={_geometry.reason} "
                f"did={inst.get('decision_id', '')}"
            )

        # RFC-218 §19 (P0 黑名单写入闭环): 全写入方唯一收口点的最终黑名单复核。
        #   病灶 (§18.3 确认): §16 守卫只在 runtime_context/topup 候选边界; DA 正式管线
        #   (仓外 pipeline.py:2529) / UE / generate 直写 save_instruction 绕过 → 被禁标的
        #   (QCOM/LCID/TME) 仍可形成可执行指令。此处在规范化后、准入门前统一复核:
        #   明确禁止的新入场指令转 SKIP + 保留 original_direction/原因 (与静态侧 SKIP 同形态)。
        #   独立开关 PLAYBOOK_BLACKLIST_FINAL_GUARD 默认 OFF (OFF=逐字节旧行为);
        #   只转新入场 (direction!=SKIP), 不动已 SKIP 票/持仓/退出链; 异常 fail-open 照常入库
        #   (审计降级优于丢指令, 与准入门同纪律), 但用 warning+exc_info 保证可见 (不添 W4)。
        try:
            from app.utils.watchlist_manager import (
                _blacklist_final_guard_enabled, is_global_blacklisted)
            if _blacklist_final_guard_enabled() and is_global_blacklisted(inst.get("symbol")):
                _bl_orig_dir = inst.get("direction")
                if _bl_orig_dir and str(_bl_orig_dir).upper() != "SKIP":
                    inst["direction"] = "SKIP"
                    inst["skip_reason"] = "GLOBAL_BLACKLIST_FINAL"
                    _bl_raw = inst.get("raw_instruction")
                    if isinstance(_bl_raw, dict):
                        _bl_raw.setdefault("original_direction", _bl_orig_dir)
                        _bl_raw["blacklist_final_guard"] = {
                            "blocked": True, "original_direction": _bl_orig_dir}
                    logger.info(
                        f"[BLACKLIST] 写入守卫转 SKIP 被禁标的: {inst.get('symbol')} "
                        f"(原方向 {_bl_orig_dir}, did={inst.get('decision_id', '')})")
        except Exception as _bl_wr_err:
            logger.warning(
                f"[BLACKLIST] 写入守卫异常 (fail-open 照常入库): {_bl_wr_err}", exc_info=True)

        # 准入门 (2026-08-06): 全写入方唯一收口点 — DA 直写/UE/topup/generate 四路都过这里。
        #   立项根因: confidence 门只写在 _build_instructions_from_votes 内 (pipeline.py:1264),
        #   DA/UE 直写 DB 绕过全部质量门 (实测 35 日 DA 219 条 BUY 平均 conf=36 全入库)。
        #   代码 fallback enforce=false; 生产 YAML 当前 enabled=true/enforce=true, 命中门槛会转 SKIP。
        #   回滚: playbook.admission.enabled=false。异常一律不阻断写入 (审计降级优于丢指令)。
        # 2026-08-07 grilling Q2 (record-only 预判): 生成时 position_size=None →
        #   notional=0 → 判据全空转 (8月 0 条生成时拦截)。用估算 size 预判,
        #   结果挂 raw_instruction.admission.precheck (只审计, 不 enforce — 估算基于
        #   评估时点乘数, 硬拦会误杀执行时乘数恢复的候选)。注意: 预判与执行时
        #   二次复核结果可能不一致, 统计侧须按 estimated 标记区分口径。
        try:
            from app.playbook.admission import apply as _admission_apply
            from app.playbook.admission import evaluate as _admission_eval
            _inst_est = dict(inst)
            if not _inst_est.get("position_size"):
                _est_qty = _estimate_admission_qty(_inst_est)
                if _est_qty and _est_qty > 0:
                    _inst_est["position_size"] = _est_qty
            inst, _adm = _admission_apply(inst)
            # 预判在 apply 之后写 (apply 会整体赋值 admission 键, 先写会被覆盖)
            if _inst_est.get("position_size"):
                try:
                    _pre = _admission_eval(_inst_est)
                    _raw_pre = inst.get("raw_instruction")
                    if not isinstance(_raw_pre, dict):
                        _raw_pre = ({"_original": _raw_pre}
                                    if _raw_pre is not None else {})
                        inst["raw_instruction"] = _raw_pre
                    _raw_pre.setdefault("admission", {})["precheck"] = {
                        "verdict": _pre["verdict"], "reasons": _pre["reasons"],
                        "metrics": _pre["metrics"], "enforced": False,
                        "estimated": True,
                    }
                except Exception:
                    pass  # 预判失败不影响写入 (审计降级)
            if _adm.get("reasons"):
                logger.info(
                    f"[admission] {inst.get('symbol')} {_adm.get('verdict')} "
                    f"reasons={_adm['reasons']} enforced={_adm.get('enforce')}"
                )
        except Exception as _adm_err:
            logger.warning(f"[admission] 判定异常 (已忽略, 指令照常入库): {_adm_err}")

        # 2026-10-18: record-only 指令质量影子标签 (方向/证据/入场结构) —
        #   只写 metadata_json.quality_shadow, 不参与任何门/仓位/止损/出场判定.
        try:
            from app.playbook.quality_shadow import attach_quality_shadow
            attach_quality_shadow(inst)
        except Exception as _qs_err:
            logger.warning(
                f"[quality_shadow] 标签写入失败 (不影响指令入库): {_qs_err}",
                exc_info=True,
            )

        conn = self._conn()
        now = now_utc().isoformat()

        # ── RFC-066 (2026-08-25): Python 层覆盖仲裁 (取代旧 ON CONFLICT(date,symbol) SQL) ──
        # 根因: 旧表 UNIQUE(date, symbol) 强制每标的每日单行, 盘中再入场重武装的
        #   UPSERT 整行覆盖并复位 executed/outcome/pnl → 第一轮已结算台账被抹除
        #   (8/7-8/24 25 行实锤, 下游 executed=1/outcome IN(win,loss) 统计全部漏计)。
        # 新语义: 约束已移除 (迁移见 _migrate_drop_date_symbol_unique), 同一 (date,
        #   symbol) 允许多轮共存, 仲裁规则 (保留旧优先级阶梯的可观察语义):
        #   ① 同 decision_id (非空) → 原地更新该行 (幂等重跑); 但已结算行
        #      (executed=1 且 outcome 终态) 永不被重写 — 结算是神圣的。
        #   ② 空 decision_id (SKIP 票) → 已有空 did 行则原地更新; 只有带源行 → 拒绝
        #      (8/17 SKIP 覆盖 DA 事故防护, 且避免 SKIP 与源行并存)。
        #   ③ intraday_reentry- → INSERT 新轮次行 (多轮共存, RFC-066 根因修复)。
        #   ④ 其他源: UE 遇组内 DA 行 → 拒绝; 新优先级 < 组内最高 → 拒绝; 否则原地
        #      更新最高优先级行 (同源类替换/高优先级覆盖, 与旧语义一致); 目标行已
        #      结算 → 拒绝 (不插入、不覆盖)。
        _did_new = str(inst.get("decision_id", "") or "")
        _date = inst.get("date")
        _symbol = inst.get("symbol")

        def _prio(did):
            d = str(did or "")
            if (d.startswith("DA-") or d.startswith("universe_expansion")
                    or d.startswith("intraday_reentry-")):
                return 3
            return 1 if d else 0

        _existing = conn.execute(
            "SELECT id, decision_id, executed, outcome, direction, skip_reason, "
            "entry_price, stop_loss, take_profit, confidence, execution_state "
            "FROM playbook_instructions "
            "WHERE date = ? AND symbol = ? "
            f"AND {EXT_INSTRUCTION_EXCLUDE_SQL} ORDER BY id",
            (_date, _symbol),
        ).fetchall()
        try:
            from app.playbook.conflict_shadow import emit_save_conflict_shadow
            emit_save_conflict_shadow(inst, _existing)
        except Exception as conflict_shadow_error:
            logger.warning(
                "[save_instruction] 冲突影子写入失败 (不影响仲裁/入库): "
                f"{conflict_shadow_error}",
                exc_info=True,
            )

        _target_id = None   # 原地更新目标行
        _do_insert = False
        if not _existing:
            _do_insert = True
        elif _did_new:
            _same = [r for r in _existing if (r[1] or "") == _did_new]
            if _same:
                _t = _same[-1]
                # 2026-10-17: executed=1 即已认领 (try_claim_execution), 不再只看
                #   终态 outcome — 在途/已成交行的生成字段 (方向/止损/仓位) 是持仓
                #   管理与结算的输入, 任何重跑都不得改写 (原先 outcome 未落终态的
                #   窗口可被盘中再生成整行覆盖)。
                if _t[2] == 1:
                    logger.info(
                        f"[save_instruction] RFC-066 拒绝重写: {_symbol} ({_date}) did={_did_new} "
                        f"行#{_t[0]} 已执行 (execution_state 已认领, outcome={_t[3]}), 生成字段不重写"
                    )
                    return _t[0]
                _target_id = _t[0]
            elif _did_new.startswith("intraday_reentry-"):
                _do_insert = True  # 新轮次行与第一轮共存 (RFC-066)
            elif (_did_new.startswith("universe_expansion")
                    and any((r[1] or "").startswith("DA-") for r in _existing)):
                logger.info(
                    f"[save_instruction] 覆盖仲裁拒绝: {_symbol} ({_date}) "
                    f"UE 浅指令不得覆盖/并存 DA 深度内容 (did={_did_new})"
                )
                self._emit_arbitration(_date, _symbol, inst, _existing[-1], "ue_vs_da")
                return _existing[-1][0]
            else:
                _max_prio = max(_prio(r[1]) for r in _existing)
                if _prio(_did_new) < _max_prio:
                    logger.info(
                        f"[save_instruction] 覆盖仲裁拒绝: {_symbol} ({_date}) "
                        f"新 did={_did_new} 优先级 {_prio(_did_new)} < 现存 {_max_prio}, 不写入"
                    )
                    self._emit_arbitration(_date, _symbol, inst,
                                           _existing[-1], "lower_priority")
                    return _existing[-1][0]
                _best = [r for r in _existing if _prio(r[1]) == _max_prio][-1]
                # sleeve 隔离: MOM 未执行行也不得被 DA/UE 原地接管。反向（DA/UE 先写）
                # 仍由上方 priority 拒绝，保持 DA 优先预算语义，不新建平行指令行。
                if (str(_best[1] or "").startswith("MOM-ETF-V1-")
                        and not _did_new.startswith("MOM-ETF-V1-")):
                    logger.warning(
                        f"[save_instruction] 跨策略覆盖拒绝: {_symbol} ({_date}) "
                        f"现存 MOM 行#{_best[0]} 不得被 did={_did_new} 接管")
                    self._emit_arbitration(
                        _date, _symbol, inst, _best, "mom_cross_strategy")
                    return _best[0]
                # [DEB-20260902-stale-bridge P1-② 2026-09-02] 同源类"新鲜度" tiebreaker:
                #   两侧 did 均可解析 DA 日期且 新 < 旧 → 拒绝覆盖 (返回现存行 id, 保留
                #   当日决策); 任一侧非 DA 源/不可解析 → 不介入 (fail-soft 保持既有阶梯语义)。
                #   回滚: playbook.stale_did_overwrite_guard_enabled=false。
                _new_did_date = _did_trade_date(_did_new)
                _old_did_date = _did_trade_date(_best[1])
                if (_new_did_date and _old_did_date
                        and _new_did_date < _old_did_date
                        and _stale_did_guard_enabled()):
                    logger.warning(
                        f"[save_instruction] 陈旧did覆盖拒绝: {_symbol} ({_date}) "
                        f"新 did={_did_new} (决策日 {_new_did_date}) < 现存行#{_best[0]} "
                        f"did={_best[1]} (决策日 {_old_did_date}) → 保留当日决策, 不写入"
                    )
                    self._emit_arbitration(_date, _symbol, inst, _best, "stale_did")
                    return _best[0]
                if _best[2] == 1:
                    logger.info(
                        f"[save_instruction] RFC-066 拒绝覆盖: {_symbol} ({_date}) 目标行#{_best[0]} "
                        f"已执行 (execution_state 已认领, outcome={_best[3]}), 新 did={_did_new} 不写入"
                    )
                    return _best[0]
                _target_id = _best[0]
        else:
            _empties = [r for r in _existing if not (r[1] or "")]
            if _empties:
                _target_id = _empties[-1][0]
            else:
                logger.info(
                    f"[save_instruction] 覆盖仲裁拒绝: {_symbol} "
                    f"({_date}) 现存行有源, 空 decision_id 写入不覆盖"
                )
                self._emit_arbitration(_date, _symbol, inst,
                                       _existing[-1], "empty_did_vs_sourced")
                return _existing[-1][0]

        if _target_id is not None:
            _target = next((r for r in _existing if r[0] == _target_id), None)
            if _target is not None and _target[10] == USER_SKIPPED_STATE:
                logger.info(
                    f"[save_instruction] 用户撤销终态不可复活: {_symbol} ({_date}) "
                    f"行#{_target_id} 保持 {USER_SKIPPED_STATE}，生成字段不重写"
                )
                return _target_id
            _preserve_same_decision_trace(conn, inst, _target_id, _did_new)

        _params = (
            inst.get("date"),
            inst.get("symbol"),
            inst.get("direction"),
            inst.get("skip_reason"),
            inst.get("entry_price"),
            inst.get("stop_loss"),
            inst.get("take_profit"),
            inst.get("entry_low"),
            inst.get("entry_high"),
            inst.get("position_size"),
            inst.get("risk_amount"),
            inst.get("risk_reward"),
            inst.get("confidence"),
            _to_json(inst.get("conditions")),
            inst.get("thesis"),
            inst.get("sector"),
            _to_json(inst.get("risks")),
            inst.get("market_regime"),
            inst.get("vix_at_generation"),
            inst.get("spy_trend_at_generation"),
            _to_json(inst.get("data_quality")),
            inst.get("ok_dimensions"),
            _to_json(inst.get("matched_patterns")),
            inst.get("pattern_verdict"),
            _to_json(inst.get("raw_instruction")),
            inst.get("decision_id", ""),
            inst.get("horizon", "short"),
            inst.get("horizon_confidence"),
            _to_json(inst.get("horizon_reasoning")),
            inst.get("created_at", now),
            now,
            inst.get("invalidation", "") or "",
            inst.get("anchor_dev_pct"),
            inst.get("model_used"),
            inst.get("is_ab_test"),
            _to_json(inst.get("metadata") if inst.get("metadata") is not None else inst.get("metadata_json")),
            inst.get("decision_conf"),
            inst.get("row_kind") or "instruction",
        )

        if _do_insert:
            cur = conn.execute("""
                INSERT INTO playbook_instructions (
                    date, symbol, direction, skip_reason,
                    entry_price, stop_loss, take_profit,
                    entry_low, entry_high,
                    position_size, risk_amount, risk_reward, confidence,
                    conditions_json, thesis, sector, risks_json,
                    market_regime, vix_at_generation, spy_trend_at_generation,
                    data_quality_json, ok_dimensions,
                    matched_patterns_json, pattern_verdict,
                    raw_instruction_json, decision_id,
                    horizon, horizon_confidence, horizon_reasoning,
                    created_at, updated_at, config_version, invalidation, anchor_dev_pct,
                    model_used, is_ab_test, metadata_json, decision_conf, row_kind
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'v2', ?, ?, ?, ?, ?, ?, ?)
            """, _params)
            conn.commit()
            return cur.lastrowid

        # 原地更新生成字段 (结算列不在列表内 — 与旧 ON CONFLICT SET 列表一致)
        cur = conn.execute("""
            UPDATE playbook_instructions SET
                direction=?, skip_reason=?, entry_price=?, stop_loss=?, take_profit=?,
                entry_low=?, entry_high=?, position_size=?, risk_amount=?, risk_reward=?,
                confidence=?, conditions_json=?, thesis=?, sector=?, risks_json=?,
                market_regime=?, vix_at_generation=?, data_quality_json=?, ok_dimensions=?,
                raw_instruction_json=?, decision_id=?,
                horizon=?, horizon_confidence=?, horizon_reasoning=?,
                invalidation=?,
                anchor_dev_pct=COALESCE(?, anchor_dev_pct),
                model_used=COALESCE(?, model_used),
                is_ab_test=COALESCE(?, is_ab_test),
                metadata_json=COALESCE(?, metadata_json),
                decision_conf=COALESCE(?, decision_conf),
                row_kind=COALESCE(?, row_kind),
                updated_at=?
            WHERE id=? AND COALESCE(executed, 0) = 0
        """, (
            _params[2], _params[3], _params[4], _params[5], _params[6],
            _params[7], _params[8], _params[9], _params[10], _params[11],
            _params[12], _params[13], _params[14], _params[15], _params[16],
            _params[17], _params[18], _params[20], _params[21],
            _params[24], _params[25],
            _params[26], _params[27], _params[28],
            _params[31],
            _params[32], _params[33], _params[34], _params[35], _params[36],
            _params[37],
            now, _target_id,
        ))
        if cur.rowcount == 0:
            # 竞态兜底: 仲裁读后、UPDATE 前被执行器认领 (try_claim_execution 置
            # executed=1) ⇒ 不覆盖在途/已成交行; 回滚本事务内的 trace 补写。
            conn.rollback()
            logger.warning(
                f"[save_instruction] 更新竞态拦截: {_symbol} ({_date}) 行#{_target_id} "
                f"在写入前已被执行认领 → 保留原行 (did={_did_new})"
            )
            return _target_id
        conn.commit()
        return _target_id

    def record_ext_instruction_intent(self, inst: Dict[str, Any]) -> int:
        """Record one EXT intent without entering DA admission/arbitration.

        The EXT executor remains the sole owner of its order path.  This dedicated
        writer deliberately bypasses ``save_instruction`` so DA admission,
        blacklist, quality-shadow and geometry hooks cannot change an EXT order.
        A write-locked same-decision lookup makes replay idempotent even without
        adding a unique index or changing the table schema.
        """
        decision_id = str(inst.get("decision_id") or "")
        if not decision_id.startswith("EXT-"):
            raise ValueError("EXT instruction intent requires an EXT- decision_id")
        direction = str(inst.get("direction") or "").upper()
        if direction not in ("BUY", "SELL_SHORT"):
            raise ValueError("EXT instruction intent requires BUY or SELL_SHORT")
        if not inst.get("date") or not inst.get("symbol"):
            raise ValueError("EXT instruction intent requires date and symbol")

        raw = inst.get("raw_instruction")
        if not isinstance(raw, dict):
            raw = {"value": raw} if raw is not None else {}
        raw = {
            "schema": "ext_instruction_intent.v1",
            "source": "extended_hours_entry",
            "record_only": True,
            **raw,
        }
        raw.setdefault("decision_id", decision_id)
        raw.setdefault("original_direction", direction)
        conn = self._conn()
        now = now_utc().isoformat()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id FROM playbook_instructions WHERE decision_id=? "
                "ORDER BY id LIMIT 1", (decision_id,),
            ).fetchone()
            if existing:
                conn.commit()
                return int(existing[0])
            cursor = conn.execute(
                """
                INSERT INTO playbook_instructions (
                    date, symbol, direction, entry_price, stop_loss, take_profit,
                    position_size, risk_amount, raw_instruction_json, decision_id,
                    created_at, updated_at, execution_state, execution_attempt,
                    broker_env, broker_order_status, row_kind, triggered, executed
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'PENDING',0,?,?,'instruction',0,0)
                """,
                (
                    inst.get("date"), inst.get("symbol"), direction,
                    inst.get("entry_price"), inst.get("stop_loss"),
                    inst.get("take_profit"), inst.get("position_size"),
                    inst.get("risk_amount"),
                    json.dumps(raw, ensure_ascii=False, default=str), decision_id,
                    inst.get("created_at") or now, now,
                    str(inst.get("broker_env") or "sim"),
                    str(inst.get("broker_order_status") or "NOT_SUBMITTED"),
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)
        except Exception:
            conn.rollback()
            raise

    def update_ext_instruction_receipt(
        self, decision_id: str, updates: Dict[str, Any] = None, **kwargs
    ) -> bool:
        """Persist EXT broker truth; BOOKED requires a filled receipt and booking.

        ``executed`` is never used as an intent/claim latch on this lane.  It is
        set only by the FILLED_UNBOOKED -> BOOKED transition after the EXT executor
        has persisted its real fill.  Terminal zero-fill outcomes become SKIP;
        booked rows cannot be regressed by a late replay.
        """
        decision_id = str(decision_id or "")
        if not decision_id.startswith("EXT-"):
            raise ValueError("EXT receipt update requires an EXT- decision_id")
        updates = {**(updates or {}), **kwargs}
        state = str(updates.get("execution_state") or "").upper()
        if state not in ("SUBMITTED", "FILLED_UNBOOKED", "BOOKED", "SKIPPED"):
            raise ValueError(f"unsupported EXT execution_state: {state or 'missing'}")

        allowed = {
            "broker_order_id", "broker_env", "broker_order_status",
            "execution_price", "execution_time", "position_size", "skip_reason",
        }
        values = {key: updates[key] for key in allowed if key in updates}
        values["execution_state"] = state
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id, execution_state, broker_order_id, broker_order_status, "
                "execution_price, execution_time, position_size "
                "FROM playbook_instructions WHERE decision_id=? ORDER BY id LIMIT 1",
                (decision_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return False
            current_state = str(row[1] or "PENDING")
            if current_state == "BOOKED":
                conn.commit()
                return True
            merged = {
                "broker_order_id": values.get("broker_order_id", row[2]),
                "broker_order_status": values.get("broker_order_status", row[3]),
                "execution_price": values.get("execution_price", row[4]),
                "execution_time": values.get("execution_time", row[5]),
                "position_size": values.get("position_size", row[6]),
            }
            status = str(merged["broker_order_status"] or "").upper().rsplit(".", 1)[-1]
            filled_status = status in ("FILLED_ALL", "CANCELLED_PART")
            try:
                fill_price = float(merged["execution_price"] or 0)
                filled_qty = float(merged["position_size"] or 0)
            except (TypeError, ValueError, OverflowError):
                fill_price = filled_qty = 0.0

            if state == "SUBMITTED":
                if current_state not in ("PENDING", "SUBMITTED") or not merged["broker_order_id"]:
                    conn.rollback()
                    return False
                values["executed"] = 0
            elif state == "FILLED_UNBOOKED":
                if (current_state not in ("PENDING", "SUBMITTED", "FILLED_UNBOOKED")
                        or not merged["broker_order_id"] or not filled_status
                        or fill_price <= 0 or filled_qty <= 0):
                    conn.rollback()
                    return False
                values["executed"] = 0
            elif state == "BOOKED":
                if (current_state != "FILLED_UNBOOKED" or not merged["broker_order_id"]
                        or not filled_status or fill_price <= 0 or filled_qty <= 0
                        or not merged["execution_time"]):
                    conn.rollback()
                    return False
                values.update({"executed": 1, "outcome": "holding", "skip_reason": ""})
            else:  # SKIPPED: only a provably unfilled intent may take this branch.
                if current_state not in ("PENDING", "SUBMITTED", "SKIPPED"):
                    conn.rollback()
                    return False
                values.update({
                    "executed": 0, "outcome": "skipped", "direction": "SKIP",
                })

            values["updated_at"] = now_utc().isoformat()
            assignments = ", ".join(f"{key}=?" for key in values)
            cursor = conn.execute(
                f"UPDATE playbook_instructions SET {assignments} WHERE id=?",
                (*values.values(), int(row[0])),
            )
            conn.commit()
            return cursor.rowcount == 1
        except Exception:
            conn.rollback()
            raise

    def get_instructions_by_date(self, date: str, include_ext: bool = False) -> List[Dict]:
        """获取某日 DA/Playbook 指令；EXT 留痕仅在显式请求时返回。"""
        conn = self._conn()
        ext_clause = "" if include_ext else f" AND {EXT_INSTRUCTION_EXCLUDE_SQL}"
        rows = conn.execute(
            "SELECT * FROM playbook_instructions WHERE date = ?"
            f"{ext_clause} ORDER BY id",
            (date,)
        ).fetchall()
        return [_row_to_dict(r) for r in rows]

    def count_executed_by_direction(self, date: str, direction: str) -> int:
        """统计某日某方向已执行指令数 (议题二C 2026-08-01: BUY 日执行配额计数).

        [DEB-fullchain #20 2026-08-16] 排除 already_held 幻影行: broker 已有持仓
        (外部/手动/ORB) 的指令被记 executed=1 + execution_price=0 + outcome='already_held'
        (pipeline L3308), 未产生任何新订单却占用配额 → BUY 供给被无声扣减。"""
        conn = self._conn()
        row = conn.execute(
            "SELECT COUNT(*) FROM playbook_instructions "
            "WHERE date = ? AND direction = ? AND executed = 1 "
            f"AND {REAL_EXECUTION_SQL} AND {EXT_INSTRUCTION_EXCLUDE_SQL}",
            (date, direction),
        ).fetchone()
        return int(row[0] or 0) if row else 0

    def mark_generate_completed(self, date: str, source: str = "pipeline") -> None:
        """[#22] 标记当日生成已完成 (幂等门依据; 异常中断不写, 允许重跑).

        source [RFC-196 2026-11-10]: 完成者来源, 审计留痕 —
          'pipeline'  服务侧全量生成收尾写
          'da_supply' DA 供给已完整落库 ⇒ 视作当日完成 (跳过全量生成)
        老库无 source 列时降级为两列写入 (标记语义不变, 只是少一列留痕)。
        """
        conn = self._conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO playbook_generate_state (date, completed_at, source) "
                "VALUES (?, ?, ?)",
                (date, now_utc().isoformat(), source),
            )
        except Exception:
            conn.execute(
                "INSERT OR REPLACE INTO playbook_generate_state (date, completed_at) "
                "VALUES (?, ?)",
                (date, now_utc().isoformat()),
            )
        conn.commit()

    def is_generate_completed(self, date: str) -> bool:
        """[#22] 当日生成是否已完成 (完成标记, 与"是否有行"解耦)."""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT 1 FROM playbook_generate_state WHERE date = ?", (date,)
            ).fetchone()
            return row is not None
        except Exception:
            return False

    def get_risk_state(self, key: str) -> Optional[str]:
        """[TZ-1] 读熔断锁存态 (无行/表未建 → None, 调用方按未熔断处理)."""
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT value FROM playbook_risk_state WHERE key = ?", (key,)
            ).fetchone()
            return row["value"] if row else None
        except Exception:
            return None

    def set_risk_state(self, key: str, value: Optional[str]) -> None:
        """[TZ-1] 写/清熔断锁存态 (value=None → 删行, 即 reset 语义)."""
        conn = self._conn()
        if value is None:
            conn.execute("DELETE FROM playbook_risk_state WHERE key = ?", (key,))
        else:
            conn.execute(
                "INSERT INTO playbook_risk_state (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, value, now_utc().isoformat()),
            )
        conn.commit()

    def get_instruction(self, date: str, symbol: str) -> Optional[Dict]:
        """获取某日某标的指令.

        RFC-066: 多行台账下同一 (date, symbol) 可有多轮 — 本方法返回
        **第一轮** (最小 id, 即盘前计划行), 保持旧单行时代的可观察语义。
        需要全部轮次用 get_instructions_by_date 后按 symbol 过滤。
        """
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM playbook_instructions "
            "WHERE date = ? AND symbol = ? "
            f"AND {EXT_INSTRUCTION_EXCLUDE_SQL} ORDER BY id ASC LIMIT 1",
            (date, symbol)
        ).fetchone()
        return _row_to_dict(row) if row else None

    def update_instruction_tracking(self, instruction_id: int, updates: Dict[str, Any]):
        """更新指令的追踪字段 (Layer 3 盘后填充)"""
        conn = self._conn()
        now = now_utc().isoformat()

        # 2026-09-09 (REVIEW-20260909 F-2): executed=1 落库即消费方眼中的成交,
        #   拦截阶段残留 skip_reason (如 chase_cap_enforced) 会让 dashboard chain /
        #   premarket_trend_verify / plan_vs_actual / short_supply_funnel 等 6+ 消费方
        #   把已成交行误计为"跳过" (实盘 12/495 行矛盾态)。强制清空 (单点不变式,
        #   覆盖主成交簿记与 already_held 回填; try_claim_execution 抢占不经本函数)。
        #   拦截留痕由 exec_gate_audit 遥测承担, 不依赖本列。
        if updates.get("executed") == 1 and "skip_reason" not in updates:
            updates = {**updates, "skip_reason": ""}

        set_clauses = []
        values = []
        for key, value in updates.items():
            # 2026-11-05: risk_reward 入白名单后, None 会真的把列写空 —— re-price 在
            #   TP/SL 缺失时算不出 RR, 语义是"本次算不出"而不是"清除计划值"
            #   (修复前该键被静默丢弃, 列本就保持计划值; 不能因为放宽而新引入写空)。
            if key == "risk_reward" and value is None:
                continue
            if key in _TRACKING_FIELDS:
                set_clauses.append(f"{key} = ?")
                values.append(value)

        if not set_clauses:
            return

        set_clauses.append("updated_at = ?")
        values.append(now)
        values.append(instruction_id)

        conn.execute(
            f"UPDATE playbook_instructions SET {', '.join(set_clauses)} WHERE id = ?",
            values
        )
        conn.commit()

    def mark_instruction_existing_position(self, instruction_id: int,
                                           observed_at: str) -> bool:
        """broker 已有持仓 (外部/手动/ORB) ⇒ 本系统不下单, 写**诚实**终态。

        与 update_instruction_tracking 分开写的原因: 后者只写 _TRACKING_FIELDS
        白名单列, 而 execution_state 不在其中 (它由 broker 镜像状态机的 CAS 方法独占)。
        这里是一次定向单行更新, 不动任何在途/已成交行:

          · executed=1  -> 保留 "已认领/不得重写" 闩 (save_instruction 仲裁按它判,
                            改 0 会让盘中再生成覆盖已落库的生成字段);
          · execution_state='SKIPPED_EXISTING_POSITION'
                          -> 不再冒充 BOOKED (BOOKED = 已成交且已入账);
          · execution_price=0 / outcome='already_held'
                          -> 读数面 is_phantom_execution() 据此剔除;
          · skip_reason='' -> 维持 executed=1 ⇒ skip_reason 必须空的单一不变式
                            (2026-09-09 REVIEW F-2)。

        Returns: True=已写入; False=行不满足条件 (已有单号/在途/已成交), 调用方无需处理。
        """
        conn = self._conn()
        cursor = conn.execute(
            "UPDATE playbook_instructions SET executed = 1, execution_price = 0, "
            "execution_time = ?, outcome = ?, skip_reason = '', "
            "execution_state = ?, updated_at = ? "
            "WHERE id = ? "
            "  AND COALESCE(broker_order_id, '') = '' "
            "  AND COALESCE(execution_state, 'PENDING') IN "
            "      ('PENDING', 'SKIPPED_EXISTING_POSITION')",
            (observed_at, ALREADY_HELD_OUTCOME, EXISTING_POSITION_STATE,
             now_utc().isoformat(), instruction_id),
        )
        conn.commit()
        return cursor.rowcount > 0

    def mark_instruction_guardrail_skip(
        self, instruction_id: int, reason: str
    ) -> bool:
        """Mark a pending instruction as SKIP without touching booked/in-flight rows."""
        conn = self._conn()
        cursor = conn.execute(
            """
            UPDATE playbook_instructions
            SET direction = 'SKIP', skip_reason = ?, updated_at = ?
            WHERE id = ?
              AND COALESCE(executed, 0) = 0
              AND execution_state = 'PENDING'
            """,
            (reason, now_utc().isoformat(), instruction_id),
        )
        conn.commit()
        return cursor.rowcount > 0

    def merge_instruction_metadata(self, instruction_id: int, patch: Dict[str, Any]) -> bool:
        """把 patch 浅合并进 playbook_instructions.metadata_json (读-改-写, 零 schema 迁移)。

        为什么不走 update_instruction_tracking: 那个函数只写 _TRACKING_FIELDS 白名单里的
        **DB 列**, 而 metadata_json 不在白名单 (它是 insert/UPSERT 时整块写入的 blob)。
        后果实测于 DEB-20260910 §18.3: pipeline.py 自 2026-06-29 起每次 re-price 都构造
        reprice_from/reprice_to/reprice_original_sl 并注释为"审计字段…审计可追溯", 但
        _TRACKING_FIELDS (42 项) 不含这三键、73 列里也没有它们 ⇒ 每次都被静默丢弃;
        db.py 白名单侧的 2026-07-11 注释同时写着"非 DB 列, 仍由 whitelist 正确忽略"。
        两侧注释对同一行为给了相反意图, 净效果是**重定价痕迹在库里从来不存在**。
        本方法给"该落库但不值得为它加列"的审计字段一条零迁移出路, 口径与既有
        metadata_json.original_instruction (intraday_reentry.py:719) 一致。

        契约:
          - 只浅合并顶层键: patch 覆盖同名旧键, 其余旧键原样保留 (生产库 377 行已有
            phantom_repair_20260827 / rfc066_backfill_round1 / ab_contamination /
            reentry_of_trade 等注记, 一个都不得丢)。
          - 现有 metadata_json 解析不出 dict ⇒ **不写**, 返回 False。宁可丢新审计,
            不可毁既有注记 (那些注记是别的批次唯一的事故留痕)。
          - 任何异常都不外抛: 审计降级优于阻断下单 (与本文件 admission 门同纪律)。
          - 同名键后写覆盖前写 (latest-wins), 不追加历史; 需要多次重定价全史的
            消费方应读 sltp_verify_shadow / sizing_delta.jsonl 影子, 不读本键。

        Returns: True=已写入; False=未写入 (行不存在 / 既有值解析失败 / 异常)。
        """
        try:
            conn = self._conn()
            row = conn.execute(
                "SELECT metadata_json FROM playbook_instructions WHERE id = ?",
                (instruction_id,),
            ).fetchone()
            if row is None:
                return False
            raw = row[0]
            meta: Dict[str, Any] = {}
            if raw not in (None, ""):
                try:
                    loaded = json.loads(raw)
                except Exception:
                    # exc_info=True: W6 棘轮口径 —— except 块里的告警必须带栈,
                    #   否则值班人只看到"解析失败"却要自己猜是什么内容解析不了。
                    logger.warning(
                        "merge_instruction_metadata: id=%s 既有 metadata_json 解析失败, "
                        "放弃写入以保全既有注记", instruction_id, exc_info=True,
                    )
                    return False
                if not isinstance(loaded, dict):
                    logger.warning(
                        "merge_instruction_metadata: id=%s 既有 metadata_json 非 dict (%s), "
                        "放弃写入以保全既有注记", instruction_id, type(loaded).__name__,
                    )
                    return False
                meta = loaded
            meta.update(patch or {})
            conn.execute(
                "UPDATE playbook_instructions SET metadata_json = ? WHERE id = ?",
                (json.dumps(meta, ensure_ascii=False), instruction_id),
            )
            conn.commit()
            return True
        except Exception as e:
            # 用 warning + exc_info 而不是 debug: W4_debug_swallow 把 except 块内的
            #   logger.debug 计为"吞异常"(审计静默死亡正是本仓反复立案的病灶),
            #   W6_except_stack 要求 except 内告警带栈 ⇒ warning(..., exc_info=True)
            #   是同时满足两个棘轮的唯一形态。
            logger.warning(
                "merge_instruction_metadata 失败 (已隔离, 不阻断下单): id=%s err=%s",
                instruction_id, e, exc_info=True,
            )
            return False

    def try_skip_instruction_by_user(self, instruction_id: int, reason: str) -> str:
        """原子撤销一条尚未认领的指令；与自动认领竞争同一执行状态。

        Returns: ``skipped``（本次撤销成功）、``already_skipped``（幂等重放）
        或 ``blocked``（已认领/已成交/方向本身为 SKIP）。任何异常由调用方处理，
        绝不把数据库失败伪装成用户撤销成功。
        """
        conn = self._conn()
        now = now_utc().isoformat()
        try:
            cur = conn.execute(
                "UPDATE playbook_instructions SET execution_state = ?, outcome = 'skipped', "
                "skip_reason = ?, updated_at = ? "
                "WHERE id = ? AND execution_state = 'PENDING' "
                "AND COALESCE(executed, 0) = 0 AND COALESCE(direction, '') <> 'SKIP'",
                (USER_SKIPPED_STATE, str(reason or "用户主动跳过"), now, instruction_id),
            )
            if cur.rowcount == 1:
                conn.commit()
                return "skipped"
            conn.rollback()
            row = conn.execute(
                "SELECT execution_state FROM playbook_instructions WHERE id = ?",
                (instruction_id,),
            ).fetchone()
            return "already_skipped" if row and row[0] == USER_SKIPPED_STATE else "blocked"
        except Exception:
            conn.rollback()
            raise

    def try_claim_execution(self, instruction_id: int) -> Optional[int]:
        """原子抢占并返回本次 attempt；只有 PENDING 指令可被领取。

        领取时先进入 UNKNOWN，而不是假定 broker 尚未受理。返回 None 表示未领取；
        返回的递增 attempt 必须用于后续所有 CAS 写，阻止旧请求的迟到结果覆盖新轮次。
        """
        conn = self._conn()
        now = now_utc().isoformat()
        # Durable same-symbol in-flight guard, independent of the optional position gate.
        pending_guard = (
            " AND NOT EXISTS (SELECT 1 FROM playbook_instructions other "
            "WHERE other.symbol=playbook_instructions.symbol AND other.id<>playbook_instructions.id "
            "AND other.execution_state IN ('UNKNOWN','SUBMITTED','FILLED_UNBOOKED') "
            "AND COALESCE(other.decision_id, '') NOT LIKE 'EXT-%') "
        )
        try:
            row = conn.execute(
                "UPDATE playbook_instructions SET executed = 1, execution_state = 'UNKNOWN', "
                "execution_attempt = COALESCE(execution_attempt, 0) + 1, "
                "broker_order_id = NULL, broker_env = NULL, broker_order_status = NULL, updated_at = ? "
                "WHERE id = ? AND execution_state = 'PENDING' AND COALESCE(executed, 0) = 0 "
                + pending_guard + "RETURNING execution_attempt",
                (now, instruction_id),
            ).fetchone()
        except sqlite3.OperationalError as exc:
            # Python/SQLite 旧版本兼容：条件 UPDATE 后按同一连接读取 attempt。
            if "RETURNING" not in str(exc).upper():
                raise
            cur = conn.execute(
                "UPDATE playbook_instructions SET executed = 1, execution_state = 'UNKNOWN', "
                "execution_attempt = COALESCE(execution_attempt, 0) + 1, "
                "broker_order_id = NULL, broker_env = NULL, broker_order_status = NULL, updated_at = ? "
                "WHERE id = ? AND execution_state = 'PENDING' AND COALESCE(executed, 0) = 0"
                + pending_guard,
                (now, instruction_id),
            )
            row = (conn.execute(
                "SELECT execution_attempt FROM playbook_instructions WHERE id = ?", (instruction_id,)
            ).fetchone() if cur.rowcount == 1 else None)
        conn.commit()
        return int(row[0]) if row is not None else None

    def observe_execution_order(self, instruction_id: int, attempt: int,
                                order_id: str, env: str, snapshot: Dict,
                                requested_qty=None, cancel_after=None,
                                _cas_retries: int = 2) -> Optional[Dict]:
        """Preserve fill high-water marks by CAS (shares, USD/share); callers lock through trade INSERT."""
        import math

        def number(value):
            try:
                value = float(value)
                return value if math.isfinite(value) else None
            except (TypeError, ValueError):
                return None

        conn = self._conn()
        row = conn.execute(
            "SELECT execution_state, broker_order_id, broker_env, metadata_json, symbol, broker_order_status "
            "FROM playbook_instructions WHERE id=? AND execution_attempt=?",
            (instruction_id, attempt),
        ).fetchone()
        if (not row or row[0] not in ('UNKNOWN', 'SUBMITTED', 'FILLED_UNBOOKED')
                or row[5] == 'FILL_EVIDENCE_PERSIST_FAILED'):
            return None
        if (str(snapshot.get('order_id') or '') != str(order_id)
                or str(snapshot.get('code') or '') != row[4]
                or row[1] not in (None, '', str(order_id)) or row[2] not in (None, '', env)):
            return None
        try:
            meta = json.loads(row[3] or '{}')
            prior = meta.get('entry_fill', {})
            if prior.get('attempt') != attempt:
                prior = {}
        except (TypeError, ValueError, AttributeError):
            return None
        if not isinstance(meta, dict) or not isinstance(prior, dict):
            return None
        status = str(snapshot.get('order_status') or 'UNKNOWN').upper().rsplit('.', 1)[-1]
        qty = number(snapshot.get('qty'))
        dealt = number(snapshot.get('dealt_qty'))
        price = number(snapshot.get('dealt_avg_price'))
        requested = number(prior.get('requested_qty', requested_qty))
        if requested is None:
            requested = qty
        high = max(float(prior.get('observed_qty') or 0), dealt or 0)
        terminal = status in {
            'FILLED_ALL', 'CANCELLED_ALL', 'CANCELLED_PART', 'CANCELLED',
            'FAILED', 'DELETED', 'DISABLED', 'REJECTED', 'EXPIRED', 'TIMEOUT',
            'SUBMIT_FAILED',  # [审计批次2] 券商提交失败终态, 此前遗漏
        }
        legal = (qty is not None and qty > 0 and qty.is_integer()
                 and qty == requested and dealt is not None and dealt >= 0
                 and dealt.is_integer() and dealt <= qty and dealt >= high
                 and (status != 'FILLED_ALL' or dealt == qty)
                 and (status != 'CANCELLED_PART' or dealt > 0))
        confirmed = bool(order_id and terminal and legal and dealt > 0 and price is not None and price > 0)
        evidence = high > 0 or status in ('FILLED_ALL', 'FILLED_PART', 'CANCELLED_PART')
        zero_terminal = bool(order_id and terminal and legal and dealt == 0 and high == 0
                             and row[0] != 'FILLED_UNBOOKED')
        observation = {
            'attempt': attempt, 'order_id': str(order_id), 'requested_qty': requested,
            'observed_qty': high, 'status': status, 'confirmed': confirmed,
            'terminal': terminal, 'zero_terminal': zero_terminal,
            # Never combine a newer quantity with an older snapshot's VWAP.
            'price': price if legal and price is not None and price > 0 else None,
            'dealt_qty': dealt if legal else None,
            'cancel_after': prior.get('cancel_after') if prior.get('cancel_after') is not None else cancel_after,
        }
        meta['entry_fill'] = observation
        state = ('FILLED_UNBOOKED' if evidence or row[0] == 'FILLED_UNBOOKED'
                 else 'SUBMITTED' if order_id else 'UNKNOWN')
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state=?, broker_order_id=?, broker_env=?, "
            "broker_order_status=?, metadata_json=?, updated_at=? "
            "WHERE id=? AND execution_attempt=? AND execution_state=? AND metadata_json IS ? "
            "AND broker_order_id IS ? AND broker_env IS ?",
            (state, str(order_id), env, status, json.dumps(meta), now_utc().isoformat(),
             instruction_id, attempt, row[0], row[3], row[1], row[2]),
        )
        conn.commit()
        if cur.rowcount == 1:
            return observation
        # Re-merge under CAS so concurrent annotations cannot erase newly observed fills.
        if _cas_retries:
            return self.observe_execution_order(
                instruction_id, attempt, order_id, env, snapshot, requested_qty,
                cancel_after, _cas_retries=_cas_retries - 1)
        if evidence:
            self.mark_execution_filled_unbooked(instruction_id, attempt, 'FILL_EVIDENCE_PERSIST_FAILED')
            logger.critical('Entry fill evidence CAS exhausted id=%s attempt=%s; manual reconciliation required',
                            instruction_id, attempt)
        return None

    def mark_execution_submitted(self, instruction_id: int, attempt: int,
                                 broker_order_id: str, broker_env: str,
                                 broker_order_status: str = "SUBMITTED") -> bool:
        """CAS 持久化 broker order id；必须在任何成交查询前调用。"""
        conn = self._conn()
        order_id = str(broker_order_id)
        env = str(broker_env or "")
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state='SUBMITTED', broker_order_id=?, "
            "broker_env=COALESCE(NULLIF(broker_env, ''), NULLIF(?, '')), "
            "broker_order_status=?, updated_at=? "
            "WHERE id=? AND execution_attempt=? AND execution_state IN ('UNKNOWN','SUBMITTED') "
            "AND (broker_order_id IS NULL OR broker_order_id='' OR broker_order_id=?) "
            "AND (?='' OR broker_env IS NULL OR broker_env='' OR broker_env=?)",
            (order_id, env, broker_order_status, now_utc().isoformat(),
             instruction_id, attempt, order_id, env, env),
        )
        conn.commit()
        return cur.rowcount == 1

    def mark_execution_unknown(self, instruction_id: int, attempt: int,
                               broker_order_id: str = "", broker_env: str = "",
                               broker_order_status: str = "UNKNOWN") -> bool:
        """CAS 保持不确定提交锁定；已进入成交态的行不会被降级。"""
        conn = self._conn()
        order_id = str(broker_order_id or "")
        env = str(broker_env or "")
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state='UNKNOWN', "
            "broker_order_id=COALESCE(NULLIF(broker_order_id, ''), NULLIF(?, '')), "
            "broker_env=COALESCE(NULLIF(broker_env, ''), NULLIF(?, '')), "
            "broker_order_status=?, updated_at=? "
            "WHERE id=? AND execution_attempt=? AND execution_state IN ('UNKNOWN','SUBMITTED') "
            "AND (?='' OR broker_order_id IS NULL OR broker_order_id='' OR broker_order_id=?) "
            "AND (?='' OR broker_env IS NULL OR broker_env='' OR broker_env=?)",
            (order_id, env, broker_order_status, now_utc().isoformat(),
             instruction_id, attempt, order_id, order_id, env, env),
        )
        conn.commit()
        return cur.rowcount == 1

    def mark_execution_filled_unbooked(self, instruction_id: int, attempt: int,
                                       broker_order_status: str = "FILLED") -> bool:
        """CAS 标记 broker 已有成交但本地账尚未完成。"""
        conn = self._conn()
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state='FILLED_UNBOOKED', "
            "broker_order_status=?, updated_at=? WHERE id=? AND execution_attempt=? "
            "AND execution_state IN ('UNKNOWN','SUBMITTED','FILLED_UNBOOKED')",
            (broker_order_status, now_utc().isoformat(), instruction_id, attempt),
        )
        conn.commit()
        return cur.rowcount == 1

    def mark_execution_booked(self, instruction_id: int, attempt: int,
                              execution_price: Optional[float] = None,
                              execution_time: Optional[str] = None,
                              outcome: str = "holding") -> bool:
        """CAS 完成簿记；可选地原子写入指令成交跟踪字段。"""
        conn = self._conn()
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state='BOOKED', executed=1, "
            "execution_price=COALESCE(?, execution_price), "
            "execution_time=COALESCE(?, execution_time), outcome=COALESCE(?, outcome), "
            "skip_reason='', updated_at=? WHERE id=? AND execution_attempt=? "
            "AND execution_state='FILLED_UNBOOKED' "
            "AND json_extract(metadata_json, '$.entry_fill.confirmed')=1 "
            "AND json_extract(metadata_json, '$.entry_fill.attempt')=execution_attempt "
            "AND json_extract(metadata_json, '$.entry_fill.order_id')=broker_order_id",
            (execution_price, execution_time, outcome, now_utc().isoformat(), instruction_id, attempt),
        )
        if cur.rowcount == 1 and conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entry_booking_outbox'").fetchone():
            # 指令 BOOKED 与意图消费同生共死；否则已 BOOKED 指令不再进入恢复扫描，
            # 消费失败会留下永久 PENDING。旧最小 schema 无 Outbox 表时维持原行为。
            try:
                conn.execute(
                    "UPDATE entry_booking_outbox SET state='BOOKED', version=version+1, updated_at=? "
                    "WHERE instruction_id=? AND attempt=? AND state='PENDING'",
                    (now_utc().isoformat(), int(instruction_id), int(attempt)))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        else:
            conn.commit()
        return cur.rowcount == 1

    def persist_booking_intent(self, instruction_id: int, attempt: int, intent_json: str,
                               futu_order_id: str, target_env: str, symbol: str) -> None:
        """A1 (RFC-211): 原子持久化入场记账意图 (PENDING)。幂等: 同 (instruction_id,attempt) 不覆盖。"""
        conn = self._conn()
        now = now_utc().isoformat()
        intent_id = f"{instruction_id}:{attempt}"
        conn.execute(
            "INSERT OR IGNORE INTO entry_booking_outbox "
            "(intent_id, instruction_id, attempt, target_env, symbol, futu_order_id, "
            "intent_json, state, version, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,'PENDING',0,?,?)",
            (intent_id, int(instruction_id), int(attempt), str(target_env), str(symbol),
             str(futu_order_id), intent_json, now, now),
        )
        conn.commit()

    def consume_booking_intent(self, instruction_id: int, attempt: int) -> None:
        """A1 (RFC-211): 投递完成后消费意图 (PENDING→BOOKED)。"""
        conn = self._conn()
        conn.execute(
            "UPDATE entry_booking_outbox SET state='BOOKED', version=version+1, updated_at=? "
            "WHERE instruction_id=? AND attempt=? AND state='PENDING'",
            (now_utc().isoformat(), int(instruction_id), int(attempt)),
        )
        conn.commit()

    def get_pending_booking_intent(self, instruction_id: int,
                                   futu_order_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """取 PENDING 意图；恢复调用必须传订单号，禁止跨订单/attempt 重放。"""
        conn = self._conn()
        sql = ("SELECT intent_json, attempt, futu_order_id, target_env, symbol "
               "FROM entry_booking_outbox WHERE instruction_id=? AND state='PENDING'")
        params = [int(instruction_id)]
        if futu_order_id is not None:
            sql += " AND futu_order_id=?"
            params.append(str(futu_order_id))
        sql += " ORDER BY attempt DESC LIMIT 1"
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def unlock_execution_if_zero_fill_terminal(self, instruction_id: int, attempt: int,
                                               broker_order_status: str,
                                               dealt_qty: Optional[float] = None) -> bool:
        """仅 broker 明确零成交终态时 CAS 解锁为 PENDING。"""
        terminal = {
            "DEFINITIVE_REJECT", "FAILED", "CANCELLED", "CANCELLED_ALL",
            "DELETED", "DISABLED", "REJECTED", "EXPIRED", "TIMEOUT",
            "SUBMIT_FAILED",  # [审计批次2] 券商提交失败终态, 此前遗漏
        }
        raw_status = str(broker_order_status or "").upper().strip()
        status = raw_status.rsplit(".", 1)[-1]
        try:
            zero = dealt_qty is not None and float(dealt_qty) == 0.0
        except (TypeError, ValueError):
            zero = False
        if "PART" in status or status not in terminal or not zero:
            return False
        conn = self._conn()
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state='PENDING', executed=0, "
            "broker_order_status=?, updated_at=? WHERE id=? AND execution_attempt=? "
            "AND execution_state IN ('UNKNOWN','SUBMITTED')",
            (status, now_utc().isoformat(), instruction_id, attempt),
        )
        conn.commit()
        return cur.rowcount == 1

    def unlock_execution_if_provably_not_sent(self, instruction_id: int, attempt: int) -> bool:
        """[审计批次2] 「可证明尚未发出」的最后防线 CAS (仅 SIM 恢复路径调用)。

        调用方须先以本地 durable marker 证明 (sim_entry_budget.provably_not_sent):
        begin_sim_submission 在 SDK 前 fsync, 无 marker/引用其它指令 ⇒ 未到达 SDK。
        本 CAS 再独立核验: state='UNKNOWN' + attempt 精确匹配 + 空单号。
        任一不满足 (已 SUBMITTED/有单号/attempt 漂移/已释放) ⇒ 拒绝, 幂等。
        释放为 PENDING/executed=0, broker_order_status='PROVABLY_NOT_SENT' 留痕。
        绝不以券商空查询/超时为依据; 绝不触碰 LIVE。
        """
        conn = self._conn()
        cur = conn.execute(
            "UPDATE playbook_instructions SET execution_state='PENDING', executed=0, "
            "broker_order_status='PROVABLY_NOT_SENT', updated_at=? "
            "WHERE id=? AND execution_attempt=? AND execution_state='UNKNOWN' "
            "AND COALESCE(broker_order_id,'')=''",
            (now_utc().isoformat(), instruction_id, attempt),
        )
        conn.commit()
        return cur.rowcount == 1

    def get_instructions_with_outcome(self, days_back: int = 90,
                                      same_day_only: bool = False) -> List[Dict]:
        """获取有结果的指令 (用于因子分析)

        same_day_only=True: 只取「同日平仓」行 (exit_time 与 execution_time 同一日历日)。
          [RFC-232] 因子台账原把跨日持有行与日内行混池统计, 而跨日行 = 「收盘时仍水下」
          才获豁免的隔夜臂 (W_WEEK / 再入场首夜, 见 app/playbook/overnight_decision.py),
          按浮亏选样 ⇒ 豁免臂的亏损被记到触发因子头上 (实测 900 行窗: 日内 412 笔
          +$3,098/PF 1.82, 跨日 73 笔 −$5,863/PF 0.19)。
        时间戳缺失的行无法判跨日 → 保留 (不静默丢行; 生产 2026-07-01 起已结算行时间戳齐全,
        缺失只会是测试/历史行)。
        """
        conn = self._conn()
        sql = """
            SELECT * FROM playbook_instructions
            WHERE outcome IS NOT NULL
              AND outcome != 'holding'
              AND direction != 'SKIP'
              AND COALESCE(decision_id, '') NOT LIKE 'EXT-%'
        """
        if same_day_only:
            sql += """
              AND (execution_time IS NULL OR exit_time IS NULL
                   OR substr(execution_time, 1, 10) = substr(exit_time, 1, 10))
            """
        sql += " ORDER BY date DESC LIMIT ?"
        rows = conn.execute(sql, (days_back * 10,)).fetchall()
        return [_row_to_dict(r) for r in rows]

    def get_recent_instructions(self, limit: int = 50, include_skip: bool = False,
                                include_ext: bool = False) -> List[Dict]:
        """获取最近的指令

        2026-08-21: 口径过滤 — 表中自 6/14 起混入反事实审计基线占位行
        (direction='SKIP', skip_reason='非当前通道候选', model_used='deterministic',
        无 entry_price, 永不结算), 8/17 后约 50 条/日, 会吃掉 LIMIT 窗口并污染
        指令数/IC 统计. 默认过滤; 需要统计 SKIP 数的消费方传 include_skip=True.
        反事实脚本走 raw SQL 不受影响.
        """
        conn = self._conn()
        clauses = [] if include_skip else ["direction != 'SKIP'"]
        if not include_ext:
            clauses.append(EXT_INSTRUCTION_EXCLUDE_SQL)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM playbook_instructions{where} ORDER BY date DESC, id LIMIT ?",
            (limit,)
        ).fetchall()
        return [_row_to_dict(r) for r in rows]

    # ========== playbook_factor_stats ==========

    def upsert_factor_stat(self, stat: Dict[str, Any]):
        """写入/更新因子统计"""
        conn = self._conn()
        now = now_utc().isoformat()

        conn.execute("""
            INSERT INTO playbook_factor_stats (
                factor_key, analysis_level, co_factors_json,
                total_trades, wins, losses, win_rate,
                avg_pnl, avg_pnl_pct, total_pnl, profit_factor,
                max_win, max_loss,
                bayesian_win_rate, bayesian_lower, bayesian_upper,
                effective_sample_size,
                verdict, last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(factor_key, analysis_level) DO UPDATE SET
                total_trades=excluded.total_trades,
                wins=excluded.wins,
                losses=excluded.losses,
                win_rate=excluded.win_rate,
                avg_pnl=excluded.avg_pnl,
                avg_pnl_pct=excluded.avg_pnl_pct,
                total_pnl=excluded.total_pnl,
                profit_factor=excluded.profit_factor,
                max_win=excluded.max_win,
                max_loss=excluded.max_loss,
                bayesian_win_rate=excluded.bayesian_win_rate,
                bayesian_lower=excluded.bayesian_lower,
                bayesian_upper=excluded.bayesian_upper,
                effective_sample_size=excluded.effective_sample_size,
                verdict=excluded.verdict,
                last_updated=excluded.last_updated
        """, (
            stat.get("factor_key"),
            stat.get("analysis_level"),
            _to_json(stat.get("co_factors")),
            stat.get("total_trades", 0),
            stat.get("wins", 0),
            stat.get("losses", 0),
            stat.get("win_rate", 0),
            stat.get("avg_pnl", 0),
            stat.get("avg_pnl_pct", 0),
            stat.get("total_pnl", 0),
            stat.get("profit_factor", 0),
            stat.get("max_win", 0),
            stat.get("max_loss", 0),
            stat.get("bayesian_win_rate"),
            stat.get("bayesian_lower"),
            stat.get("bayesian_upper"),
            stat.get("effective_sample_size"),
            stat.get("verdict", "observing"),
            now,
        ))
        conn.commit()

    def get_factor_stats(self, level: str = None, verdict: str = None) -> List[Dict]:
        """获取因子统计"""
        conn = self._conn()
        query = "SELECT * FROM playbook_factor_stats WHERE 1=1"
        params = []

        if level:
            query += " AND analysis_level = ?"
            params.append(level)
        if verdict:
            query += " AND verdict = ?"
            params.append(verdict)

        query += " ORDER BY total_trades DESC"
        rows = conn.execute(query, params).fetchall()
        return [_row_to_dict(r) for r in rows]

    # ========== playbook_patterns ==========

    def upsert_pattern(self, pattern: Dict[str, Any]):
        """写入/更新 pattern"""
        conn = self._conn()
        now = now_utc().isoformat()

        conn.execute("""
            INSERT INTO playbook_patterns (
                pattern_key, conditions_json,
                total_trades, wins, losses, win_rate,
                avg_pnl, avg_pnl_pct, max_win, max_loss, profit_factor,
                bayesian_win_rate, bayesian_lower, bayesian_upper,
                status, first_seen, last_seen, last_updated, weekly_notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(pattern_key) DO UPDATE SET
                total_trades=excluded.total_trades,
                wins=excluded.wins,
                losses=excluded.losses,
                win_rate=excluded.win_rate,
                avg_pnl=excluded.avg_pnl,
                avg_pnl_pct=excluded.avg_pnl_pct,
                max_win=excluded.max_win,
                max_loss=excluded.max_loss,
                profit_factor=excluded.profit_factor,
                bayesian_win_rate=excluded.bayesian_win_rate,
                bayesian_lower=excluded.bayesian_lower,
                bayesian_upper=excluded.bayesian_upper,
                status=excluded.status,
                last_seen=excluded.last_seen,
                last_updated=excluded.last_updated,
                weekly_notes=excluded.weekly_notes
        """, (
            pattern.get("pattern_key"),
            _to_json(pattern.get("conditions")),
            pattern.get("total_trades", 0),
            pattern.get("wins", 0),
            pattern.get("losses", 0),
            pattern.get("win_rate", 0),
            pattern.get("avg_pnl", 0),
            pattern.get("avg_pnl_pct", 0),
            pattern.get("max_win", 0),
            pattern.get("max_loss", 0),
            pattern.get("profit_factor", 0),
            pattern.get("bayesian_win_rate"),
            pattern.get("bayesian_lower"),
            pattern.get("bayesian_upper"),
            pattern.get("status", "observing"),
            pattern.get("first_seen", now),
            pattern.get("last_seen", now),
            now,
            pattern.get("weekly_notes"),
        ))
        conn.commit()

    def get_patterns(self, status: str = None) -> List[Dict]:
        """获取 patterns"""
        conn = self._conn()
        if status:
            rows = conn.execute(
                "SELECT * FROM playbook_patterns WHERE status = ? ORDER BY total_trades DESC",
                (status,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM playbook_patterns ORDER BY total_trades DESC"
            ).fetchall()
        return [_row_to_dict(r) for r in rows]

    # ========== playbook_user_feedback ==========

    def save_user_feedback(self, feedback: Dict[str, Any]) -> int:
        """保存用户反馈"""
        conn = self._conn()
        now = now_utc().isoformat()

        cursor = conn.execute("""
            INSERT INTO playbook_user_feedback (
                instruction_id, action, skip_reason,
                modified_field, original_value, modified_value,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            feedback.get("instruction_id"),
            feedback.get("action"),
            feedback.get("skip_reason"),
            feedback.get("modified_field"),
            feedback.get("original_value"),
            feedback.get("modified_value"),
            now,
        ))
        conn.commit()
        return cursor.lastrowid

    def get_user_feedback(self, instruction_id: int) -> List[Dict]:
        """获取某指令的用户反馈"""
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM playbook_user_feedback WHERE instruction_id = ?",
            (instruction_id,)
        ).fetchall()
        return [_row_to_dict(r) for r in rows]

    def get_recent_feedback(self, days: int = 7) -> List[Dict]:
        """获取最近 N 天的所有用户反馈 (Phase 1: 反馈学习)"""
        conn = self._conn()
        from datetime import datetime, timedelta
        cutoff = (now_utc() - timedelta(days=days)).isoformat()
        rows = conn.execute(
            "SELECT * FROM playbook_user_feedback WHERE created_at >= ? ORDER BY created_at DESC",
            (cutoff,)
        ).fetchall()
        return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def get_instruction_by_id(self, instruction_id: int) -> Optional[Dict]:
        """通过 ID 获取单条指令"""
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM playbook_instructions WHERE id = ?",
            (instruction_id,)
        ).fetchone()
        return _row_to_dict(row)

    def void_instruction(
        self,
        instruction_id: int,
        reason: str,
        operator: str = "system",
    ) -> bool:
        """将指令标记为 void (phantom / manual reconcile 等), 并写入审计日志.

        Returns:
            True 若成功, False 若指令不存在或已是终态.
        """
        from app.playbook.audit import log_reconciliation

        before = self.get_instruction_by_id(instruction_id)
        if before is None:
            logger.warning(f"[PlaybookDB] void_instruction({instruction_id}) 不存在")
            return False

        current_outcome = before.get("outcome")
        if current_outcome in ("win", "loss"):
            logger.warning(
                f"[PlaybookDB] void_instruction({instruction_id}) 已是终态 {current_outcome}, 跳过"
            )
            return False

        conn = self._conn()
        now = now_utc().isoformat()
        conn.execute(
            "UPDATE playbook_instructions SET outcome=?, updated_at=? WHERE id=?",
            ("void", now, instruction_id),
        )
        conn.commit()

        after = self.get_instruction_by_id(instruction_id)
        log_reconciliation(
            action="void_instruction",
            reason=reason,
            operator=operator,
            before=before,
            after=after,
            metadata={"instruction_id": instruction_id},
        )
        logger.info(f"[PlaybookDB] void_instruction({instruction_id}) 已标记: {reason}")
        return True

    # ========== playbook_signal_context ==========

    def save_signal_context(self, ctx: Dict[str, Any]) -> None:
        """UPSERT 信号上下文 (信息层数据)."""
        conn = self._conn()
        now = now_utc().isoformat()
        conn.execute("""
            INSERT INTO playbook_signal_context (
                date, symbol,
                news_headlines_json, news_sentiment,
                insider_signal, insider_cluster_score, insider_net_shares, insider_cluster_buyers_json,
                earnings_next_date, earnings_days_until, earnings_beat_rate,
                pe, market_cap, industry, revenue_growth_yoy, roe, debt_to_equity, high_52w, low_52w,
                theme_momentum, theme_wind, theme_narratives_json,
                llm_reasoning_json, raw_data_json,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date, symbol) DO UPDATE SET
                news_headlines_json=excluded.news_headlines_json,
                news_sentiment=excluded.news_sentiment,
                insider_signal=excluded.insider_signal,
                insider_cluster_score=excluded.insider_cluster_score,
                insider_net_shares=excluded.insider_net_shares,
                insider_cluster_buyers_json=excluded.insider_cluster_buyers_json,
                earnings_next_date=excluded.earnings_next_date,
                earnings_days_until=excluded.earnings_days_until,
                earnings_beat_rate=excluded.earnings_beat_rate,
                pe=excluded.pe, market_cap=excluded.market_cap, industry=excluded.industry,
                revenue_growth_yoy=excluded.revenue_growth_yoy, roe=excluded.roe,
                debt_to_equity=excluded.debt_to_equity, high_52w=excluded.high_52w, low_52w=excluded.low_52w,
                theme_momentum=excluded.theme_momentum, theme_wind=excluded.theme_wind,
                theme_narratives_json=excluded.theme_narratives_json,
                llm_reasoning_json=excluded.llm_reasoning_json,
                raw_data_json=excluded.raw_data_json
        """, (
            ctx.get("date"), ctx.get("symbol"),
            _to_json(ctx.get("news_headlines")), ctx.get("news_sentiment"),
            ctx.get("insider_signal"), ctx.get("insider_cluster_score"),
            ctx.get("insider_net_shares"), _to_json(ctx.get("insider_cluster_buyers")),
            ctx.get("earnings_next_date"), ctx.get("earnings_days_until"),
            ctx.get("earnings_beat_rate"),
            ctx.get("pe"), ctx.get("market_cap"), ctx.get("industry"),
            ctx.get("revenue_growth_yoy"), ctx.get("roe"), ctx.get("debt_to_equity"),
            ctx.get("high_52w"), ctx.get("low_52w"),
            ctx.get("theme_momentum"), ctx.get("theme_wind"),
            _to_json(ctx.get("theme_narratives")),
            _to_json(ctx.get("llm_reasoning")),
            _to_json(ctx.get("raw_data")),
            now,
        ))
        conn.commit()

    def get_signal_context(self, date: str, symbol: str) -> Optional[Dict]:
        """获取某日某标的的信号上下文."""
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM playbook_signal_context WHERE date = ? AND symbol = ?",
            (date, symbol),
        ).fetchone()
        return _row_to_dict(row) if row else None

    def get_signal_contexts_by_date(self, date: str) -> List[Dict]:
        """获取某日所有信号上下文."""
        conn = self._conn()
        rows = conn.execute(
            "SELECT * FROM playbook_signal_context WHERE date = ? ORDER BY symbol",
            (date,),
        ).fetchall()
        return [d for r in rows if (d := _row_to_dict(r)) is not None]

    # ========== playbook_regime_log ==========

    def save_regime_log(self, regime_data: Dict[str, Any]):
        """保存市场环境日志 (每日一条, UPSERT by date)"""
        conn = self._conn()
        now = now_utc().isoformat()

        conn.execute("""
            INSERT INTO playbook_regime_log (
                date, regime, vix, spy_price, spy_ma20, spy_ma50,
                score, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                regime=excluded.regime,
                vix=excluded.vix,
                spy_price=excluded.spy_price,
                spy_ma20=excluded.spy_ma20,
                spy_ma50=excluded.spy_ma50,
                score=excluded.score,
                notes=excluded.notes
        """, (
            regime_data.get("date"),
            regime_data.get("regime"),
            regime_data.get("vix"),
            regime_data.get("spy_price"),
            regime_data.get("spy_ma20"),
            regime_data.get("spy_ma50"),
            regime_data.get("score"),
            regime_data.get("notes"),
            now,
        ))
        conn.commit()

    def get_regime_log(self, days: int = 30, include_markers: bool = False) -> List[Dict]:
        """获取近期 regime 日志

        include_markers=False (默认): 过滤掉非市场环境的幂等标记行 (周报任务借本表
            存幂等标记, regime='weekly_report' 且 date=未来周五, 会排到真实环境行之上),
            供 push/service 读"最新真实环境"。
        include_markers=True: 返回全部行 (供周报幂等自查等需要看到标记的场景)。
        """
        conn = self._conn()
        if include_markers:
            rows = conn.execute(
                "SELECT * FROM playbook_regime_log ORDER BY date DESC LIMIT ?",
                (days,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM playbook_regime_log WHERE regime NOT LIKE '%weekly%' "
                "ORDER BY date DESC LIMIT ?",
                (days,)
            ).fetchall()
        return [_row_to_dict(r) for r in rows]

    def mark_weekly_report(self, week_end: str) -> None:
        """[RFC-187] 写周报幂等标记 —— **不再占用 playbook_regime_log 的 date**。

        原写法把 regime='weekly_report' 的占位行 UPSERT 进环境表同一主键,
        与当日环境行互斥 (谁后写谁赢), 实测吃掉 16/18 个周五的环境行。
        """
        conn = self._conn()
        conn.execute(
            "INSERT INTO playbook_weekly_markers (week_end, created_at) VALUES (?, ?) "
            "ON CONFLICT(week_end) DO UPDATE SET created_at=excluded.created_at",
            (str(week_end)[:10], now_utc().isoformat()),
        )
        conn.commit()

    def has_weekly_report_marker(self, week_end: str) -> bool:
        """周报幂等标记精确查询 (RFC-187: 独立表, 与环境行互不干扰)."""
        conn = self._conn()
        row = conn.execute(
            "SELECT 1 FROM playbook_weekly_markers WHERE week_end = ? LIMIT 1",
            (str(week_end)[:10],),
        ).fetchone()
        return row is not None

    # ========== 汇总统计 ==========

    def get_summary_stats(self, days: int = 30) -> Dict[str, Any]:
        """获取汇总统计"""
        conn = self._conn()

        # 总指令数
        total = conn.execute(
            "SELECT COUNT(*) FROM playbook_instructions WHERE direction != 'SKIP' "
            f"AND {EXT_INSTRUCTION_EXCLUDE_SQL}"
        ).fetchone()[0]

        # 执行了的
        # 2026-11-03: 补 already_held 排除 — 与 count_executed_by_direction (DEB-fullchain
        #   #20) / factor_analyzer (RFC-112) 既有约定对齐; 幻影行 (executed=1, price=0,
        #   无真实下单, 如 11-02 的 LMT/MRK 再提名行) 此前虚增执行数。
        executed = conn.execute(
            "SELECT COUNT(*) FROM playbook_instructions WHERE executed = 1 "
            f"AND {REAL_EXECUTION_SQL} AND {EXT_INSTRUCTION_EXCLUDE_SQL}"
        ).fetchone()[0]

        # 胜率
        wins = conn.execute(
            "SELECT COUNT(*) FROM playbook_instructions WHERE outcome = 'win' "
            f"AND {EXT_INSTRUCTION_EXCLUDE_SQL}"
        ).fetchone()[0]
        losses = conn.execute(
            "SELECT COUNT(*) FROM playbook_instructions WHERE outcome = 'loss' "
            f"AND {EXT_INSTRUCTION_EXCLUDE_SQL}"
        ).fetchone()[0]

        # 总盈亏 (2026-08-07 修复: 排除 outcome='void' — 19 笔 void 中 10 笔 pnl 非零
        #   (6/30-7/15 ghost 交易 BABA+63.5/COIN+77.2/AMZN-58.0), 合计 +$11.23 持续
        #   污染 total_pnl; void 本就不计入 win_rate 分母, 口径应一致)
        # 2026-11-03: 同法排除 already_held (幻影行, 理由见上方 executed 计数注释)。
        total_pnl = conn.execute(
            "SELECT COALESCE(SUM(pnl), 0) FROM playbook_instructions "
            "WHERE executed = 1 AND COALESCE(outcome, '') NOT IN ('void', 'already_held') "
            f"AND {EXT_INSTRUCTION_EXCLUDE_SQL}"
        ).fetchone()[0]

        decided = wins + losses
        win_rate = (wins / decided * 100) if decided > 0 else 0

        # 2026-08-07 grilling Q1: conf 分布统计 — DA 侧 confidence 恒 35 (8月 54 条
        #   零方差, 实测) = 无信息列, 任何 conf 判据/分层在 DA 侧失效; 此统计让
        #   恒值可观测, 下游切片/IC 分析时对零方差来源排除或单独标注。
        try:
            _conf_rows = conn.execute(
                "SELECT CASE WHEN decision_id LIKE 'DA-%' THEN 'DA' "
                "WHEN decision_id LIKE 'universe_expansion:%' THEN 'UE' "
                "WHEN decision_id LIKE 'intraday_reentry-%' THEN 'REENTRY' "
                "ELSE 'OTHER' END AS src, "
                "COUNT(*) AS n, ROUND(AVG(confidence), 1) AS avg_conf, "
                "MIN(confidence) AS mn, MAX(confidence) AS mx "
                "FROM playbook_instructions "
                "WHERE date >= date('now', '-30 day') "
                # [DEB-20261027 B] 排除供给占位行: 它们 confidence 恒 0 (占位行
                #   没有真实指令), 全落 'OTHER' 桶 ⇒ avg_conf 被压到 0, 该分布失去意义。
                f"AND {ROW_KIND_EXCLUDE_PLACEHOLDER_SQL} "
                f"AND {EXT_INSTRUCTION_EXCLUDE_SQL} "
                "GROUP BY src"
            ).fetchall()
            conf_stats = [
                {"src": r[0], "n": r[1], "avg_conf": r[2], "min": r[3], "max": r[4]}
                for r in _conf_rows
            ]
        except Exception:
            conf_stats = []

        return {
            "total_instructions": total,
            "executed": executed,
            "wins": wins,
            "losses": losses,
            "win_rate": round(win_rate, 1),
            "total_pnl": round(total_pnl, 2),
            "conf_stats": conf_stats,
        }

    # ========== Horizon 统计 ==========

    def save_horizon_stat(self, stat: Dict[str, Any]):
        """写入/更新 horizon 统计"""
        conn = self._conn()
        now = now_utc().isoformat()

        conn.execute("""
            INSERT INTO playbook_horizon_stats (
                feature_key, horizon,
                total_trades, wins, losses, win_rate,
                avg_return, avg_pnl, profit_factor,
                bayesian_win_rate, bayesian_lower, bayesian_upper,
                last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(feature_key, horizon) DO UPDATE SET
                total_trades=excluded.total_trades,
                wins=excluded.wins,
                losses=excluded.losses,
                win_rate=excluded.win_rate,
                avg_return=excluded.avg_return,
                avg_pnl=excluded.avg_pnl,
                profit_factor=excluded.profit_factor,
                bayesian_win_rate=excluded.bayesian_win_rate,
                bayesian_lower=excluded.bayesian_lower,
                bayesian_upper=excluded.bayesian_upper,
                last_updated=excluded.last_updated
        """, (
            stat.get("feature_key"),
            stat.get("horizon"),
            stat.get("total_trades", 0),
            stat.get("wins", 0),
            stat.get("losses", 0),
            stat.get("win_rate", 0),
            stat.get("avg_return", 0),
            stat.get("avg_pnl", 0),
            stat.get("profit_factor", 0),
            stat.get("bayesian_win_rate"),
            stat.get("bayesian_lower"),
            stat.get("bayesian_upper"),
            now,
        ))
        conn.commit()

    def get_horizon_stats(self, feature_key: str = None, horizon: str = None) -> List[Dict]:
        """获取 horizon 统计"""
        conn = self._conn()
        query = "SELECT * FROM playbook_horizon_stats WHERE 1=1"
        params = []

        if feature_key:
            query += " AND feature_key = ?"
            params.append(feature_key)
        if horizon:
            query += " AND horizon = ?"
            params.append(horizon)

        query += " ORDER BY total_trades DESC"
        rows = conn.execute(query, params).fetchall()
        return [_row_to_dict(r) for r in rows]


# ========== 辅助函数 ==========

_TRACKING_FIELDS = {
    "triggered", "executed", "execution_price", "execution_time",
    "exit_price", "exit_time", "exit_reason", "holding_period_hours",
    "pnl", "pnl_pct",
    "max_favorable_excursion", "max_adverse_excursion", "mfe_analysis",
    "outcome", "shadow_pnl", "lesson",
    "decision_id",
    # Phase 1: IC 追踪
    "fwd_return_intraday", "fwd_return_t1", "fwd_return_t3", "fwd_return_t5",
    "fwd_return_t1_adj", "fwd_return_t3_adj", "fwd_return_t5_adj",
    # Horizon 决策追踪
    "horizon", "horizon_confidence", "horizon_reasoning",
    # 2026-06-29: re-price 审计 — 记录触发时重新定价后的 entry/stop
    "entry_price", "stop_loss",
    # 2026-07-11: re-price 审计补全 — position_size/take_profit 此前被 whitelist 挡下,
    #   导致 bridge(DA) 路径触发时兜底算出的仓位/止盈从不落库 (审计断裂: 成交单已正确
    #   带 size 走 execute_instruction 的 custom_params, 但 playbook_instructions 审计列恒 0)。
    #   加入后 re-price 的 position_size/take_profit 与实际下单一致, 审计可追溯。
    #   (reprice_from/to/original_sl 非 DB 列, 仍由 whitelist 正确忽略。)
    "position_size", "take_profit",
    # 2026-07-13: risk_amount 派生落库 — re-price 时补算 |entry-SL|×position_size,
    #   此前 DA/bridge 路径恒 NULL (盘前推送 {risk:.0f} 曾崩). 让审计/推送/周报可见每笔风险敞口。
    "risk_amount",
    # 2026-11-05: risk_reward 落库 — 此前 **静默丢弃** (与 reprice_from/to 同型事故):
    #   auto_execute 的 re-price 已把重算后的 effective RR 放进 _reprice_params 并传本函数,
    #   但白名单不含该列 ⇒ 列值永远停在 LLM 计划口径 (实测 COIN 列 4.44 / 实际几何 1.50),
    #   所有直接读列的分析/看板继续偏乐观。
    #   口径 (与 app/playbook/price_ledger.py 对齐):
    #     · 列 risk_reward      = **effective** (re-price 后 entry/SL/TP 的几何比值);
    #     · 计划值               = metadata_json.reprice_audit.planned_risk_reward (v2 起);
    #     · 旧行 (本次修复前写入) 列值仍是计划口径 — 由 price_ledger 按有无 v2 审计区分。
    "risk_reward",
    # 2026-07-17: 盘前定桶落库 — DA/UE 直写指令绕过 vol_bucket 分桶, 盘前用日线 ATR 定桶后
    #   落主表, 使桶分类可解释、可事后查询 (此前桶名仅落 shadow jsonl)。
    "vol_bucket", "atr_pct",
    # 2026-07-19 (DEB-round3 #2): thesis 失效作废 — 漂移>5% 写 skip_reason=
    #   'thesis_drift_invalidate' 永久作废指令, 需经白名单才能落库.
    "skip_reason",
    # 2026-07-19 (DEB-round3 #11): ic_tracker open 代理回填标记 (见迁移注释).
    "fwd_proxy",
    # 2026-07-24 (DEB-20260723 方向4): regime 落库补全 — DA/UE 直写指令三字段恒 NULL,
    #   盘前由 run_playbook_normalize_vol_buckets 统一补写 (只填 NULL 行, 幂等).
    "market_regime", "vix_at_generation", "spy_trend_at_generation",
    # 2026-08-01: open 基准前瞻收益 (见迁移注释 — 双价格基准口径).
    "fwd_return_intraday_open", "fwd_return_t1_open", "fwd_return_t3_open",
}


def _to_json(value) -> Optional[str]:
    """安全地将值转为 JSON 字符串"""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _preserve_same_decision_trace(conn, inst: Dict[str, Any], target_id: int, decision_id: str) -> None:
    if not decision_id:
        return
    row = conn.execute(
        "SELECT decision_id, raw_instruction_json, model_used "
        "FROM playbook_instructions WHERE id=?",
        (target_id,),
    ).fetchone()
    if row is None or row[0] != decision_id:
        return

    def decode_raw(value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                return None
        return value

    existing_raw = decode_raw(row[1])
    incoming_raw = inst.get("raw_instruction")
    if isinstance(existing_raw, dict):
        inst["raw_instruction"] = (
            {**existing_raw, **incoming_raw}
            if isinstance(incoming_raw, dict) else existing_raw
        )
    if decision_id.startswith("DA-") and not str(inst.get("model_used") or ""):
        inst["model_used"] = row[2]


def _row_to_dict(row) -> Optional[Dict]:
    """将 sqlite3.Row 转为 dict, 自动解析 JSON 字段"""
    if row is None:
        return None
    d = dict(row)
    # 自动解析 JSON 字段
    for key in ("conditions_json", "risks_json", "data_quality_json",
                "matched_patterns_json", "raw_instruction_json",
                "co_factors_json"):
        if key in d and d[key]:
            try:
                d[key] = json.loads(d[key])
            except (json.JSONDecodeError, TypeError):
                pass
    return d


def route_playbook_db(target_env: str) -> PlaybookDB:
    """Route instructions to the explicit SIM/LIVE playbook lane.

    SIM uses the pinned research lane; LIVE uses the isolated live lane. Neither
    depends on the legacy global TRADE_ENV switch.
    """
    normalized = str(target_env or "").strip().lower()
    if normalized in {"real", "live"}:
        return PlaybookDB(db_name="ftseek_us_live")
    if normalized in {"sim", "simulate"}:
        return PlaybookDB(db_name="ftseek_research")
    raise ValueError(f"unknown playbook target_env: {target_env!r}")


# ========== Schema SQL ==========

_CREATE_SIGNAL_CONTEXT_SQL = """
CREATE TABLE IF NOT EXISTS playbook_signal_context (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    -- 新闻
    news_headlines_json TEXT,       -- top5 标题列表
    news_sentiment REAL,            -- -1.0 ~ 1.0
    -- 内部人交易
    insider_signal TEXT,            -- strong_buy/buy/neutral/sell
    insider_cluster_score REAL,     -- 0-1
    insider_net_shares INTEGER,     -- 30日净买入
    insider_cluster_buyers_json TEXT,  -- 集群买入人列表
    -- 财报
    earnings_next_date TEXT,
    earnings_days_until INTEGER,
    earnings_beat_rate REAL,
    -- 基本面
    pe REAL,
    market_cap REAL,
    industry TEXT,
    revenue_growth_yoy REAL,
    roe REAL,
    debt_to_equity REAL,
    high_52w REAL,
    low_52w REAL,
    -- Deepulse 主题雷达 (per-symbol)
    theme_momentum REAL,            -- -1.0 ~ 1.0
    theme_wind REAL,                -- -1.0 ~ 1.0
    theme_narratives_json TEXT,     -- 关键叙事列表
    -- LLM 投票 reasoning (从 decisions.db 关联, 可能没命中)
    llm_reasoning_json TEXT,        -- [{model_id, direction, strength, confidence, reasoning}]
    -- 原始数据完整快照
    raw_data_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(date, symbol)
);
CREATE INDEX IF NOT EXISTS idx_signal_context_date ON playbook_signal_context(date);
"""

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS playbook_instructions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    skip_reason TEXT,

    -- 执行参数
    entry_price REAL,
    stop_loss REAL,
    take_profit REAL,
    position_size INTEGER,
    risk_amount REAL,
    risk_reward REAL,
    confidence INTEGER,

    -- 选股条件
    conditions_json TEXT,
    thesis TEXT,
    sector TEXT,
    risks_json TEXT,

    -- 市场环境
    market_regime TEXT,
    vix_at_generation REAL,
    spy_trend_at_generation TEXT,

    -- 数据质量
    data_quality_json TEXT,
    ok_dimensions INTEGER,

    -- Pattern 匹配
    matched_patterns_json TEXT,
    pattern_verdict TEXT,

    -- 追踪
    triggered INTEGER DEFAULT 0,
    executed INTEGER DEFAULT 0,
    execution_price REAL,
    execution_time TEXT,
    exit_price REAL,
    exit_time TEXT,
    exit_reason TEXT,
    holding_period_hours REAL,
    pnl REAL DEFAULT 0,
    pnl_pct REAL DEFAULT 0,

    -- MFE/MAE
    max_favorable_excursion REAL,
    max_adverse_excursion REAL,
    mfe_analysis TEXT,

    -- Horizon 决策 (2026-06-26)
    horizon TEXT DEFAULT 'short',
    horizon_confidence REAL,
    horizon_reasoning TEXT,

    -- 波动率分桶 (2026-07-17: 盘前用日线 ATR 定桶落库, 桶分类可解释可查)
    vol_bucket TEXT,
    atr_pct REAL,

    outcome TEXT,
    shadow_pnl REAL,

    -- IC 追踪 (Phase 1: 2026-06-19)
    fwd_return_intraday REAL,
    fwd_return_t1 REAL,
    fwd_return_t3 REAL,
    fwd_return_t5 REAL,

    -- 复盘
    lesson TEXT,

    -- LLM 原始输出
    raw_instruction_json TEXT,

    -- IC 归因 (关联 VotingCoordinator decision_id)
    decision_id TEXT DEFAULT '',

    created_at TEXT NOT NULL,
    updated_at TEXT,

    -- B1-lite: broker 接单与本地簿记分阶段持久化
    execution_state TEXT NOT NULL DEFAULT 'PENDING',
    execution_attempt INTEGER NOT NULL DEFAULT 0,
    broker_order_id TEXT,
    broker_env TEXT,
    broker_order_status TEXT,

    -- [DEB-20261027 B] 行类型: 'instruction'(真指令, 默认) | 'supply_placeholder'(供给占位行)
    row_kind TEXT NOT NULL DEFAULT 'instruction'

    -- RFC-066 (2026-08-25): 移除 UNIQUE(date, symbol)。
    --   旧约束强制每标的每日单行: 盘中再入场重武装的 UPSERT 整行覆盖并复位
    --   executed/outcome/pnl → 第一轮已结算台账被抹除 (8/7-8/24 25 行实锤,
    --   下游 executed=1/outcome IN(win,loss) 统计全部漏计)。多轮共存后同一
    --   (date, symbol) 每轮一行 (各自独立 decision_id), 覆盖仲裁下沉到
    --   save_instruction Python 层, "已执行/已终态行永不覆盖"为硬规则。
    --   存量表迁移见 ensure_tables → _migrate_drop_date_symbol_unique。
);

CREATE TABLE IF NOT EXISTS entry_booking_outbox (
    intent_id TEXT PRIMARY KEY,
    instruction_id INTEGER NOT NULL,
    attempt INTEGER NOT NULL,
    target_env TEXT NOT NULL,
    symbol TEXT NOT NULL,
    futu_order_id TEXT NOT NULL,
    intent_json TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'PENDING',
    version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(instruction_id, attempt)
);

CREATE TABLE IF NOT EXISTS playbook_factor_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    factor_key TEXT NOT NULL,
    analysis_level TEXT NOT NULL,
    co_factors_json TEXT,

    total_trades INTEGER DEFAULT 0,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    win_rate REAL DEFAULT 0,
    avg_pnl REAL DEFAULT 0,
    avg_pnl_pct REAL DEFAULT 0,
    total_pnl REAL DEFAULT 0,
    profit_factor REAL DEFAULT 0,
    max_win REAL DEFAULT 0,
    max_loss REAL DEFAULT 0,

    bayesian_win_rate REAL,
    bayesian_lower REAL,
    bayesian_upper REAL,
    effective_sample_size REAL,

    verdict TEXT DEFAULT 'observing',
    last_updated TEXT,

    UNIQUE(factor_key, analysis_level)
);

CREATE TABLE IF NOT EXISTS playbook_horizon_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feature_key TEXT NOT NULL,
    horizon TEXT NOT NULL,
    total_trades INTEGER DEFAULT 0,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    win_rate REAL DEFAULT 0,
    avg_return REAL DEFAULT 0,
    avg_pnl REAL DEFAULT 0,
    profit_factor REAL DEFAULT 0,
    bayesian_win_rate REAL,
    bayesian_lower REAL,
    bayesian_upper REAL,
    last_updated TEXT,
    UNIQUE(feature_key, horizon)
);

CREATE INDEX IF NOT EXISTS idx_playbook_horizon_stats_feature
    ON playbook_horizon_stats(feature_key);
CREATE INDEX IF NOT EXISTS idx_playbook_horizon_stats_horizon
    ON playbook_horizon_stats(horizon);

CREATE TABLE IF NOT EXISTS playbook_patterns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern_key TEXT NOT NULL UNIQUE,
    conditions_json TEXT NOT NULL,

    total_trades INTEGER DEFAULT 0,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    win_rate REAL DEFAULT 0,
    avg_pnl REAL DEFAULT 0,
    avg_pnl_pct REAL DEFAULT 0,
    max_win REAL DEFAULT 0,
    max_loss REAL DEFAULT 0,
    profit_factor REAL DEFAULT 0,

    bayesian_win_rate REAL,
    bayesian_lower REAL,
    bayesian_upper REAL,

    status TEXT DEFAULT 'observing',
    first_seen TEXT,
    last_seen TEXT,
    last_updated TEXT,
    weekly_notes TEXT
);

CREATE TABLE IF NOT EXISTS playbook_user_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    instruction_id INTEGER NOT NULL REFERENCES playbook_instructions(id),
    action TEXT NOT NULL,
    skip_reason TEXT,
    modified_field TEXT,
    original_value TEXT,
    modified_value TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playbook_regime_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL UNIQUE,
    regime TEXT NOT NULL,
    vix REAL,
    spy_price REAL,
    spy_ma20 REAL,
    spy_ma50 REAL,
    score INTEGER,
    notes TEXT,
    created_at TEXT NOT NULL
);

-- [RFC-187 2026-11-06] 周报幂等标记**独立成表**: 原先写进 playbook_regime_log 且 date=周报周五,
--   与当日环境行撞 UNIQUE(date) ⇒ UPSERT 谁后写谁赢, 实测窗口内 18 个周五只有 2 天有环境行
--   (缺失 36 天里 16 天是周五, 其中 11 天与标记同日) ⇒ 兜底读 regime 的消费方拿到陈旧值。
CREATE TABLE IF NOT EXISTS playbook_weekly_markers (
    week_end TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);

-- [DEB-fullchain #22 2026-08-16] 生成完成标记: 幂等门从"任意行存在"改为"生成完成",
-- UE 盘前写入不再锁死 pipeline 生成 (中断的半成品也可重跑)。
-- [RFC-196 2026-11-10] source 列: 完成者来源留痕 ('pipeline' / 'da_supply')。
CREATE TABLE IF NOT EXISTS playbook_generate_state (
    date TEXT PRIMARY KEY,
    completed_at TEXT NOT NULL,
    source TEXT
);

-- [TZ-1 2026-08-30 DEB-timezone-duplication-audit] 熔断器锁存持久化:
-- RiskCircuitBreaker._stop_until 原为纯内存实例字段, 唯一调用方 (pipeline 周报) 每轮
-- 新建实例 → "连亏5停开仓1日"的窗口从未跨调用生效 (实测 2026-08-30)。
-- 本表存熔断锁存态; value=None 语义用 DELETE 行表达 (reset)。
CREATE TABLE IF NOT EXISTS playbook_risk_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_playbook_instructions_date
    ON playbook_instructions(date);

CREATE INDEX IF NOT EXISTS idx_playbook_instructions_outcome
    ON playbook_instructions(outcome);

CREATE INDEX IF NOT EXISTS idx_playbook_factor_stats_level
    ON playbook_factor_stats(analysis_level);

CREATE INDEX IF NOT EXISTS idx_playbook_patterns_status
    ON playbook_patterns(status);
"""
