"""A10 时代谓词 (SSOT `app.core.db_utils.era_clean_where`) 的解析回归 (2026-11-30 复核批)。

病灶: `scripts/okr_2026_11_scoring.py::resolve_era_where` 原实现是
`except Exception: return ""` —— 把两种完全不同的情况压成同一个空谓词:
  ① 正常 fail-open: 载体表缺 `trade_date/data_quality/source_type` 列 (旧库/fixture);
  ② 事故: 解释器 `sys.path` 里没有仓根 ⇒ `from app.core.db_utils import ...` 失败。
②在真实调用形态下会发生: `venv/bin/python scripts/okr_2026_11_settlement_runner.py`
的 sys.path[0] 是 `scripts/`, 仓根不在其中。实测该形态下结算 runner 只在 KR5 留一行
「A10 谓词 era_clean_where() 返回空 ⇒ 未确认现役时代口径」, 谓词静默变空; 补
`PYTHONPATH=.` 后同一行消失。修法 = 失败时显式把仓根补进 sys.path 再试一次 + 仍失败
时把异常类型/正文打到 stderr, 不再静默。

回滚: 删本文件即可 (纯只读契约, 零生产代码依赖)。
"""
import importlib.util
import os
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "okr_2026_11_scoring", PROJECT_ROOT / "scripts" / "okr_2026_11_scoring.py")
scoring = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scoring)

_FULL_SCHEMA = """
CREATE TABLE trade_records (
    id INTEGER PRIMARY KEY, trade_date TEXT, data_quality TEXT, source_type TEXT
)
"""
_BARE_SCHEMA = "CREATE TABLE trade_records (id INTEGER PRIMARY KEY, realized_pnl REAL)"


def _mk(tmp_path, schema):
    p = tmp_path / "t.db"
    conn = sqlite3.connect(str(p))
    conn.execute(schema)
    conn.commit()
    conn.close()
    return p


def test_predicate_resolves_when_repo_root_missing_from_syspath(tmp_path, monkeypatch):
    """直接 `venv/bin/python scripts/x.py` 形态 (仓根不在 sys.path) 也必须解析到 SSOT。"""
    root = os.path.realpath(str(scoring.ROOT))
    db = _mk(tmp_path, _FULL_SCHEMA)
    saved_path = sys.path[:]
    saved_mods = {k: v for k, v in list(sys.modules.items())
                  if k == "app" or k.startswith("app.")}
    try:
        sys.path[:] = [p for p in sys.path if os.path.realpath(p) != root]
        for k in saved_mods:
            sys.modules.pop(k, None)
        where = scoring.resolve_era_where(db)
    finally:
        sys.path[:] = saved_path
        sys.modules.update(saved_mods)

    assert where.strip(), "不得因 sys.path 缺仓根而静默返回空谓词 (A10 口径静默失效)"
    assert "2026-07-01" in where
    assert "POSITION_SYNC" in where


def test_failopen_only_for_missing_columns(tmp_path):
    """表缺列仍按设计 fail-open 返回空串 (不把两种成因混为一谈的另一半)。"""
    db = _mk(tmp_path, _BARE_SCHEMA)
    assert scoring.resolve_era_where(db) == ""