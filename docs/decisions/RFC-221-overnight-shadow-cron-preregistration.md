# RFC-221: 夜盘只读影子连续采集 cron 预注册（23 小时制度 · PERMANENT_MEASURE · 待用户签批）

> **状态**：**已签批 · cron 已实施（2026-12-03，用户裁「都接」）**。crontab 备份 `/tmp/crontab.backup.20261203T113529Z_before_overnight_cron`（464 行）→ 挂 `*/5 10-16 * * 1-5` 行（465 行，diff 仅 +1，其余 cron 未动）；`tests/test_us_overnight_shadow.py` **8 passed**；dry 验证窗外自跳过 exit0。**仍零交易行为变更**——不改 app/config/注册表 .py、不重启、不下单、不接实盘。注册表 notes 补「已挂 cron」并入 RFC-220 注册批（该批本就改 shadow_registry.py + 重启）。首个自然采集窗 = 12-04 CST 10:00（ET 12-03 21:00，旧 ATS 制度 tagged ats_overnight）；新制度 exchange_overnight 自 12-07 CST 10:00（ET 12-06 21:00）起。
> **日期**：2026-12-03
> **承接**：`DEB-20261203-futu-opend-overnight-readiness.md` §4 P1.4（新 cron/持续采集须用户另行明确授权）＋ `RFC-220` §3.1.6（隔夜风险观察并行项）。
> **对象**：注册表 `us_overnight_shadow`（status OBSERVING，**PERMANENT_MEASURE**，min_n=30，eval_on_demand，`scripts/us_overnight_shadow_eval.py`）。
> **变更类型**：L1（仅挂只读采集 cron，无交易语义）；**不新增 alpha 实验、不占 KR4 编额**（PERMANENT_MEASURE 已注册，与 RFC-220 新前瞻窗的 KR4 腾位解耦）。

---

## 0. 用户裁向（2026-12-03）

用户裁「需要」——批准起草本夜盘影子 cron 预注册，与 RFC-220 一并裁。**默认静默、任何推送走 `app/push/` hub（无料不推）**；本批 record-only **无推送**。

## 1. 目的与边界

**目的**：在 23 小时新制度下，对**实际持仓 + WATCH 榜**做连续只读夜盘行情观察，量化夜盘点差/报价完整性/成交量/相对 RTH close 偏离/夜盘涨跌幅，为「隔夜亏损仓风险」与 RFC-220 制度上下文提供**实测数据**（非假设）。

**硬边界**：
- **PERMANENT_MEASURE，无毕业转门路径**（注册表原文）：不驱动入场/退出/订单/尺寸；任何交易用途须另立 RFC + 用户裁 + 先验证 SIM 夜盘下单能力与流动性。
- **SIM 不支持夜盘下单**；本项只采 `overnight_*` 快照，不写交易 DB、不产生成交或收益结论。
- **不动全局 MarketPhase**（OVERNIGHT 仍休眠语义）；本项只在独立影子内标 `session_phase=OVERNIGHT_TRADING`。
- **制度分段不混算**：逐行 `market_structure=ats_overnight|exchange_overnight`，12-06 前后禁止跨段收益推断。
- 持仓覆盖只读 `mode=ro + PRAGMA query_only`，失败只影响观察覆盖并 stderr 告警，不影响交易。

## 2. cron 提案（签批即冻结）

| 项 | 提案值 | 依据 |
|---|---|---|
| crontab | `*/5 10-16 * * 1-5`（**CST**） | 夜盘段 ET 21:00–04:00 = CST 10:00–17:00；10:00–16:55 CST = 21:00–03:55 ET；周一至五 CST = 周日至周四 ET 夜 |
| 命令 | `cd /opt/ftseek/FTSeek-US && PYTHONPATH=. timeout 120 ./venv/bin/python scripts/us_overnight_shadow.py --top 40 >> logs/us_overnight_shadow.log 2>&1` | 沿用既有脚本，--top 40 榜 + WATCH + 持仓 |
| 时段闸 | 脚本自带 `in_window`（维护窗 20:00–21:00 ET / 周末 / 假日 / 周五夜自跳过） | cron 即便误触发窗外，脚本 return 0 不采 |
| 起点切换 | `US_OVERNIGHT_START` **不设**（脚本 12-06 起自动 21:00，旧 ATS 20:00） | DEB §6.1 已实施 |
| 开关 | `US_OVERNIGHT_SHADOW=true`（默认） | 回滚=false |
| 安装前置 | `crontab -l > /tmp/crontab.backup.<ts>_before_overnight_cron` | 既有 cron 治理惯例 |

**配额足迹（披露）**：每次运行 **2 个批量行情调用**（`get_us_overnight_rank` count≤200 + `get_market_snapshot` 批量），~84 运行/夜 ⇒ ~168 调用/夜，远低于 60 次/30s 速率墙；**无逐票 company_earnings 调用**（避 10-23 429 风暴先例）。`--top 40` 可调；若配额紧张降 `*/10`。

## 3. 产物与 eval

- 输出 `data/shadow/us_overnight/<session_date>.jsonl`（append）：overnight_price/high/low/volume/turnover/change_rate/amplitude、prev_close、rth_close、after_price、spread、rth_volume、ts、session_date、**trade_date**（官方）、session_phase、**market_structure**、window_start。
- eval `scripts/us_overnight_shadow_eval.py`（只读汇总行数/标的数/首末 ts/坏行/每 symbol 最新快照；无文件 NO_DATA 非零），eval_on_demand，**不取行情、不写文件、不算交易收益**。
- 现状产物仅 `2026-11-11.jsonl`（36 行，手动）；挂 cron 后连续覆盖。

## 4. 描述性测量目标（无裁决权 · 非门 · 预注册防事后挑格子）

新制度下积累 ≥30 行 ∧ ≥10 个 ET 交易日后，只读描述（**不作交易判据、不毕业转门**）：
1. 持仓夜盘相对 RTH close 偏离分布（中位/P95/最大不利）；
2. 夜盘 spread vs RTH spread（流动性风险，不得拿 RTH 外推）；
3. 报价完整性/陈旧度（overnight_price>0 占比、快照龄）；
4. 夜盘涨跌幅 vs 次日开盘跳空关系（**经验回答「23 小时连续交易是否收窄隔夜跳空尾部」**，分段不混算）。

⚠️ 以上仅描述性读数，任何据此改退出/隔夜规则的动作须另立行为变更 RFC + 影子先行 + 用户裁（C4/C17 等红线不因此松动）。

## 5. 推送（默认静默）

本批 **record-only 无推送**。如未来加夜盘风险告警（如持仓偏离 > 阈值），**必须走 `app/push/` hub、默认静默（无料不推）**，禁直连 notifier/自写 webhook，且另立预注册（一次一变量，本批不含告警层）。

## 6. agent 不做清单

不驱动入场/退出/订单；不动全局 MarketPhase；不接实盘；不假设 SIM 能夜盘成交；不跨制度混算；不据夜盘读数改 RTH 策略/退出参数；不新增 alpha 实验/不占 KR4 编额；不触碰他人 WIP；不终止 SIM。

## 7. 签批后执行序

1. crontab 备份 → 挂 `*/5 10-16 * * 1-5` 行（带注释：RFC-221 / 回滚=删本行 + US_OVERNIGHT_SHADOW=false）。
2. 注册表 `us_overnight_shadow` notes 补「已挂 cron RFC-221」（status 仍 OBSERVING / PERMANENT_MEASURE，**不改判据**）。
3. 首个夜盘窗（12-07 周一 CST 10:00 起）自然采集 → eval 只读核行数/制度标签/持仓覆盖。
4. ≥30 行 ∧ ≥10 ET 日后出 §4 描述性读数（record-only，呈报不转门）。

## 8. 凭据 / 验证 / 未验证 / 回滚

- **凭据**：新增本 RFC（纯 .md 草案）＋ handoff 条目。起点 HEAD=`ea9b24d64`；`git status --porcelain -- app/ scripts/ config/ tests/` 仅 4 个他人未归属 probe（未触碰）。零代码/env/crontab/注册表改动。
- **验证**：脚本锚已核（`us_overnight_shadow.py` in_window:62 / default_window_start:90 / official_trade_date:97 / market_structure_for:106 / load_open_us_symbols:113 mode=ro+query_only / main:147 两批量调用 / OUT:34）；注册表 PERMANENT_MEASURE 原文（shadow_registry.py:5054-5072）；eval 只读（us_overnight_shadow_eval.py）；CST=ET+13 由既有 crontab（21:00 CST=08:00 ET premarket_data_check）反推核。
- **未验证**：cron **未挂**（待签批）；新制度夜盘真实行情/流动性/点差待自然观察（当前无收益/成交结论）；富途 `get_us_overnight_rank`/`overnight_*` 快照在 10.9 OpenD 的实际可达性待首夜验证（DEB §1 源码确认路径存在，未连 OpenD 实采）；§4 描述性读数须 ≥30 行 ∧ ≥10 ET 日；配额足迹为估算非实测。
- **回滚**：本批纯 .md 草案 `git revert` 即可。签批后回滚 = 删 crontab 本行 + `US_OVERNIGHT_SHADOW=false`（下一 tick 生效，无需重启）+ 注册表 notes revert；产物留档不删，无数据迁移、无交易语义。