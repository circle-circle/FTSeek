# 复审简报：RFC-233 阶段 0 实现（Claude Code，2026-12-27）

仓库：`/opt/ftseek/FTSeek-US`；skill 代码在 `/root/.hermes/skills/deep-stock-analysis/scripts/`。
依据：`/opt/ftseek/FTSeek-US/docs/decisions/RFC-233-challenger-claim-checks.md`（§4 有口径修正、§10 有实施记录）。

## 我改了什么（要复查的对象）

1. `llm_synth.py::_run_challenger` 的 `challenger_system_v2` 契约新增 `claim_checks` + `check_unavailable_reason` 两键与 4 行说明；`_debate` 透传同两键（约 3436 行）。
2. 新脚本 `scripts/challenger_claim_checker.py`（只读核销器，写 `data/shadow/challenger_claim_checks.jsonl`）。
3. 新测试 `tests/test_challenger_claim_checker.py`（12 passed）。
4. crontab 新增 `10 5 * * 2-6`，注释说 = ET 16:10（冬令时）。
5. skill `SKILL.md` version 0.100→0.101 + `references/CHANGELOG.md` 加 v0.101 条。

## 要你验的（限 6 条命令，别多）

1. 公式对照：`grep -n "avg_volume_20d\|prev_close_5d\|pre_change_rate" scripts/tripwire_checker.py | head -20`，与新脚本里 量比/5日涨跌/盘前涨跌幅 的实现是否**同口径**（尤其 20 日均量是否含当日、5 日基准取哪一根）。
2. 调度可达性：cron 无参跑时 `targets=[最新一期 scan]`。检查是否存在「卡在 12-24 出、deadline=12-29」这种**永远等不到评测**的样本（即 pending 之后没有任何再读路径）——有就直说。
3. 幂等与 pending：`sed -n '1,120p' scripts/challenger_claim_checker.py` 看 pending/unevaluable 的边界会不会把样本写死。
4. 契约是否会被模型破坏：`grep -n "claim_checks" llm_synth.py` 看 prompt 里 JSON 示例括在大括号内是否合法、是否会诱发模型把 `claim_checks` 写成说明文字。
5. 跑测试：`venv/bin/python -m pytest tests/test_challenger_claim_checker.py -q`。
6. 时区：`10 5 * * 2-6` 是否真等于 ET 16:10（冬令时）并覆盖周一至周五 ET。

## 输出（≤400 字中文，直接打印，不写文件）

五节：①复算/实测结果 ②发现的缺陷（按严重度，标文件:行）③口径或设计上你不同意的地方 ④最大遗漏（≤3）⑤只做一件事的话先修哪件。

纪律：只读，不改文件/DB/配置；结论必须基于你跑出的输出。
