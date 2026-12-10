"""D4 低风险工程项等价回归 (2026-12-11, DEB-20261210-netcap-speedup §5.2 D4, 用户授权).

① late_fill_evidence._tail_rows 反向字节窗 vs 原 deque 全迭代: 逐行等价
   (尾换行/无尾换行/空行/CRLF/坏UTF-8/跨64KB块边界/limit边界)。
② 三影子账本去重缓存 vs 原版 (钉死 SHA b7a08b06b): 返回值+落盘字节逐次全等,
   含坏行跳过/空event_id/外部写入失效/批量append。
声明性差异 (非判定): 坏行告警现为全量计数 (原早退路径可能少报), 去重判定不变。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from collections import deque
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ORIG_SHA = "b7a08b06b25c99408854b1bdc4f033718705b02d"  # D4 前基线 (kimi 要求钉死防自对拍)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def orig_modules(tmp_path_factory):
    d = tmp_path_factory.mktemp("d4_orig")
    mods = {}
    for rel in ("app/playbook/late_fill_evidence.py",
                "app/playbook/eth_held_exit_shadow.py",
                "app/playbook/conflict_shadow.py",
                "app/playbook/true_reverse_shadow.py"):
        p = d / Path(rel).name
        p.write_text(subprocess.run(
            ["git", "show", f"{ORIG_SHA}:{rel}"],
            cwd=ROOT, capture_output=True, text=True, check=True).stdout)
        mods[Path(rel).stem] = _load(f"orig_{Path(rel).stem}", p)
    return mods


def _legacy_tail_rows(path, limit):
    try:
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8") as handle:
            tail = deque(handle, maxlen=limit)
        rows = []
        for line in tail:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except Exception:
                continue
            if isinstance(parsed, dict):
                rows.append(parsed)
        return rows
    except Exception:
        return []  # 原 _tail_rows 外层降级 (坏 UTF-8 全文 decode 失败 → [])


@pytest.mark.parametrize("n_lines,trailing_nl,crlf,limit", [
    (0, True, False, 4000), (1, True, False, 4000), (5, False, False, 4000),
    (5, True, False, 3), (5, False, False, 3), (5, True, True, 3),
    (100, True, False, 100), (100, False, False, 99),
    (5000, True, False, 4000),  # 跨 64KB 块边界
])
def test_tail_rows_equivalent_to_legacy_deque(tmp_path, n_lines, trailing_nl, crlf, limit):
    from app.playbook import late_fill_evidence as new
    p = tmp_path / "ledger.jsonl"
    eol = "\r\n" if crlf else "\n"
    lines = [json.dumps({"i": i, "x": "值" * (i % 7)}) for i in range(n_lines)]
    if n_lines:
        text = eol.join(lines) + (eol if trailing_nl else "")
        p.write_bytes(text.encode("utf-8"))
    else:
        p.write_bytes(b"")
    assert new._tail_rows(p, limit) == _legacy_tail_rows(p, limit)


def test_tail_rows_blank_and_bad_lines(tmp_path):
    from app.playbook import late_fill_evidence as new
    p = tmp_path / "ledger.jsonl"
    p.write_text('{"a":1}\n\n{bad json\n{"b":2}\n   \n', encoding="utf-8")
    assert new._tail_rows(p, 4000) == _legacy_tail_rows(p, 4000)
    assert new._tail_rows(p, 2) == _legacy_tail_rows(p, 2)


def test_tail_rows_missing_file(tmp_path):
    from app.playbook import late_fill_evidence as new
    assert new._tail_rows(tmp_path / "nope.jsonl") == []


def test_tail_rows_multibyte_across_64k_boundary(tmp_path):
    """kimi 反例①: 多字节字符精确跨 64KB 块首 (整文件读修复后钉死)."""
    from app.playbook import late_fill_evidence as new
    p = tmp_path / "ledger.jsonl"
    target = json.dumps({"ok": 1, "zh": "中文值"}, ensure_ascii=False)
    zh_offset = target.encode("utf-8").index("中".encode("utf-8"))
    filler = json.dumps({"pad": "x" * 60})
    body = "\n".join([filler] * 900)
    need = 65534 - zh_offset - 1  # body 字节数: 使 "中" 起于 65534, 跨 65536 块界
    pad_len = need - len(body.encode("utf-8")) - 1
    assert pad_len > 11
    body += "\n" + '{"pad": "' + "x" * (pad_len - 11) + '"}'
    assert len(body.encode("utf-8")) == need
    text = body + "\n" + target + "\n"
    raw = text.encode("utf-8")
    assert raw[65534:65537] == "中".encode("utf-8")  # 精确压界
    p.write_bytes(raw)
    assert new._tail_rows(p, 2) == _legacy_tail_rows(p, 2)
    assert new._tail_rows(p, 4000) == _legacy_tail_rows(p, 4000)


def test_tail_rows_bad_utf8_before_window_both_degrade(tmp_path):
    """kimi 反例①b: 坏 UTF-8 在尾窗前 — 原版全文 decode 失败→[], 新版必须同."""
    from app.playbook import late_fill_evidence as new
    p = tmp_path / "ledger.jsonl"
    good = (json.dumps({"ok": 2}) + "\n") * 5000
    p.write_bytes(b"\xff\xfe bad bytes\n" + good.encode("utf-8"))
    assert new._tail_rows(p, 4000) == _legacy_tail_rows(p, 4000) == []


@pytest.mark.parametrize("mod_name,func", [
    ("eth_held_exit_shadow", "append_event"),
    ("conflict_shadow", "append_event"),
])
def test_append_event_equal_length_rewrite_race(tmp_path, orig_modules, mod_name, func):
    """kimi 反例②: 扫描后外部等长重写 (a→z), 缓存不得把已不存在的 a 误判重复."""
    orig = orig_modules[mod_name]
    new = _load(f"new_{mod_name}_race", ROOT / "app" / "playbook" / f"{mod_name}.py")
    new._DEDUP_CACHE.clear()
    po, pn = tmp_path / "o.jsonl", tmp_path / "n.jsonl"
    assert getattr(orig, func)(_event("a"), po) is True
    assert getattr(new, func)(_event("a"), pn) is True
    assert getattr(new, func)(_event("a"), pn) is False  # 二次调用建热缓存 (kimi: 首 append 后无缓存)
    # 外部等长重写: event_id a → z (字节数相同)
    for p in (po, pn):
        p.write_text(p.read_text().replace('"a"', '"z"'), encoding="utf-8")
    ro = getattr(orig, func)(_event("a"), po)
    rn = getattr(new, func)(_event("a"), pn)
    assert ro == rn is True  # a 已不存在, 必须可追加
    assert po.read_bytes() == pn.read_bytes()
    # z 现在存在 → 两版都拒
    assert getattr(orig, func)(_event("z"), po) is False
    assert getattr(new, func)(_event("z"), pn) is False


def test_append_events_equal_length_rewrite_race(tmp_path, orig_modules):
    orig = orig_modules["true_reverse_shadow"]
    new = _load("new_true_reverse_race", ROOT / "app/playbook/true_reverse_shadow.py")
    new._DEDUP_CACHE.clear()
    po, pn = tmp_path / "o.jsonl", tmp_path / "n.jsonl"
    assert orig.append_events([_event("a")], po) == (1, 0)
    assert new.append_events([_event("a")], pn) == (1, 0)
    assert new.append_events([_event("a")], pn) == (0, 1)  # 建热缓存
    for p in (po, pn):
        p.write_text(p.read_text().replace('"a"', '"z"'), encoding="utf-8")
    assert orig.append_events([_event("a")], po) == \
           new.append_events([_event("a")], pn) == (1, 0)
    assert po.read_bytes() == pn.read_bytes()


def _event(eid, payload="x"):
    return {"event_id": eid, "payload": payload}


@pytest.mark.parametrize("mod_name,func", [
    ("eth_held_exit_shadow", "append_event"),
    ("conflict_shadow", "append_event"),
])
def test_append_event_parity_with_external_writes(tmp_path, orig_modules, mod_name, func):
    orig = orig_modules[mod_name]
    new = _load(f"new_{mod_name}", ROOT / "app" / "playbook" / f"{mod_name}.py")
    new._DEDUP_CACHE.clear()
    po, pn = tmp_path / "o.jsonl", tmp_path / "n.jsonl"
    seq = [_event("e1"), _event("e2"), _event("e1"), _event(""), _event("e3"),
           _event("e2"), _event("e4")]
    for i, ev in enumerate(seq):
        ro = getattr(orig, func)(ev, po)
        rn = getattr(new, func)(ev, pn)
        assert ro == rn, (i, ev)
        assert po.read_bytes() == pn.read_bytes(), i
        if i == 3:  # 外部写入者追加 (缓存必须失效)
            ext = json.dumps(_event("ext-1"), ensure_ascii=False, sort_keys=True) + "\n"
            po.open("a").write(ext); pn.open("a").write(ext)
        if i == 5:  # 外部写入重复 id (缓存不得掩蔽)
            ext = json.dumps(_event("e6"), ensure_ascii=False, sort_keys=True) + "\n"
            po.open("a").write(ext); pn.open("a").write(ext)
            ro = getattr(orig, func)(_event("e6"), po)
            rn = getattr(new, func)(_event("e6"), pn)
            assert ro == rn is False
    # 坏行夹具
    pb_o, pb_n = tmp_path / "bo.jsonl", tmp_path / "bn.jsonl"
    bad = '{"event_id": "b1"}\n{bad json\n{"event_id": "b2"}\n'
    pb_o.write_text(bad); pb_n.write_text(bad)
    for eid in ("b1", "b3", "b2", "b3"):
        assert getattr(orig, func)(_event(eid), pb_o) == getattr(new, func)(_event(eid), pb_n)
        assert pb_o.read_bytes() == pb_n.read_bytes()


def test_append_events_batch_parity(tmp_path, orig_modules):
    orig = orig_modules["true_reverse_shadow"]
    new = _load("new_true_reverse", ROOT / "app/playbook/true_reverse_shadow.py")
    new._DEDUP_CACHE.clear()
    po, pn = tmp_path / "o.jsonl", tmp_path / "n.jsonl"
    batches = [
        [_event("a"), _event("b"), _event("a")],
        [_event("b"), _event("c")],
        [],
        [_event("d"), _event("")],
    ]
    for i, batch in enumerate(batches):
        assert orig.append_events(batch, po) == new.append_events(batch, pn), i
        assert po.read_bytes() == pn.read_bytes(), i
        if i == 1:
            ext = json.dumps(_event("ext"), ensure_ascii=False, sort_keys=True) + "\n"
            po.open("a").write(ext); pn.open("a").write(ext)
            assert orig.append_events([_event("ext")], po) == \
                   new.append_events([_event("ext")], pn) == (0, 1)
    # 坏行
    pb_o, pb_n = tmp_path / "bo.jsonl", tmp_path / "bn.jsonl"
    bad = '{"event_id": "z1"}\n{bad\n'
    pb_o.write_text(bad); pb_n.write_text(bad)
    assert orig.append_events([_event("z1"), _event("z2")], pb_o) == \
           new.append_events([_event("z1"), _event("z2")], pb_n)
    assert pb_o.read_bytes() == pb_n.read_bytes()