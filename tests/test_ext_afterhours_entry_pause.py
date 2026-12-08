"""盘后新开仓暂停闸契约测试 (DEB-20261205 §18 R1)。

钉死: ①盘后+开关开 ⇒ 下单口短路、不落券商、留审计 ②盘前不受开关影响 ③开关关 ⇒ 旧行为。
"""
import contextlib
import json

import scripts.extended_hours_entry_executor as ex


def _stub_passthrough(monkeypatch):
    """放行路径打桩: 账户锁与下单口都不真跑。"""
    import app.risk.sim_entry_budget as budget

    @contextlib.contextmanager
    def _guard(_env):
        yield None

    monkeypatch.setattr(budget, "sim_entry_account_guard", _guard)
    calls = []

    def _locked(symbol, qty, price, session, chg, vol, earn, dry, **kw):
        calls.append({"symbol": symbol, "session": session, "side": kw.get("side")})
        return {"ok": True, "symbol": symbol, "session": session}

    monkeypatch.setattr(ex, "_execute_account_locked", _locked)
    return calls


def test_afterhours_pause_blocks_order_and_audits(monkeypatch, tmp_path):
    monkeypatch.setattr(ex, "AFTERHOURS_NEW_ENTRY_PAUSE", True)
    monkeypatch.setattr(ex, "AUDIT", tmp_path / "audit.jsonl")
    calls = _stub_passthrough(monkeypatch)
    r = ex._execute("US.AMD", 10, 490.99, "afterhours", 7.18, 1000, {}, False,
                    gate_mode="research_momentum")
    assert r["ok"] is False and r["skip"] == "afterhours_new_entry_paused"
    assert calls == [], "暂停时不得进入下单口"
    rows = [json.loads(l) for l in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["symbol"] == "US.AMD"
    assert rows[0]["session"] == "afterhours" and rows[0]["side"] == "LONG"


def test_premarket_unaffected_by_pause(monkeypatch):
    monkeypatch.setattr(ex, "AFTERHOURS_NEW_ENTRY_PAUSE", True)
    calls = _stub_passthrough(monkeypatch)
    r = ex._execute("US.SNOW", 5, 312.0, "premarket", 4.0, 1000, {}, False, side="SHORT")
    assert r["ok"] is True
    assert calls == [{"symbol": "US.SNOW", "session": "premarket", "side": "SHORT"}]


def test_pause_off_keeps_old_behaviour(monkeypatch):
    monkeypatch.setattr(ex, "AFTERHOURS_NEW_ENTRY_PAUSE", False)
    calls = _stub_passthrough(monkeypatch)
    r = ex._execute("US.AMD", 10, 490.99, "afterhours", 7.18, 1000, {}, False)
    assert r["ok"] is True and len(calls) == 1
