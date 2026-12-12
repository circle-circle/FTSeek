"""DA 研报年龄影子：默认动态窗口与空窗 fail-loud 契约。"""
import datetime as dt
import json
import sys

import pytest

from scripts import deb20261210_da_research_age_shadow as m


def _analysis(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "symbol": "US.TEST", "action": "SKIP", "_llm_output": {},
        "sentiment": {"research_reports": []},
    }))


def test_scan_uses_documented_half_open_window(tmp_path):
    _analysis(tmp_path / "2026-12-10" / "US.TEST.json")
    _analysis(tmp_path / "2026-12-11" / "US.TEST.json")
    out = m.scan(str(tmp_path), "2026-12-10", "2026-12-11")
    assert out["days"] == 1 and out["analyses"] == 1
    assert list(out["by_day"]) == ["2026-12-10"]


def test_default_end_covers_current_et_day():
    expected = dt.datetime.now(m.ET).date() + dt.timedelta(days=1)
    assert m._default_end_exclusive() == expected.isoformat()


def test_empty_window_fails_instead_of_zero_percent(tmp_path):
    with pytest.raises(ValueError, match="空窗/零分析"):
        m.scan(str(tmp_path), "2026-12-10", "2026-12-10")


def test_main_empty_window_writes_no_report(tmp_path, monkeypatch):
    out = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", [
        "probe", "--ckpt", str(tmp_path / "empty"),
        "--from", "2026-12-10", "--to", "2026-12-10", "--out", str(out),
    ])
    with pytest.raises(SystemExit) as exc:
        m.main()
    assert exc.value.code == 2 and not out.exists()
