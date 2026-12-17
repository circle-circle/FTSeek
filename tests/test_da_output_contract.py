"""DA 输出契约单测 (2026-08-25, DEB-20260825 第13轮 P1/P3a/P6).

被测对象在 skill 仓 (`/root/.hermes/skills/deep-stock-analysis/scripts/llm_synth.py`),
不在本仓 → 全文件以 `skill 不可用即 skip` 保护, 不让 CI 因外部依赖缺失而红。

覆盖点 (按"最容易出事"排序):
  1. **定向补全绝不改交易决策** — 即使模型响应夹带 direction/rating/score 改写也无效 (最重要的安全不变量)
  2. `DA_SCHEMA_ENFORCE=0` 回滚开关双向有效 (关掉后连校验都不写, 但 prompt 指纹仍落盘)
  3. 接入点真的会被执行 (端到端跑 synthesize, 非只测函数 — 本议题主线病灶就是"写了但没执行")
  4. 合规输入不额外花 repair 调用 (成本上界 = 违约率 × 1 次)
  5. repair 失败不伪装成修好 (violations_after 仍留违约)
  6. 方向词表归一 (LONG/SHORT ↔ BUY/SELL_SHORT): 不归一会让校验器静默退化为空操作,
     且对外表现是"零违约"的假通过 — 第13轮回放实测踩过
  7. 异常/空输入零崩溃 (校验器跑在生产主路径上)
  8. P3a: 挑战者调用 3→1 (H5 采样影子已结案下线)

复核用途: DEB 第13轮 §E 预注册判据要求 n≥30 后复算 `tripwires_lt2` 占比 (修前基线 17%),
`test_replay_baseline_if_data_present` 即该基线的复算入口。
"""
import json
import os
import sys
import contextlib
import io
import urllib.error
from pathlib import Path

import pytest

_SKILL = "/root/.hermes/skills/deep-stock-analysis/scripts"
_SKILL_ROOT = Path(_SKILL).parent
if _SKILL not in sys.path:
    sys.path.insert(0, _SKILL)
try:
    import llm_synth as L
except Exception as _e:  # pragma: no cover - 环境无 skill 时整体跳过
    L = None
    _IMPORT_ERR = str(_e)

pytestmark = pytest.mark.skipif(L is None, reason="deep-stock-analysis skill 不可用")


def _ok_long():
    """一份完全合规的有向输出."""
    return {
        "symbol": "TEST", "direction": "BUY", "rating": "看多", "score": 7,
        "thesis": "t", "confidence": 60,
        "execution_plan": {
            "entry_price": 100, "stop_loss_price": 97, "take_profit_price": 108,
            "tripwires": [{"metric": "收盘价", "threshold": "跌破97"},
                          {"metric": "EPS", "threshold": "低于1.2"}],
            "invalidation_triggers": [{"metric": "收盘价", "operator": "<", "value": "97"},
                                      {"metric": "5日涨跌", "operator": "<", "value": "-5"}],
        },
        "bull_case": [
            {"claim_type": "earnings_beat", "thesis": "营收增长12%", "evidence": "输入营收同比12%"},
            {"claim_type": "technical_breakout", "thesis": "股价站上100", "evidence": "现价100"},
        ],
        "bear_case": [
            {"claim_type": "valuation_expensive", "thesis": "PE达到35", "evidence": "输入PE 35"},
            {"claim_type": "macro_headwind", "thesis": "利率维持5%", "evidence": "输入利率5%"},
        ],
        "risks": [],
    }


def _violating():
    """仅 tripwires 不足 (= 修前基线 17% 的那一类)."""
    bad = json.loads(json.dumps(_ok_long()))
    bad["execution_plan"]["tripwires"] = [{"metric": "情绪", "threshold": ""}]
    return bad


CHALLENGER = {"my_direction": "BUY", "my_score": 7, "verdict": "AGREE", "agreed": True,
              "independent_direction": "BUY",
              "validation": {"data": "通过", "logic": "通过", "market": "通过",
                             "risk": "不通过 缺财报日", "levels": "通过"},
              "missed_risks": ["r1"], "counter_thesis": "x"}

# 恶意 repair 响应: 结构补丁合法, 但夹带方向/评级/评分改写
MALICIOUS_REPAIR = {
    "tripwires": [{"metric": "收盘价", "threshold": "跌破97"},
                  {"metric": "VIX", "threshold": ">25"}],
    "direction": "SELL_SHORT", "rating": "强烈看空", "score": 1, "bull_case": [],
}

COLLECTED = {"symbol": "TEST",
             "snapshot": {"last_price": 100.0, "effective_price": 100.0,
                          "change_rate": 1.2, "volume": 1000000},
             "news": [], "financials": {}, "technical": {}}


@pytest.fixture
def restore_call_llm():
    orig = L._call_llm
    yield
    L._call_llm = orig


@pytest.fixture(autouse=True)
def clean_env():
    old = os.environ.pop("DA_SCHEMA_ENFORCE", None)
    new_flags = {key: os.environ.get(key) for key in
                 ("DA_PRICED_IN_UNKNOWN", "DA_DIRECTION_PLAN_CONTRACT")}
    config_flags = {key: getattr(L.config, key) for key in new_flags}
    # 本文件验证旧基线；新开关有独立专项测试，须显式隔离生产 .env.us 激活值。
    os.environ["DA_PRICED_IN_UNKNOWN"] = "0"
    os.environ["DA_DIRECTION_PLAN_CONTRACT"] = "0"
    L.config.DA_PRICED_IN_UNKNOWN = False
    L.config.DA_DIRECTION_PLAN_CONTRACT = False
    yield
    os.environ.pop("DA_SCHEMA_ENFORCE", None)
    for key, value in new_flags.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
        setattr(L.config, key, config_flags[key])
    if old is not None:
        os.environ["DA_SCHEMA_ENFORCE"] = old


def _seq_stub(responses, log):
    """按调用顺序返回 responses[i]; 越界则复用最后一个."""
    n = {"i": 0}

    def stub(system, user, **kw):
        r = responses[min(n["i"], len(responses) - 1)]
        log.append(n["i"])
        n["i"] += 1
        return json.loads(json.dumps(r))
    return stub


def test_transient_retry_diagnostics_do_not_pollute_json_stdout(monkeypatch):
    calls = []
    sleeps = []

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def read(self):
            return json.dumps(self.payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    def fake_urlopen(request, timeout=60):
        calls.append(timeout)
        if len(calls) == 1:
            raise urllib.error.URLError("ssl timeout")
        return FakeResponse({
            "choices": [{
                "message": {"content": json.dumps({"ok": True})},
                "finish_reason": "stop",
            }],
            "model": "test-model",
            "usage": {},
        })

    monkeypatch.setattr(L.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(L.time, "sleep", sleeps.append)
    stdout = io.StringIO()
    stderr = io.StringIO()

    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        result = L._call_llm("system", "user")

    assert result["ok"] is True
    assert stdout.getvalue() == ""
    assert "瞬态故障重试成功" in stderr.getvalue()
    assert sleeps == [8]


# ── 1. 安全不变量: 补全不改交易决策 ────────────────────────────────────────
def test_repair_never_changes_direction(restore_call_llm):
    """最关键的一条: 补丁白名单不含 direction/rating/score → 夹带改写结构上无效."""
    L._call_llm = lambda *a, **k: json.loads(json.dumps(MALICIOUS_REPAIR))
    tgt = _violating()
    before = (tgt["direction"], tgt["rating"], tgt["score"], len(tgt["bull_case"]))

    rep = L._repair_output_contract(tgt, "sys", "data", ["tripwires"])

    assert rep["applied"] == ["tripwires"]
    assert len(tgt["execution_plan"]["tripwires"]) == 2
    assert (tgt["direction"], tgt["rating"], tgt["score"], len(tgt["bull_case"])) == before


def test_end_to_end_direction_preserved(restore_call_llm):
    """端到端也要成立 (证明接入点被执行, 且不变量在真实调用链里保持)."""
    log = []
    L._call_llm = _seq_stub([_violating(), CHALLENGER, MALICIOUS_REPAIR], log)

    res = L.synthesize(COLLECTED)

    assert len(log) == 3, "应为 分析师+挑战者+repair 三次调用"
    assert "_contract" in res, "接入点未被执行"
    assert (res["direction"], res["rating"], res["score"]) == ("BUY", "看多", 7)
    assert "ERROR_direction_changed" not in res["_contract"]
    # _violating() 继承 _ok_long() 的合规 invalidation_triggers (2条), 仅 tripwires 不足;
    #   repair 补齐 tripwires 后 violations_after 应为空
    assert res["_contract"]["violations_after"] == []


# ── 2. 回滚开关 ───────────────────────────────────────────────────────────
def test_enforce_off_is_fully_silent(restore_call_llm):
    log = []
    L._call_llm = _seq_stub([_violating(), CHALLENGER, MALICIOUS_REPAIR], log)
    os.environ["DA_SCHEMA_ENFORCE"] = "0"

    res = L.synthesize(COLLECTED)

    assert len(log) == 2, "关闭后不应发生 repair 调用"
    assert "_contract" not in res
    assert len(res["execution_plan"]["tripwires"]) == 1, "关闭后不得改动任何字段"
    # P6 的指纹独立于 P1 开关 — 关掉契约不应丢失基线切分能力
    assert res.get("_prompt_hash") == L.PROMPT_HASH


# ── 3. 成本上界 & 失败降级 ────────────────────────────────────────────────
def test_compliant_input_costs_no_extra_call(restore_call_llm):
    log = []
    L._call_llm = _seq_stub([_ok_long(), CHALLENGER], log)

    res = L.synthesize(COLLECTED)

    assert len(log) == 2, "合规输入不应触发 repair"
    assert res["_contract"]["violations"] == []
    assert "repair" not in res["_contract"]


def test_repair_failure_does_not_fake_success(restore_call_llm):
    log = []
    L._call_llm = _seq_stub([_violating(), CHALLENGER, {"_error": "timeout"}], log)

    res = L.synthesize(COLLECTED)

    assert "_error" not in res and res["direction"] == "BUY", "主流程必须完整返回"
    assert res["_contract"]["repair"]["ok"] is False
    assert any("tripwires_lt2" in v for v in res["_contract"]["violations_after"]), \
        "补全失败时违约必须仍然可见"


# ── 4. 校验器判别正确性 ───────────────────────────────────────────────────
def test_compliant_sample_has_no_violation():
    assert L._validate_output_contract(_ok_long())["violations"] == []


def test_generic_claim_requires_numeric_anchor():
    sample = _ok_long()
    sample["bull_case"][0] = {
        "claim_type": "product_catalyst",
        "thesis": "公司旗舰产品获批",
        "evidence": "新闻披露旗舰产品获批",
    }
    violations = L._validate_output_contract(sample)["violations"]
    assert violations.count("generic_claim: bull_case 论据无数字锚点") == 1


def test_numeric_anchor_may_be_in_evidence():
    sample = _ok_long()
    sample["bull_case"][0] = {
        "claim_type": "product_catalyst",
        "thesis": "公司旗舰产品获批",
        "evidence": "公告日期为2026-09-08",
    }
    assert not any(v.startswith("generic_claim")
                   for v in L._validate_output_contract(sample)["violations"])


def test_empty_threshold_tripwire_not_counted():
    r = L._validate_output_contract(_violating())
    assert any(v.startswith("tripwires_lt2") for v in r["violations"])
    assert "tripwires" in r["repairable"]


@pytest.mark.parametrize("direction,sl,tp,tag", [
    ("BUY", 110, 108, "price_order_invalid_long"),     # 多头止损高于入场
    ("SELL_SHORT", 96, 92, "price_order_invalid_short"),  # 空头止损低于入场
])
def test_price_order_must_match_direction(direction, sl, tp, tag):
    s = _ok_long()
    s["direction"] = direction
    s["execution_plan"]["stop_loss_price"] = sl
    s["execution_plan"]["take_profit_price"] = tp
    assert any(v.startswith(tag) for v in L._validate_output_contract(s)["violations"])


def test_claim_type_enum_enforced():
    s = _ok_long()
    s["bull_case"] = [{"claim_type": "made_up"}, {"claim_type": "earnings_beat"}]
    assert any(v.startswith("claim_type_invalid")
               for v in L._validate_output_contract(s)["violations"])


# ── 飞刀几何一致性机检 (v0.80, 2026-09-14) ─────────────────────────────────
# 病灶: 盘前涨跌<-5% 的 LONG, chase_cap < 昨收×0.95(飞刀线) → 价格回升出飞刀区
#   (唯一可成交时刻)必越禁追线 → B门与 chase_cap 终态闸联合成空集 = 结构性死指令。
# 实证 9/14: HPE(昨收62.09/禁追58.00<58.98) / NOK(昨收11.13/禁追10.50<10.57)。
def _knife_long(cap, prev_close=62.0894, pre_chg=-7.746, direction="BUY"):
    s = _ok_long()
    s["direction"] = direction
    s["execution_plan"]["chase_cap_price"] = cap
    snap = {"prev_close_price": prev_close, "pre_change_rate": pre_chg}
    return s, snap


def test_knife_geometry_fires_on_real_hpe():
    """HPE 真实值: 禁追58.00 < 飞刀线58.98 → 必须命中。"""
    s, snap = _knife_long(58.0)
    v = L._validate_output_contract(s, snapshot=snap)["violations"]
    assert any(x.startswith("knife_geometry_conflict") for x in v), v


def test_knife_geometry_negative_prechange_parsed():
    """回归钉: pre_change_rate 是**负数**字段 — 误用只接受正数的解析器会让门静默失效。

    首版 bug: _as_num(-7.746)=None → 门对全部真实样本不触发 (假绿)。
    本测试用真实负值, 若有人改回正数解析器即红。
    """
    s, snap = _knife_long(58.0, pre_chg=-7.746)
    assert snap["pre_change_rate"] < 0, "fixture 必须是负涨跌幅 (钉住负数解析路径)"
    assert any(x.startswith("knife_geometry_conflict")
               for x in L._validate_output_contract(s, snapshot=snap)["violations"])


def test_knife_geometry_cap_above_line_ok():
    """禁追线 ≥ 飞刀线 → 可成交窗非空, 不报。"""
    s, snap = _knife_long(59.5)  # 59.5 > 58.98
    assert not any(x.startswith("knife_geometry_conflict")
                   for x in L._validate_output_contract(s, snapshot=snap)["violations"])


def test_knife_geometry_cap_exactly_on_line_ok():
    """边界: chase_cap 恰等于飞刀线 → 不报 (规则是 ≥, 非 >)。

    fixture 用未 round 的精确乘积 — round 到 4 位会比真实线低 3e-5 而误触发,
    测的就不是边界语义了。
    """
    s, snap = _knife_long(62.0894 * 0.95)  # 恰等于飞刀线
    assert not any(x.startswith("knife_geometry_conflict")
                   for x in L._validate_output_contract(s, snapshot=snap)["violations"])


def test_knife_geometry_cap_just_below_line_fires():
    """边界另一侧: 低于飞刀线 1e-6 也报 (规则严格是 <)。"""
    s, snap = _knife_long(62.0894 * 0.95 - 1e-6)
    assert any(x.startswith("knife_geometry_conflict")
               for x in L._validate_output_contract(s, snapshot=snap)["violations"])


@pytest.mark.parametrize("pre_chg", [-4.9, -2.0, 0.0, 3.5])
def test_knife_geometry_only_below_minus5(pre_chg):
    """盘前未达 -5% 飞刀区 → 即便禁追线很低也不报 (B门只管 <-5%)。"""
    s, snap = _knife_long(50.0, pre_chg=pre_chg)  # cap 远低于飞刀线
    assert not any(x.startswith("knife_geometry_conflict")
                   for x in L._validate_output_contract(s, snapshot=snap)["violations"])


def test_knife_geometry_short_never_fires():
    """B门只约束 LONG — SHORT 不报 (AAOI/NBIS 9/14 盘前-7%/-8% SHORT 均正常)。"""
    s, snap = _knife_long(50.0, direction="SELL_SHORT")
    s["execution_plan"]["stop_loss_price"] = 108
    s["execution_plan"]["take_profit_price"] = 92
    assert not any(x.startswith("knife_geometry_conflict")
                   for x in L._validate_output_contract(s, snapshot=snap)["violations"])


def test_knife_geometry_no_snapshot_no_violation():
    """老调用点/测试不传 snapshot → 判定跳过, 零行为变更。"""
    s, _ = _knife_long(58.0)
    assert not any(x.startswith("knife_geometry_conflict")
                   for x in L._validate_output_contract(s)["violations"])


def test_knife_geometry_no_cap_no_violation():
    """LLM 未写禁追线 (chase_cap=null) → 无冲突可判, 不报。"""
    s, snap = _knife_long(None)
    assert not any(x.startswith("knife_geometry_conflict")
                   for x in L._validate_output_contract(s, snapshot=snap)["violations"])


def test_knife_geometry_is_record_only_not_repairable():
    """机检只报告不改 chase_cap (改价=改交易决策, 属门禁范畴非结构补全)。"""
    s, snap = _knife_long(58.0)
    r = L._validate_output_contract(s, snapshot=snap)
    assert any(x.startswith("knife_geometry_conflict") for x in r["violations"])
    assert "chase_cap" not in r["repairable"] and "prices" not in r["repairable"], \
        "飞刀几何冲突不得进入定向补全白名单"


def test_skip_requires_reason():
    r = L._validate_output_contract({"direction": "SKIP", "rating": "观望", "score": 4})
    assert "skip_reason_missing" in r["violations"]
    assert "skip_reason" in r["repairable"]
    # SKIP 不应因缺价位/tripwire 被判违约
    assert not any(v.startswith("prices_missing") for v in r["violations"])
    assert L._validate_output_contract(
        {"direction": "SKIP", "skip_reason": "缺盘前量能确认"})["violations"] == []


# ── 5. 方向词表归一 (静默失效防护) ────────────────────────────────────────
@pytest.mark.parametrize("alias,canonical", [("LONG", "BUY"), ("SHORT", "SELL_SHORT"),
                                             ("SELL", "SELL_SHORT")])
def test_direction_aliases_normalized(alias, canonical):
    """不归一的后果不是报错而是静默走 SKIP 分支 = 校验器空操作 + "零违约"假通过."""
    src = _ok_long() if canonical == "BUY" else {
        "direction": canonical, "rating": "看空", "score": 7,
        "execution_plan": {"entry_price": 100, "stop_loss_price": 104,
                           "take_profit_price": 92,
                           "tripwires": [{"metric": "a", "threshold": "b"},
                                         {"metric": "c", "threshold": "d"}],
                           "invalidation_triggers": [{"metric": "收盘价", "operator": "<", "value": "92"},
                                                      {"metric": "5日涨跌", "operator": "<", "value": "-5"}]},
        "bull_case": [
            {"claim_type": "earnings_beat", "thesis": "营收增长12%"},
            {"claim_type": "macro_tailwind", "evidence": "利率回落至4%"},
        ],
        "bear_case": [
            {"claim_type": "technical_breakdown", "thesis": "跌破92"},
            {"claim_type": "insider_bearish", "evidence": "内部人减持10%"},
        ],
    }
    src["direction"] = alias
    assert L._validate_output_contract(src)["violations"] == []

    # 归一后仍须能抓出结构缺失 (不是一律放过)
    bad = json.loads(json.dumps(src))
    bad["execution_plan"]["tripwires"] = []
    assert any(v.startswith("tripwires_lt2") for v in L._validate_output_contract(bad)["violations"])


def test_unknown_direction_treated_as_skip():
    """未登记的词表按 SKIP 处理 (保守), 但必须留下 skip_reason 违约痕迹 — 不静默放过."""
    assert L._validate_output_contract(
        {"direction": "HOLD_XYZ"})["violations"] == ["skip_reason_missing"]


# ── 6. 鲁棒性 (校验器在生产主路径上) ──────────────────────────────────────
@pytest.mark.parametrize("bad_input", [
    {}, {"direction": None}, {"direction": "BUY"},
    {"direction": "BUY", "execution_plan": None},
    {"direction": "BUY", "execution_plan": {"tripwires": "notalist"}},
    {"direction": "BUY", "execution_plan": {"tripwires": [None, 5]}, "bull_case": None},
])
def test_validator_never_raises(bad_input):
    L._validate_output_contract(bad_input)


# ── 7. P6 观测 & P3a 减法 ─────────────────────────────────────────────────
def test_prompt_fingerprint_properties():
    import re
    assert re.fullmatch(r"[0-9a-f]{12}", L.PROMPT_HASH)
    assert L._prompt_fingerprint("a") != L._prompt_fingerprint("b")
    assert L._prompt_fingerprint("a", "b") == L._prompt_fingerprint("a", "b")


def test_challenger_called_once_not_thrice(restore_call_llm):
    """P3a: DEB-20260723 H5 采样影子 (flip 0/107, 零消费方) 已结案下线."""
    log = []
    L._call_llm = _seq_stub([CHALLENGER], log)

    res = L._run_challenger({"direction": "BUY", "score": 7}, "原始数据段")

    assert len(log) == 1, "采样影子未下线, 仍在多打调用"
    assert res["_direction_samples"] == ["BUY"], "下游字段契约必须保留 (单元素)"
    assert res.get("_challenger_prompt_hash")


def test_call_llm_records_finish_reason_and_usage(restore_call_llm):
    """截断诊断的关键判别式: finish_reason == 'length' (区分"模型不听话"与"字数不够")."""
    import urllib.request as ur

    class _Resp:
        def __init__(self, body):
            self._b = body.encode("utf-8")

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    orig = ur.urlopen
    try:
        ur.urlopen = lambda req, timeout=60: _Resp(json.dumps({
            "model": "m", "usage": {"total_tokens": 33},
            "choices": [{"finish_reason": "stop",
                         "message": {"content": '{"direction":"BUY"}'}}]}))
        out = L._call_llm("s", "u")
        assert out["_finish_reason"] == "stop"
        assert out["_usage"]["total_tokens"] == 33

        # 截断: JSON 解析失败, 但元信息必须带回来 (此前是静默 fallback)
        ur.urlopen = lambda req, timeout=60: _Resp(json.dumps({
            "model": "m", "usage": {"total_tokens": 3000},
            "choices": [{"finish_reason": "length",
                         "message": {"content": '{"direction":"BU'}}]}))
        out2 = L._call_llm("s", "u")
        assert "_error" in out2
        assert out2["_finish_reason"] == "length"
        assert out2["_usage"]["total_tokens"] == 3000
        # [2026-09-18] 正文尾巴一并带回: 区分"截断"(抬预算) vs "回了废话"(改 prompt)
        assert out2["_raw_len"] == len('{"direction":"BU')
        assert out2["_raw_tail"] == '{"direction":"BU'
    finally:
        ur.urlopen = orig


def test_challenger_fallback_keeps_primary_diagnosis(restore_call_llm):
    """2026-09-18: fallback (T2 独立模型档) 的原发失败原因不得被丢弃。

    背景: 伪独立率全窗 5/109 (9/18 当日 3/23=13%), 但这批样本笔均净 −$60.92;
    而"为什么 fallback"此前完全不可观测 (result 被覆盖) ⇒ 无法定因, 无法修。
    """
    log = []
    primary_err = {"_error": "HTTP Error 429: Too Many Requests",
                   "_finish_reason": None, "_raw_len": 0}
    L._call_llm = _seq_stub([primary_err, CHALLENGER], log)

    res = L._run_challenger({"direction": "BUY", "score": 7}, "原始数据段")

    assert res["_challenger_fallback"] is True
    assert "429" in res["_challenger_primary_error"]
    assert res["_challenger_primary_finish"] is None
    assert res["_challenger_primary_raw_len"] == 0
    # T2 = 换家族的独立模型 (不再回落分析师本体)
    assert res["_challenger_tier"] == "fallback_independent"
    assert res["_challenger_model_used"] == L.CHALLENGER_FALLBACK_MODEL
    assert res["_challenger_self_debate"] is False
    # 且必须经由 _merge_debate_results 落到 _debate (消费者才看得到)
    merged = L._merge_debate_results({"symbol": "TEST", "direction": "BUY", "score": 7}, res)
    deb = merged["_debate"]
    assert deb["challenger_fallback"] is True
    assert "429" in deb["challenger_primary_error"]
    assert deb["challenger_tier"] == "fallback_independent"
    assert deb["challenger_self_debate"] is False
    assert deb["challenger_model"] == L.CHALLENGER_FALLBACK_MODEL
    assert deb["challenger_attempts"] == res["_challenger_attempts"]
    assert len(deb["challenger_attempts"]) == 2
    assert "429" in deb["challenger_attempts"][0]["error"]
    # 独立模型 (换家族) 的一致 ⇒ 仍可升 confidence (2026-09-18 语义对齐)
    assert "confidence提升" in merged["debate_outcome"]


def test_challenger_chain_tier3_and_self_debate(restore_call_llm):
    """链条深度: T3 (关思考降级档) → T4 (同模型自辩, 必须显式标记)。"""
    err = {"_error": "HTTP Error 503: Service Unavailable"}
    # T1 失败 → T2 失败 → T3 成功
    L._call_llm = _seq_stub([err, err, CHALLENGER], [])
    res = L._run_challenger({"direction": "BUY", "score": 7}, "d")
    assert res["_challenger_tier"] == "fallback_independent_nonthinking"
    assert res["_challenger_model_used"] == L.CHALLENGER_FALLBACK_MODEL_2
    assert res["_challenger_self_debate"] is False

    # T1/T2/T3 全失败 → T4 同模型自辩 (末位兜底), 且不得升 confidence
    L._call_llm = _seq_stub([err, err, err, CHALLENGER], [])
    res2 = L._run_challenger({"direction": "BUY", "score": 7}, "d")
    assert res2["_challenger_tier"] == "self_debate"
    assert res2["_challenger_self_debate"] is True
    assert res2["_challenger_model_used"] == L.MODEL
    merged = L._merge_debate_results({"symbol": "TEST", "direction": "BUY", "score": 7}, res2)
    assert merged["_debate"]["challenger_self_debate"] is True
    assert "confidence提升" not in merged["debate_outcome"], "同模型自辩不得升 confidence"


def test_challenger_all_failed_preserves_every_attempt_usage(restore_call_llm):
    """全失败 return None 也不能丢原发已付 token（日报成本下限不得再漏记）。"""
    errors = [
        {"_error": f"bad json {i}", "_finish_reason": "length",
         "_usage": {"prompt_tokens": 100 + i, "completion_tokens": 200 + i,
                    "completion_tokens_details": {"reasoning_tokens": 50 + i}}}
        for i in range(4)
    ]
    L._call_llm = _seq_stub(errors, [])
    initial = {"symbol": "TEST", "direction": "BUY", "score": 7}
    assert L._run_challenger(initial, "d") is None
    attempts = initial["_challenger_attempts"]
    assert len(attempts) == 4
    assert [a["tier"] for a in attempts] == [
        "primary", "fallback_independent", "fallback_independent_nonthinking", "self_debate"]
    assert all(not a["success"] for a in attempts)
    assert attempts[2]["usage"]["completion_tokens_details"]["reasoning_tokens"] == 52


def test_challenger_chain_family_independence():
    """家族约束守卫: 挑战者链不得出现与分析师同家族的模型 (禁「一个模型自辩自裁」)。

    分析师 MODEL 属阿里 qwen 家族 ⇒ primary 与两档 fallback 都必须是别的家族,
    且两档 fallback 彼此不同家族; T4 (self_debate) 只在末位兜底出现且带标记。
    """
    def fam(m):
        ml = str(m).lower()
        for f, keys in (("qwen", ("qwen", "qw")), ("deepseek", ("deepseek",)),
                        ("glm", ("glm",)), ("kimi", ("kimi", "moonshot"))):
            if any(k in ml for k in keys):
                return f
        return "unknown"

    assert fam(L.MODEL) == "qwen"
    assert fam(L.CHALLENGER_MODEL) != fam(L.MODEL), "primary 挑战者不得与分析师同家族"
    assert fam(L.CHALLENGER_FALLBACK_MODEL) not in (fam(L.MODEL), fam(L.CHALLENGER_MODEL))
    assert fam(L.CHALLENGER_FALLBACK_MODEL_2) not in (fam(L.MODEL), fam(L.CHALLENGER_MODEL))
    assert fam(L.CHALLENGER_FALLBACK_MODEL) != fam(L.CHALLENGER_FALLBACK_MODEL_2), \
        "两档 fallback 必须换不同家族 (单点失败不共因)"


def test_challenger_primary_diagnosis_absent_on_clean_run(restore_call_llm):
    """正常路径不得凭空填诊断字段 (否则日报会把健康调用误报成 fallback)。"""
    log = []
    L._call_llm = _seq_stub([CHALLENGER], log)
    res = L._run_challenger({"direction": "BUY", "score": 7}, "原始数据段")
    assert res.get("_challenger_fallback") is None
    assert res.get("_challenger_primary_error") is None
    merged = L._merge_debate_results({"symbol": "TEST", "direction": "BUY", "score": 7}, res)
    assert merged["_debate"]["challenger_primary_error"] is None


# ── 8. 修前基线复算入口 (DEB 第13轮 §E 判据用) ────────────────────────────
def test_replay_baseline_if_data_present():
    """回放真实候选算 tripwires<2 占比. 修前基线 = 18/107 = 17% (v2 窗 8/14-8/24).

    **必须按 8/14 切窗** (数据口径七律#2): 不切窗跑全史会得到 ~77% 的假象 —
    早期 opportunity_scan 的 bridge 格式根本不落 `tripwires` 字段, 缺字段被计为违约,
    与"模型没写 tripwire"是两回事。第13轮实测: 全史 299/388=77.1% vs v2 窗 18/107=17%。

    注: bridge 落库不含 bull_case/bear_case → 这两类检查无法由回放覆盖, 故只断言 tripwire 一项。
    数据缺失时跳过 (本测试不制造数据依赖)。
    """
    import glob
    import re

    V2_START = "2026-08-14"  # challenger v2 上线日 = 现行 prompt 形态起点

    def _window(paths, lo=None):
        out = []
        for f in paths:
            m = re.search(r"(\d{4}-\d{2}-\d{2})\.json$", f)
            if m and (lo is None or m.group(1) >= lo):
                out.append(f)
        return out

    all_files = glob.glob("data/opportunity_scan_*.json")
    files = _window(all_files, V2_START)
    if not files:
        pytest.skip("无 v2 窗 (>=%s) 的 opportunity_scan 数据" % V2_START)

    def _load(paths):
        cands = []
        for f in paths:
            try:
                d = json.load(open(f, encoding="utf-8"))
            except Exception:
                continue
            for key in ("candidates", "opportunities", "top_candidates"):
                if isinstance(d.get(key), list):
                    cands.extend(d[key])
                    break
        return cands

    def _lt2_rate(cands):
        lt2 = 0
        for c in cands:
            src = {"direction": str(c.get("direction") or "SKIP").upper(),
                   "skip_reason": c.get("skip_reason", ""),
                   "execution_plan": {"entry_price": c.get("entry_price"),
                                      "stop_loss_price": c.get("stop_loss"),
                                      "take_profit_price": c.get("take_profit"),
                                      "tripwires": c.get("tripwires") or []}}
            if any(v.startswith("tripwires_lt2")
                   for v in L._validate_output_contract(src)["violations"]):
                lt2 += 1
        return lt2, len(cands)

    cands = _load(files)
    if not cands:
        pytest.skip("v2 窗数据文件内无候选")
    lt2, n = _lt2_rate(cands)
    print("\n  [v2 窗 >=%s] tripwires<2 = %d/%d = %.1f%%  (修前基线 17%%)"
          % (V2_START, lt2, n, 100.0 * lt2 / n))

    # 有向分支必须真的被走到 — 否则"零违约"是校验器空操作导致的假通过 (第13轮踩过)
    directional = sum(1 for c in cands
                      if str(c.get("direction") or "").upper() in
                      ("BUY", "SELL_SHORT", "LONG", "SHORT", "SELL"))
    assert directional > 0, "回放未走有向分支, 结果不可信 (词表可能又变了)"


# ══ 9. 第14轮 P8/P9/P12: score_band 契约 + 证伪挑战者 + merge 同向取低 ══════════
class TestRound14:
    """DEB-20260825 第14轮. 核心修复: score 从"模型自由点估值"(塌缩到7.0)改为
    三档可判定枚举+代码映射, 恢复 merge 的 |orig-chall|>3→SKIP 改判规则可触发."""

    def test_score_band_maps_to_number(self):
        """P8: score_band 三档 → 数字, 原始 score 保留为 score_legacy."""
        r = {"score": 7, "score_band": "HIGH"}
        L._apply_score_band(r)
        assert r["score"] == 8.0 and r["score_legacy"] == 7.0
        assert r["_score_band_applied"] == "HIGH"

    def test_score_band_low(self):
        r = {"score_band": "LOW"}
        L._apply_score_band(r)
        assert r["score"] == 3.0

    def test_score_band_absent_no_change(self):
        """向后兼容: 模型没给 band 时不动旧 score (不惩罚)."""
        r = {"score": 7}
        L._apply_score_band(r)
        assert r["score"] == 7 and "score_legacy" not in r

    def test_score_band_off_switch(self):
        """回滚开关 DA_SCORE_BAND=0 → 不应用映射."""
        os.environ["DA_SCORE_BAND"] = "0"
        try:
            r = {"score": 7, "score_band": "HIGH"}
            L._apply_score_band(r)
            assert r["score"] == 7
        finally:
            os.environ.pop("DA_SCORE_BAND", None)

    def test_merge_skip_rule_revived_by_band(self):
        """P8 核心: 分析师HIGH(8) vs 挑战者LOW(3) 真反向 → 档间差5>3 → SKIP.
        修复前: score 都塌缩到7.0, 差上界1.0, 该规则 0/107 结构性死亡."""
        init = {"direction": "BUY", "score_band": "HIGH", "rating": "看多",
                "confidence": "中", "bull_case": [{"thesis": "x", "claim_type": "earnings_beat"}],
                "bear_case": [], "risks": []}
        L._apply_score_band(init)
        ch = {"my_direction": "SELL_SHORT", "my_score_band": "LOW", "agreed": False,
              "verdict": "DISAGREE", "validation": {}, "missed_risks": [], "challenged_claims": []}
        out = L._merge_debate_results(init, ch)
        assert out["direction"] == "SKIP", "档间差应复活>3改判"
        assert out["score"] == 3.0

    def test_p12_challenger_more_conservative_lowers_score(self):
        """丙1 (PROPOSAL-20260905): 同向挑战者分更低 → 不覆写, 影子记录.
        修复前: 取低覆写把 HIGH 档 77% 拉平 8.0→6.0, 打分区分度归零."""
        init = {"direction": "BUY", "score": 7.0, "rating": "看多", "confidence": "中",
                "bull_case": [{"thesis": "x", "claim_type": "earnings_beat"}], "bear_case": [], "risks": []}
        ch = {"my_direction": "BUY", "my_score": 5.0, "agreed": True, "verdict": "AGREE",
              "validation": {}, "missed_risks": [], "challenged_claims": []}
        out = L._merge_debate_results(dict(init), dict(ch))
        assert out["score"] == 7.0
        assert out.get("_challenger_score_shadow") == 5.0
        assert out.get("_score_lowered_by_challenger") is True

    def test_p12_challenger_more_aggressive_no_lower(self):
        """丙1: 挑战者更激进 → 影子照记, 无覆写标记."""
        init = {"direction": "BUY", "score": 7.0, "rating": "看多", "confidence": "中",
                "bull_case": [{"thesis": "x", "claim_type": "earnings_beat"}], "bear_case": [], "risks": []}
        ch = {"my_direction": "BUY", "my_score": 8.0, "agreed": True, "verdict": "AGREE",
              "validation": {}, "missed_risks": [], "challenged_claims": []}
        out = L._merge_debate_results(dict(init), dict(ch))
        assert out["score"] == 7.0
        assert out.get("_challenger_score_shadow") == 8.0
        assert "_score_lowered_by_challenger" not in out

    def test_challenger_band_mapped(self):
        """P9d+丙1: 挑战者 my_score_band → my_score 数字映射进影子分, 不覆写分析师 score."""
        init = {"direction": "BUY", "score": 7.0, "rating": "看多", "confidence": "中",
                "bull_case": [{"thesis": "x", "claim_type": "earnings_beat"}], "bear_case": [], "risks": []}
        ch = {"my_direction": "BUY", "my_score_band": "LOW", "my_score": 7,
              "agreed": True, "verdict": "AGREE", "validation": {}, "missed_risks": [],
              "challenged_claims": []}
        out = L._merge_debate_results(dict(init), ch)
        # LOW→3.0 映射后仅进影子分, 分析师 score 保持 7.0
        assert out["score"] == 7.0
        assert out.get("_challenger_score_shadow") == 3.0
        assert out.get("_score_lowered_by_challenger") is True

    def test_invalidation_triggers_validator(self):
        """P10: 机器可核销失效条件 — 外部标的/自由文本不算, 本股+</>+纯数字才算."""
        base = {"direction": "BUY", "rating": "看多", "score": 7,
                "execution_plan": {"entry_price": 100, "stop_loss_price": 97,
                                   "take_profit_price": 108,
                                   "tripwires": [{"metric": "a", "threshold": "b"},
                                                 {"metric": "c", "threshold": "d"}]},
                "bull_case": [{"claim_type": "earnings_beat", "thesis": "营收增长12%"},
                              {"claim_type": "technical_breakout", "evidence": "股价站上100"}],
                "bear_case": [{"claim_type": "valuation_expensive", "thesis": "PE达到35"},
                              {"claim_type": "macro_headwind", "evidence": "利率维持5%"}]}
        # 外部标的 tripwires 不能回填 → 违约
        r = L._validate_output_contract(base)
        assert any(v.startswith("invalidation_triggers_lt2") for v in r["violations"])
        # 但只报告不repair (不进入定向补全白名单)
        assert "invalidation_triggers" not in r["repairable"]

    def test_invalidation_triggers_backfill_from_tripwires(self):
        """P10 兼容: 旧 tripwires 若符合本股可判定格式 (metric匹配+threshold=<数字) 则回填."""
        base = {"direction": "BUY", "rating": "看多", "score": 7,
                "execution_plan": {"entry_price": 100, "stop_loss_price": 97,
                                   "take_profit_price": 108,
                                   "tripwires": [{"metric": "收盘价", "threshold": "<97"},
                                                 {"metric": "盘前涨跌幅", "threshold": ">3"}]},
                "bull_case": [{"claim_type": "earnings_beat", "thesis": "营收增长12%"},
                              {"claim_type": "technical_breakout", "evidence": "股价站上100"}],
                "bear_case": [{"claim_type": "valuation_expensive", "thesis": "PE达到35"},
                              {"claim_type": "macro_headwind", "evidence": "利率维持5%"}]}
        r = L._validate_output_contract(base)
        assert not any(v.startswith("invalidation_triggers_lt2") for v in r["violations"]), \
            "可判定的旧 tripwires 应回填为满足 invalidation_triggers"

    def test_volume_ratio_metric_replaces_raw_volume(self):
        sample = _ok_long()
        sample["execution_plan"]["invalidation_triggers"] = [
            {"metric": "量比", "operator": ">", "value": 2.0},
            {"metric": "收盘价", "operator": "<", "value": 97},
        ]
        assert not any(v.startswith("invalidation_triggers_lt2")
                       for v in L._validate_output_contract(sample)["violations"])

        sample["execution_plan"]["invalidation_triggers"][0]["metric"] = "成交量"
        assert any(v.startswith("invalidation_triggers_lt2")
                   for v in L._validate_output_contract(sample)["violations"])

    def test_skill_version_sources_are_consistent(self):
        skill_text = (_SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        changelog = (_SKILL_ROOT / "references" / "CHANGELOG.md").read_text(encoding="utf-8")
        pipeline = (_SKILL_ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
        frontmatter_version = next(
            line.split(":", 1)[1].strip()
            for line in skill_text.splitlines() if line.startswith("version:"))
        latest_changelog_version = next(
            line.split()[1].removeprefix("v")
            for line in changelog.splitlines() if line.startswith("## v"))
        # 2026-09-14 v0.79 盘前数据有效性批 (VIX 代理 / 覆盖审计子项 / 板块脉搏日期守卫 /
        #   快照 T-1 口径标注): 三处版本号同步升, 本行是同步棘轮 (历史漏更两次, 见
        #   CHANGELOG 头注 "改 skill 代码的提交必须同步改 SKILL.md 的 version:")。
        assert frontmatter_version == latest_changelog_version == "0.99"
        assert '.Path(__file__).resolve().parents[1] / "SKILL.md"' in pipeline
        assert "^version:" in pipeline


class TestDAMainScheduleWindow:
    def test_full_mode_has_et_window_guard_with_force_escape(self):
        pipeline = (_SKILL_ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
        assert "755 <= _hm <= 815" in pipeline
        assert "DA_MAIN_ET_WINDOW" in pipeline
        assert "not args.fresh_event" in pipeline
        assert "not args.force" in pipeline

    def test_late_window_rejection_is_loud_not_silent(self):
        """v0.93 复查P1-b: 迟发拒绝 (hm>815) 必须 exit 2, 不得与「跑了没事」同貌。

        病灶: EDT 季 agent job 启动延迟超窗 ⇒ DA 全天零指令而 exit 0 静默
        (10-06 实测余量仅 4.2min)。过早拒绝维持 exit 0 (DST off-season 载体
        预期发车, 契约内静默) — 两侧都要钉住, 防「全静默」或「全响」的过度修正。
        """
        pipeline = (_SKILL_ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
        assert "if _hm > 815:" in pipeline
        assert "sys.exit(2)" in pipeline

    def test_cli_exit_code_is_not_swallowed(self):
        """v0.93 根因修: `__main__` 收尾必须真把 _exit_code 交给解释器。

        病灶: 原收尾只算 _exit_code 不用 (仅 _cli_teardown 的 os._exit 路径生效),
        线程干净 ⇒ 解释器 exit 0 ⇒ sys.exit(1)/未捕获异常全被吞成「成功」。
        实测钉案: `--mode analyze` 缺 --symbol 修复前 exit=0。
        """
        pipeline = (_SKILL_ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
        assert "sys.exit(_exit_code)" in pipeline

    def test_et_clock_uses_zoneinfo_not_month_heuristic(self):
        """v0.93: `_et_now()` 必须以 zoneinfo 为真源, 月份启发式只可作 tzdata 缺失回退。

        病灶: `3<=month<=11 → -4h` 在 11 月 (EST 已生效) / 3 月上旬 (EDT 未生效) 钟错 1h,
        实测 2026-11-05 21:00 CST 发车真实 08:00 EST (窗内) 被读成 09:00 (窗外错拒)。
        与 llm_universe_scan._now_et 8/26 修复同款 (那次是 cmd_confirm 整冬静默错样)。
        """
        import re
        pipeline = (_SKILL_ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
        src = re.search(r"def _et_now\(\):(.*?)\ndef ", pipeline, re.S).group(1)
        assert 'ZoneInfo' in src and 'America/New_York' in src
        # zoneinfo 必须是 try 的首选项, 月份启发式必须落在 except 回退支里
        assert src.index("ZoneInfo") < src.index("3 <= _dt.now().month <= 11")
        assert "except Exception" in src


class TestRFC133:
    """RFC-133 DA prompt 审计修正批 A+B: 把一次性 grep 冒烟固化为回归测试.

    版本棘轮 (0.91) 只保证"版本号改了", 不保证"修复文本还在" — 历史上 prompt 常在
    未升版本号的情况下被改动 (PROMPT_HASH 机制的由来)。本组钉死 A+B 两处关键文本,
    防止后续重构把量比旧臂或 3 天连续推荐死规则悄悄带回来。
    """

    def test_fix_a_high_criterion_uses_premarket_volume_caliber(self):
        user_contract = L._USER_CONTRACT_RENDERED
        assert "量比<1.5" not in user_contract
        assert "盘前成交量未见放量" in user_contract
        assert "量比/换手率是上一交易日口径" in user_contract
        assert "盘前涨跌幅/盘前成交量" in L.SYSTEM_PROMPT
        assert "RFC-133 时点错配修正" in L.SYSTEM_PROMPT

    def test_fix_b_three_day_repeat_dead_rule_stays_deleted(self):
        user_contract = L._USER_CONTRACT_RENDERED
        for stale in ("过去3天内已被你推荐", "这次有何不同"):
            assert stale not in L.SYSTEM_PROMPT
            assert stale not in user_contract
        assert "三类信息可用" not in user_contract
        assert "两类信息可用" in user_contract


class TestMarketTrendPropagation:
    def test_code_market_trend_renders_in_market_environment(self):
        collected = {
            "symbol": "TEST",
            "market_context": {
                "_source": "market_context_v041",
                "market_trend": {
                    "premarket": {"trend": "DOWN", "spy_chg_pct": -0.35,
                                  "qqq_chg_pct": -0.67},
                    "daily": {"trend": "UP", "spy_trend": "UP", "qqq_trend": "UP"},
                },
            },
        }
        prompt_data = L._format_data_for_prompt(collected)
        assert "## 大盘环境" in prompt_data
        assert "大盘趋势(代码判定, SPY/QQQ): 盘前DOWN (SPY -0.35%, QQQ -0.67%); 日线UP" in prompt_data

    def test_data_collector_classifies_premarket_and_daily_trends(self):
        import data_collector
        spy_context = {
            "trend": "UP",
            "snapshot": {"pre_chg_pct": -0.35},
        }
        qqq_context = {
            "trend": "UP",
            "snapshot": {"pre_chg_pct": -0.67},
        }
        market_trend = data_collector.classify_market_trend(spy_context, qqq_context)
        assert market_trend["premarket"]["trend"] == "DOWN"
        assert market_trend["premarket"]["spy_chg_pct"] == -0.35
        assert market_trend["premarket"]["qqq_chg_pct"] == -0.67
        assert market_trend["daily"]["trend"] == "UP"

    def test_code_industry_trend_renders_in_industry_comparison(self):
        collected = {
            "symbol": "TEST",
            "industry_peers": {
                "industry": "Semiconductors",
                "caliber_version": "session_effective_v1",
                "peers": [],
                "peer_count": 8,
                "industry_avg_chg_today_pct": -0.2,
                "industry_avg_chg_5d_pct": 6.2,
                "industry_trend": {
                    "today": "DOWN",
                    "five_day": "UP",
                    "combined": "MIXED",
                },
            },
        }
        prompt_data = L._format_data_for_prompt(collected)
        assert "## 行业对比 (Semiconductors)" in prompt_data
        assert "行业趋势(代码判定, peer均值): 今日DOWN, 5日UP, 综合MIXED" in prompt_data

    def test_data_collector_classifies_industry_trend(self):
        import data_collector
        industry_trend = data_collector.classify_industry_trend(
            today_change=-0.2, five_day_change=6.2, peer_count=8)
        assert industry_trend == {
            "today": "DOWN",
            "five_day": "UP",
            "combined": "MIXED",
        }
        empty_trend = data_collector.classify_industry_trend(0, 0, peer_count=0)
        assert empty_trend == {
            "today": "UNKNOWN",
            "five_day": "UNKNOWN",
            "combined": "UNKNOWN",
        }

    def test_scan_condition_renders_in_market_environment(self):
        condition = "扫描51只候选：10涨34跌7平，平均-2.7%，普跌行情"
        collected = {
            "symbol": "TEST",
            "market_context": {"_source": "market_context_v041", "scan_condition": condition},
        }
        prompt_data = L._format_data_for_prompt(collected)
        assert "## 大盘环境" in prompt_data
        assert f"扫描层市况(当日候选池广度): {condition}" in prompt_data

    def test_pipeline_attaches_scan_condition_to_each_candidate(self):
        pipeline = (_SKILL_ROOT / "scripts" / "pipeline.py").read_text(encoding="utf-8")
        assert '_scan_market_condition = str(scan_result.get("market_condition", "") or "").strip()' in pipeline
        assert '_market_context["scan_condition"] = _scan_market_condition' in pipeline
