"""RFC-196 供给跳过分支的 signal_context 恢复契约。"""
import json
import sqlite3

from app.playbook.db import PlaybookDB
from app.playbook.pipeline_parts.signal_context_store import persist_da_supply_contexts
from app.playbook.playbook_service import PlaybookService


def _db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    db = PlaybookDB(conn=conn)
    db.ensure_tables()
    return db


def _inst(db, *, decision_id, thesis="真实 DA 论点", row_kind="instruction"):
    return db.save_instruction({
        "date": "2026-12-28", "symbol": "US.MU", "direction": "BUY",
        "decision_id": decision_id, "row_kind": row_kind,
        "entry_price": 741.4, "stop_loss": 720.0, "take_profit": 780.0,
        "position_size": 7, "thesis": thesis,
        "conditions": ["news_positive", "above_ma20"],
    })


def test_da_supply_skip_restores_real_instruction_brief():
    db = _db()
    _inst(db, decision_id="DA-20261228-US.MU-x")
    written = persist_da_supply_contexts(db, "2026-12-28", logger=__import__("logging").getLogger(__name__))
    assert written == 1

    row = db.get_signal_context("2026-12-28", "US.MU")
    raw = json.loads(row["raw_data_json"])
    assert raw["source"] == "da_supply_skip"
    assert raw["brief_conclusion"] == "真实 DA 论点"
    assert raw["brief_reasons"] == ["news_positive", "above_ma20"]
    assert raw["entry_strategy"] == "BUY @741.40"
    assert raw["stop_trigger"] == "SL @720.00"
    assert raw["data_quality"] == ["context:da_instruction_only", "news_fundamental:unavailable"]

    service = PlaybookService.__new__(PlaybookService)
    brief = service._get_signal_context_or_fallback(row, {"symbol": "US.MU"})["brief"]
    assert brief["conclusion"] == "真实 DA 论点"
    assert brief["reasons"] == ["news_positive", "above_ma20"]
    assert brief["stop_trigger"] == "SL @720.00"

    # 幂等: 同日同票仍一行，不制造额外记录。
    assert persist_da_supply_contexts(db, "2026-12-28", __import__("logging").getLogger(__name__)) == 1
    assert len(db.get_signal_contexts_by_date("2026-12-28")) == 1


def test_non_da_and_missing_thesis_never_fabricate_context():
    db = _db()
    _inst(db, decision_id="universe_expansion:2026-12-28:MU", thesis="非 DA")
    assert persist_da_supply_contexts(db, "2026-12-28", __import__("logging").getLogger(__name__)) == 0
    db.save_instruction({
        "date": "2026-12-28", "symbol": "US.NOPE", "direction": "BUY",
        "decision_id": "DA-20261228-US.NOPE-x", "entry_price": 10,
        "stop_loss": 9, "take_profit": 11, "position_size": 1, "thesis": "",
    })
    assert persist_da_supply_contexts(db, "2026-12-28", __import__("logging").getLogger(__name__)) == 0
    assert db.get_signal_context("2026-12-28", "US.NOPE") is None
