"""生产库写入密封夹具 (2026-12-11, 既存测试污染归因修复, DEB-20261211 §10).

病灶: 部分测试经生产解析缝直写 ftseek_us.db (capital_state/earnings_calendar)
与 trail_state.db (trail_state/trail_state_snapshot) — 污染实盘资金安全状态与
移动止损状态 (conftest 库级豁免只计数不拦截)。

手法: sqlite backup API 一致性副本 + 重定向全部已知写入解析缝到副本:
读见真实数据 (语义不变), 写落副本 (生产零污染)。定点用于已归因肇事测试;
写入点改造完成后应从 conftest _KNOWN_PRODUCTION_WRITE_DBS 豁免清单移除。

缝清单 (异构解析风格全覆盖):
  db_utils.get_main_db / get_trade_records_db (call-time import)
  paths.get_trade_records_db_for_arm (capital_safety init)
  trail_state_store._DB_PATH (硬编码常量)
  earnings_guard.DEFAULT_DB_PATH (import-time 绑定)
"""
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _backup(src_path: Path, dst_path: Path) -> None:
    if not src_path.exists():
        sqlite3.connect(str(dst_path)).close()
        return
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


@pytest.fixture(scope="module")
def prod_db_seal(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("prod_db_seal")
    main = tmp / "ftseek_us.db"
    live = tmp / "ftseek_us_live.db"
    trail = tmp / "trail_state.db"
    _backup(ROOT / "data" / "ftseek_us.db", main)
    _backup(ROOT / "data" / "ftseek_us_live.db", live)
    _backup(ROOT / "data" / "trail_state.db", trail)

    import app.core.db_utils as du
    import app.core.paths as paths
    import app.risk.trail_state_store as tss
    import app.risk.earnings_guard as eg
    import app.risk.pdt_guard as pg
    import app.risk.capital_safety as cs

    mp = pytest.MonkeyPatch()
    mp.setattr(du, "get_main_db", lambda: main)
    mp.setattr(du, "get_trade_records_db", lambda: main)
    mp.setattr(paths, "get_trade_records_db", lambda: main)
    # for_arm 的 sim 分支必须**动态委托** paths.get_trade_records_db (历史契约:
    # 测试/调用方覆盖该缝即生效, 整体替换会打断委托链 — ACB 回归实证)。
    mp.setattr(paths, "get_trade_records_db_for_arm",
               lambda env: live if str(env or "").lower() in {"real", "live"}
               else paths.get_trade_records_db())
    mp.setattr(tss, "_DB_PATH", str(trail))
    # __init__ 默认参数在 import 期绑定 _DB_PATH, 且单例可能已持生产路径实例:
    # 必须改 __defaults__ 并重置单例 (undo 时还原原实例)。
    mp.setattr(tss.TrailStateStore.__init__, "__defaults__", (str(trail),))
    mp.setattr(tss, "_store_instance", None)
    mp.setattr(eg, "DEFAULT_DB_PATH", main)
    # 单例双向密封 (kimi 审查修复): 预热生产单例会绕封, 密封期新建单例 undo 后
    # 会泄漏 tmp 指向 —— setup 全部重置为 None (测试期在副本上重建), undo 还原原值。
    mp.setattr(eg, "_singleton", None)
    mp.setattr(pg, "_guard", None)
    mp.setattr(cs, "_capital_instance", None)
    mp.setattr(cs, "_capital_real_instance", None)
    yield tmp
    mp.undo()