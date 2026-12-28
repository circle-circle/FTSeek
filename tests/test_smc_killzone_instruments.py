"""SMC/killzone 只读仪器的净额与完整 RTH 边界。"""
import json
from datetime import datetime, timedelta

from scripts import smc_killzone_audit as audit
from scripts import sweep_reclaim_power as power
from scripts import sweep_reclaim_screen as screen


def _bars(day, count, *, event=False):
    start = datetime.fromisoformat(f"{day}T09:30:00")
    rows = []
    for i in range(count):
        stamp = (start + timedelta(minutes=i)).isoformat()
        if event:
            # H=105/L=95 的前日水平会被同时上下扫过并收回。
            rows.append([stamp, 100.0, 106.0, 94.0, 104.0])
        else:
            rows.append([stamp, 100.0, 105.0, 95.0, 100.0])
    return rows


def _write_symbol(tmp_path, previous_count):
    (tmp_path / "US_TEST.json").write_text(
        json.dumps(
            _bars("2026-11-27", previous_count)
            + _bars("2026-11-30", 100, event=True)
        ),
        encoding="utf-8",
    )


def test_net_basis_never_turns_unknown_fees_into_zero():
    assert audit._net_usd({"pnl_net": 3, "realized_pnl": 5, "fees_est": 2}) == 3
    assert audit._net_usd({"pnl_net": None, "realized_pnl": 5, "fees_est": 2}) == 3
    assert audit._net_usd({"pnl_net": None, "realized_pnl": 5, "fees_est": None}) is None
    assert audit._net_usd({"pnl_net": None, "realized_pnl": None, "fees_est": 0}) is None


def test_half_day_previous_rth_is_excluded_from_both_instruments(tmp_path, monkeypatch, capsys):
    _write_symbol(tmp_path, previous_count=210)
    monkeypatch.setattr(screen, "BARS", str(tmp_path))
    monkeypatch.setattr(power, "BARS", str(tmp_path))

    events, _ = screen._scan(placebo=False)
    assert events == []
    power.main()
    assert "事件 上=0 下=0 合计=0" in capsys.readouterr().out


def test_complete_previous_rth_still_produces_preregistered_events(tmp_path, monkeypatch):
    _write_symbol(tmp_path, previous_count=390)
    monkeypatch.setattr(screen, "BARS", str(tmp_path))

    events, _ = screen._scan(placebo=False)
    assert [event[2] for event in events] == ["up", "dn"]
