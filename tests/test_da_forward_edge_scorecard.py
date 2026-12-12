"""scripts/da_forward_edge_scorecard.py 最小契约测试 (只读, 不写生产库)。

钉住四条契约:
1. 只读连接: sqlite 层拒绝任何写操作。
2. (date,id) 复合键 join 不扇出: join 行数 == 成交行数, 且每笔成交只出现一次。
3. ok_dimensions 位掩码必须 popcount, 且 None 不得当 0。
4. 空分母返回 None 而非 0 (mean_stats / eta_sq / diff_cluster_t)。
"""
import importlib.util
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "da_forward_edge_scorecard.py"


def _load():
    spec = importlib.util.spec_from_file_location("da_forward_edge_scorecard",
                                                  SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MOD = _load()


class TestReadOnlyConnection:
    def test_write_is_rejected_at_sqlite_layer(self, tmp_path):
        # 在临时库副本上验证同一个 open_ro 函数拒绝写入,
        # 避免对生产库发起写语句触发仓内写护栏台账
        tmp = tmp_path / "probe.db"
        w = sqlite3.connect(tmp)
        w.execute("CREATE TABLE t(x)")
        w.commit()
        w.close()
        conn = MOD.open_ro(tmp)
        try:
            try:
                conn.execute("INSERT INTO t VALUES (1)")
            except sqlite3.OperationalError as e:
                assert "readonly" in str(e).lower() or "read-only" in str(e).lower()
            else:
                raise AssertionError("只读连接竟然允许 INSERT")
        finally:
            conn.close()

    def test_connection_uri_is_mode_ro(self):
        # 契约: 任何连接字符串必须带 mode=ro
        src = SCRIPT.read_text()
        assert 'mode=ro' in src
        assert "connect(f\"file:{db_path}?mode=ro\"" in src


class TestJoinNoFanout:
    def test_join_rows_equal_trade_rows_and_unique(self):
        """(date,id) 复合键 + 去扇出: join 后每笔成交恰好一行。"""
        conn = MOD.open_ro(MOD.DB_PATH)
        try:
            rows = MOD.collect(conn)
        finally:
            conn.close()
        ids = [r["id"] for r in rows]
        assert len(ids) == len(set(ids)), "成交 id 出现多次 => join 扇出"
        # 与裸 (date,id) 连接行数一致 (脚本内 fanout_probe 同口径)
        conn = MOD.open_ro(MOD.DB_PATH)
        try:
            raw = conn.execute(
                "SELECT COUNT(*) FROM trade_records t "
                "JOIN playbook_instructions p "
                "ON p.date=t.trade_date "
                "AND p.id=json_extract(t.metadata_json,'$.playbook_instruction_id') "
                "WHERE t.decision_id LIKE 'DA-%' AND t.exit_price>0 "
                "AND t.pnl_net IS NOT NULL "
                "AND COALESCE(json_extract(t.metadata_json,'$.exclusion_reason'),'')='' "
                "AND COALESCE(t.source_type,'') NOT IN ('POSITION_SYNC','MANUAL')"
            ).fetchone()[0]
        finally:
            conn.close()
        assert len(rows) == raw

    def test_composite_key_unique_and_bare_id_status(self):
        """钉住复合键契约, 并如实记录裸 id 现状 (2026-12-03 实测:
        playbook_instructions.id 当前全局唯一, 跨日 0 复用 —— 跨日复用为历史
        schema 风险, 复合键 (date,id) 属防御性正确契约, 两种键当前同结果)。"""
        conn = MOD.open_ro(MOD.DB_PATH)
        try:
            dup_composite = conn.execute(
                "SELECT COUNT(*) FROM (SELECT date, id FROM playbook_instructions "
                "GROUP BY date, id HAVING COUNT(*) > 1)"
            ).fetchone()[0]
            assert dup_composite == 0, "(date,id) 出现重复 => 复合键失效"
            # 裸 id 当前无跨日复用; 若未来 schema 回退为每日序号,
            # 该断言会先红, 提醒裸键不可用
            dup_bare = conn.execute(
                "SELECT COUNT(*) FROM (SELECT id FROM playbook_instructions "
                "GROUP BY id HAVING COUNT(DISTINCT date) > 1)"
            ).fetchone()[0]
            assert dup_bare == 0
        finally:
            conn.close()


class TestPopcount:
    def test_popcount_values(self):
        assert MOD.popcount(19) == 3      # 0b10011
        assert MOD.popcount(6) == 2       # 0b110
        assert MOD.popcount(0) == 0
        assert MOD.popcount(0b1111) == 4

    def test_popcount_none_is_not_zero(self):
        # 契约: 缺失掩码不得被当成 0 个维度 (那是可测读数)
        assert MOD.popcount(None) is None
        assert MOD.popcount("not-a-number") is None


class TestEmptyDenominator:
    def test_mean_stats_empty_returns_none(self):
        assert MOD.mean_stats([], []) is None

    def test_eta_sq_empty_returns_none(self):
        assert MOD.eta_sq([]) is None
        assert MOD.eta_sq([[]]) is None
        assert MOD.eta_sq([[1.0]]) is None  # 单组无组间方差

    def test_diff_cluster_t_empty_returns_none(self):
        assert MOD.diff_cluster_t([], [], [1.0], ["d"]) is None
        assert MOD.diff_cluster_t([1.0], ["d"], [], []) is None

    def test_single_value_has_no_zero_division(self):
        st = MOD.mean_stats([1.5], ["d"])
        assert st is not None and st["mean"] == 1.5 and st["se"] is None

    def test_daily_mean_equal_weight_empty_returns_none(self):
        # 仓内口径 (每日每笔均值等权) 的空分母同样不得返回 0
        assert MOD.daily_mean_equal_weight([], []) is None
        st = MOD.daily_mean_equal_weight([1.0, 2.0], ["d", "d"])
        assert st["days"] == 1 and st["t"] is None and st["mean"] == 1.5

    def test_small_bucket_exclusion_threshold_fixed(self):
        # 契约: 桶 n<5 不进 range/eta2 (n=1 桶炮制假梯度, 2026-12-03 R2 修正)
        assert MOD.MIN_BUCKET_N == 5
        keep, drop = MOD.eligible_buckets({"a": [1.0] * 5, "b": [2.0] * 4,
                                           "c": [3.0] * 30})
        assert keep == ["a", "c"]
        assert drop == [("b", 4)]
        assert MOD.eligible_buckets({}) == ([], [])

    def test_threshold_passing_requires_both_criteria(self):
        fa = {"f": {"horizons": {"30m": {"eta_sq": 0.02,
                                         "range_cluster_t": 2.5},
                                 "120m": {"eta_sq": 0.02,
                                          "range_cluster_t": 1.5},
                                 "eod": {"eta_sq": 0.005,
                                         "range_cluster_t": 9.0}}}}
        got = MOD.threshold_passing(fa)
        assert [(c["field"], c["horizon"]) for c in got] == [("f", "30m")]

    def test_cross_validation_helpers_no_sign_double_apply(self):
        # 方向符号契约: verdict_outcomes 的 excess_dir 已含方向签名,
        # 交叉验证只比较符号, 不得再乘 sign (见 2026-09-11 空头全反事故)
        src = SCRIPT.read_text()
        assert "excess_dir" in src
        assert "row.get(\"ret_eod\" if mine == \"eod\"" in src
        # 交叉验证函数不得对 vo 值再乘 sign
        import re
        m = re.search(r"def cross_validate_verdicts.*?(?=\ndef )", src, re.S)
        assert m and "sign * vo" not in m.group(0)
