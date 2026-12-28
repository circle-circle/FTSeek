"""修尺子批钉子 (2026-09-06, ADR-038 续; 用户裁「需要」→ 三项尺子改动)。

病灶 (本轮实测三处, 全部是"数字看着正常但仪器在说谎"):
  ① **美元口径跨 sizing 断点不可比**: 2026-08-06 三提交 (8b81f4dc 单笔上限 4%→6% /
     8e281cd3 BUY 仓位因子 0.5→1.0 / e889b6b5 删重复 max_position_pct 键) 使名义额中位
     $3,307→$5,737 (8/7 一步跳), 而每笔佣金几乎不变 ($4.14→$4.21) → "净 $/笔从 −$2.03
     变 +$8.79" 里混着"注下大了 2.5 倍"。治法: bps of notional 与美元口径**并列**输出。
  ② **G4 回撤腿永久免检**: 旧码读 capital_state 逐行算峰谷, 但该表是单行状态表
     (UNIQUE INDEX idx_capital_state_trade_env, app/risk/capital_safety.py:741 + 建表即
     DELETE 非最大 id 行 :733) → 窗口内恒 1 行 → max_drawdown_pct 恒 0.0 且 ok=True。
     治法: 从 trade_records 出场日记账重建权益曲线, 锚定 capital_state.current_equity
     (与 app/risk/absolute_circuit_breaker.py::_restore_from_db 同源, 不造平行层)。
  ③ **同口径时序缺失**: trigger_gate_history.jsonl 10 行的 since 随 --days 30 滚动
     (6/19,7/1,7/8,7/15,7/22,7/29,8/5,8/7…), 于是"缺口 4.955→0.703 收窄"其实是窗口起点
     在动; render 里写的"持续 ≥2 周"判据零留痕。治法: 冻结 ANCHOR_SINCE 锚点块 +
     generated_at (带时区) + 连续观测计数。

本文件钉住的语义:
  Ⓐ bps 算式的**量纲契约** (毛 − 费 = 净 恒等; 分母是名义额, 不是 quantity);
  Ⓑ SQL 侧 (okr_status) 与 Python 侧 (exit_scorecard) 两把尺子**必须同值** —
     钉死本轮实犯的 `/` `*` 左结合优先级事故 (裸写 pnl/entry_price*quantity 被解析成
     (pnl/entry_price)*quantity, bps 炸到 +1.5e6);
  Ⓒ 取样面一致 (未结算净额的行不得计入 n, 否则 n 与均值的真实样本数不符);
  Ⓓ **不可测 ≠ 0**: 无样本/无锚点/日聚类<3/零方差 一律 None, 不得静默变成 PASS;
  Ⓔ 按日聚类是**等权日** (成交多的日子不得主导统计量, 宪章第9律);
  Ⓕ 回撤单位是**正百分点**且终点与权威权益对齐 (capital_state 入库是带符号分数,
     量纲不同, 只作交叉校验不得混用);
  Ⓖ 锚点是判据的一部分: 滚动窗口的 history 行不得混进"持续≥2周"计数。

回滚: 删本文件 + revert 对应提交即可, 零生产代码依赖 (三个脚本均为只读报表)。
"""
import importlib.util
import math
import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


esc = _load("exit_scorecard_under_test", "scripts/exit_scorecard.py")
tgr = _load("trigger_gate_report_under_test", "scripts/trigger_gate_report.py")

_OKR_SRC = (PROJECT_ROOT / "scripts" / "okr_status.py").read_text(encoding="utf-8")

# 合成样本: quantity 故意 ≠ 1 —— 优先级事故在 quantity=1 时**完全隐形**, 只有不等 1 才暴露。
#   (trade_date, entry_price, quantity, realized_pnl, fees_est, pnl_net)
_ROWS = [
    ("2026-08-10", 100.0, 10, 10.0, 1.0, 9.0),      # notional 1000 → 毛 +100bps 费 10bps 净 +90bps
    ("2026-08-11", 50.0, 100, -25.0, 5.0, -30.0),   # notional 5000 → 毛 −50bps  费 10bps 净 −60bps
    ("2026-08-12", 200.0, 0, 999.0, 1.0, 998.0),    # notional 0    → 必须被 guard 剔除
    ("2026-08-13", 100.0, 10, None, 1.0, None),     # 未结算        → 必须被 guard 剔除
]


def _rows_as_dicts():
    out = []
    for d, px, qty, gross, fee, net in _ROWS:
        out.append({"date": d, "gross": gross, "net": net, "fee": fee or 0.0,
                    "notional": (px * qty) if (px is not None and qty is not None) else None})
    return out


def _okr_bps_aggregates():
    """从 okr_status.py 源码里抽出真实的 bps 聚合表达式并解析 f-string 占位符。

    不复制一份 SQL 到测试里 —— 复制就等于测不到源头的量纲事故。
    """
    net = re.search(r'^_NET = "(.+?)"$', _OKR_SRC, re.M).group(1)
    notional = re.search(r'^_NOTIONAL = "(.+?)"$', _OKR_SRC, re.M).group(1)
    guard = (re.search(r'^_BPS_GUARD = f"(.+?)"$', _OKR_SRC, re.M).group(1)
             .replace("{_NOTIONAL}", notional))
    aggs = {}
    for key in ("cnt_bps", "gross_bps", "fee_bps", "net_bps", "avg_notional"):
        m = re.search(rf"^\s*(.+?)\s+as {key},?$", _OKR_SRC, re.M)
        assert m, f"okr_status.py 里找不到 {key} 聚合 — 尺子被删了?"
        aggs[key] = (m.group(1).replace("{_BPS_GUARD}", guard)
                     .replace("{_NOTIONAL}", notional).replace("{_NET}", net))
    return aggs, notional


def _mk_db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE trade_records (
        trade_date TEXT, entry_price REAL, quantity REAL,
        realized_pnl REAL, fees_est REAL, pnl_net REAL)""")
    con.executemany("INSERT INTO trade_records VALUES (?,?,?,?,?,?)", _ROWS)
    return con


# ══════════════════════ Ⓐ/Ⓒ bps 量纲契约 ══════════════════════

def test_size_normalized_identity_gross_minus_fee_equals_net():
    sn = esc.size_normalized(_rows_as_dicts(), 15.0)
    assert sn["n"] == 2, "notional=0 与未结算行必须被剔除, 只剩两笔可算"
    assert sn["gross_bps"] == 25.0     # mean(+100, −50)
    assert sn["fee_bps"] == 10.0       # mean(10, 10)
    assert sn["net_bps"] == 15.0       # mean(+90, −60)
    assert round(sn["gross_bps"] - sn["fee_bps"], 6) == sn["net_bps"], "毛 − 费 = 净 必须恒等"
    assert sn["unit"].startswith("bps of notional")


def test_size_normalized_denominator_is_notional_not_quantity():
    """量纲钉: 分母必须是名义额。若误用 quantity 或漏括号, 本例立刻炸 (qty=10/100)。"""
    sn = esc.size_normalized(_rows_as_dicts(), 15.0)
    assert abs(sn["gross_bps"]) < 1000, f"bps 数量级异常 ({sn['gross_bps']}) — 分母量纲错了"
    single = esc.size_normalized([{"date": "d", "gross": 10.0, "net": 9.0, "fee": 1.0,
                                   "notional": 1000.0}], 15.0)
    assert single["gross_bps"] == 100.0, "1000 名义额上赚 10 元 = 100bps (=1%)"


def test_size_normalized_unmeasurable_is_none_not_zero():
    """Ⓓ 不可测 ≠ 0: 空样本必须 n=0 + note, 不得输出 0.0bps 让人读成"打平"。"""
    empty = esc.size_normalized([], 15.0)
    assert empty["n"] == 0 and "gross_bps" not in empty and empty.get("note")
    bad = esc.size_normalized([{"date": "d", "gross": 5.0, "net": 5.0, "fee": 0.0,
                                "notional": 0}], 15.0)
    assert bad["n"] == 0
    unsettled = esc.size_normalized([{"date": "d", "gross": None, "net": None, "fee": 1.0,
                                      "notional": 1000.0}], 15.0)
    assert unsettled["n"] == 0, "净额未结算的行不得计入 n (取样面与 SQL guard 必须同面)"


def test_size_normalized_slip_haircut_is_roundtrip_and_flag_follows():
    sn = esc.size_normalized(_rows_as_dicts(), 15.0)
    assert sn["slip_haircut_roundtrip_bps"] == 30.0, "来回 = 2×单边 haircut (RFC-062 门1口径)"
    assert sn["net_bps_after_slip_haircut"] == -15.0
    assert sn["edge_covers_roundtrip_cost"] is False
    rich = esc.size_normalized([{"date": "d", "gross": 100.0, "net": 90.0, "fee": 10.0,
                                 "notional": 1000.0}], 15.0)
    assert rich["net_bps"] == 900.0, "1000 名义额上净赚 90 元 = 900bps (=9%)"
    assert rich["net_bps_after_slip_haircut"] == 870.0
    assert rich["edge_covers_roundtrip_cost"] is True


# ══════════════════════ Ⓑ 两把尺子必须同值 ══════════════════════

def test_okr_sql_bps_equals_python_bps():
    """钉死 `/` `*` 左结合事故: SQL 侧与 Python 侧同一批行必须给出同一个数。"""
    aggs, notional = _okr_bps_aggregates()
    assert notional.startswith("(") and notional.endswith(")"), (
        "_NOTIONAL 必须带括号 — 裸写 entry_price * quantity 会让 `pnl / entry_price * quantity` "
        "被解析成 (pnl/entry_price)*quantity, bps 放大 quantity 倍 (实测炸到 +1.5e6)")
    con = _mk_db()
    row = con.execute("SELECT " + ", ".join(f"{aggs[k]} AS {k}" for k in aggs)
                      + " FROM trade_records").fetchone()
    sn = esc.size_normalized(_rows_as_dicts(), 15.0)
    assert row["cnt_bps"] == sn["n"] == 2
    assert round(row["gross_bps"], 6) == sn["gross_bps"]
    assert round(row["fee_bps"], 6) == sn["fee_bps"]
    assert round(row["net_bps"], 6) == sn["net_bps"]


def test_okr_guard_excludes_unsettled_rows_from_every_mean():
    """Ⓒ 取样面一致: 未结算行既不进 cnt_bps 也不进任何一个均值 (否则费被稀释, 恒等式破)。"""
    aggs, _ = _okr_bps_aggregates()
    con = _mk_db()
    row = con.execute("SELECT " + ", ".join(f"{aggs[k]} AS {k}" for k in aggs)
                      + " FROM trade_records").fetchone()
    assert row["cnt_bps"] == 2
    assert round(row["gross_bps"] - row["fee_bps"], 6) == round(row["net_bps"], 6)
    assert row["avg_notional"] == 3000.0, "avg_notional 同样只算可算行 (1000 与 5000 的均值)"


# ══════════════════════ Ⓔ 按日聚类是等权日 ══════════════════════

def test_day_clustered_t_insufficient_or_degenerate_is_none():
    assert esc._day_clustered_t([1.0, 2.0]) is None, "日聚类 <3 → 不可判, 不得当 0"
    assert esc._day_clustered_t([5.0, 5.0, 5.0]) is None, "零方差 → t 无定义"
    assert esc._day_clustered_t([]) is None


def test_day_clustered_t_weights_days_equally_not_trades():
    """宪章第9律: 一天 100 笔不得压过另一天 1 笔 (先按日取均值, 再对日均值做 t)。"""
    loud = [10.0] * 100 + [-10.0]        # 日1: 均值 +10; 日2: −10; 日3: 0
    daily = [10.0, -10.0, 0.0]
    got = esc._day_clustered_t(daily)
    assert got["day_mean"] == 0.0 and got["n_days"] == 3
    assert abs(got["t"]) < 2.0 and got["distinguishable"] is False
    assert len(loud) == 101              # 逐笔塞进去会得出完全不同的 t — 故必须传日均值


def test_day_clustered_t_known_value_and_significance_gate():
    vals = [10.0, 12.0, 14.0, 16.0]      # mean 13, sd ≈ 2.582 → t = 13/(2.582/2) ≈ 10.07
    got = esc._day_clustered_t(vals)
    assert got["n_days"] == 4
    assert abs(got["t"] - 13.0 / (math.sqrt(sum((v - 13) ** 2 for v in vals) / 3) / 2)) < 0.01
    assert got["distinguishable"] is True
    assert got["mde_80pct"] == round(2.802 * math.sqrt(sum((v - 13) ** 2 for v in vals) / 3) / 2, 2)


# ══════════════════════ Ⓕ G4 回撤重建 ══════════════════════

def test_reconstruct_drawdown_known_curve():
    """锚点(窗口末权益) 1000, 窗口内 −100 再 +50 → 倒推起点 1050, 谷底 950
    → 回撤 (1050−950)/1050 = 9.52% (峰是**窗口内**峰, 不取开户至今)。"""
    events = [("t1", -100.0), ("t2", 50.0)]
    got = esc.reconstruct_max_drawdown(events, 1000.0)
    assert got["equity_end"] == 1000.0, "曲线终点必须与权威权益严格对齐"
    assert got["equity_start"] == 1050.0, "起点 = 锚点 − 窗口净盈亏合计 (1000 − (−50))"
    assert got["n_events"] == 2 and got["n_points"] == 3
    assert got["max_drawdown_pct"] == round(100.0 / 1050.0 * 100.0, 2) == 9.52
    assert got["max_drawdown_pct"] > 0, "单位是**正百分点** (5.0 = 5%), 不是带符号分数"


def test_reconstruct_drawdown_start_is_anchor_minus_window_net():
    events = [("t1", -100.0), ("t2", 50.0)]
    got = esc.reconstruct_max_drawdown(events, 1000.0)
    assert got["equity_start"] == 1000.0 - (-50.0) == 1050.0
    assert got["equity_end"] - got["equity_start"] == -50.0, "曲线净位移 = 窗口净盈亏"


def test_reconstruct_drawdown_peak_is_window_local_and_monotone_rise_is_zero():
    rising = [("t1", 10.0), ("t2", 10.0), ("t3", 10.0)]
    got = esc.reconstruct_max_drawdown(rising, 1030.0)
    assert got["max_drawdown_pct"] == 0.0, "一路上涨 → 零回撤 (不是 None, 不是负数)"
    dd = esc.reconstruct_max_drawdown([("t1", -200.0), ("t2", 100.0)], 1000.0)
    assert dd["max_drawdown_pct"] == round(200.0 / 1100.0 * 100.0, 2), "峰=窗口初 1100, 谷=900"


def test_reconstruct_drawdown_unmeasurable_is_none_not_zero():
    """Ⓓ 核心钉: 旧码在 capital_state 单行时静默返回 0.0 (=免检假绿)。现在必须 None。"""
    assert esc.reconstruct_max_drawdown([], 1000.0) is None, "无出场事件 → 不可测"
    assert esc.reconstruct_max_drawdown([("t1", -5.0)], None) is None, "无权益锚点 → 不可测"
    assert esc.reconstruct_max_drawdown([("t1", -5.0)], 0.0) is None, "锚点 ≤0 → 不可测"
    assert esc.reconstruct_max_drawdown([("t1", -5.0)], -100.0) is None


def test_reconstruct_drawdown_single_row_state_table_cannot_fake_green():
    """② 的反证: 只有一笔出场时也给出真实回撤 (2 个曲线点), 而不是 0.0%。"""
    got = esc.reconstruct_max_drawdown([("t1", -500.0)], 9500.0)
    assert got["n_points"] == 2
    assert got["max_drawdown_pct"] == round(500.0 / 10000.0 * 100.0, 2) == 5.0
    assert got["max_drawdown_pct"] >= 5.0, "5% 阈值线上, ok 腿必须判不过而非免检"


# ══════════════════════ Ⓖ 触发门同口径锚点 ══════════════════════

def test_anchor_is_single_source_of_truth_with_baseline():
    assert tgr.ANCHOR_SINCE == "2026-07-24"
    assert "BASELINE = ANCHOR_SINCE" in (PROJECT_ROOT / "scripts" / "trigger_gate_report.py").read_text(
        encoding="utf-8"), "基线警告与同口径锚点必须共用一个日期 (改锚点=改判据)"


def _hist(tmp_path, docs):
    import json
    p = tmp_path / "trigger_gate_history.jsonl"
    p.write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in docs) + "\n", encoding="utf-8")
    return p


def test_streak_ignores_rolling_window_rows(tmp_path, monkeypatch):
    """Ⓖ 滚动 since 的旧行没有 fixed_anchor → 不得计入 (计入即造假时序)。"""
    monkeypatch.setattr(tgr, "OUT_HISTORY", _hist(tmp_path, [
        {"since": "2026-08-05", "adverse_selection_gap_pct": 2.285, "timestamp": "x"},
        {"since": "2026-08-07", "adverse_selection_gap_pct": 0.703, "timestamp": "y"},
    ]))
    st = tgr._fixed_anchor_streak(1.5, True)
    assert st["n_points"] == 1, "只算当前这一个锚点观测"
    assert st["consecutive_positive_robust"] == 1
    assert st["criterion_ge2_met"] is False


def test_streak_counts_consecutive_anchor_points(tmp_path, monkeypatch):
    monkeypatch.setattr(tgr, "OUT_HISTORY", _hist(tmp_path, [
        {"fixed_anchor": {"adverse_selection_gap_pct": 3.0, "robust_both_directions": True},
         "generated_at": "2026-09-06T06:24:01-04:00"},
        {"fixed_anchor": {"adverse_selection_gap_pct": 2.8, "robust_both_directions": True},
         "generated_at": "2026-09-13T06:24:01-04:00"},
    ]))
    st = tgr._fixed_anchor_streak(2.5, True)
    assert st["n_points"] == 3
    assert st["consecutive_positive_robust"] == 3
    assert st["criterion_ge2_met"] is True, "≥2 个同口径观测点 → '持续≥2周'判据可裁"


def test_streak_breaks_on_negative_or_non_robust(tmp_path, monkeypatch):
    monkeypatch.setattr(tgr, "OUT_HISTORY", _hist(tmp_path, [
        {"fixed_anchor": {"adverse_selection_gap_pct": 3.0, "robust_both_directions": True}},
        {"fixed_anchor": {"adverse_selection_gap_pct": -0.4, "robust_both_directions": True}},
        {"fixed_anchor": {"adverse_selection_gap_pct": 2.0, "robust_both_directions": True}},
    ]))
    st = tgr._fixed_anchor_streak(1.0, False)
    assert st["consecutive_positive_robust"] == 0, "缺口为正但不双向稳健 → 连续计数断开"
    assert st["criterion_ge2_met"] is False
    st2 = tgr._fixed_anchor_streak(1.0, True)
    assert st2["consecutive_positive_robust"] == 2, "从尾部往前数, 遇到负缺口即停"


def test_streak_collapses_same_day_runs(tmp_path, monkeypatch):
    """判据要的是**时间跨度**, 不是运行次数: 同日重跑不得凑够 2 个点假满足"持续≥2周"。"""
    monkeypatch.setattr(tgr, "OUT_HISTORY", _hist(tmp_path, [
        {"fixed_anchor": {"adverse_selection_gap_pct": 3.0, "robust_both_directions": True},
         "generated_at": "2026-09-06T06:24:01-04:00"},
        {"fixed_anchor": {"adverse_selection_gap_pct": 2.9, "robust_both_directions": True},
         "generated_at": "2026-09-06T17:50:00-04:00"},
    ]))
    st = tgr._fixed_anchor_streak(2.859, True, at="2026-09-06T18:10:00-04:00")
    assert st["n_points"] == 1, "同日三次运行 → 只算 1 个观测点"
    assert st["consecutive_positive_robust"] == 1
    assert st["criterion_ge2_met"] is False
    assert st["points"][-1]["gap_pct"] == 2.859, "同日保留最后一次 (最新值)"


def test_streak_requires_distinct_days_to_meet_criterion(tmp_path, monkeypatch):
    monkeypatch.setattr(tgr, "OUT_HISTORY", _hist(tmp_path, [
        {"fixed_anchor": {"adverse_selection_gap_pct": 3.0, "robust_both_directions": True},
         "generated_at": "2026-09-06T06:24:01-04:00"},
    ]))
    st = tgr._fixed_anchor_streak(2.9, True, at="2026-09-13T06:24:01-04:00")
    assert st["n_points"] == 2
    assert st["criterion_ge2_met"] is True, "两个**不同日**的锚点观测 → 判据可裁"


def test_streak_survives_missing_or_corrupt_history(tmp_path, monkeypatch):
    monkeypatch.setattr(tgr, "OUT_HISTORY", tmp_path / "nope.jsonl")
    st = tgr._fixed_anchor_streak(1.0, True)
    assert st["n_points"] == 1 and st["criterion_ge2_met"] is False
    assert st["history_rows_skipped_bad_json"] == 0 and st["history_error"] is None
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json}\n\n", encoding="utf-8")
    monkeypatch.setattr(tgr, "OUT_HISTORY", bad)
    st2 = tgr._fixed_anchor_streak(1.0, True)
    assert st2["n_points"] == 1, "坏行跳过, 不得抛异常拖垮只读报表"
    assert st2["history_rows_skipped_bad_json"] == 1, (
        "坏行必须**显性计数** — 静默 continue 会让'零观测点'与'history 坏了'不可区分 "
        "(R5 模式 / except:pass 棘轮基线只降不升)")
    assert st2["history_error"] is None


# ══════════════════════ 锚点裁决推送 (走 app/push hub) ══════════════════════

import pytest  # noqa: E402  (置于文件尾: 上半部纯断言不需要 pytest)

from app.push import PushHub, Level, Category  # noqa: E402
from app.push.channels import Channel  # noqa: E402
import app.push as _app_push  # noqa: E402


@pytest.fixture(autouse=True)
def _anchor_delivery_state_sandbox(tmp_path, monkeypatch):
    # 本模块用 importlib 别名加载，conftest 的规范模块名缝表无法覆盖，需显式隔离。
    monkeypatch.setattr(tgr, "OUT_PUSH_STATE", tmp_path / "trigger_gate_anchor_push.json")


class _MockChannel(Channel):
    def __init__(self, will_succeed=True):
        self.name = "mock"
        self.priority = 1
        self.will_succeed = will_succeed
        self.sent = []

    def is_available(self):
        return True

    def send(self, msg):
        self.sent.append(msg)
        return self.will_succeed


class _RecordingHub:
    """包住真 PushHub, 只为记下 sync= 实参 (钉住"短命 cron 进程必须同步"的决定)。"""

    def __init__(self, hub):
        self._hub = hub
        self.calls = []

    def push(self, msg, sync=False):
        self.calls.append({"msg": msg, "sync": sync})
        return self._hub.push(msg, sync=sync)


_ANCHOR_RESULT = {
    "since": "2026-08-07",
    "adverse_selection_gap_pct": 0.703,
    "generated_at": "2026-09-13T06:24:01-04:00",
    "fixed_anchor": {
        "since": "2026-07-24",
        "executed": {"n": 302, "avg_fwd_pct": -0.164},
        "missed": {"n": 246, "avg_fwd_pct": 2.695},
        "missed_opportunity": {"n_with_shadow_pnl": 245, "total_shadow_pnl": 25604.53},
        "adverse_selection_gap_pct": 2.859,
        "gap_by_direction": {"buy": 3.036, "short": 2.144},
        "robust_both_directions": True,
    },
    "fixed_anchor_streak": {"n_points": 2, "consecutive_positive_robust": 2,
                            "criterion_ge2_met": True},
}


@pytest.fixture
def hub(monkeypatch, tmp_path):
    """真 PushHub + mock 通道; 并把失败落盘重定向到 tmp。

    不隔离就会把测试的失败记录写进**生产** data/push_failures.jsonl
    (同 tests/coordinator/test_push_hub.py 的 autouse 隔离理由)。
    """
    import app.core.paths as _paths
    monkeypatch.setattr(_paths, "get_data_dir", lambda: tmp_path)
    ch = _MockChannel()
    real = PushHub(channels=[ch], enable_health_check=False, async_mode=False)
    rec = _RecordingHub(real)
    monkeypatch.setattr(_app_push, "get_push_hub", lambda: rec)
    yield rec, ch
    real.stop()


def test_push_text_carries_anchor_caliber_and_criterion_state():
    title, body = tgr._anchor_push_text(_ANCHOR_RESULT)
    assert "2.859" in title and "2/2" in title and "可裁" in title
    assert "2026-07-24" in body, "必须写清锚点 since (否则读者以为是滚动窗)"
    assert "302" in body and "246" in body
    assert "25604.53" in body and "245" in body
    assert "持续≥2周" in body and "满足" in body
    assert "0.703" in body, "滚动窗口值必须并列作对照, 且标注跨行不可比"
    assert "跨行不可比" in body
    assert "C7" in body, "裁决含义要点明冻结期不动退出参数"


def test_push_uses_hub_with_weekly_review_contract(hub):
    rec, ch = hub
    info = tgr.push_anchor_verdict(_ANCHOR_RESULT, prior_anchor_days=set())
    assert info == {"pushed": True, "reason": "sent", "ok": True, "error": None}
    assert len(ch.sent) == 1, "必须真的走通道 (军规: 禁直连 notifier/自写 webhook)"
    msg = ch.sent[0]
    assert msg.category == Category.REVIEW_WEEKLY
    assert msg.level == Level.NORMAL, (
        "不用 CRITICAL — 那是 kill_switch/RISK_OFF 语义 (广播全通道 + 写 flag 文件); "
        "也不用 INFO — 全通道失败时 INFO 不 durable 落盘")
    assert rec.calls[0]["sync"] is True, (
        "短命 cron 进程必须 sync=True 拿真实送达结果, 不得依赖解释器退出时 atexit join 线程池")
    assert msg.payload["gap_pct"] == 2.859 and msg.payload["criterion_ge2_met"] is True


def test_push_day_guard_blocks_same_day_rerun(hub):
    """判据数的是**不同日**, 推送也不该数运行次数 — 手动重跑当日不得重复推。"""
    rec, ch = hub
    info = tgr.push_anchor_verdict(_ANCHOR_RESULT, prior_anchor_days={"2026-09-13"})
    assert info["pushed"] is False and info["ok"] is None
    assert "同日只推一次" in info["reason"]
    assert ch.sent == [] and rec.calls == [], "闸在推送之前就拦下, 不得先推再解释"


def test_push_defaults_day_guard_from_history_when_not_supplied(hub, tmp_path, monkeypatch):
    """调用方忘传 prior_anchor_days 时, 从 history 自取 (而不是无脑推)。"""
    monkeypatch.setattr(tgr, "OUT_HISTORY", _hist(tmp_path, [
        {"fixed_anchor": {"adverse_selection_gap_pct": 2.9, "robust_both_directions": True},
         "generated_at": "2026-09-13T06:24:01-04:00"},
    ]))
    rec, ch = hub
    info = tgr.push_anchor_verdict(_ANCHOR_RESULT)
    assert info["pushed"] is False and ch.sent == []


def test_push_failure_is_explicit_not_swallowed(hub):
    """推送失败不得拖垮只读报表, 但必须显性 (承 except:pass 棘轮: 不静默吞)。"""
    rec, ch = hub
    ch.will_succeed = False
    info = tgr.push_anchor_verdict(_ANCHOR_RESULT, prior_anchor_days=set())
    assert info["pushed"] is True and info["ok"] is False and info["error"] is None
    assert len(ch.sent) >= 1, "试过了才算失败 — 没试就报失败是另一种说谎"
    # 不断言确切次数: hub 自带 send_retries=1 (共 2 次尝试), 那是 hub 的行为不是本函数的


def test_push_exception_is_reported_not_raised(hub, monkeypatch):
    rec, _ = hub

    def _boom():
        raise RuntimeError("hub 炸了")

    monkeypatch.setattr(_app_push, "get_push_hub", _boom)
    info = tgr.push_anchor_verdict(_ANCHOR_RESULT, prior_anchor_days=set())
    assert info["pushed"] is True and info["ok"] is False
    assert "RuntimeError" in info["error"] and "hub 炸了" in info["error"]


def test_push_without_anchor_block_is_noop(hub):
    rec, ch = hub
    info = tgr.push_anchor_verdict({"since": "x"}, prior_anchor_days=set())
    assert info["pushed"] is False and "fixed_anchor" in info["reason"]
    assert ch.sent == [] and rec.calls == []


def test_push_is_opt_in_so_manual_runs_stay_silent():
    """默认不推 — 只读报表被手动重跑时不得骚扰告警面; 推送由周六 cron 显式 --push 触发。"""
    src = (PROJECT_ROOT / "scripts" / "trigger_gate_report.py").read_text(encoding="utf-8")
    assert '"--push"' in src and 'action="store_true"' in src
    assert "if args.push:" in src, "推送必须挂在显式开关下, 不得无条件执行"


@pytest.fixture
def scorecard_compute_db(monkeypatch):
    from types import SimpleNamespace
    import app.storage.db_pool as db_pool
    import app.core.config_container as config_container

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE trade_records (
            trade_date TEXT, exit_time TEXT, realized_pnl REAL, fees_est REAL,
            pnl_net REAL, entry_price REAL, quantity REAL, source_type TEXT,
            trade_mode TEXT, exit_reason TEXT);
        CREATE TABLE playbook_instructions (
            outcome TEXT, fwd_return_intraday REAL, direction TEXT, date TEXT);
        CREATE TABLE capital_state (
            id INTEGER PRIMARY KEY, current_equity REAL, max_drawdown_pct REAL);
        INSERT INTO playbook_instructions VALUES ('win', 0.01, 'BUY', '2026-12-15');
    """)

    def get_db(name):
        assert name == "ftseek_us"
        return SimpleNamespace(connection=lambda: conn)

    monkeypatch.setattr(db_pool, "get_db", get_db)
    monkeypatch.setattr(config_container, "get_config", lambda: SimpleNamespace(
        get_dotted=lambda key, default: 15.0))

    def compute(rows, equity=1000.0):
        conn.execute("DELETE FROM trade_records")
        conn.execute("DELETE FROM capital_state")
        conn.execute("INSERT INTO capital_state VALUES (1, ?, -0.02)", (equity,))
        for i, row in enumerate(rows):
            values = {
                "trade_date": "2026-12-15", "exit_time": f"2026-12-15 10:{i:02d}:00",
                "realized_pnl": None, "fees_est": None, "pnl_net": None,
                "entry_price": 100.0, "quantity": 10.0,
                "source_type": "PLAYBOOK_SIM", "trade_mode": "simulate",
                "exit_reason": "STOP_LOSS",
            }
            values.update(row)
            conn.execute("INSERT INTO trade_records VALUES (?,?,?,?,?,?,?,?,?,?)", tuple(values.values()))
        return esc.compute("2026-12-01")

    yield compute
    conn.close()


def test_compute_missing_fee_gross_is_not_net(scorecard_compute_db, capsys):
    rep = scorecard_compute_db([
        {"realized_pnl": 100.0, "fees_est": None, "quantity": 900.0},
        {"realized_pnl": 10.0, "fees_est": 1.0},
    ])
    pf = rep["payoff"]
    assert (pf["closed_n"], pf["known_net_n"], pf["unknown_net_n"]) == (2, 1, 1)
    assert pf["net_coverage_pct"] == 50.0
    assert pf["gross_total"] == 110.0
    assert pf["known_net_total"] == pf["total_pnl"] == 9.0
    assert pf["n"] == 1 and pf["expectancy_per_trade"] == 9.0
    assert pf["avg_notional"] == 1000.0 and pf["expectancy_slip_adj"] == 6.0
    assert rep["size_normalized"]["n"] == 1
    assert rep["size_normalized"]["net_bps"] == 90.0
    esc.render(rep)
    out = capsys.readouterr().out
    assert "闭仓 2 笔 / 已知净 1 笔 / 未知净 1 笔 / 净覆盖率 50.0%" in out
    assert "已知毛合计: $110.0" in out and "已知净合计: $9.0" in out
    assert "不是完整总净收益" in out and "盈利未证" in out
    assert "正期望" not in out.split("判词", 1)[-1]


@pytest.mark.parametrize("gross,fee,net", [
    (100.0, 5.0, -7.0),
    (100.0, None, -7.0),
    (100.0, None, 0.0),
    (None, None, 7.0),
])
def test_compute_pnl_net_authoritative_even_zero_or_missing_fee(
        scorecard_compute_db, capsys, gross, fee, net):
    rep = scorecard_compute_db([{"realized_pnl": gross, "fees_est": fee, "pnl_net": net}])
    pf = rep["payoff"]
    assert pf["known_net_n"] == 1 and pf["unknown_net_n"] == 0
    assert pf["net_coverage_pct"] == 100.0
    assert pf["total_pnl"] == net and pf["expectancy_per_trade"] == net
    assert rep["size_normalized"]["n"] == 1
    assert rep["size_normalized"]["net_bps"] == net * 10
    if fee is None:
        assert rep["size_normalized"]["fee_bps"] is None
    if gross is None:
        assert rep["size_normalized"]["gross_bps"] is None
    assert rep["g4_survival"]["verdict"] == "PASS"
    esc.render(rep)
    out = capsys.readouterr().out
    if fee is None:
        assert "N/A (费用缺失)" in out
    if gross is None:
        assert "N/A (毛额缺失)" in out


@pytest.mark.parametrize("gross,fee,expected", [(10.0, 0.0, 10.0), (10.0, 3.0, 7.0), (3.0, 3.0, 0.0)])
def test_compute_gross_minus_known_fee_including_zero(scorecard_compute_db, gross, fee, expected):
    rep = scorecard_compute_db([{"realized_pnl": gross, "fees_est": fee}])
    assert rep["payoff"]["known_net_n"] == 1
    assert rep["payoff"]["total_pnl"] == expected
    assert rep["payoff"]["expectancy_per_trade"] == expected
    sn = rep["size_normalized"]
    assert sn["fee_bps"] == fee * 10
    assert sn["net_bps"] == expected * 10
    assert rep["g4_survival"]["verdict"] == "PASS"


def test_compute_all_net_unknown_is_unmeasurable_not_zero(scorecard_compute_db, capsys):
    rep = scorecard_compute_db([
        {"realized_pnl": 10.0},
        {"fees_est": 0.0},
    ])
    pf = rep["payoff"]
    assert (pf["closed_n"], pf["known_net_n"], pf["unknown_net_n"]) == (2, 0, 2)
    assert pf["net_coverage_pct"] == 0.0 and pf["gross_total"] == 10.0
    assert pf["known_net_total"] is None and pf["total_pnl"] is None
    assert pf["expectancy_per_trade"] is None and pf["expectancy_slip_adj"] is None
    assert pf["avg_notional"] is None and rep["size_normalized"]["n"] == 0
    esc.render(rep)
    out = capsys.readouterr().out
    assert "无已知净收益样本" in out and "已知净合计: N/A" in out
    assert "本窗口总净收益与盈利能力未证" in out


def test_compute_unknown_net_makes_both_g4_legs_unknown(scorecard_compute_db):
    rep = scorecard_compute_db([
        {"pnl_net": -10.0}, {"pnl_net": -10.0},
        {"realized_pnl": 100.0},
        {"pnl_net": -10.0}, {"pnl_net": -10.0}, {"pnl_net": -10.0},
    ])
    g4 = rep["g4_survival"]
    assert g4["unknown_net_n"] == 1
    for key in ("max_drawdown_pct", "max_drawdown_ok", "dd_source", "dd_window",
                "max_consecutive_losses", "consecutive_losses_ok"):
        assert g4[key] is None, key
    assert g4["dd_anchor_missing"] is False
    assert g4["verdict"] == "UNKNOWN_FAIL_CLOSE"


def test_compute_real_zero_stays_in_expectancy_denominator(scorecard_compute_db):
    rep = scorecard_compute_db([
        {"realized_pnl": 14.0, "fees_est": 4.0, "pnl_net": 10.0,
         "entry_price": 100.0, "quantity": 20.0},
        {"realized_pnl": 4.0, "fees_est": 4.0, "pnl_net": 0.0,
         "entry_price": 100.0, "quantity": 20.0},
    ])
    pf = rep["payoff"]
    assert (pf["closed_n"], pf["known_net_n"], pf["n"], pf["breakeven_n"]) == (2, 2, 1, 1)
    assert pf["expectancy_n"] == 2
    assert pf["win_rate"] == 100.0  # 胜负样本与期望样本刻意分开
    assert pf["expectancy_per_trade"] == 5.0
    assert pf["avg_notional"] == 2000.0
    assert pf["expectancy_slip_adj"] == -1.0


def test_compute_complete_net_samples_keep_existing_metrics(scorecard_compute_db):
    rep = scorecard_compute_db([
        {"realized_pnl": 10.0, "fees_est": 1.0, "pnl_net": 9.0},
        {"realized_pnl": -25.0, "fees_est": 5.0, "pnl_net": -30.0,
         "entry_price": 50.0, "quantity": 100.0},
    ])
    pf = rep["payoff"]
    expected = {"n": 2, "win_rate": 50.0, "avg_win": 9.0, "avg_loss": -30.0,
                "rr": 0.3, "breakeven_rr": 1.0, "rr_gap": -0.7,
                "expectancy_per_trade": -10.5, "avg_notional": 3000.0,
                "slip_haircut_bps": 15.0, "expectancy_slip_adj": -19.5,
                "total_pnl": -21.0, "profit_factor": 0.3}
    assert {key: pf[key] for key in expected} == expected
    assert (pf["closed_n"], pf["known_net_n"], pf["unknown_net_n"]) == (2, 2, 0)
    assert pf["net_coverage_pct"] == 100.0
    assert pf["gross_total"] == -15.0 and pf["known_net_total"] == -21.0
    sn = rep["size_normalized"]
    assert (sn["n"], sn["gross_bps"], sn["fee_bps"], sn["net_bps"]) == (2, 25.0, 10.0, 15.0)
    g4 = rep["g4_survival"]
    assert g4["max_drawdown_pct"] == 2.91
    assert g4["dd_window"] == {"equity_start": 1021.0, "equity_end": 1000.0,
                               "n_points": 3, "n_events": 2}
    assert g4["max_consecutive_losses"] == 1 and g4["verdict"] == "PASS"


def test_compute_complete_net_losses_still_fail_g4(scorecard_compute_db):
    rep = scorecard_compute_db([{"pnl_net": -1.0}] * 5)
    assert rep["g4_survival"]["max_consecutive_losses"] == 5
    assert rep["g4_survival"]["consecutive_losses_ok"] is False
    assert rep["g4_survival"]["verdict"] == "FAIL"


def test_compute_empty_window_is_unmeasurable_and_renders(scorecard_compute_db, capsys):
    rep = scorecard_compute_db([])
    assert rep["payoff"]["closed_n"] == 0
    assert rep["payoff"]["net_coverage_pct"] is None
    assert rep["payoff"]["total_pnl"] is None
    assert rep["payoff"]["expectancy_per_trade"] is None
    assert rep["g4_survival"]["consecutive_losses_ok"] is None
    assert rep["g4_survival"]["verdict"] == "UNKNOWN_FAIL_CLOSE"
    esc.render(rep)
    assert "窗口内无已平仓成交" in capsys.readouterr().out


def test_compute_known_net_without_notional_renders_na(scorecard_compute_db, capsys):
    rep = scorecard_compute_db([{"pnl_net": 7.0, "quantity": 0.0}])
    assert rep["payoff"]["total_pnl"] == 7.0
    assert rep["payoff"]["avg_notional"] is None
    assert rep["payoff"]["expectancy_slip_adj"] is None
    assert rep["size_normalized"]["n"] == 0
    esc.render(rep)
    assert "已知净样本avg名义 N/A" in capsys.readouterr().out


def test_compute_source_window_cohort_filters_unchanged(scorecard_compute_db):
    rep = scorecard_compute_db([
        {"pnl_net": 1.0},
        {"pnl_net": 99.0, "source_type": "ORB_ENGINE"},
        {"pnl_net": 99.0, "trade_mode": "live"},
        {"pnl_net": 99.0, "trade_date": "2026-11-30"},
        {"pnl_net": 99.0, "exit_reason": None},
    ])
    assert rep["payoff"]["closed_n"] == rep["payoff"]["known_net_n"] == 1
    assert rep["payoff"]["total_pnl"] == 1.0


def test_compute_partial_fee_coverage_does_not_dilute_fee_to_zero(scorecard_compute_db, capsys):
    rep = scorecard_compute_db([
        {"realized_pnl": 10.0, "fees_est": 1.0, "pnl_net": 9.0},
        {"realized_pnl": 20.0, "pnl_net": 20.0},
    ])
    assert rep["payoff"]["known_net_n"] == 2 and rep["payoff"]["net_coverage_pct"] == 100.0
    sn = rep["size_normalized"]
    assert sn["n"] == 2 and sn["fee_bps"] is None
    assert sn["gross_bps"] == 150.0 and sn["net_bps"] == 145.0
    esc.render(rep)
    assert "N/A (费用缺失)" in capsys.readouterr().out


def test_reconstruct_drawdown_unknown_event_cannot_be_zero():
    assert esc.reconstruct_max_drawdown([("t1", None)], 1000.0) is None
    assert esc.reconstruct_max_drawdown([("t1", -5.0), ("t2", None), ("t3", 5.0)], 1000.0) is None
    known_zero = esc.reconstruct_max_drawdown([("t1", 0.0)], 1000.0)
    assert known_zero["max_drawdown_pct"] == 0.0 and known_zero["n_events"] == 1


@pytest.fixture
def readiness_g1(monkeypatch):
    lrr = _load("live_readiness_under_test", "scripts/live_readiness_report.py")

    def compute(payoff):
        def load_json(path):
            assert path in (lrr.EXIT_SC, lrr.DIR_SC)
            return {"payoff": payoff} if path == lrr.EXIT_SC else {}

        monkeypatch.setattr(lrr, "_load_json", load_json)
        return {row["id"]: row for row in lrr._g1({"haircut_bps": 15.0})}

    return compute


@pytest.mark.parametrize("adj,rr,expectancy_pass,rr_pass", [
    (0.0, 1.29, True, True),
    (-0.01, 1.29, False, True),
    (0.0, 1.28, True, False),
])
def test_readiness_g1_complete_net_coverage_preserves_thresholds(
        readiness_g1, adj, rr, expectancy_pass, rr_pass):
    rows = readiness_g1({"closed_n": 2, "known_net_n": 2, "expectancy_slip_adj": adj,
                         "expectancy_per_trade": 7.0, "rr": rr, "breakeven_rr": 1.0})
    assert rows["G1-1"]["pass"] is expectancy_pass
    assert rows["G1-4"]["pass"] is rr_pass
    assert rows["G1-1"]["threshold"] == "haircut=15bps 冻结"
    assert rows["G1-4"]["threshold"] == "R:R≥1.29 冻结 (当前盈亏平衡 1.0)"
    for key in ("G1-1", "G1-4"):
        assert "已知净 2 / 闭仓 2" in rows[key]["note"]
        assert "不可测" not in rows[key]["note"]
    assert "毛期望" not in rows["G1-1"]["note"]
    assert "已知净样本期望" in rows["G1-1"]["note"]


@pytest.mark.parametrize("coverage", [
    {"closed_n": 2, "known_net_n": 1},
    {"closed_n": 2, "known_net_n": 0},
    {"closed_n": 0, "known_net_n": 0},
    {"closed_n": 2},
    {"known_net_n": 2},
    {"net_coverage_pct": 100.0},
    {},
])
def test_readiness_g1_partial_empty_or_legacy_net_coverage_cannot_pass(readiness_g1, coverage):
    payoff = {"expectancy_slip_adj": 100.0, "expectancy_per_trade": 100.0, "rr": 9.0}
    payoff.update(coverage)
    rows = readiness_g1(payoff)
    for key in ("G1-1", "G1-4"):
        assert rows[key]["pass"] is False
        assert "已知净" in rows[key]["note"] and "闭仓" in rows[key]["note"]
        assert "净覆盖不足或未披露, 不可测" in rows[key]["note"]
    assert "毛期望" not in rows["G1-1"]["note"]


def test_readiness_g1_absent_payoff_is_unmeasurable(readiness_g1):
    rows = readiness_g1({})
    for key in ("G1-1", "G1-4"):
        assert rows[key]["pass"] is False
        assert "已知净 N/A / 闭仓 N/A" in rows[key]["note"]
