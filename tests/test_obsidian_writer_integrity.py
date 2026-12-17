"""Obsidian 展示完整性回归：战绩口径、链接、占位行业与日报计数标签。"""
import sqlite3
from pathlib import Path

import pytest

from app.core.obsidian_writer import ObsidianWriter
from app.review.daily_review import DailyReviewGenerator


@pytest.fixture
def writer(tmp_path):
    return ObsidianWriter(str(tmp_path / "vault"))


def test_symbol_stats_aggregate_all_directions_by_wins(writer, tmp_path):
    db_path = tmp_path / "strategy_memory.db"
    connection = sqlite3.connect(db_path)
    connection.execute(
        "create table symbol_memory ("
        "symbol text, direction text, total_trades integer, wins integer, "
        "win_rate real, avg_pnl real, unique(symbol, direction))"
    )
    connection.executemany(
        "insert into symbol_memory values (?, ?, ?, ?, ?, ?)",
        [
            ("US.CAT", "SHORT", 8, 8, 1.0, 36.0625),
            ("US.CAT", "LONG", 11, 6, 6 / 11, -44.1255),
        ],
    )
    connection.commit()
    connection.close()

    stats = writer._read_symbol_stats("US.CAT", db_path=str(db_path))

    assert stats == {"total_trades": 19, "win_rate": 0.74}


def test_premarket_symbol_links_use_real_underscore_page_names(writer):
    path = writer.write_daily_premarket({
        "date": "2026-11-27",
        "market": "US",
        "targets": ["US.CAT", "US.ORCL"],
        "restricted": ["US.BABA"],
    })

    text = Path(path).read_text(encoding="utf-8")
    assert "[[US_CAT]]" in text and "[[US_ORCL]]" in text
    assert "[[US_BABA]]" in text
    assert "[[US.CAT]]" not in text and "[[US.BABA]]" not in text


def test_postmarket_does_not_mint_dead_numeric_trade_links(writer):
    path = writer.write_daily_postmarket({
        "date": "2026-11-27",
        "market": "US",
        "total_trades": 3,
        "trades": [{"code": "US.BABA", "id": "1950", "pnl": 12.34}],
        "open_trades": [{"code": "US.BA", "id": "1939", "entry": "2026-11-23T10:00:00-05:00"}],
    })
    text = Path(path).read_text(encoding="utf-8")

    assert "[[2026-11-27_US_BABA_1950]]" not in text
    assert "[[2026-11-27_US_BA_1939]]" not in text
    assert "US.BABA" in text and "台账 #1950" in text
    assert "US.BA" in text and "台账 #1939" in text
    assert "今日触达" in text and "当前过夜持仓" in text


def test_postmarket_unknown_net_is_na_and_zero_is_preserved(writer, tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.obsidian_writer.get_obsidian_writer", lambda **kwargs: writer)
    monkeypatch.setattr("app.core.paths.get_obsidian_vault", lambda: writer.vault)
    generator = DailyReviewGenerator.__new__(DailyReviewGenerator)
    generator.output_dir = tmp_path / "reviews"
    generator.output_dir.mkdir()
    report = {
        "summary": {
            "total_trades": 2, "total_pnl_net": 0.0, "win_rate_net": 0.5,
            "net_measurable_n": 1, "net_unknown_count": 1,
        },
        "trades": [
            {"symbol": "US.ZERO", "id": 1, "realized_pnl": 5.0, "fees_est": 5.0, "pnl_net": 0.0},
            {"symbol": "US.UNKNOWN", "id": 2, "realized_pnl": 11.97, "fees_est": None, "pnl_net": None},
        ],
        "open_trades": [],
    }
    generator._save_report(report, "2026-12-14")
    path = Path(writer.vault) / "daily" / "postmarket" / "2026-12-14_us_postmarket.md"
    text = path.read_text(encoding="utf-8")
    assert "- US.ZERO | 台账 #1 | +0.00" in text
    assert "- US.UNKNOWN | 台账 #2 | N/A（净额未知）" in text
    assert "+11.97" not in text
    assert "已知净额 (1/2 笔可测)**: +0.00 | 1 笔未知" in text
    assert "胜率 (已平可测净额口径)**: 50.0%" in text


def test_postmarket_zero_measurable_uses_na_and_legacy_coverage_falls_back(writer):
    path = writer.write_daily_postmarket({
        "date": "2026-12-14", "market": "US", "total_trades": 2,
        "total_pnl": 0.0, "win_rate": 0.0,
        "net_measurable_n": 0, "net_unknown_count": 2,
        "trades": [
            {"code": "US.A", "id": "1", "pnl": None},
            {"code": "US.B", "id": "2", "pnl": None},
        ],
    })
    text = Path(path).read_text(encoding="utf-8")
    assert "胜率 (已平可测净额口径)**: n/a（无可测净额样本）" in text
    assert "已知净额 (0/2 笔可测)**: +0.00 | 2 笔未知" in text
    assert "0.0%" not in text

    legacy_path = writer.write_daily_postmarket({
        "date": "2026-12-15", "market": "US", "total_trades": 1,
        "total_pnl": 1.0, "win_rate": 1.0,
        "trades": [{"code": "US.C", "id": "3", "pnl": 1.0}],
    })
    legacy = Path(legacy_path).read_text(encoding="utf-8")
    assert "已知净额 (1/1 笔可测)**: +1.00" in legacy

    partial_path = writer.write_daily_postmarket({
        "date": "2026-12-16", "market": "US", "total_trades": 1,
        "total_pnl": None, "win_rate": None,
        "trades": [{"code": "US.D", "id": "4", "pnl": 1.0}],
    })
    partial = Path(partial_path).read_text(encoding="utf-8")
    assert "胜率 (已平可测净额口径)**: n/a\n" in partial
    assert "已知净额 (1/1 笔可测)**: n/a" in partial


def test_symbol_page_uses_effective_coverage_and_names_failed_sources(writer, monkeypatch):
    monkeypatch.setattr(writer, "_read_symbol_stats", lambda symbol: {})
    monkeypatch.setattr(writer, "_load_claim_ic", lambda: {})
    path = writer.write_symbol_analysis({
        "symbol": "US.CD",
        "name": "CD",
        "action": "BUY",
        "data_quality": {
            "total": 19,
            "ok": 19,
            "coverage_pct": 100.0,
            "effective_ok": 18,
            "effective_coverage_pct": 95.0,
            "source_failed": ["sentiment"],
        },
    })

    text = Path(path).read_text(encoding="utf-8")
    assert "有效 18/19 (95%)" in text
    assert "原始返回 19/19" in text
    assert "失败源: sentiment" in text


def test_placeholder_industry_never_matches_unrelated_symbol(writer):
    symbols = Path(writer.vault) / "symbols"
    symbols.mkdir(parents=True)
    (symbols / "US_ZCSH.md").write_text(
        '---\nindustry: "N/A"\n---\n', encoding="utf-8"
    )
    (symbols / "US_PEER.md").write_text(
        '---\nindustry: "Semiconductors"\n---\n', encoding="utf-8"
    )

    assert writer._find_industry_peers("N/A", "US_BRZL") == []
    assert writer._find_industry_peers("unknown", "US_BRZL") == []
    assert writer._find_industry_peers("Semiconductors", "US_TEST") == ["US_PEER"]
