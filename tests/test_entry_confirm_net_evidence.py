# -*- coding: utf-8 -*-
"""entry-confirm 净额并行证据 (DEB-20261216 §6.4, 2026-12-16).

病灶: load_sim_pnl 用 COALESCE(pnl_net, realized_pnl) 把「缺费只有毛额」的
external_close 行当成已知净额, 真实库已有 6 条 (合计毛 +98.82)。本批**不改**
formal verdict/95% 门, 只新增 net_evidence 并行披露: pnl_net 直读 / 可由
毛额-费用重算 / 两者皆缺 (net_unknown, 不补 0)。
"""
import json
import sqlite3

import pytest

from scripts import settle_entry_confirm_forward as st


def _db(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE trade_records ("
        "symbol TEXT, trade_date TEXT, entry_time TEXT, exit_time TEXT, "
        "exit_reason TEXT, fees_est REAL, quantity REAL, entry_price REAL, "
        "pnl_net REAL, realized_pnl REAL, exit_price REAL, source_type TEXT, "
        "decision_id TEXT, metadata_json TEXT)"
    )
    rows = [
        # ① pnl_net 直读
        ("US.AAA", "2026-12-10", "2026-12-10T10:00", "2026-12-10T10:30",
         "SL_BREAKEVEN", 4.2, 10, 100.0, 12.5, 16.7, 101.2, "PLAYBOOK_SIM",
         "d-1", "{}"),
        # ② pnl_net 缺但 fees 可用 → realized_pnl - fees_est
        ("US.BBB", "2026-12-11", "2026-12-11T10:00", "2026-12-11T10:30",
         "SL_TRAIL_LOCK", 4.1, 10, 100.0, None, 20.0, 101.0, "PLAYBOOK_SIM",
         "d-2", "{}"),
        # ③ pnl_net/fees 皆缺 (外部平仓仅毛额) → unknown, 不补 0
        ("US.CCC", "2026-12-12", "2026-12-12T10:00", "2026-12-12T10:30",
         "external_close", None, 10, 100.0, None, 9.13, 101.0, "PLAYBOOK_SIM",
         "d-3", "{}"),
    ]
    con.executemany(
        "INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    monkeypatch.setattr(st, "DB", str(db))
    return db


def test_load_sim_pnl_exposes_raw_net_columns(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    rows = st.load_sim_pnl("2026-11-05")
    assert len(rows) == 3
    by_sym = {r["symbol"]: r for r in rows}
    assert by_sym["US.AAA"]["net"] == 12.5
    assert by_sym["US.CCC"]["pnl_net"] is None and by_sym["US.CCC"]["fees_est"] is None
    assert by_sym["US.BBB"]["pnl_net"] is None and by_sym["US.BBB"]["fees_est"] == 4.1


def test_net_evidence_partitions_three_sources(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    ev = st.net_evidence(st.load_sim_pnl("2026-11-05"))
    assert ev["n_total"] == 3
    assert ev["n_net_from_pnl_net"] == 1
    assert ev["n_net_recomputed_from_gross_minus_fees"] == 1
    assert ev["n_net_unknown_gross_only"] == 1
    # 现行 COALESCE 口径: 12.5 + 20.0 + 9.13
    assert ev["net_used_by_verdict_sum"] == pytest.approx(41.63)
    # 已知净额并行口径: 12.5 + (20.0-4.1)
    assert ev["net_known_parallel_sum"] == pytest.approx(28.4)
    assert ev["net_unknown_gross_sum"] == pytest.approx(9.13)


def test_net_evidence_zero_and_dict_rows():
    assert st.net_evidence([])["n_total"] == 0
    ev = st.net_evidence([{"net": 0.0, "pnl_net": 0.0, "fees_est": 0.0,
                           "realized_pnl": 0.0}])
    assert ev["n_net_from_pnl_net"] == 1, "真实 0 净额必须保留为已知净额"
    assert ev["net_used_by_verdict_sum"] == 0.0


def test_contract_keeps_formal_verdict_untouched():
    src = (__import__("pathlib").Path(st.__file__).read_text(encoding="utf-8"))
    assert '"net_evidence": {"cohort_since": verdict_since, **net_ev}' in src
    # 正式裁决块仍用 COALESCE 口径 (本批不改门柱)
    assert "COALESCE(pnl_net, realized_pnl) AS net" in src
