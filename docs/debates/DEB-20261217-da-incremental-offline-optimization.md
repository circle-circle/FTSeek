# DEB-20261217 · DA 增量优化：现役语义纠偏、证据可见性与离线单变量实验臂

> **状态**：第一批已实施并完成隔离/真实 checkpoint 零调用验收；**生产 Prompt、挑战者视图、合并结果、Gate、仓位、执行、cron 均未改变**。
> **授权**：用户先认可“不推倒重来、保留现有 DA 思路和框架、不重复造轮子”，随后明确「执行」「继续」。本批只执行双方确认的直接修正与离线补丁；付费 A/B、生产激活、持续影子均不在授权内。
> **边界**：不改 `app/`、`.env.us`、YAML、DB、Hermes cron、系统 cron、注册表或四锁；不调用 LLM/券商/通知，不新增推送，不重启 `ftseek-us`，不占持续实验槽，不 commit/push。

## 1. 预注册范围与验收

| 项 | 本批动作 | 验收 | 生产行为 |
|---|---|---|---|
| 现役语义纠偏 | 修正生产预算、Gate、OKR 指针与 SKIP 注释 | 文档/注释与现役源码一致 | 零 |
| SKIP 行为表征 | 固化分析师 SKIP 不救回、挑战者弃权、真反向两档 | 合成真值表通过，原输出不变 | 零 |
| 字段消费者登记 | 在既有 DA 执行契约追加当前读取面 | live/measurement/shadow 不混淆，不删字段 | 零 |
| 挑战者可见性审计 | 对 analyst H2 段逐段比较 control 与离线 parity | FULL/TRUNCATED/DROPPED、数字尾部可复算 | 零 |
| EventContext 诊断 | 对照 brief `as_of` ET 日期与 DA session 日期 | 解释未注入原因，不改窗口/不造事件 | 零 |
| B1 离线补丁 | `evidence_parity` 只补五类证据段全量 | current 逐字节同生产；parity 不进生产 | 未激活 |
| B2 离线补丁 | `priced_in_unknown` 只改“无异动=真 edge”条款 | current 原文不变；dry-run 不调密钥函数/输出/API | 未激活 |
| 零调用基线 | 真实 raw 审计＋recommendation evidence replay | 输入不变、零模型/DB/checkpoint 写 | 零 |

**不做**：不替换生产 DA 2.0，不删除挑战者，不允许 SKIP 救回，不改原始价/SL/TP/chase cap/conditions，不降低输出上限，不启用 EventContext 新日期规则，不把 reachable/hit 当经济收益。

## 2. 现役事实纠偏

1. 当前生产默认由 DA `config.py` 实读：temp 0、thinking 开、`DA_THINKING_BUDGET=0`、`DA_UNCAPPED_MAX_TOKENS=131072`；旧 3000 属 no-thinking/旧模型路径。Hermes `SKILL.md` 已改为该真实口径。
2. `quality_score` 是测量字段；final tier 主要由 `score + decision_conf` 及既有约束决定，不是 `PASS≥65/WARN≥40` 的质量分阈值。
3. 多空各至少两条已不是现役要求；本批不改当前“合计 2–6、最终方向侧至少 2、反方允许 0”的契约。
4. 分析师 SKIP 时，挑战者选边不会把最终 direction 改为 BUY/SHORT；这与既有 `docs/specs/da-execution-contract-20261023.md` §6 一致。历史“无救回”是结构语义，不能单独证明挑战者无事实纠错价值。
5. `planned_entry`、SL/TP、`chase_cap_price`、`conditions` 仍有真实但不同的下游消费者；`quality_score`、`position_size_hint`、自然语言失效条件和 `recommendation_evidence` 不得误称实际下单/仓位约束。逐字段登记见既有契约 §13。

仓外 `llm_synth.py` 仅改函数 docstring/注释；`SYSTEM_PROMPT`、`debate_outcome`、合并语句和全部可执行 AST 均未改。

## 3. 实施载体

### 仓内

- 新增 `scripts/da_incremental_offline_audit.py`
  - 从当前生产函数 AST 编译 `_challenger_data_view`，显式注入 config/env 依赖，避免把 DA config/IO 导入审计进程；缺失全局名或 config 属性在 exec 前 fail-closed，防止生产函数内部 `except Exception → [:4000]` 把依赖漂移伪装成旧视图；
  - 用生产 `_USER_TAIL_V2` 标记精确剥离 JSON 契约前缀，renderer 接收真实 `data_text`；两个开关分别复刻 config 的“非字面 0 即真”和 renderer 的“仅 process env 字面 1 为真”语义；
  - `current` 逐字节返回生产控制视图；重复标题按位置与内容配对，不整日中止；
  - `evidence_parity` 仅对 `历史负向论据警示`、`本系统成交档案（背景事实）`、`最新新闻`、`研报`、`社区讨论` 保留全量，其余段保持控制结果；
  - 每段记录字符数、FULL/TRUNCATED/DROPPED、600 字后的数字样例；
  - 读取 raw `event_context` 和现有 latest brief，诊断 ET 日期是否一致；只有 `observation_date == session_date` 才允许作 live 新鲜度判断，历史日期明确 `HISTORICAL_BRIEF_STATE_UNAVAILABLE`，不用今天的 latest 倒推历史；
  - 默认只打印，`--output` 以 `x` 模式创建新文件，存在即拒绝覆盖。
- 修改 `scripts/da_model_ab_replay.py`
  - 新增 `--system-mode current|priced_in_unknown`，默认 current；
  - treatment 要求旧条款恰好命中一次，否则 fail-closed；
  - 只替换“盘前无异动/量能不支撑＝真 edge”一段，其余 system/user、挑战者、Gate、Playbook 不变；
  - manifest 同时记录 production/effective system hash、offline-only 单变量元数据及 `economic_verdict_eligible=false`。
- 新增 `tests/test_da_incremental_offline_audit.py`；更新既有 dry-run 测试显式 stub system prompt；`tests/test_da_output_contract.py` 的 Skill 版本同步棘轮随 v0.98 更新。
- 更新 `docs/specs/da-execution-contract-20261023.md` §13，复用既有契约，不新建第二套字段 SSOT。

### 仓外 Hermes

- `SKILL.md`：只修正文档中的预算、Gate 和已届期 OKR 指针；版本按 Hermes 纪律升为 **v0.98**，供后续 bridge 归因切分。
- `references/CHANGELOG.md`：登记 v0.98 的零行为边界、真实读数和验证结果。
- `scripts/llm_synth.py`：只修 `_merge_debate_results` docstring/SKIP 注释，不改运行文本和逻辑。

## 4. 2026-12-16 真实 checkpoint 零调用基线

命令：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
  scripts/da_incremental_offline_audit.py --date 2026-12-16 \
  --observation-date 2026-12-16 --include-sections \
  --output /tmp/da_incremental_offline_20261216_v2.json \
  > /tmp/da_incremental_offline_20261216_v2.stdout.log
```

| 读数 | 结果 |
|---|---:|
| raw checkpoint | 29 份 |
| analyst H2 段合计 | 720 |
| 控制视图 FULL / TRUNCATED / DROPPED | 600 / 67 / 53 |
| `历史负向论据警示` 丢失 | 29/29 |
| `本系统成交档案（背景事实）` 丢失 | 24/29（其余 5 份无该段，不补记） |
| 截断且 600 字后含数字的段 | **67/67** |
| parity 相对 control 改变的段 | 120；其余 600 段保持 FULL |
| EventContext injected | 0/29 |
| 未注入原因 | `brief_date_mismatch` 29/29 |

现有 brief：`brief_id=049e5ef165a262b508ca`、`as_of=2026-12-15T11:30:02.441967+00:00`，ET 日期 12-15；DA session 与本次实际观察日均明确记录为 12-16 ⇒ `BRIEF_ET_DATE_MISMATCH_CONFIRMED`，与 29 份 checkpoint reason 一致。brief 文件 SHA256=`fc856de975d3cb6497414123f04019338c008bbe9241c6a1b16779f05c7e6344`。本批**未改日期窗、未生成新 brief、未启用注入**。

报告输入聚合 SHA256=`598ffb799c5d8fc1749f9ebc3a986fd9529051c2958d61d2706a1ba0f539d759`；`llm_calls=0`、`paid_calls=0`、`production_write=false`、`economic_value_claimed=false`。

### 证据卡确定性回放

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
  scripts/da_recommendation_evidence_replay.py --date 2026-12-16 \
  --output /tmp/da_recommendation_evidence_20261216.json \
  > /tmp/da_recommendation_evidence_20261216.log
```

29/29 prompt 未变、collected 未变；29 cards、164 claims、753 条新闻引用均解析到时间；`linked_claims=4`、`unlinked=160`。UNLINKED 只表示精确 ID/URL/标题链接未建立，**不等于无证据或事实错误**。`llm_calls=0`、DB/checkpoint writes=0。

## 5. B2 dry-run 清单（未执行付费）

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python \
  scripts/da_model_ab_replay.py --n 6 --per-day 3 \
  --dates 2026-12-15,2026-12-16 --models qwen4-max \
  --allow-missing-bars --system-mode priced_in_unknown \
  > /tmp/da_priced_in_unknown_dryrun_20261217_v2.log
```

- 分层样本 6 份、2 个 ET 日；计划调用 6，**实际调用 0**。
- production system hash 前缀 `52f09490c62e`；effective `b14683646ea6`。
- frozen user prompt 原文不变；生产参数实读 qwen4-max/temp0/thinking 开/budget0/max_tokens131072。
- 未传 `--execute`，未调用 `load_dashscope_key`、未写 JSONL/manifest、未发起 API；`production_call_settings` 仍按既有行为读取本地 config，**不声称完全未读密钥材料**。`load_system_prompt` 已改为 AST 读取静态文本，不再为 dry-run 新增 `llm_synth` import 依赖。

后续若另批付费，必须先冻结 A1/A2（current 重跑）噪声与质量门，再解盲 B；不得用本 6 份 dry-run 样本宣称质量或经济改善。

## 6. 新产物字段、单位与消费者

新字段只存在于离线 JSON/manifest，不写数据库，因此不进入 W2 DB 基线。

| 字段族 | 单位/枚举 | 已登记消费者 |
|---|---|---|
| `*_chars` | Unicode 字符计数 | 可见性审计、token 成本前置估计 |
| `*_count(s)` | 计数 | DEB/离线质量基线 |
| `control_status`／`evidence_parity_status` | FULL/TRUNCATED/DROPPED/DIFFERENT | 离线段落差异审计 |
| `system_mode` | current/priced_in_unknown | A/B manifest 分桶，禁止跨臂混算 |
| `economic_verdict_eligible` | bool，恒 false | 阻止几何诊断被当作经济毕业 |
| `brief.matches_session_et_date` | bool/null | EventContext 日期诊断；null=无法判断 |

## 7. 验证

首轮相关隔离回归：

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. ./venv/bin/python -m pytest \
  -p no:cacheprovider \
  tests/test_da_incremental_offline_audit.py \
  tests/test_da_model_ab_replay.py \
  tests/test_da_chain_contract_audit.py \
  tests/test_da_event_inject_report.py \
  tests/test_da_challenger_fact_consistency.py -q
```

结果：**127 passed**，日志 `/tmp/da_incremental_offline_tests_20261217.log`。另已跑新增/修改 Python 的 `py_compile`、`scripts/check_undefined_names.py` 和限定 `git diff --check`。最终扩展回归结果见 §9。

## 8. 回滚与未验证

回滚：

- 仓内新增脚本/测试删除；既有两个脚本、测试和契约按本批 diff 反向恢复。
- 仓外备份：`/opt/ftseek/backups/da-skill-pre-20261217-incremental-offline/`。
  - `SKILL.md` SHA256=`06682ad9c26c41c492974f30d972a251160d91afd2a37fbb47fa371ded081ebe`；
  - `llm_synth.py` SHA256=`010c9bdedae85a0a4f753019f316c65b57b29d2b90bb7c21ed3fc48dcc487e00`。
  - `CHANGELOG.md` SHA256=`24b66381d9db016bfc3e8f383f099ac6ee664912bc2c6c4462bb48f3e294a68c`。
  - 备份是在编辑后按已记录原文精确重建并校验到实施前哈希；不是声称编辑前已复制。恢复三文件即可，其他仓外 WIP 不动。

未验证/不宣称：付费模型质量提升、生产自然 tick、实际成交与净收益、事件包下一自然日更新、全仓 12k 测试。当前 67 个数字尾部和 53 个丢段证明**可见性缺口**，不证明历史亏损由它们造成；brief 日期不一致证明当前未注入原因，不授权放宽新鲜度门。

## 9. 最终扩展验收与后续门

扩展束覆盖新增审计、model A/B、链契约/真值表、输出契约、EventContext、Prompt injection、挑战者、citation/repeatability、except/UTC-4/naive-now/W2/W456/pipeline/config 棘轮、根锚点、控制环台账、ops 同步和生产写隔离。

- 首轮工作树结果：**437 passed / 4 failed**，日志 `/tmp/da_incremental_offline_expanded_20261217.log`。
- 干净 HEAD 隔离 worktree 对同四项复跑：**同样 4 failed**，日志 `/tmp/da_incremental_clean_head_failures_20261217.log`；临时 worktree 已删除。
- 两项 `test_da_prompt_injection` 使用动态 `now` 与当日 16:00 ET expiry，在 ET 收盘后以 `brief_expired` 失败；属时间相关存量测试问题，本批未改其判据。
- `test_except_pass_ratchet` 在干净 HEAD 同样为 930→932；本批新增代码没有 `except:pass/continue`，未抬基线。
- `test_config_key_census` 仍是既存 `default_method`、`simulated_mode_force_options`、`reasoning_effort` 三项，本批未新增配置键。
- 因此不得宣称全仓绿；可确认的是**本批零新增测试失败**。

后续顺序固定：

1. 本批零行为改动复核通过后，才可另批付费 A1/A2/B；
2. B1 与 B2 不同批，不与角色替换、三层因果链删除、挑战者条件化捆绑；
3. 12-24 仍按 `DEB-20261210-da-supply-hygiene` 原机械点结算 P-A/P-C，不提前扩事件身份；
4. 任何生产 Prompt/挑战者视图变化或持续影子，另立用户裁决并处理五槽编额；离线通过不等于生产激活。

## 10. 独立只读复核与修正（2026-12-17）

非实现者复核未改文件、未跑 pytest/LLM/DB，发现 4 项中/中低与 4 项低优先问题；均已收口：

| 复核发现 | 修正 |
|---|---|
| 完整 user_prompt 被误当生产 data_text；full_data=0 会读契约前缀 | 用 `_USER_TAIL_V2` 精确剥离契约，补真实前缀与 full_data=0 反例 |
| AST 新全局依赖可能触发生产函数内部异常并静默回退 | symtable 全局名＋config 属性白名单，缺失在 exec 前 fail-closed，并加漂移反例 |
| 两个 flag 的 env 文件/字符串语义与生产不同 | FULL_DATA 仅 process 字面 1；FACT 复刻 process＞.env.us＞默认、非字面 0 即真 |
| 重复标题会整日中止 | 按位置与内容配对，补重复段反例 |
| 单个 reason 被过度概括为全组一致；latest 不可倒推历史 | 只有同 session observation 才诊断，29/29 才记一致；历史标 UNAVAILABLE |
| 外部 skill 缺失时测试不 skip，fixture 无真实前缀 | 文件级 skip guard＋真实契约前缀 fixture＋输出拒覆盖测试 |
| dry-run“未读密钥”表述过宽，新增 llm_synth import 依赖 | `load_system_prompt` 改 AST；只声明未调密钥加载函数/未发 API，本地 config 既有读取如实披露 |

修正后聚焦回归 **32 passed**（最终日志 `/tmp/da_incremental_review_closure_tests_20261217.log`；含 `getattr(config, "FLAG", ...)` 漂移反例，brief 哈希与 JSON 使用同一字节快照）；修正后真实报告 `/tmp/da_incremental_offline_20261216_v2.json` 保持 29 份、600/67/53、67 数字尾部与 29/29 日期原因不变。Skill 版本棘轮同步至 0.98 后，最终扩展复跑 **443 passed / 4 failed**（`/tmp/da_incremental_offline_expanded_final_v3_20261217.log`），剩余仍为上文干净 HEAD 同现的两项动态时间测试与两项既存棘轮，本批净增失败 0。独立 follow-up 确认 M1–M3/L1–L4 已关闭；其追加的低优先 `getattr` 依赖识别缺口也已补测修复。
