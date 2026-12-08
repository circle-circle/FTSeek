"""批次4b · RFC-209 DA 降频结算器「真实入场顺序排名 + 未结齐日期单列待结」验收。

审计 #17: 旧 _load WHERE exit_price>0 在 SQL 层丢未平早单 ⇒ B/C 冒充 A/B;
未结齐日期被算作第 30 日并报毕业候选。修复后: 含未平早单排名, 未结齐日单列 pending,
30 日门只数已结齐日; 冻结预注册 (COHORT_START/CAPS/MIN_DAYS) 与 12-28 死线不动。
"""
import importlib.util
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "settle_da_frequency_cap_pivot", ROOT / "scripts" / "settle_da_frequency_cap_pivot.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def _row(day, hhmm, net, sym="US.X", open_=False):
    return {
        "symbol": sym, "trade_date": day, "entry_time": f"{day} {hhmm}:00",
        "entry_price": 100.0, "quantity": 10,
        "pnl_net": None if open_ else net,
        "realized_pnl": None if open_ else net + 4.0,
        "fees_est": None if open_ else 4.0,
        "mfe_pct": 0.5, "owner_strategy": "playbook_sim", "entry_session": "regular",
        "market_regime": "cautious", "exit_reason": None if open_ else "TIME_EXIT",
        "entry_reason": "playbook_futu_simulate",
    }


def test_preregistration_frozen():
    assert mod.COHORT_START == "2026-11-16"
    assert mod.CAPS == (2, 3)
    assert mod.MIN_DAYS == 30


def test_unsettled_early_trade_makes_day_pending_not_graduation():
    # repro17: 30 天 × (A 09:35 未平 + B/C 盈 + D 亏)。真实前2=A/B; 旧版取 B/C 且 days=30 毕业。
    rows = []
    for i in range(30):
        day = f"2026-12-{i + 1:02d}"
        rows += [_row(day, "09:35", None, "US.AAA", open_=True),
                 _row(day, "09:40", 30.0, "US.BBB"),
                 _row(day, "09:50", 20.0, "US.CCC"),
                 _row(day, "10:00", -(40.0 + i), "US.DDD")]
    report = mod.settle(rows)
    assert report["uncapped"]["days"] == 0          # 无已结齐日
    assert report["n_pending_days"] == 30
    assert report["verdict"] == "TOO_EARLY"          # 不再 GRADUATION_CANDIDATE
    first = report["pending_days"]["2026-12-01"]
    assert first["n_open"] == 1 and "US.AAA" in first["open_symbols"]
    assert all(c["pass"] is False for c in report["caps"])


def test_complete_day_cap2_picks_true_earliest_two():
    # A 已结 ⇒ 该日完整; cap2 按真实入场顺序取 A/B (即便传入乱序)。
    day = "2026-12-01"
    rows = [_row(day, "09:50", 20.0, "US.CCC"),
            _row(day, "09:35", 10.0, "US.AAA"),
            _row(day, "10:00", -5.0, "US.DDD"),
            _row(day, "09:40", 30.0, "US.BBB")]
    report = mod.settle(rows)
    assert report["uncapped"]["days"] == 1
    assert report["n_pending_days"] == 0
    # cap2 kept = 前2笔 A/B; 其净 = 10+30=40 (而非 B/C=30+20=50)
    assert report["caps"][0]["kept_trades"] == 2
    assert report["caps"][0]["cap_day_mean_usd"] == pytest.approx(40.0)


def test_late_open_trade_beyond_cap_still_pending():
    # 第4笔未平 (超出 cap2/3) ⇒ uncapped 当日不完整 ⇒ 该日仍待结。
    day = "2026-12-01"
    rows = [_row(day, "09:35", 10.0, "US.AAA"),
            _row(day, "09:40", 30.0, "US.BBB"),
            _row(day, "09:50", 20.0, "US.CCC"),
            _row(day, "10:00", None, "US.DDD", open_=True)]
    report = mod.settle(rows)
    assert report["uncapped"]["days"] == 0
    assert report["n_pending_days"] == 1
    assert "US.DDD" in report["pending_days"][day]["open_symbols"]


def test_mixed_days_count_only_complete_toward_30():
    rows = []
    for i in range(35):
        day = (date(2026, 11, 16) + timedelta(days=i)).isoformat()
        rows += [_row(day, "09:35", 10.0, "US.AAA"),
                 _row(day, "09:40", -5.0, "US.BBB"),
                 _row(day, "09:50", -5.0, "US.CCC")]
        if i < 10:  # 前 10 天各加一笔未平早单 ⇒ 待结
            rows.append(_row(day, "09:30", None, "US.OPEN", open_=True))
    report = mod.settle(rows)
    assert report["n_pending_days"] == 10
    assert report["uncapped"]["days"] == 25          # 35−10
    assert report["verdict"] == "TOO_EARLY"          # 25<30


def _mkdb(path):
    c = sqlite3.connect(str(path))
    c.execute("""CREATE TABLE trade_records (
        symbol TEXT, trade_date TEXT, entry_time TEXT, entry_price REAL, quantity REAL,
        pnl_net REAL, realized_pnl REAL, fees_est REAL, mfe_pct REAL, owner_strategy TEXT,
        entry_session TEXT, market_regime TEXT, exit_reason TEXT, entry_reason TEXT,
        source_type TEXT, metadata_json TEXT, exit_price REAL)""")
    day = "2026-12-01"
    # 已平 B (09:40) + 未平 A (09:35, exit_price NULL)
    c.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("US.BBB", day, f"{day} 09:40:00", 100.0, 10, 30.0, 34.0, 4.0, 0.5,
               "playbook_sim", "regular", "cautious", "TIME_EXIT", "playbook_futu_simulate",
               "PLAYBOOK_SIM", "{}", 100.3))
    c.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("US.AAA", day, f"{day} 09:35:00", 100.0, 10, None, None, None, 0.5,
               "playbook_sim", "regular", "cautious", None, "playbook_futu_simulate",
               "PLAYBOOK_SIM", "{}", None))
    c.commit()
    c.close()


def test_load_default_excludes_open_include_open_keeps_order(tmp_path):
    db = tmp_path / "t.db"
    _mkdb(db)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    default = mod._A._load(conn, "2026-11-16", "playbook_sim")
    opened = mod._A._load(conn, "2026-11-16", "playbook_sim", include_open=True)
    conn.close()
    assert [r["symbol"] for r in default] == ["US.BBB"]          # 默认仍丢未平 (旧契约)
    assert [r["symbol"] for r in opened] == ["US.AAA", "US.BBB"]  # 含未平, 按入场顺序 A 在前
