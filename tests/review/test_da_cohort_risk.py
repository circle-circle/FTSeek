import json

from app.review import bundle_builder
from app.review.bundle_builder import build, build_da_cohort_risk
from app.review.bundle_render import render_md
from tests.review.test_bundle_builder import _create_db


def _insert(connection, symbol, direction, decision_id, exit_time, net, metadata, entry=100.0, quantity=10):
    connection.execute(
        "insert into trade_records(trade_date,symbol,direction,entry_time,exit_time,entry_session,"
        "exit_reason,source_type,entry_price,quantity,realized_pnl,pnl_net,fees_est,decision_id,metadata_json)"
        " values ('2026-11-09',?,?,'2026-11-09T10:00:00-05:00',?,'regular',"
        " 'TEST','PLAYBOOK_SIM',?,?,?,?,0.0,?,?)",
        (symbol, direction, exit_time, entry, quantity, net, net, decision_id, json.dumps(metadata)),
    )


def _cache(tmp_path):
    path = tmp_path / "daily.json"
    path.write_text(json.dumps({"symbols": {
        "US.LONG": {"autype": "NONE", "source": "test_unadjusted",
                    "bars": [{"time": "2026-11-09", "close": 102.0}]},
        "US.SHORT": {"autype": "NONE", "source": "test_unadjusted",
                     "bars": [{"time": "2026-11-09", "close": 51.0}]},
    }}), encoding="utf-8")
    return path


def test_da_cohort_risk_separates_realized_net_and_open_mtm(tmp_path, monkeypatch):
    connection = _create_db()
    _insert(connection, "US.CLOSED", "LONG", "DA-CLOSED", "2026-11-09T11:00:00-05:00", 10.0, {})
    _insert(connection, "US.LONG", "LONG", "DA-LONG", None, None, {"_effective_sl_observed": 95.0})
    _insert(connection, "US.SHORT", "SHORT", "DA-SHORT", "", None, {"stop_loss": 55.0}, entry=50.0, quantity=5)
    cache = _cache(tmp_path)

    out = build_da_cohort_risk(connection, "2026-11-09", cache)

    assert out["realized_trade_count"].value == 1
    assert out["realized_net_pnl"].value == 10.0
    assert out["realized_gross_pnl"].value == 10.0
    assert out["realized_fees"].value == 0.0
    assert out["realized_fee_to_gross"].value == 0.0
    assert out["open_trade_count"].value == 2
    assert out["open_gross_mtm"].value == 15.0
    assert out["open_mtm_complete"].value is True
    assert out["positions"][0]["initial_stop"] is None
    assert out["positions"][0]["effective_stop"] == 95.0
    assert out["positions"][0]["effective_stop_source"] == "observed"
    assert out["positions"][1]["initial_stop"] == 55.0
    assert out["positions"][1]["effective_stop"] is None
    assert out["positions"][1]["effective_stop_source"] == "missing"

    monkeypatch.setattr(bundle_builder, "_DAILY_KLINE_CACHE", cache)
    full_md, _ = render_md(build(connection, "2026-11-09"))
    assert "新 DA cohort 常规收盘风险（非 A9）" in full_md
    assert "毛 MTM +$15.00" in full_md
    assert "US.LONG" in full_md
    assert "初始止损" in full_md and "动态有效止损" in full_md
    assert "55.0 | N/A" in full_md
    header = next(line for line in full_md.splitlines() if line.startswith("| 标的 | 方向"))
    delimiter = full_md.splitlines()[full_md.splitlines().index(header) + 1]
    assert header.count("|") == delimiter.count("|") == 9


def test_da_cohort_risk_keeps_total_unknown_when_exact_close_is_missing(tmp_path):
    connection = _create_db()
    _insert(connection, "US.MISSING", "LONG", "DA-MISSING", None, None, {"stop_loss": 95.0})

    out = build_da_cohort_risk(connection, "2026-11-09", tmp_path / "missing.json")

    assert out["open_trade_count"].value == 1
    assert out["open_gross_mtm"].value is None
    assert out["open_mtm_complete"].value is False
    assert out["open_mtm_missing_symbols"].value == ["US.MISSING"]


def test_da_cohort_risk_uses_early_close_and_timestamped_daily_bars(tmp_path, monkeypatch):
    connection = _create_db()
    _insert(connection, "US.CLOSED", "LONG", "DA-CLOSED-EARLY",
            "2026-11-27T13:00:00-05:00", 5.0, {})
    _insert(connection, "US.OPEN", "LONG", "DA-OPEN-EARLY",
            "2026-11-27T13:00:01-05:00", None, {})
    connection.execute("update trade_records set trade_date='2026-11-27'")
    cache = tmp_path / "early_close.json"
    cache.write_text(json.dumps({"symbols": {
        "US.OPEN": {"autype": "NONE", "source": "test_unadjusted",
                    "bars": [{"time": "2026-11-27 00:00:00", "close": 110.0}]},
    }}), encoding="utf-8")

    out = build_da_cohort_risk(connection, "2026-11-27", cache)

    assert out["realized_trade_count"].value == 1
    assert out["open_trade_count"].value == 1
    assert out["open_mtm_complete"].value is True
    assert out["open_gross_mtm"].value == 100.0
    assert out["positions"][0]["close_price"] == 110.0
    assert out["mtm_as_of"].value.startswith("2026-11-27T13:00:00")

    monkeypatch.setattr(bundle_builder, "_DAILY_KLINE_CACHE", cache)
    full_md, _ = render_md(build(connection, "2026-11-27"))
    assert "13:00 ET 前已平仓" in full_md
    assert "16:00 ET 前已平仓" not in full_md


def test_qfq_open_mtm_is_unknown_and_position_count_survives(tmp_path):
    connection = _create_db()
    _insert(connection, "US.SNDK", "SHORT", "DA-SNDK", None, None, {},
            entry=1737.99, quantity=10)
    cache = tmp_path / "qfq.json"
    cache.write_text(json.dumps({"symbols": {
        "US.SNDK": {"autype": "QFQ", "source": "futu_test",
                    "as_of": "2026-11-09", "fetched_at": 1.0,
                    "bars": [{"time": "2026-11-09", "close": 217.24875}]},
    }}), encoding="utf-8")

    out = build_da_cohort_risk(connection, "2026-11-09", cache)

    assert out["open_trade_count"].value == 1
    assert out["open_gross_mtm"].value is None
    assert out["open_mtm_complete"].value is False
    assert out["open_mtm_basis_mismatch_symbols"].value == ["US.SNDK"]
    position = out["positions"][0]
    assert position["gross_mtm"] is None
    assert position["gross_mtm_status"] == "UNKNOWN"
    assert position["basis_status"] == "basis_mismatch"


def test_unknown_net_is_na_everywhere_not_zero(tmp_path, monkeypatch):
    connection = _create_db()
    _insert(connection, "US.TSLA", "LONG", "DA-TSLA",
            "2026-11-09T10:45:43-05:00", None, {})
    connection.execute(
        "update trade_records set realized_pnl=12.88,fees_est=NULL where symbol='US.TSLA'")
    cache = _cache(tmp_path)
    monkeypatch.setattr(bundle_builder, "_DAILY_KLINE_CACHE", cache)

    bundle = build(connection, "2026-11-09")
    regular = bundle.sections["slices"]["regular"]
    assert regular["closed_n"].value == 1
    assert regular["n"].value == 0
    assert regular["unknown_n"].value == 1
    assert regular["net"].value is None
    assert regular["win_rate"].value is None
    assert bundle.headline["net_pnl"].value is None
    assert bundle.headline["win_rate"].value is None
    research = bundle.sections["research_arm"]
    assert research["core_net_pnl"].value is None
    assert research["core_win_rate"].value is None
    assert research["research_net_pnl"].value == 0.0
    assert research["research_win_rate"].value == 0.0

    full_md, _ = render_md(bundle)
    assert "| 盘中 | 1 | 0 | 1 | N/A | +$12.88 | N/A | 0 |" in full_md
    assert "其余（DA+严格臂）：1 笔 / 净 N/A / 胜率 N/A" in full_md
    assert "| 盘中 | 1 | 0 | 1 | +$0.00" not in full_md
    assert "其余（DA+严格臂）：1 笔 / 净 +$0.00 / 胜率 0.0%" not in full_md
    assert "研究臂：0 笔 / 净 +$0.00 / 胜率 0.0%" in full_md


def test_unknown_gross_and_fees_are_na_not_zero(tmp_path, monkeypatch):
    connection = _create_db()
    _insert(connection, "US.UNKNOWN", "LONG", "DA-UNKNOWN",
            "2026-11-09T10:45:43-05:00", None, {})
    connection.execute("update trade_records set fees_est=NULL where symbol='US.UNKNOWN'")
    monkeypatch.setattr(bundle_builder, "_DAILY_KLINE_CACHE", _cache(tmp_path))

    bundle = build(connection, "2026-11-09")
    assert bundle.headline["net_pnl"].value is None
    assert bundle.headline["gross_pnl"].value is None
    assert bundle.headline["fees"].value is None
    assert bundle.headline["fee_to_gross"].value is None
    regular = bundle.sections["slices"]["regular"]
    assert regular["net"].value is None
    assert regular["gross"].value is None

    full_md, _ = render_md(bundle)
    assert "| 盘中 | 1 | 0 | 1 | N/A | N/A | N/A | 0 |" in full_md
    assert "| 已记录费用 | N/A |" in full_md
    assert "| 费毛比 | N/A |" in full_md
