# -*- coding: utf-8 -*-
"""DEB-20261129 §35 — 官方结算守卫 runner 契约测试。

钉死：G1 时间硬底/安全带/批准槽、G2 周一证据（软门 ack）、G2b 次日污染（硬门）、
G3 冻结命名/拒绝覆盖/preview 不占 official 槽、G4 漂移指纹、rc 语义、三件凭据、
KR4 curated 分桶算术、全程 mode=ro、check-only 零写入。

隔离纪律（tests/conftest.py）：所有 DB/产物写入均落 tmp_path（参数化 --db/--out
＋monkeypatch REPORTS_DIR/CHECKPOINT_DIR），不登记新生产缝、不触生产 data/。
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "okr_settlement_runner_under_test", ROOT / "scripts" / "okr_2026_11_settlement_runner.py")
runner = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = runner
_spec.loader.exec_module(runner)


def et(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=runner.ET)


IN_BAND = et(2026, 11, 30, 20, 15)   # ＝12-01 09:15 CST，用户批准槽内
SUNDAY = et(2026, 11, 29, 12, 0)


# ── G1 时间门（纯函数） ─────────────────────────────────────────────────────


def test_time_floor_before_rth_close():
    assert runner.time_gates(et(2026, 11, 30, 15, 59))["time_floor_ok"] is False
    assert runner.time_gates(et(2026, 11, 30, 16, 0))["time_floor_ok"] is True


def test_band_boundaries():
    assert runner.time_gates(et(2026, 11, 30, 20, 4))["band_ok"] is False
    assert runner.time_gates(et(2026, 11, 30, 20, 5))["band_ok"] is True
    assert runner.time_gates(et(2026, 12, 1, 7, 59))["band_ok"] is True
    assert runner.time_gates(et(2026, 12, 1, 8, 0))["band_ok"] is False


def test_approved_slot_cst_boundaries():
    # 09:10–09:30 CST ＝ 20:10–20:30 ET（EST=UTC-5, CST=UTC+8）
    assert runner.time_gates(et(2026, 11, 30, 20, 10))["in_approved_slot_cst"] is True
    assert runner.time_gates(et(2026, 11, 30, 20, 29))["in_approved_slot_cst"] is True
    assert runner.time_gates(et(2026, 11, 30, 20, 30))["in_approved_slot_cst"] is False
    assert runner.time_gates(et(2026, 11, 30, 20, 5))["in_approved_slot_cst"] is False


def _pre(settled=2, entries=3, next_day=0, checkpoint=False):
    return {"settled_on_date_n": settled, "entries_on_date_n": entries,
            "next_day_entries_n": next_day, "checkpoint_dir_exists": checkpoint}


# ── 标签判定（纯函数） ──────────────────────────────────────────────────────


def test_official_when_all_gates_pass():
    label, gates, caveats = runner.decide_label(IN_BAND, _pre(), False, False)
    assert label == runner.LABEL_OFFICIAL
    assert gates["time_floor_ok"] and gates["band_ok"]
    assert gates["monday_evidence_ok"] and gates["no_next_day_contamination"]
    assert caveats == []


def test_no_monday_evidence_preview_without_ack():
    label, _, caveats = runner.decide_label(IN_BAND, _pre(0, 0, 0, False), False, False)
    assert label == runner.LABEL_PREVIEW
    assert any("G2" in c for c in caveats)


def test_no_monday_evidence_official_with_ack_and_caveat():
    label, _, caveats = runner.decide_label(IN_BAND, _pre(0, 0, 0, False), False, True)
    assert label == runner.LABEL_OFFICIAL
    assert any("ack-no-monday-activity" in c for c in caveats)


def test_checkpoint_dir_alone_is_evidence():
    label, _, _ = runner.decide_label(IN_BAND, _pre(0, 0, 0, True), False, False)
    assert label == runner.LABEL_OFFICIAL


def test_out_of_band_preview_without_ack_official_with_ack():
    now = et(2026, 11, 30, 17, 0)  # RTH 已收盘但 EXT 闸未结束
    label, _, _ = runner.decide_label(now, _pre(), False, False)
    assert label == runner.LABEL_PREVIEW
    label, _, caveats = runner.decide_label(now, _pre(), True, False)
    assert label == runner.LABEL_OFFICIAL
    assert any("ack-window-caveat" in c for c in caveats)


def test_time_floor_hard_even_with_acks():
    label, _, caveats = runner.decide_label(et(2026, 11, 30, 10, 0), _pre(), True, True)
    assert label == runner.LABEL_PREVIEW
    assert any("陷阱A" in c for c in caveats)


def test_next_day_contamination_hard_even_with_acks():
    label, _, caveats = runner.decide_label(IN_BAND, _pre(next_day=1), True, True)
    assert label == runner.LABEL_PREVIEW
    assert any("G2b" in c for c in caveats)


def test_in_band_out_of_slot_records_caveat_not_downgrade():
    now = et(2026, 11, 30, 21, 0)  # ＝12-01 10:00 CST，带内槽外
    label, _, caveats = runner.decide_label(now, _pre(), False, False)
    assert label == runner.LABEL_OFFICIAL
    assert any("批准槽" in c for c in caveats)


# ── G4 指纹（纯函数） ───────────────────────────────────────────────────────


def test_fingerprint_equal_and_drift():
    getter = lambda r: r.get("pnl_net")
    rows = [{"pnl_net": -6.0}, {"pnl_net": 9.0}, {"pnl_net": -2.5}]
    fp = runner.rows_fingerprint(rows, getter)
    assert fp == (3, 0.5)
    assert runner.rows_fingerprint(rows + [{"pnl_net": 1.0}], getter) != fp
    assert runner.rows_fingerprint([{"pnl_net": -6.0}, {"pnl_net": 9.0},
                                    {"pnl_net": -2.0}], getter) != fp


def test_fingerprint_none_net_fail_close():
    getter = lambda r: r.get("pnl_net")
    assert runner.rows_fingerprint([{"pnl_net": 1.0}, {}], getter) is None


# ── G3 命名（纯函数） ───────────────────────────────────────────────────────


def test_official_default_and_version_naming():
    p1 = runner.resolve_out_path(runner.LABEL_OFFICIAL, 1, None, IN_BAND)
    assert p1.name == "okr_2026_11_settlement_1130_official.json"
    p2 = runner.resolve_out_path(runner.LABEL_OFFICIAL, 2, None, IN_BAND)
    assert p2.name == "okr_2026_11_settlement_1130_official_v2.json"


def test_preview_default_never_occupies_official_stem():
    p = runner.resolve_out_path(runner.LABEL_PREVIEW, 1, None, IN_BAND)
    assert p.name.startswith("okr_2026_11_settlement_1130_preview_")
    assert not p.name.startswith(runner.OFFICIAL_STEM)


def test_preview_explicit_out_official_name_refused():
    with pytest.raises(runner.FreezeError):
        runner.resolve_out_path(runner.LABEL_PREVIEW, 1,
                                str(runner.REPORTS_DIR / "okr_2026_11_settlement_1130_official.json"),
                                IN_BAND)


def test_preview_explicit_other_name_allowed():
    p = runner.resolve_out_path(runner.LABEL_PREVIEW, 1, "/tmp/x/preview.json", IN_BAND)
    assert p == Path("/tmp/x/preview.json")


# ── KR4 curated 分桶（纯函数） ──────────────────────────────────────────────


def _shadow(sid, status="OBSERVING", nar=""):
    return SimpleNamespace(id=sid, status=SimpleNamespace(value=status),
                           no_adjudication_reason=nar)


def test_kr4_classify_buckets():
    assert runner.kr4_classify("x", "OBSERVING", "PERMANENT_MEASURE:foo") == "PERM"
    assert runner.kr4_classify("broker_capacity_shadow", "OBSERVING", "") == "DORMANT"
    assert runner.kr4_classify("x", "OBSERVING", "AWAITING_USER:foo") == "OTHER_HOLD"
    assert runner.kr4_classify("x", "OBSERVING", "") == "EXPERIMENT"


def test_kr4_curated_arithmetic():
    reg = [
        _shadow("da_frequency_cap_pivot_shadow"),
        _shadow("fee_gate_shadow", "KILLED"),
        _shadow("execution_tca_spread_shadow", "OBSERVING", "PERMANENT_MEASURE:x"),
        _shadow("risk_size_tier_forward"),
        _shadow("budget_p3_sizing"),
        *[_shadow(s) for s in runner.OVER5],
        *[_shadow(s) for s in sorted(runner.DORMANT_IDS)],
        _shadow("hold_item", "OBSERVING", "AWAITING_USER:x"),
        _shadow("dead_item", "KILLED"),
    ]
    block = runner.kr4_curated_block(reg)
    assert block["total"] == len(reg)
    assert block["live_buckets"] == {"EXPERIMENT": 8, "PERM": 1, "DORMANT": 3, "OTHER_HOLD": 1}
    assert block["keep5_in_experiment_n"] == 3
    assert block["over5_in_experiment_n"] == 5
    assert block["keep5_plus_over5_in_experiment_n"] == 8
    assert block["exceeds_parallel_5"] is True
    assert block["experiment_total_n"] == 8
    assert "用户裁决" in block["caliber_note"]
    fee = next(i for i in block["keep5"] if i["id"] == "fee_gate_shadow")
    assert fee["status"] == "KILLED" and fee["in_experiment"] is False


# ── 集成（tmp sqlite，全部写入落 tmp_path） ─────────────────────────────────

CREATE = """CREATE TABLE trade_records (
    trade_date TEXT, symbol TEXT, decision_id TEXT, entry_price REAL, quantity REAL,
    realized_pnl REAL, pnl_net REAL, fees_est REAL, mfe_pct REAL, exit_reason TEXT,
    source_type TEXT, exit_price REAL, metadata_json TEXT, data_quality TEXT,
    created_at TEXT, exit_time TEXT)"""
INSERT = """INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""


def _row(td, did, net, exit_price=99.0, mfe=0.5, source="PLAYBOOK_SIM"):
    realized = None if net is None else net + 1.0
    return (td, "TEST", did, 100.0, 10.0, realized, net, 1.0, mfe, "test_exit",
            source, exit_price, "{}", "clean", "2026-11-30T00:00:00", "2026-11-30T10:00:00")


BASE_ROWS = [
    _row("2026-11-25", "DA-TEST-1", -6.0),
    _row("2026-11-25", "DA-TEST-2", 9.0),
    _row("2026-11-30", "DA-TEST-3", -2.5, mfe=0.1),
    _row("2026-11-30", "DA-TEST-4", None, exit_price=None),   # 未平
    _row("2026-11-30", "MOM-TEST-1", 3.0),                    # 非 DA
]


def _make_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute(CREATE)
    conn.executemany(INSERT, rows)
    conn.commit()
    conn.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "settle_test.db"
    _make_db(db, BASE_ROWS)
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(runner, "REPORTS_DIR", reports)
    monkeypatch.setattr(runner, "CHECKPOINT_DIR", tmp_path / "checkpoint" / "2026-11-30")
    monkeypatch.setattr(runner, "_git_head", lambda: "testhead123")
    monkeypatch.setattr(runner, "_load_registry",
                        lambda: [_shadow(s) for s in runner.KEEP5 + runner.OVER5])
    return SimpleNamespace(db=db, reports=reports, tmp=tmp_path)


def test_missing_db_rc2(tmp_path):
    assert runner.main(["--db", str(tmp_path / "nope.db")], now_et=IN_BAND) == 2


def test_check_only_sunday_preview_rc3_zero_write(env):
    # WAL 库的只读连接会重建 -wal/-shm 基础设施文件（SQLite 读取器标准行为，
    # 非逻辑写入）⇒ 零写入断言排除之；产物目录必须为空。
    before = {p.name for p in env.tmp.rglob("*")
              if not p.name.endswith(("-wal", "-shm"))}
    rc = runner.main(["--db", str(env.db)], now_et=SUNDAY)
    assert rc == 3
    assert {p.name for p in env.tmp.rglob("*")
            if not p.name.endswith(("-wal", "-shm"))} == before
    assert not list(env.reports.iterdir())


def test_check_only_in_band_official_eligible_rc0(env):
    rc = runner.main(["--db", str(env.db)], now_et=IN_BAND)
    assert rc == 0
    assert not list(env.reports.iterdir())  # check-only 不写


def test_write_official_artifact_and_credentials(env):
    rc = runner.main(["--db", str(env.db), "--write"], now_et=IN_BAND)
    assert rc == 0
    out = env.reports / "okr_2026_11_settlement_1130_official.json"
    assert out.exists()
    art = json.loads(out.read_text())
    assert art["label"] == "OFFICIAL"
    assert art["settlement_date"] == "2026-11-30"
    creds = art["credentials"]
    assert creds["kr1_da_n"] == 3                    # DA 已平 3 笔（MOM/未平不入）
    assert creds["kr1_da_net_usd"] == 0.5            # -6+9-2.5
    # 指纹覆盖整个主口径取数人群（含 MOM 已平行），非仅 DA：4 笔 Σ净 3.5。
    assert creds["rows_fingerprint_before"] == [4, 3.5]
    assert creds["rows_fingerprint_after"] == [4, 3.5]
    assert creds["git_head"] == "testhead123"
    assert creds["run_at_cst"].startswith("2026-12-01T09:15")
    assert creds["run_at_utc"].startswith("2026-12-01T01:15")
    assert art["scorer_block"]["kr1"]["primary"]["n"] == 3
    assert art["kr4_curated"]["live_n"] == 10
    assert art["preconditions"]["settled_on_date_n"] == 2   # DA-TEST-3 + MOM-TEST-1
    assert art["preconditions"]["entries_on_date_n"] == 3


def test_freeze_refuse_overwrite_rc4(env):
    assert runner.main(["--db", str(env.db), "--write"], now_et=IN_BAND) == 0
    out = env.reports / "okr_2026_11_settlement_1130_official.json"
    content = out.read_text()
    assert runner.main(["--db", str(env.db), "--write"], now_et=IN_BAND) == 4
    assert out.read_text() == content
    assert runner.main(["--db", str(env.db), "--write", "--version", "2"], now_et=IN_BAND) == 0
    assert (env.reports / "okr_2026_11_settlement_1130_official_v2.json").exists()


def test_preview_write_never_occupies_official_slot(env):
    rc = runner.main(["--db", str(env.db), "--write"], now_et=SUNDAY)
    assert rc == 3
    files = list(env.reports.iterdir())
    assert len(files) == 1
    assert files[0].name.startswith("okr_2026_11_settlement_1130_preview_")
    art = json.loads(files[0].read_text())
    assert art["label"] == "PREVIEW_NOT_OFFICIAL"
    assert not (env.reports / "okr_2026_11_settlement_1130_official.json").exists()


def test_preview_explicit_official_out_rc4(env):
    rc = runner.main(["--db", str(env.db), "--write", "--out",
                      str(env.reports / "okr_2026_11_settlement_1130_official.json")],
                     now_et=SUNDAY)
    assert rc == 4
    assert not list(env.reports.iterdir())


def test_next_day_contamination_preview_even_with_acks(env):
    conn = sqlite3.connect(str(env.db))
    conn.execute(INSERT, _row("2026-12-01", "DA-NEXT-1", 5.0))
    conn.commit()
    conn.close()
    rc = runner.main(["--db", str(env.db), "--write",
                      "--ack-window-caveat", "--ack-no-monday-activity"], now_et=IN_BAND)
    assert rc == 3
    files = list(env.reports.iterdir())
    assert len(files) == 1 and files[0].name.startswith("okr_2026_11_settlement_1130_preview_")
    art = json.loads(files[0].read_text())
    assert art["label"] == "PREVIEW_NOT_OFFICIAL"
    assert any("G2b" in c for c in art["caveats"])


def test_no_monday_evidence_ack_path(env):
    db2 = env.tmp / "no_monday.db"
    _make_db(db2, BASE_ROWS[:2])  # 只有 11-25 行
    rc = runner.main(["--db", str(db2)], now_et=IN_BAND)
    assert rc == 3
    rc = runner.main(["--db", str(db2), "--write", "--ack-no-monday-activity"], now_et=IN_BAND)
    assert rc == 0
    art = json.loads((env.reports / "okr_2026_11_settlement_1130_official.json").read_text())
    assert art["label"] == "OFFICIAL"
    assert art["acks"]["no_monday_activity"] is True
    assert any("attestation" in c for c in art["caveats"])
    assert art["credentials"]["kr1_da_n"] == 2


def test_out_of_band_ack_path(env):
    now = et(2026, 11, 30, 17, 0)
    assert runner.main(["--db", str(env.db)], now_et=now) == 3
    assert runner.main(["--db", str(env.db), "--ack-window-caveat"], now_et=now) == 0


def test_drift_rc5_no_write(env, monkeypatch):
    sc = runner._load_scorer()
    real = sc.fetch_rows
    calls = {"n": 0}

    def fake(db_path, **kw):
        calls["n"] += 1
        rows = real(db_path, **kw)
        if calls["n"] == 4:  # 判分后的漂移复核取数
            rows = rows + [dict(rows[0], decision_id="DA-DRIFT")]
        return rows

    monkeypatch.setattr(sc, "fetch_rows", fake)
    rc = runner.main(["--db", str(env.db), "--write"], now_et=IN_BAND)
    assert rc == 5
    assert not list(env.reports.iterdir())


def test_all_db_connections_read_only(env, monkeypatch):
    captured = []
    prev = sqlite3.connect

    def capture(database, *a, **kw):
        captured.append(str(database))
        return prev(database, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", capture)
    rc = runner.main(["--db", str(env.db)], now_et=IN_BAND)
    assert rc == 0
    assert captured
    for uri in captured:
        assert uri.startswith("file:") and "mode=ro" in uri, uri


def test_json_check_only_output(env, capsys):
    rc = runner.main(["--db", str(env.db), "--json"], now_et=IN_BAND)
    assert rc == 0
    art = json.loads(capsys.readouterr().out)
    assert art["label"] == "OFFICIAL"
    assert art["credentials"]["kr1_da_n"] == 3
    assert not list(env.reports.iterdir())
