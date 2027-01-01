"""ReviewSnapshot 的同版、换版与零输出差契约。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime as RealDatetime
from pathlib import Path

import app.review.daily_review as daily_module
import app.review.review_snapshot as snapshot_module
from app.core import scheduler_triggers as triggers
from app.review.daily_review import DailyReviewGenerator
from app.review.net_basis import resolve_net_pnl
from app.review.review_orchestrator import ReviewDataCollector
from app.review.review_snapshot import get_review_snapshot


DAY = "2026-12-31"


def _insert_trade(connection, trade_id, *, symbol, trade_date=DAY, exit_time=None,
                  exit_price=None, realized_pnl=None, pnl_net=None, fees_est=None,
                  exit_reason=None, source_type="PLAYBOOK_SIM", decision_id=None,
                  metadata_json=None, created_at=None):
    connection.execute(
        """INSERT INTO trade_records (
               id, trade_date, symbol, direction, entry_time, exit_time,
               entry_price, exit_price, quantity, realized_pnl, pnl_pct,
               exit_reason, holding_hours, signal_strength, source_type,
               trade_mode, owner_strategy, mfe_pct, mae_pct, pnl_net, fees_est,
               created_at, decision_id, metadata_json, final_strength,
               consensus_level, max_drawdown, strategy
           ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            trade_id, trade_date, symbol, "LONG", f"{trade_date}T09:30:00-05:00",
            exit_time, 100.0, exit_price, 10, realized_pnl, 0.01, exit_reason,
            1.0, 80, source_type, "simulate", "playbook_v2", 2.0, 0.5,
            pnl_net, fees_est, created_at or f"{trade_date}T10:00:00-05:00",
            decision_id, metadata_json, 0, 0, 0.25, "test",
        ),
    )


def _make_db(tmp_path: Path) -> Path:
    path = tmp_path / "review-snapshot.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE trade_records (
            id INTEGER PRIMARY KEY, trade_date TEXT, symbol TEXT, direction TEXT,
            entry_time TEXT, exit_time TEXT, entry_price REAL, exit_price REAL,
            quantity INTEGER, realized_pnl REAL, pnl_pct REAL, exit_reason TEXT,
            holding_hours REAL, signal_strength INTEGER, signal_confidence REAL,
            voting_result TEXT, decision_reason TEXT, source_type TEXT,
            trade_mode TEXT, mode TEXT, owner_strategy TEXT, trace_id TEXT,
            mfe_pct REAL, mae_pct REAL, pnl_net REAL, fees_est REAL,
            created_at TEXT, decision_id TEXT, metadata_json TEXT,
            final_strength REAL, consensus_level REAL, max_drawdown REAL,
            strategy TEXT, lessons_learned TEXT, review_notes TEXT, account_type TEXT
        );
        CREATE TABLE playbook_instructions (
            id INTEGER PRIMARY KEY, date TEXT, symbol TEXT, direction TEXT,
            decision_id TEXT, max_favorable_excursion REAL, max_adverse_excursion REAL,
            mfe_analysis TEXT, conditions_json TEXT, thesis TEXT,
            matched_patterns_json TEXT, pattern_verdict TEXT, fwd_return_t1 REAL,
            fwd_return_t3 REAL, fwd_return_t5 REAL, confidence REAL,
            market_regime TEXT, vix_at_generation REAL, stop_loss REAL,
            take_profit REAL, raw_instruction_json TEXT, executed INTEGER,
            execution_state TEXT, outcome TEXT, execution_price REAL, skip_reason TEXT
        );
        CREATE TABLE capital_state (
            last_update TEXT, current_equity REAL, cash REAL,
            drawdown_pct REAL, water_level TEXT
        );
        """
    )
    connection.execute(
        """INSERT INTO playbook_instructions (
               id, date, symbol, direction, decision_id, thesis,
               raw_instruction_json, executed
           ) VALUES (101, ?, 'US.CLOSED', 'BUY', 'DA-CLOSED', 'same snapshot', '{}', 1)""",
        (DAY,),
    )
    _insert_trade(
        connection, 1, symbol="US.CLOSED", exit_time=f"{DAY}T11:00:00-05:00",
        exit_price=101.2, realized_pnl=12.0, pnl_net=10.0, fees_est=2.0,
        exit_reason="TP", decision_id="DA-CLOSED",
        metadata_json=json.dumps({"playbook_instruction_id": 101}),
        created_at=f"{DAY}T11:00:00-05:00",
    )
    _insert_trade(
        connection, 2, symbol="US.CARRY", trade_date="2026-12-30",
        created_at="2026-12-30T10:00:00-05:00",
    )
    _insert_trade(
        connection, 3, symbol="US.PHANTOM", exit_time=f"{DAY}T11:01:00-05:00",
        exit_price=99.0, realized_pnl=-10.0, pnl_net=-10.0, fees_est=0.0,
        exit_reason="PHANTOM_RECONCILE_VOID",
    )
    _insert_trade(
        connection, 4, symbol="US.OTHER", exit_time=f"{DAY}T11:02:00-05:00",
        exit_price=101.0, realized_pnl=100.0, pnl_net=100.0, fees_est=0.0,
        exit_reason="TP", source_type="MAIN_PIPELINE",
    )
    connection.execute(
        "INSERT INTO capital_state VALUES (?, 10000, 5000, 0.01, 'normal')",
        (f"{DAY}T16:00:00-05:00",),
    )
    connection.commit()
    connection.close()
    return path


def test_same_fingerprint_builds_once_and_both_consumers_agree(tmp_path, monkeypatch):
    db_path = _make_db(tmp_path)
    builds = 0
    original = snapshot_module._build_review_snapshot

    def counted(*args):
        nonlocal builds
        builds += 1
        return original(*args)

    monkeypatch.setattr(snapshot_module, "_build_review_snapshot", counted)
    snapshot = get_review_snapshot(DAY, db_path)
    assert get_review_snapshot(DAY, db_path) is snapshot
    assert builds == 1

    data = ReviewDataCollector(str(db_path)).collect_daily(DAY, snapshot=snapshot)
    generator = DailyReviewGenerator()
    summary = generator._generate_summary(
        snapshot.trades, snapshot.closed_trades, {}, report_date=DAY,
        open_trades=snapshot.open_trades,
    )

    base_ids = [row["id"] for row in snapshot.trades]
    assert base_ids == [row["id"] for row in data["trades"]] == [1]
    assert [row["id"] for row in snapshot.closed_trades] == [1]
    assert [row["id"] for row in snapshot.open_trades] == [2]
    assert [row["exit_reason"] for row in data["closed_trades"]] == ["TP"]
    assert data["trades"][0]["pb_thesis"] == "same snapshot"
    assert "pb_thesis" not in snapshot.trades[0], "LLM 字段不得泄入日报/Obsidian 投影"

    llm_nets = [resolve_net_pnl(row) for row in data["closed_trades"]]
    daily_nets = [resolve_net_pnl(row) for row in snapshot.closed_trades]
    assert llm_nets == daily_nets == [10.0]
    assert summary["total_pnl_net"] == sum(daily_nets) == 10.0
    assert summary["fees_total"] == sum(row["fees_est"] for row in data["closed_trades"]) == 2.0
    assert summary["net_measurable_n"] == data["by_source"]["PLAYBOOK_SIM"]["trades"] == 1
    assert data["by_source"] == snapshot.by_source


def test_changed_fingerprint_creates_new_version_with_late_fill(tmp_path):
    db_path = _make_db(tmp_path)
    first = get_review_snapshot(DAY, db_path)

    connection = sqlite3.connect(db_path)
    _insert_trade(
        connection, 5, symbol="US.LATE", trade_date="2026-12-30",
        exit_time=f"{DAY}T15:59:59-05:00", exit_price=98.0,
        realized_pnl=-20.0, pnl_net=-22.0, fees_est=2.0,
        exit_reason="SL", created_at=f"{DAY}T16:01:00-05:00",
    )
    connection.commit()
    connection.close()

    second = get_review_snapshot(DAY, db_path)
    assert second is not first
    assert second.input_fingerprint != first.input_fingerprint
    assert second.version != first.version
    assert 5 not in {row["id"] for row in first.closed_trades}
    late = next(row for row in second.closed_trades if row["id"] == 5)
    assert (late["symbol"], late["exit_reason"], late["pnl_net"], late["fees_est"]) == (
        "US.LATE", "SL", -22.0, 2.0)
    assert get_review_snapshot(DAY, db_path) is second


def _isolate_daily_generation(monkeypatch, db_path, tmp_path):
    monkeypatch.setattr(daily_module, "get_trade_records_db", lambda: db_path)
    monkeypatch.setattr(daily_module, "get_reviews_dir", lambda: tmp_path)
    monkeypatch.setattr(DailyReviewGenerator, "_save_report", lambda *args, **kwargs: None)
    monkeypatch.setattr(DailyReviewGenerator, "_get_capital_state", lambda *args: {})
    monkeypatch.setattr(DailyReviewGenerator, "_analyze_coordinator", lambda *args: {})
    monkeypatch.setattr(DailyReviewGenerator, "_analyze_shadow_vs_real", lambda *args: {})
    monkeypatch.setattr(DailyReviewGenerator, "_analyze_pnl_outliers", lambda *args: {})
    monkeypatch.setattr(DailyReviewGenerator, "_analyze_loss_guard", lambda *args: {})
    monkeypatch.setattr(DailyReviewGenerator, "_load_entry_confirm_directions", lambda *args: {})
    monkeypatch.setattr("app.review.error_pattern_detector.detect_error_patterns", lambda days: [])


class _FixedDatetime(RealDatetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 31, 16, 30, tzinfo=tz)


def test_daily_report_obsidian_fields_and_push_text_match_legacy_golden(
        tmp_path, monkeypatch):
    db_path = _make_db(tmp_path)
    _isolate_daily_generation(monkeypatch, db_path, tmp_path)
    real_snapshot_loader = daily_module.get_review_snapshot

    def fail_snapshot(*args):
        raise RuntimeError("force the pre-snapshot read path")

    monkeypatch.setattr(daily_module, "get_review_snapshot", fail_snapshot)
    legacy = DailyReviewGenerator().generate(DAY)
    monkeypatch.setattr(daily_module, "get_review_snapshot", real_snapshot_loader)
    current = DailyReviewGenerator().generate(DAY)

    legacy["generated_at"] = current["generated_at"] = "fixed"
    assert current == legacy, "完整日报 JSON（含 Obsidian 输入字段）必须逐键一致"

    monkeypatch.setattr(triggers, "datetime", _FixedDatetime)
    legacy_text = triggers._format_daily_review(legacy)
    assert triggers._format_daily_review(current) == legacy_text
    assert "US.CLOSED" not in legacy_text  # 正文仍是被治理过的短摘要，不扩写明细
    assert "全平净 $+10.00" in legacy_text


def test_weekly_push_text_and_legacy_fingerprint_remain_golden(tmp_path, monkeypatch):
    report = {
        "period_start": "2026-12-25", "period_end": "2026-12-31",
        "summary": {
            "total_trades": 1, "closed_trades": 1, "total_pnl": 12.0,
            "win_rate": 1.0, "avg_pnl_per_trade": 12.0, "fees_total": 2.0,
            "total_pnl_net": 10.0, "net_measurable_n": 1,
            "net_unknown_count": 0, "win_rate_net": 1.0, "fake_wins": 0,
        },
    }
    monkeypatch.setattr(triggers, "datetime", _FixedDatetime)
    assert triggers._format_weekly_review(report) == (
        "📊 FTSeek-US 每周复盘\n\n"
        "📅 周期：2026-12-25 至 2026-12-31\n\n"
        "🟢 周度统计\n"
        "• 总交易：1 笔 (已平仓 1)\n"
        "• 胜率：毛 100.0% | 可核净 100.0%\n"
        "• 总盈亏：毛 $+12.00 | 已记录费用 $2.00 | 全平净 $+10.00\n"
        "• 平均每笔: 毛 $+12.00 | 可核净 $+10.00\n"
        "\n\n\n\n\n"
        "📋 下周计划\n继续执行当前策略\n\n"
        "⏰ 生成时间：2026-12-31 16:30 ET\n"
    )

    db_path = _make_db(tmp_path)
    monkeypatch.setattr("app.core.paths.get_trade_records_db", lambda: db_path)
    monkeypatch.setattr("app.core.paths.get_reviews_dir", lambda: tmp_path)
    # 原算法直接在测试内重算，钉住抽取共用函数前后的指纹值不变。
    sources = [db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-journal")]
    signatures = []
    for path in sources:
        try:
            stat = path.stat()
            signatures.append((str(path), "present", stat.st_dev, stat.st_ino,
                               stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except FileNotFoundError:
            signatures.append((str(path), "missing"))
    for day in ("2026-12-25", "2026-12-26", "2026-12-27",
                "2026-12-28", "2026-12-29", "2026-12-30", DAY):
        path = tmp_path / f"daily_review_{day}.json"
        try:
            stat = path.stat()
            signatures.append((str(path), "present", stat.st_dev, stat.st_ino,
                               stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except FileNotFoundError:
            signatures.append((str(path), "missing"))
    import hashlib
    payload = json.dumps(signatures, ensure_ascii=False, separators=(",", ":"))
    expected = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    assert triggers._weekly_review_input_version("2026-12-25", DAY) == expected
