"""盘中诊断事件门控契约钉 (2026-10-09 推送治理批, 用户裁方案A).

病灶: job 36cc015242ee (`ops/hermes/intraday_diagnose.py`) 旧版每 30min 无条件推
全量诊断 — 一晚 6 条, 10 行指令表原样重播; 而成交/平仓富卡已实时双发飞书
(broadcast_trade_events=on), outcome/pnl/持仓块全是迟到的二手信息。
另有死指标: `grep -c 'ERROR|Traceback'` 少 -E ⇒ 恒 0 (同一日志 -E 真数 21)。

改造 (方案A): 交易日首轮推「计划快照」, 其后仅白名单事件才推
(E1 服务宕机每轮重复 / E2 触发未执行持续>10min / E3 水位变化 / E4 退出卡单 /
E5 ERROR 突增≥3 或任意 CRITICAL / E6 新增指令), 无事件 ⇒ 空 stdout = SILENT。

本文件两层钉:
  A. 源码级: 死指标不得回归; 静默契约/fail-open/宕机白名单/E2 计时机制在位。
  B. 功能级: 沙盒副本 (常量替换到 tmp_path + systemctl→echo) 实跑, 用真 sqlite
     构造事件, 验「首轮推/无事静默/各事件触发一次且仅一次/损坏 state fail-open」。

⚠️ E2 的教训 (2026-10-09 实测): 不得用 playbook_instructions.updated_at 判挂起龄 —
chase_cap 每轮重定价会刷新它 (ARM 挂起 2h 而龄恒 ~2min) ⇒ 必须用 state 记
「连续见到 pending 的首次时刻」(trig_pending_first_seen)。
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CARRIER = REPO / "ops" / "hermes" / "intraday_diagnose.py"
SRC = CARRIER.read_text(encoding="utf-8")


# ══════════════════════ A. 源码级契约 ══════════════════════

def test_dead_error_metric_never_returns():
    """旧版 `grep -c` 匹配字面量 'ERROR|Traceback' (少 -E) 恒 0 = 死指标, 不得回归.

    ⚠️ 只查代码体 — 载体 docstring 里记着这个历史教训的字面量, 全文匹配会假红
    (与 test_hardcoded_utc4_ratchet 排除 docstring 同族)。
    """
    body = SRC.split('"""', 2)[2]  # 剥掉模块 docstring
    assert "ERROR|Traceback" not in body, (
        "字面量 'ERROR|Traceback' grep 回归 — 该判据自上线起恒 0 (缺 -E), 是死指标")
    assert "] ERROR:" in body and "] CRITICAL:" in body, "ERROR/CRITICAL 增量扫描缺失"


def test_silence_contract_and_fail_open():
    assert "Empty stdout = SILENT" in SRC, "no_agent 静默契约标记缺失"
    assert "_load_state" in SRC and "_save_state" in SRC
    # fail-open: 损坏 state 必须照发而非崩 (rc≠0 会触发 Hermes 失败告警, 更糟)
    assert "fail-open" in SRC


def test_service_down_is_always_delivered():
    """服务宕机不参与去重 — 每轮重复提醒是特性 (同 late 档 _ALWAYS_DELIVER_MARKERS 语义)."""
    assert "服务未运行" in SRC


def test_e2_uses_state_timer_not_updated_at():
    """E2 挂起龄必须来自 state 计时, 不得回退到 updated_at (chase_cap 会刷新它)."""
    assert "trig_pending_first_seen" in SRC
    e2_block = SRC[SRC.index("# E2."):SRC.index("# E3.")]
    # 剥注释行 — 教训注释里写着 updated_at 字面量 (与死指标 docstring 同族假红)
    code_only = "\n".join(l for l in e2_block.splitlines() if not l.strip().startswith("#"))
    assert "updated_at" not in code_only, (
        "E2 又用 updated_at 判龄 — 2026-10-09 实测 chase_cap 每轮重定价刷新该列, "
        "ARM 挂起 2h 而龄恒 ~2min ⇒ 判据对最典型挂单永不触发")


def test_trading_day_gate_by_stdout():
    """假日判据契约 (test_trading_day_check_contract 同款, 此处防改写时误回退)."""
    assert '"NON_TRADING_DAY" in' in SRC
    assert "returncode != 0" not in SRC


# ══════════════════════ B. 功能级沙盒实跑 ══════════════════════

def _sandbox(tmp_path: Path, svc: str = "active",
             now_et_override: str | None = None) -> Path:
    """常量替换出沙盒副本: 不触生产 DB/state, 时钟与周末门测试无关化."""
    src = SRC
    repl = {
        "'/opt/ftseek/FTSeek-US/data/ftseek_us.db'": f"'{tmp_path}/ftseek_us.db'",
        "'/opt/ftseek/FTSeek-US/data/playbook_exits.db'": f"'{tmp_path}/playbook_exits.db'",
        "'/opt/ftseek/FTSeek-US/logs/ftseek_us.log'": f"'{tmp_path}/ftseek_us.log'",
        "'/opt/ftseek/FTSeek-US/venv/bin/python3'": f"'{tmp_path}/no_python'",
        "'/opt/ftseek/FTSeek-US/scripts/trading_day_check.py'": f"'{tmp_path}/no_tdc.py'",
        "'/opt/ftseek/FTSeek-US/data/.intraday_diagnose_events.json'": f"'{tmp_path}/state.json'",
        "'/opt/ftseek/FTSeek-US/data/shadow/exec_gate_audit.jsonl'": f"'{tmp_path}/exec_gate_audit.jsonl'",
        "'/opt/ftseek/FTSeek-US/config/unified_config.yaml'": f"'{tmp_path}/unified_config.yaml'",
        "['systemctl', 'is-active', 'ftseek-us']": "['echo', '%s']" % svc,
        "if weekday >= 5:": "if False:  # 沙盒: 时钟无关化",
    }
    for old, new in repl.items():
        assert old in src, f"沙盒替换锚点丢失: {old} — 生产脚本结构变了, 同步更新本测试"
        src = src.replace(old, new)
    if now_et_override:
        old = "now_et = datetime.now(et)"
        assert old in src, "沙盒 now_et 锚点丢失"
        src = src.replace(old, f"now_et = {now_et_override}")
    p = tmp_path / "carrier.py"
    p.write_text(src, encoding="utf-8")
    (tmp_path / "ftseek_us.log").write_text("", encoding="utf-8")
    return p


def _run(carrier: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(carrier)],
                          capture_output=True, text=True, timeout=60)


def _mk_main_db(tmp_path: Path, today: str):
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.executescript("""
    CREATE TABLE playbook_instructions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT, symbol TEXT, direction TEXT, confidence INTEGER, entry_price REAL,
        stop_loss REAL, take_profit REAL, position_size INTEGER, decision_id TEXT,
        triggered INTEGER DEFAULT 0, executed INTEGER DEFAULT 0,
        skip_reason TEXT, execution_state TEXT);
    CREATE TABLE capital_state (
        id INTEGER PRIMARY KEY AUTOINCREMENT, trade_env INTEGER,
        current_equity REAL, drawdown_pct REAL, water_level TEXT,
        is_locked INTEGER DEFAULT 0, lock_reason TEXT);
    CREATE TABLE trade_records (
        symbol TEXT, direction TEXT, quantity REAL, entry_price REAL,
        source_type TEXT, exit_price REAL, exit_time TEXT);
    """)
    db.execute("INSERT INTO playbook_instructions "
               "(date,symbol,direction,confidence,entry_price,stop_loss,take_profit,"
               "position_size,decision_id,triggered,executed) VALUES (?,?,?,?,?,?,?,?,?,0,0)",
               (today, "US.TEST1", "BUY", 70, 100.0, 95.0, 110.0, 10, "DA-x"))
    db.execute("INSERT INTO capital_state "
               "(trade_env,current_equity,drawdown_pct,water_level,is_locked,lock_reason) "
               "VALUES (1,100000,-0.001,'green',0,NULL)")
    db.commit()
    db.close()


def _mk_exit_db(tmp_path: Path):
    db = sqlite3.connect(tmp_path / "playbook_exits.db")
    db.execute("CREATE TABLE exit_intents (intent_id TEXT, symbol TEXT, state TEXT, "
               "last_error TEXT, updated_at REAL)")
    db.commit()
    db.close()


@pytest.fixture()
def sbx(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    # 与载体同口径: zoneinfo 真实 ET (DST 自适)。硬编码 UTC−4 在 EST 期恒快 1h,
    # UTC 04:00–05:00 (CST 12:00–13:00) 窗内日期比载体多一天 ⇒ 指令日期错配假红
    # (2026-12-10 修, 窗内实测 6F; 载体主路径本就是 ZoneInfo, 见其 L74–82)。
    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    _mk_main_db(tmp_path, today)
    _mk_exit_db(tmp_path)
    carrier = _sandbox(tmp_path)
    return carrier, tmp_path, today


def test_round1_plan_then_silence(sbx):
    """首轮推计划快照; 无变化次轮空 stdout = SILENT."""
    carrier, tmp_path, today = sbx
    r1 = _run(carrier)
    assert r1.returncode == 0
    assert "交易日计划" in r1.stdout and "US.TEST1" in r1.stdout
    assert "水位 green" in r1.stdout
    r2 = _run(carrier)
    assert r2.returncode == 0 and r2.stdout.strip() == "", (
        f"无事件轮未静默: {r2.stdout!r}")


def test_e2_pending_fires_once_after_aging(sbx):
    """触发未执行: 首见轮只播种 (避开正常执行延迟), 持续 >10min 才报, 且仅一次."""
    carrier, tmp_path, today = sbx
    _run(carrier)  # round1 seeds state
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("UPDATE playbook_instructions SET triggered=1, skip_reason='chase_cap_enforced(reprice=1,cap=2)' "
               "WHERE symbol='US.TEST1'")
    db.commit(); db.close()
    r2 = _run(carrier)
    assert "⛔" not in r2.stdout, "首见轮不应报 (10min 龄未满足)"
    # 回拨 state 计时 11min
    sp = tmp_path / "state.json"
    s = json.loads(sp.read_text())
    s["trig_pending_first_seen"] = {"US.TEST1": time.time() - 660}
    sp.write_text(json.dumps(s))
    r3 = _run(carrier)
    assert "⛔ US.TEST1" in r3.stdout and "chase_cap_enforced" in r3.stdout
    r4 = _run(carrier)
    assert r4.stdout.strip() == "", "同一 (symbol,原因) 应去重, 只报一次"


def test_e2_attributes_budget_defer_over_db_label(sbx):
    """E2 归因必须区分「价格门」与「下单被拒」(2026-12-09 缺陷修复).

    病灶: DB `skip_reason` 每轮重评会被最后一道门覆盖; 12/08 实测 13 条挂单里
    7 条已发出下单并被 `[SIM_ENTRY_BUDGET]` 拒绝, 报告却只显示 chase_cap/vwap/
    slope ⇒ 被读成"追价帽拦的", 真实原因是账户风险预算已满。
    修法: 同时读 exec_gate_audit(action=skipped_fail) 与日志预算拒行, 输出
    「实拦=… · DB标签=…」, 并在当日首次预算拦截时附预算余额。
    """
    from datetime import datetime
    carrier, tmp_path, today = sbx
    _run(carrier)  # 首轮播种 state
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("UPDATE playbook_instructions SET triggered=1, "
               "skip_reason='chase_cap_enforced(reprice=1,cap=2)' WHERE symbol='US.TEST1'")
    db.commit(); db.close()
    # 执行侧证据: 审计 1 行 skipped_fail + 日志 1 行预算拒 (两者都要)
    with (tmp_path / "exec_gate_audit.jsonl").open("w", encoding="utf-8") as f:
        f.write(json.dumps({"date": today, "symbol": "US.TEST1",
                            "action": "skipped_fail"}, ensure_ascii=False) + "\n")
    with (tmp_path / "ftseek_us.log").open("a", encoding="utf-8") as f:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        f.write(f"{ts},000 [X] [a.b] WARNING: [playbook] ⚠️ US.TEST1 自动执行未成功 "
                f"(execution_state=PENDING): [SIM_ENTRY_BUDGET] "
                f"remaining_budget_insufficient\n")
    sp = tmp_path / "state.json"
    s = json.loads(sp.read_text())
    s["trig_pending_first_seen"] = {"US.TEST1": time.time() - 660}
    sp.write_text(json.dumps(s))
    r = _run(carrier)
    assert "⛔ US.TEST1" in r.stdout, r.stdout
    assert "实拦=账户风险预算不足 (下单被拒 1 次)" in r.stdout, (
        f"预算拦截未被识别 (仍按价格门归因): {r.stdout!r}")
    assert "DB标签=chase_cap_enforced" in r.stdout, r.stdout
    assert "💰 SIM 入场风险预算剩余" in r.stdout, "预算余额行缺失"
    # 括号内的参数是首轮命中值 (前缀去重后不再更新), 不得当当前值印出
    assert "cap=2" not in r.stdout, f"陈旧参数值被当成当前值印出: {r.stdout!r}"


def test_e2_budget_uses_et_today_and_sim_capital_row(tmp_path):
    """预算拒日志按 CST→ET 日期过滤 (不按最新命中 12h 锚); 预算读 SIM capital 行."""
    fixed = "datetime(2026, 12, 9, 9, 5, tzinfo=et)"
    _mk_main_db(tmp_path, "2026-12-09")
    _mk_exit_db(tmp_path)
    carrier = _sandbox(tmp_path, now_et_override=fixed)
    _run(carrier)  # seed state
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("UPDATE playbook_instructions SET triggered=1, "
               "skip_reason='chase_cap_enforced(...)' WHERE symbol='US.TEST1'")
    # REAL 行 id 更大: 预算查询必须仍取 trade_env=1 的 SIM 行 ($100,000)
    db.execute("INSERT INTO capital_state "
               "(trade_env,current_equity,drawdown_pct,water_level,is_locked,lock_reason) "
               "VALUES (0,111111,-0.20,'green',0,NULL)")
    db.commit(); db.close()
    with (tmp_path / "ftseek_us.log").open("a", encoding="utf-8") as f:
        # ET 09:04 12-09 (today)
        f.write("2026-12-09 22:04:00,000 [X] [a.b] WARNING: [SIM_ENTRY_BUDGET] US.TEST1\n")
        # ET 21:05 12-08 (yesterday), 但距 today 行仅 12h — 旧 12h 锚会误计
        f.write("2026-12-09 10:05:00,000 [X] [a.b] WARNING: [SIM_ENTRY_BUDGET] US.TEST1\n")
    sp = tmp_path / "state.json"
    st = json.loads(sp.read_text())
    st["trig_pending_first_seen"] = {"US.TEST1": time.time() - 660}
    sp.write_text(json.dumps(st))
    r = _run(carrier)
    assert "下单被拒 1 次" in r.stdout, f"跨 ET 日的 CST 日志被计入: {r.stdout!r}"
    assert "权益 $100,000" in r.stdout, f"预算未读 trade_env=1 SIM 行: {r.stdout!r}"
    assert "$111,111" not in r.stdout


def test_budget_source_has_no_12h_anchor_and_scopes_trade_env():
    assert "EXEC_EVIDENCE_WINDOW_S" not in SRC
    assert "astimezone(et).date().isoformat()" in SRC
    assert "WHERE trade_env=1 ORDER BY id DESC LIMIT 1" in SRC


def test_e2_budget_from_audit_when_log_rotated(sbx):
    """日志每 CST 03:16 轮转后 12h 窗会丢上午的预算拒行 ⇒ 审计行 skip_why 才是主源.

    修后 (2026-12-09) `skipped_fail` 行带 `skip_why`, 故即使日志里一行都没有,
    归因仍必须判为预算拒绝 —— 否则轮转后归因静默退化成"价格门"。
    """
    carrier, tmp_path, today = sbx
    _run(carrier)
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("UPDATE playbook_instructions SET triggered=1, "
               "skip_reason='vwap_gate_blocked(dev=-0.0045,逆BUY,下轮复评)' "
               "WHERE symbol='US.TEST1'")
    db.commit(); db.close()
    with (tmp_path / "exec_gate_audit.jsonl").open("w", encoding="utf-8") as f:
        f.write(json.dumps({"date": today, "symbol": "US.TEST1",
                            "action": "skipped_fail",
                            "skip_why": "[SIM_ENTRY_BUDGET] remaining_budget_insufficient"},
                           ensure_ascii=False) + "\n")
    sp = tmp_path / "state.json"
    st = json.loads(sp.read_text())
    st["trig_pending_first_seen"] = {"US.TEST1": time.time() - 660}
    sp.write_text(json.dumps(st))
    r = _run(carrier)
    assert "实拦=账户风险预算不足 (下单被拒 1 次)" in r.stdout, r.stdout
    assert "DB标签=vwap_gate_blocked" in r.stdout, r.stdout


def test_e2_price_gate_still_reported_when_no_submission(sbx):
    """无执行侧证据时仍按价格门归因 (不得把价格门说成预算)."""
    carrier, tmp_path, today = sbx
    _run(carrier)
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("UPDATE playbook_instructions SET triggered=1, "
               "skip_reason='vwap_gate_blocked(dev=-0.0045,逆BUY,下轮复评)' "
               "WHERE symbol='US.TEST1'")
    db.commit(); db.close()
    sp = tmp_path / "state.json"
    s = json.loads(sp.read_text())
    s["trig_pending_first_seen"] = {"US.TEST1": time.time() - 660}
    sp.write_text(json.dumps(s))
    r = _run(carrier)
    assert "实拦=价格门 vwap_gate_blocked" in r.stdout, r.stdout
    assert "账户风险预算不足" not in r.stdout
    assert "💰" not in r.stdout


def test_e4_stuck_intent_fires_once(sbx):
    carrier, tmp_path, today = sbx
    _run(carrier)
    db = sqlite3.connect(tmp_path / "playbook_exits.db")
    db.execute("INSERT INTO exit_intents VALUES ('intent-1','US.X','PENDING','exit_order_pending',?)",
               (time.time() - 400,))
    db.commit(); db.close()
    r2 = _run(carrier)
    assert "🚨 退出卡单: US.X" in r2.stdout
    r3 = _run(carrier)
    assert r3.stdout.strip() == "", "同一 intent 应去重"
    # 新鲜 intent (<5min) 不报
    db = sqlite3.connect(tmp_path / "playbook_exits.db")
    db.execute("INSERT INTO exit_intents VALUES ('intent-2','US.Y','HELD',NULL,?)", (time.time(),))
    db.commit(); db.close()
    r4 = _run(carrier)
    assert r4.stdout.strip() == "", "宽限期内 (<5min) 不应报卡单"


def test_e5_error_spike_threshold(sbx):
    carrier, tmp_path, today = sbx
    _run(carrier)  # round1 播种 err_offset (不回放历史)
    log = tmp_path / "ftseek_us.log"
    # +2 条 ERROR: 低于阈值 3, 静默
    with log.open("a", encoding="utf-8") as f:
        for i in range(2):
            f.write(f"2026-10-09 10:0{i}:00,000 [X] [a.b] ERROR: boom {i}\n")
    r2 = _run(carrier)
    assert r2.stdout.strip() == "", "2 条 ERROR < 阈值 3 应静默 (细粒度告警在 error_alert 钉钉侧)"
    # 再 +2 条 (本轮增量 2)? 不 — offset 已推进; 一次写 3 条才触发
    with log.open("a", encoding="utf-8") as f:
        for i in range(3):
            f.write(f"2026-10-09 10:1{i}:00,000 [X] [a.b] ERROR: same boom\n")
    r3 = _run(carrier)
    assert "ERROR +3" in r3.stdout and "same boom ×3" in r3.stdout
    r4 = _run(carrier)
    assert r4.stdout.strip() == "", "offset 已推进, 无新增应静默"


def test_e5_critical_always_fires(sbx):
    carrier, tmp_path, today = sbx
    _run(carrier)
    log = tmp_path / "ftseek_us.log"
    with log.open("a", encoding="utf-8") as f:
        f.write("2026-10-09 10:20:00,000 [X] [a.b] CRITICAL: meltdown\n")
    r2 = _run(carrier)
    assert "CRITICAL +1" in r2.stdout


def test_e3_water_level_change(sbx):
    carrier, tmp_path, today = sbx
    _run(carrier)
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("INSERT INTO capital_state "
               "(trade_env,current_equity,drawdown_pct,water_level,is_locked,lock_reason) "
               "VALUES (1,97000,-0.03,'yellow',0,NULL)")
    db.commit(); db.close()
    r2 = _run(carrier)
    assert "🟡 水位变化: green → yellow" in r2.stdout
    r3 = _run(carrier)
    assert r3.stdout.strip() == "", "同一水位状态应去重"


def test_e6_new_instruction(sbx):
    carrier, tmp_path, today = sbx
    _run(carrier)
    db = sqlite3.connect(tmp_path / "ftseek_us.db")
    db.execute("INSERT INTO playbook_instructions "
               "(date,symbol,direction,confidence,entry_price,stop_loss,take_profit,"
               "position_size,decision_id,triggered,executed) VALUES (?,?,?,?,?,?,?,?,?,0,1)",
               (today, "US.TEST2", "SELL_SHORT", 70, 50.0, 52.0, 46.0, 20, "intraday_reentry-1"))
    db.commit(); db.close()
    r2 = _run(carrier)
    assert "➕ 新增指令: US.TEST2 SELL_SHORT" in r2.stdout and "[再入场]" in r2.stdout
    r3 = _run(carrier)
    assert "➕" not in r3.stdout


def test_e1_service_down_repeats(tmp_path):
    """独立沙盒 (svc=inactive), 不复用 sbx — 同 tmp_path 双建库会 already exists."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    # 与载体同口径 (sbx 同款病灶 2026-12-10 修; E1 宕机白名单不依赖日期, 口径仍须一致)。
    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    _mk_main_db(tmp_path, today)
    _mk_exit_db(tmp_path)
    carrier = _sandbox(tmp_path, svc="inactive")
    r1 = _run(carrier)
    assert "🔴 ftseek-us 服务未运行!" in r1.stdout
    r2 = _run(carrier)
    assert "🔴 ftseek-us 服务未运行!" in r2.stdout, "宕机告警必须每轮重复 (不去重)"


def test_corrupt_state_fail_open(sbx):
    """损坏 state ⇒ 不崩 (rc=0) 且按首轮语义照发 — 绝不因自身故障吞投递."""
    carrier, tmp_path, today = sbx
    (tmp_path / "state.json").write_text("{corrupt!!", encoding="utf-8")
    r = _run(carrier)
    assert r.returncode == 0
    assert "交易日计划" in r.stdout, "损坏 state 应 fail-open 到首轮快照而非静默"


def test_missing_exit_db_warns_once(sbx, tmp_path):
    """退出账本缺失本身是告警 (退出链未产生 intent 或旧版在跑), 且只报一次."""
    os.remove(tmp_path / "playbook_exits.db")
    r1 = _run(sbx[0])
    assert "退出账本 playbook_exits.db 不存在" in r1.stdout
    r2 = _run(sbx[0])
    assert "退出账本" not in r2.stdout
