"""ask7 (DEB-20261129 §25): shadow_registry._count_samples 复合 distinct 键计数契约.

病灶: `distinct:(date_et,symbol,exit_reason)` 的整串被当单字段名 ⇒ row.get=None ⇒ 恒 0
(磁盘真值 4)。本版仅 `distinct:` 分支解析复合键为字段元组; 标量路径逐字保留。

钉死:
  - 复合键: 按元组去重; 重复元组去重; 缺任一键字段行跳过 (不伪造样本); 坏 JSON/空行跳过;
  - 标量回归: distinct:<field> 行为不变 (含 None 丢弃);
  - 单字段括号 "(date)" 退化标量;
  - 非 .jsonl 路径不经过本分支 (.json 固定键回归, iv_hv 型);
  - 全注册表唯一复合用户 = exit_session_window (契约钉)。
"""
from __future__ import annotations

import json
from dataclasses import replace

from app.playbook import shadow_registry as registry


def _esw_item():
    return next(i for i in registry.REGISTRY if i.id == "exit_session_window")


def _write_jsonl(tmp_path, rel, lines):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _row(date_et, symbol, exit_reason, **extra):
    r = {"date_et": date_et, "symbol": symbol, "exit_reason": exit_reason}
    r.update(extra)
    return json.dumps(r)


def test_esw_count_mode_is_compound_contract():
    """全注册表唯一复合 distinct 用户 (契约钉, 防静默改轴)."""
    item = _esw_item()
    assert item.count_mode == "distinct:(date_et,symbol,exit_reason)"
    compound = [i.id for i in registry.REGISTRY
                if i.count_mode.startswith("distinct:(")]
    assert compound == ["exit_session_window"]


def test_compound_four_rows_four_tuples(tmp_path):
    item = replace(_esw_item(), data_path="data/shadow/x.jsonl")
    _write_jsonl(tmp_path, item.data_path, [
        _row("2026-11-05", "US.ALB", "SL_BREAKEVEN"),
        _row("2026-11-11", "US.NET", "SL_TRAIL_LOCK"),
        _row("2026-11-16", "US.PDD", "SL_TRAIL_LOCK"),
        _row("2026-11-25", "US.BABA", "SL_TRAIL_LOCK"),
    ])
    assert registry._count_samples(item, tmp_path) == 4


def test_compound_duplicate_tuples_dedup(tmp_path):
    """同 (date,symbol,reason) 多行 = 1 样本; 不同 reason 同日同票 = 2."""
    item = replace(_esw_item(), data_path="data/shadow/x.jsonl")
    _write_jsonl(tmp_path, item.data_path, [
        _row("2026-11-05", "US.ALB", "SL_BREAKEVEN"),
        _row("2026-11-05", "US.ALB", "SL_BREAKEVEN"),
        _row("2026-11-05", "US.ALB", "SL_TRAIL_LOCK"),
        _row("2026-11-06", "US.ALB", "SL_BREAKEVEN"),
        _row("2026-11-06", "US.ALB", "SL_BREAKEVEN"),
    ])
    assert registry._count_samples(item, tmp_path) == 3


def test_compound_missing_field_row_skipped(tmp_path):
    """缺任一键字段 ⇒ 跳过不伪造样本 (None 元组不入计数)."""
    item = replace(_esw_item(), data_path="data/shadow/x.jsonl")
    _write_jsonl(tmp_path, item.data_path, [
        _row("2026-11-05", "US.ALB", "SL_BREAKEVEN"),
        json.dumps({"date_et": "2026-11-06", "symbol": "US.NET"}),  # 缺 exit_reason
        json.dumps({"date_et": "2026-11-07", "exit_reason": "SL_TRAIL_LOCK"}),  # 缺 symbol
    ])
    assert registry._count_samples(item, tmp_path) == 1


def test_compound_bad_json_and_blank_lines_skipped(tmp_path):
    item = replace(_esw_item(), data_path="data/shadow/x.jsonl")
    _write_jsonl(tmp_path, item.data_path, [
        _row("2026-11-05", "US.ALB", "SL_BREAKEVEN"),
        "{not json",
        "",
        "   ",
        _row("2026-11-11", "US.NET", "SL_TRAIL_LOCK"),
    ])
    assert registry._count_samples(item, tmp_path) == 2


def test_scalar_distinct_regression(tmp_path):
    """标量 distinct:date 行为逐字不变 (去重 + None 丢弃)."""
    item = replace(_esw_item(), data_path="data/shadow/x.jsonl",
                   count_mode="distinct:date")
    _write_jsonl(tmp_path, item.data_path, [
        json.dumps({"date": "2026-11-05"}),
        json.dumps({"date": "2026-11-05"}),
        json.dumps({"date": "2026-11-06"}),
        json.dumps({"date": None}),
        json.dumps({"other": 1}),
    ])
    assert registry._count_samples(item, tmp_path) == 2


def test_single_field_paren_degrades_to_scalar(tmp_path):
    item = replace(_esw_item(), data_path="data/shadow/x.jsonl",
                   count_mode="distinct:(date)")
    _write_jsonl(tmp_path, item.data_path, [
        json.dumps({"date": "2026-11-05"}),
        json.dumps({"date": "2026-11-05"}),
        json.dumps({"date": "2026-11-06"}),
    ])
    assert registry._count_samples(item, tmp_path) == 2


def test_non_jsonl_path_uses_json_fixed_key_branch(tmp_path):
    """iv_hv 型 .json 固定键扫描不经过 distinct 分支 (模拟伪影回归钉)."""
    iv = next(i for i in registry.REGISTRY if i.id == "futu_channel_iv_hv")
    item = replace(iv, data_path="data/shadow/x.json")
    p = tmp_path / item.data_path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"n": 317}), encoding="utf-8")
    assert iv.count_mode == "distinct:collected_at"
    assert registry._count_samples(item, tmp_path) == 317
