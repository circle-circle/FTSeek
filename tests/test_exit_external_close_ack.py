"""外部对账已落账 ⇒ 只补 ACK 的身份核验 (RFC-227)。

病灶: position_sync 外部平仓不写 metadata.exit_intent_id ⇒ pipeline ack 撞
close_flow 双重记账守卫 ⇒ intent 滞留 FILLED_UNBOOKED ⇒ exit_symbol_busy 冻结
该标的后续出场。身份锚是平仓订单号/指令号/数量/成交价; 刻意不用成交时刻
(`confirmed_at=now` 会随每轮重试刷新, 滞留后必然失配)。
"""
import json
import sqlite3

import pytest

from app.playbook.pipeline import _exit_already_booked_elsewhere


def _conn(row="default"):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE trade_records (id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT,"
        " quantity REAL, exit_price REAL, close_futu_order_id TEXT, metadata_json TEXT)")
    if row == "default":
        row = {}
    if row is not None:
        conn.execute(
            "INSERT INTO trade_records VALUES (?,?,?,?,?,?,?)",
            (2032, row.get("symbol", "US.MSFT"), row.get("direction", "SHORT"),
             row.get("quantity", 9.0), row.get("exit_price", 438.91),
             row.get("close_futu_order_id", "8462718"),
             row.get("metadata_json", json.dumps({"playbook_instruction_id": 5993}))))
    return conn


def _owner(**kw):
    base = {"trade_id": 2032, "symbol": "US.MSFT", "direction": "SHORT",
            "instruction_id": 5993, "quantity": 9.0}
    base.update(kw)
    return base


def _verify(conn, **kw):
    kw.setdefault("price", 438.91)
    kw.setdefault("close_order_id", "8462718")
    return _exit_already_booked_elsewhere(conn, _owner(), **kw)


def test_close_order_identity_match():
    assert _verify(_conn())


def test_without_order_ids_other_anchors_suffice():
    # 两侧都无平仓订单号: 指令号 + 数量 + 成交价 + 方向 + 标的 联合证明同一笔。
    assert _verify(_conn({"close_futu_order_id": None}), close_order_id=None)


def test_one_sided_order_id_is_not_identity():
    # 运行侧有单号而台账没记: 不因此拒绝, 其余锚仍须全部吻合。
    assert _verify(_conn({"close_futu_order_id": None}))


@pytest.mark.parametrize("patch", [
    {"close_futu_order_id": "9999999"},   # 另一张平仓单 = 另一笔平仓
    {"exit_price": 440.24},               # 价格不符
    {"exit_price": None},                 # 未平仓
    {"symbol": "US.ARM"},                 # 串标的
    {"direction": "LONG"},                # 串方向
    {"quantity": 23.0},                   # 数量不符 (ARM 的 23 股)
])
def test_mismatched_anchor_rejected(patch):
    assert not _verify(_conn(patch))


def test_instruction_identity_mismatch_rejected():
    assert not _verify(_conn({"metadata_json": json.dumps({"playbook_instruction_id": 9999})}))


def test_unparseable_metadata_fails_closed():
    assert not _verify(_conn({"metadata_json": "{not json"}))


def test_missing_trade_row_rejected():
    assert not _exit_already_booked_elsewhere(_conn(None), _owner(), price=438.91)


def test_absent_instruction_id_on_owner_does_not_block():
    # 老行可能没有 instruction 关联: 不因缺字段拒绝, 其余锚仍须吻合。
    assert _exit_already_booked_elsewhere(
        _conn(), _owner(instruction_id=None), price=438.91, close_order_id="8462718")


class _FakeDual:
    """只关心 ACK 是否到达; 成交腿证据故意不可用 (该路径自带降级)。"""

    def __init__(self):
        self.acked = []

    def _exit_lifecycle(self):
        raise RuntimeError("no leg evidence in this test")

    def acknowledge_close(self, intent_id, receipt):
        self.acked.append((intent_id, receipt))
        return True


def _book_result():
    return {
        "success": True, "order_filled": True, "exit_state": "FILLED_UNBOOKED",
        "exit_intent_id": "intent-1", "filled_price": 438.91, "dealt_qty": 9.0,
        "price_source": "broker_deal", "futu_order_id": "8462718",
        "confirmed_at": 1797261462.32,
        "owner": _owner(kind="playbook", db_path=":memory:", entry_price=440.24,
                        entry_time="2026-12-14T09:54:23-05:00", entry_order_id="8462565",
                        source_type="PLAYBOOK_SIM"),
        "decision": {"metadata": {}, "reason": "SL_BREAKEVEN", "holding_hours": 0.4},
    }


def test_recovery_acks_instead_of_raising_when_already_booked(monkeypatch):
    """控制流级验证: 双重记账守卫抛错 ⇒ 核验通过 ⇒ 不重复落账且 ACK 必达。"""
    from app.playbook import pipeline as pl

    def _raise(*args, **kwargs):
        raise ValueError("trade is already closed without this exit receipt")

    monkeypatch.setattr(pl, "_close_trade_record", _raise)
    dual = _FakeDual()
    assert pl._book_playbook_exit_result(dual, _book_result(), conn=_conn()) == 0
    assert [i for i, _ in dual.acked] == ["intent-1"]


def test_recovery_still_raises_when_identity_cannot_be_proven(monkeypatch):
    """核验不过 ⇒ 原异常必须继续上抛 (不得静默吞掉真正的账实不符)。"""
    from app.playbook import pipeline as pl

    def _raise(*args, **kwargs):
        raise ValueError("trade is already closed without this exit receipt")

    monkeypatch.setattr(pl, "_close_trade_record", _raise)
    dual = _FakeDual()
    with pytest.raises(ValueError):
        pl._book_playbook_exit_result(dual, _book_result(), conn=_conn({"symbol": "US.ARM"}))
    assert dual.acked == []


def test_unrelated_value_error_is_not_swallowed(monkeypatch):
    from app.playbook import pipeline as pl

    def _raise(*args, **kwargs):
        raise ValueError("exit owner immutable entry identity mismatch")

    monkeypatch.setattr(pl, "_close_trade_record", _raise)
    dual = _FakeDual()
    with pytest.raises(ValueError):
        pl._book_playbook_exit_result(dual, _book_result(), conn=_conn())
    assert dual.acked == []


# ── 竞态的归因标注 (RFC-228): 只增不改, exit_reason 与既有 cohort 人群保持不变 ──


def _annotate(conn, **kw):
    kw.setdefault("intent_id", "intent-1")
    kw.setdefault("reason", "SL_BREAKEVEN")
    kw.setdefault("marked_at", "2026-12-15T07:49:55-05:00")
    return pl_module()._annotate_external_close_race(conn, _owner(), **kw)


def pl_module():
    from app.playbook import pipeline as pl
    return pl


def test_annotation_is_additive_and_preserves_exit_reason():
    conn = _conn({"metadata_json": json.dumps({"playbook_instruction_id": 5993,
                                               "breakeven_triggered": True})})
    assert _annotate(conn)
    row = conn.execute("SELECT exit_price,quantity,close_futu_order_id,metadata_json "
                       "FROM trade_records WHERE id=2032").fetchone()
    meta = json.loads(row[3])
    assert row[:3] == (438.91, 9.0, "8462718")            # 价格/数量/单号不动
    assert meta["playbook_instruction_id"] == 5993          # 既有键保留
    assert meta["breakeven_triggered"] is True
    assert meta["exit_intent_id"] == "intent-1"
    assert meta["external_close_race"]["engine_exit_reason"] == "SL_BREAKEVEN"
    assert meta["external_close_race"]["booking_path"] == "position_sync.external_close"


def test_annotation_is_idempotent():
    conn = _conn()
    assert _annotate(conn)
    before = conn.execute("SELECT metadata_json FROM trade_records WHERE id=2032").fetchone()[0]
    assert not _annotate(conn)                              # 已标注 ⇒ 不再写
    after = conn.execute("SELECT metadata_json FROM trade_records WHERE id=2032").fetchone()[0]
    assert before == after


def test_annotation_fails_closed_on_bad_metadata():
    assert not _annotate(_conn({"metadata_json": "{not json"}))


def test_annotation_missing_row():
    assert not _annotate(_conn(None))


def test_recovery_annotates_real_exit_reason(monkeypatch):
    """ACK 收口的同时把引擎真实出场原因写入台账, 供结算方选用。"""
    pl = pl_module()

    def _raise(*args, **kwargs):
        raise ValueError("trade is already closed without this exit receipt")

    monkeypatch.setattr(pl, "_close_trade_record", _raise)
    dual = _FakeDual()
    conn = _conn()
    pl._book_playbook_exit_result(dual, _book_result(), conn=conn)
    meta = json.loads(conn.execute(
        "SELECT metadata_json FROM trade_records WHERE id=2032").fetchone()[0])
    assert meta["external_close_race"]["engine_exit_reason"] == "SL_BREAKEVEN"
    assert meta["exit_intent_id"] == "intent-1"
    assert dual.acked


def _disk_recovery(tmp_path, monkeypatch):
    pl = pl_module()
    path = tmp_path / "closed_trade.db"
    seed = _conn()
    seed.commit()
    with sqlite3.connect(path) as target:
        seed.backup(target)
        target.execute("ALTER TABLE trade_records ADD COLUMN exit_reason TEXT")
        target.execute("UPDATE trade_records SET exit_reason='external_close'")
    seed.close()

    def already_closed(*args, **kwargs):
        raise ValueError("trade is already closed without this exit receipt")

    monkeypatch.setattr(pl, "_close_trade_record", already_closed)
    result = _book_result()
    result["owner"]["db_path"] = str(path)
    return pl, path, result


def test_owned_recovery_annotation_is_durable_before_ack(tmp_path, monkeypatch):
    pl, path, result = _disk_recovery(tmp_path, monkeypatch)

    class DurableAck(_FakeDual):
        def acknowledge_close(self, intent_id, receipt):
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as reader:
                reason, raw = reader.execute(
                    "SELECT exit_reason,metadata_json FROM trade_records WHERE id=2032"
                ).fetchone()
            assert reason == "external_close"
            assert json.loads(raw)["exit_intent_id"] == intent_id
            return super().acknowledge_close(intent_id, receipt)

    dual = DurableAck()
    assert pl._book_playbook_exit_result(dual, result) == 0
    assert pl._book_playbook_exit_result(dual, result) == 0
    with sqlite3.connect(path) as reader:
        meta = json.loads(reader.execute(
            "SELECT metadata_json FROM trade_records WHERE id=2032"
        ).fetchone()[0])
    assert meta["playbook_instruction_id"] == 5993
    assert meta["external_close_race"]["engine_exit_reason"] == "SL_BREAKEVEN"
    assert len(dual.acked) == 2


def test_caller_owned_recovery_is_durable_without_committing_caller_transaction(tmp_path, monkeypatch):
    pl, path, result = _disk_recovery(tmp_path, monkeypatch)
    conn = sqlite3.connect(path)
    try:
        class DurableAck(_FakeDual):
            def acknowledge_close(self, intent_id, receipt):
                with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as reader:
                    raw = reader.execute(
                        "SELECT metadata_json FROM trade_records WHERE id=2032"
                    ).fetchone()[0]
                assert json.loads(raw)["exit_intent_id"] == intent_id
                return super().acknowledge_close(intent_id, receipt)

        dual = DurableAck()
        assert pl._book_playbook_exit_result(dual, result, conn=conn) == 0
        # 调用方自己的未提交业务不受独立恢复事务影响。
        conn.execute("CREATE TABLE caller_scratch (value TEXT)")
        conn.execute("INSERT INTO caller_scratch VALUES ('rollback-me')")
        assert conn.in_transaction
        conn.rollback()
        meta = json.loads(conn.execute(
            "SELECT metadata_json FROM trade_records WHERE id=2032"
        ).fetchone()[0])
        assert meta["exit_intent_id"] == "intent-1"
        assert meta["external_close_race"]["engine_exit_reason"] == "SL_BREAKEVEN"
        assert conn.execute("SELECT value FROM caller_scratch").fetchall() == []
    finally:
        conn.close()


def test_annotation_commit_failure_does_not_ack_or_log_success(tmp_path, monkeypatch, caplog):
    pl, path, result = _disk_recovery(tmp_path, monkeypatch)
    original_connect = sqlite3.connect

    class FailedCommit(sqlite3.Connection):
        def commit(self):
            raise sqlite3.OperationalError("fixture commit failure")

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: original_connect(
        *a, **dict(kw, factory=FailedCommit)))
    dual = _FakeDual()
    with caplog.at_level("INFO"), pytest.raises(sqlite3.OperationalError, match="fixture commit failure"):
        pl._book_playbook_exit_result(dual, result)
    assert dual.acked == []
    assert "外部对账竞态已标注真实出场机制" not in caplog.text
    with original_connect(path) as reader:
        meta = json.loads(reader.execute(
            "SELECT metadata_json FROM trade_records WHERE id=2032"
        ).fetchone()[0])
    assert "exit_intent_id" not in meta


def _partial_recovery_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE trade_records (id INTEGER PRIMARY KEY, symbol TEXT, direction TEXT,"
        "quantity REAL, exit_price REAL, close_futu_order_id TEXT, metadata_json TEXT,"
        "realized_pnl REAL, entry_price REAL, entry_time TEXT, source_type TEXT,"
        "futu_order_id TEXT, exit_time TEXT)"
    )
    state = {
        "events": [{"intent_id": "trim-10", "qty": 10.0, "filled_price": 101.0,
                    "gross_pnl": 10.0}],
        "completed_totals": {"qty": 10.0, "gross": 10.0, "exit_notional": 1010.0},
    }
    conn.execute(
        "INSERT INTO trade_records VALUES (2032,'US.FCX','LONG',17,?,?,?,24,100,?,?,?,'2026-12-18')",
        (101.41176470588235, "FINAL-7",
         json.dumps({"playbook_instruction_id": 5993,
                     "overnight_gap_budget_canary": state}),
         "2026-12-18T09:30:00-05:00", "PLAYBOOK_SIM", "ENTRY-17"),
    )
    return conn


def _partial_owner():
    return _owner(
        kind="playbook", db_path=":memory:", symbol="US.FCX", direction="LONG", quantity=7.0, entry_price=100.0,
        entry_time="2026-12-18T09:30:00-05:00", entry_order_id="ENTRY-17",
        source_type="PLAYBOOK_SIM", exit_intent_id="intent-final",
    )


def test_partial_reduction_external_close_full_leg_conservation():
    from app.playbook.pipeline_parts.exit_external_close import (
        _exit_already_booked_with_partials)
    assert _exit_already_booked_with_partials(
        _partial_recovery_conn(), _partial_owner(), price=102.0,
        close_order_id="FINAL-7")


@pytest.mark.parametrize("field,value", [
    ("quantity", 7.0), ("exit_price", 102.0), ("realized_pnl", 14.0),
    ("close_futu_order_id", "OTHER"), ("futu_order_id", "OTHER"),
    ("source_type", "OTHER"),
])
def test_partial_recovery_rejects_broken_conservation(field, value):
    from app.playbook.pipeline_parts.exit_external_close import (
        _exit_already_booked_with_partials)
    conn = _partial_recovery_conn()
    conn.execute(f"UPDATE trade_records SET {field}=? WHERE id=2032", (value,))
    assert not _exit_already_booked_with_partials(
        conn, _partial_owner(), price=102.0, close_order_id="FINAL-7")


def test_partial_recovery_rejects_mismatched_canary_totals():
    from app.playbook.pipeline_parts.exit_external_close import (
        _exit_already_booked_with_partials)
    conn = _partial_recovery_conn()
    raw = conn.execute("SELECT metadata_json FROM trade_records WHERE id=2032").fetchone()[0]
    meta = json.loads(raw)
    meta["overnight_gap_budget_canary"]["completed_totals"]["gross"] = 9.0
    conn.execute("UPDATE trade_records SET metadata_json=? WHERE id=2032",
                 (json.dumps(meta),))
    assert not _exit_already_booked_with_partials(
        conn, _partial_owner(), price=102.0, close_order_id="FINAL-7")


def test_partial_identity_mismatch_recovers_and_acks(monkeypatch):
    pl = pl_module()
    monkeypatch.setattr(pl, "_close_trade_record", lambda *a, **k: (_ for _ in ()).throw(
        ValueError("exit owner immutable entry identity mismatch")))
    result = _book_result()
    result.update(filled_price=102.0, dealt_qty=7.0, futu_order_id="FINAL-7")
    result["owner"] = _partial_owner()
    dual = _FakeDual()

    assert pl._book_playbook_exit_result(dual, result, conn=_partial_recovery_conn()) == 0
    assert [intent for intent, _ in dual.acked] == ["intent-1"]
