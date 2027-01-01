# 议题：智能体框架逐项盘点——哪些技能、脚本、入口规则和定时任务已不需要

## 状态

- [ ] 进行中
- [ ] 待决策
- [x] 已决策
- [x] 已验证
- [ ] 已关闭

## 背景

用户 2027-01-01 令：「检查我的智能体框架，逐一检查过去添加的所有技能、代码逻辑和 AGENTS.md 修改，看看现在是否还需要它们。然后提出修改建议，并创建 DEB 说明需要更新的技能和设计逻辑」。

本 DEB 只做**只读盘点与建议**，未删除、停用、修改任何技能、脚本、定时任务、记忆或入口文件。同类前作：`DEB-20261213-codex-work-environment-capability-audit.md`（16 项环境发现，F04「独立复核角色有文件无入口」、F13「一次性任务过期触发」在本次复核中仍然成立）。

## 目标

回答三件事：①框架现在由什么构成；②每一项是否仍被使用、是否仍准确；③哪些该保留、修正、合并或退役，以及退役前必须先过什么。

## 范围与方法

**「智能体框架」的口径**：给智能体看的入口与规则 + 技能 + 智能体定义 + 定时任务 + 只为任务/技能服务的运维脚本 + 长期记忆。三个 harness 分别是 Qoder、Claude Code、Hermes。

**不在本次范围**（如实声明）：`app/` 交易链逻辑的正确性（由各业务 DEB 负责）；系统 crontab 的 145 条 FTSeek 行只核了脚本是否存在，未逐条评估必要性；Qoder 自动记忆 729 篇只做了关键词与路径存在性核对，未逐篇通读；Hermes 自带通用技能 89 个未逐个分析。

方法：目录清点 + 引用反查（Hermes `jobs.json`、系统 crontab、runbook、`AGENT.md`/`AGENTS.md`/`handoff.md`、`docs/`）+ 路径存在性核对 + 实际运行只读对账测试。所有数字为 2027-01-01 快照。

## 一、框架现状

| 组成 | 数量 | 说明 |
|---|---:|---|
| 入口文件 | 3 | `AGENTS.md`（30 行，路由）、`AGENT.md`（43 行，权威规矩，最近提交 `e964a1f9e`）、`CLAUDE.md`（5 行指针） |
| Qoder 自定义智能体 | 3 | `glm-verifier`、`kimi-reviewer`、`qwen-architect` |
| 项目内技能 | 1 | `.agents/skills/six-surface-zero-ref` |
| Claude 用户技能 | 1 | `financial-data-query` |
| Hermes 技能 | 127 个 SKILL.md | 其中 FTSeek 定制 38 个，其余 89 个为自带通用技能 |
| Hermes 定时任务 | 43 | 30 个启用、13 个关闭 |
| FTSeek 运维脚本 | 46（仓内 `ops/hermes/`） | 自称线上脚本的版本控制 SSOT |
| 三份 runbook | 3 | 盘前预检、盘后复盘、周复盘 |
| 长期记忆 | — | Hermes `MEMORY.md`/`USER.md`/`ftseek/memory/us.json`；Qoder 自动记忆 729 篇 |

## 二、逐项发现

### F01 · P1 · 两个自定义智能体当前加载失败

`qodercli agents list` 输出 `2 errors loading agent configs`；本会话可调度的用户智能体只有 `kimi-reviewer`。根因已定位（复核轮补证）：`/root/.qoder/logs/runs/2027-01-01T19-32-31-702+08-00-jcvvme-p2938182/qodercli.log:2042–2043` 明确 `configured model "Qwen3.8-Max" was not found in the current model list. Agent "qwen-architect" was not registered`，`GLM-5.3` 同理。两个定义自 2026-09-03 未更新，写死的模型名已不在当前模型目录。

影响：宪章要求辩论方与独立复核方尽量换模型；现在实际只剩一个跨厂商复核者可用。

建议：从当前模型目录选合法模型名与档位改写这两个 frontmatter（两个文件头部注释本就写明「模型名或档位写错会静默不注册，但列表照样显示」），改后复跑 `qodercli agents list` 确认零错误；若不想再用这两家模型，则删除定义，避免「看起来有三个复核者、实际只有一个」。

### F02 · P1 · 运维脚本的同步对账测试是红的

`ops/hermes/README.md` 规定仓内副本与 `/root/.hermes/scripts/` 必须双向一致，由 `tests/test_ops_scripts_sync.py` 守护。实跑结果 **1 failed / 2 passed**：

- 内容漂移 5 个：`alpha_backfill_run.py`、`ftseek_weekly_checkpoint.py`、`insider_signal_carrier.py`、`nomination_lift_weekly.sh`、`weekly_scorecard_carrier.py`
- 只在线上、未入库 4 个：`autoheal_watchdog.py`、`check_queue.py`、`fix_llm.py`、`ftseek_open_check.py`

影响：这条防线正是为防止「线上脚本被改而 git 无痕迹」而设，现已失效；任何全仓测试的「既存失败」里都混着它。

建议：逐个比对线上版与仓内版，确认哪一侧是现行有效版本后再同步，不要默认「线上为准」或「仓内为准」；4 个未入库脚本先判断是否仍被调用，再决定收编或删除。

### F03 · P1 · Hermes 有 13 个关闭的任务仍留在任务表

| 类别 | 任务 | 最后运行 | 建议 |
|---|---|---|---|
| 已被替代 | DA main EST carrier `9476e44276`、EDT carrier `e0d574cc1a` | 2026-11-03 | 删除；已由按美东时间钉死的 `9694df7b60` 替代 |
| 已被替代 | 盘前综合预检 `2d69370d5c` | 2026-12-09 | 删除；已由美东时间版 `99009068d9` 替代 |
| 一次性核验已过期 | 双锚活体核验 `fe648f3aa7`（10-07，送达失败）、RFC-135 到期核验 `532c4d3408`（10-13）、UE glm-5.3 首跑核验 `f60a2e40d1`（09-16） | 2026-09～10 | 删除；对应结案已在各 DEB |
| 已停用且无后续 | 硬止损监控上/下午段 `0104bac6e9`、`582b61f0e1`（12-11 停）、门活性探针 `ed464d8e22`（09-30 停）、E1 影子臂采集 `27c495f96f`（09-05 停）、W7 分母抓包 `8a989cf450`（12-11 停） | — | 先查各自 DEB 的结案状态与消费方，确认无「待重开」后删除 |
| 已报错停用 | Deepulse 情报日报 `9ac3efd8c5`（09-18 起报错）、gap-rank 日归因 `fcec2b6482b`（11-13 起报错，已有台账更正记录） | — | 删除任务；Deepulse 技能一并进入退役评估 |

影响：F13 指出的风险仍然存在——关闭任务留在表里，后续模型容易把它当成「待恢复」。

### F04 · P2 · 22 个运维脚本已无启用中的调用方

`ops/hermes/` 46 个脚本中，22 个没有被任何启用的 Hermes 任务、系统 crontab 或 runbook 引用：

- 只被上述关闭任务引用的 8 个：`deb0815_stoploss_monitor.py`、`e1_shadow_collect.sh`、`entry_anchor_dual_live_carrier.py`、`gap_rank_daily.sh`、`gate_liveness_carrier.py`、`ue_glm53_first_run_verify.py`、`verify_rfc135_expiry.py`、`w7_denominator_probe.py`
- 未被任何任务或 runbook 引用的 14 个：`ah_shadow_stop_verify.py`、`ftseek_post_restart_observe.py`、`ftseek_restart_rfc066fix.py`、`ftseek_rfc174_check.py`、`ftseek_us_daily_diagnose.py`、`ftseek_us_restart_20260829_hotfix.sh`、`ftseek_us_restart_macro_calendar.sh`、`futu_channel_adjudication_run.py`、`open_hour_verify_20260908.py`、`ue_truncation_readout.py`、`verify_post_ca4487_first_output.py`、`verify_prior_move_194.py`、`verify_rfc123_stage0_graduation.py`、`watch_signal_gate_run.py`

这些多是为某次核验写的一次性脚本，最近提交在 2026-08～11。本次只反查了任务表、crontab 和 runbook，未反查其他脚本内部调用与 DEB 中的复跑引用。

建议：退役前按 `six-surface-zero-ref` 技能逐个做零引用审计（含调度器与字符串面）；仍被 DEB 当作复跑凭据的，移入归档目录而非删除。

### F05 · 已撤回 · 原「盘后复盘任务引用了缺失脚本」判断不成立

原稿称 `deep-analysis 盘后复盘+记忆更新`（`3a6c83bbd8`）提示词中的 `dc_calibration_collector.py`、`deadfetus_adjudicator.py`、`deadfetus_collector.py`、`feedback_loop.py` 四个脚本「仓内和线上脚本目录都找不到，步骤可能没执行」。独立复核证伪：四个脚本都在 `/root/.hermes/skills/deep-stock-analysis/scripts/`（属 DA 技能包，不在 `ops/hermes` 的收编范围），且 `logs/deep_analysis_review.log:5,23` 显示 2027-01-01 该轮 `feedback_loop.py`、`deadfetus_collector.py` 等步骤 `rc=0`。作者已亲自复验文件存在与日志。

**撤回该指控，本条不再构成整改项。** 教训：脚本存在性核对必须覆盖技能包目录，不能只看仓内 git 文件与 `/root/.hermes/scripts/`；「任务状态 ok 不代表步骤执行」的怀疑要用日志证伪，不能直接写成发现。仍然成立的只剩 `scripts/run_strategy_debate.py` 一处失效引用，已归入 F07。

### F06 · P2 · 38 个定制技能没有任何一个被入口文件索引

`AGENT.md`、`AGENTS.md`、`handoff.md` 对这 38 个技能的命中数全部为 0，只有 `deep-stock-analysis` 和 `deepulse` 被定时任务直接调用，其余 36 个完全依赖智能体按名称自行匹配。宪章和十几份 DEB 明文要求「退役前跑六面零引用审计」，但没有入口告诉新会话这个技能存在。

建议：清理完成后，在 `AGENTS.md`「指针」段加一行指向技能索引；不建议把 38 个技能逐条写进入口文件。

### F07 · P2 · 技能内容陈旧（按严重程度）

| 技能 | 问题 | 建议 |
|---|---|---|
| `ftseek-troubleshooting-playbook`（1214 行） | 引用的 87 条路径里约 20 条已不存在（`app/scalping/engine.py`、`app/evolution/shadow_tracker.py`、`scripts/run_postmarket.sh` 等） | 与 `ftseek-failure-path-audit`、`ftseek-intraday-cron-diagnosis` 合并为一份现行故障手册；旧版归档 |
| `ftseek-cron-health-check`（477 行） | 引用 2 个不存在的路径；只看系统 crontab，未覆盖 Hermes `jobs.json`（F03 的 13 个关闭任务它查不到） | 改为同时读取 `jobs.json`，输出启用/关闭/一次性三类计数 |
| `deep-stock-analysis`（868 行，9 个 `.bak`） | 33 条路径中 2 条失效：`app/agents/voting/voting_coordinator.py`、`data/exit_param_override.json` | 修正 2 条路径；`.bak` 移出技能目录 |
| `project-management/playbook-project`（749 行） | 引用已不存在的 `docs/specs/PROJECT_STATUS.md`，2026-06 后未更新 | 退役候选 |
| `devops/deep-python-codebase-audit`（1607 行） | 引用不存在的 `OPTIMIZATION_REPORT_2026-05-12.md` | 修正或并入 `ftseek-verification-audit` |
| `karpathy-coding-guidelines`（637 行） | 自述为 `engineering-change-protocol` 的子组件 | 可合并，优先级低 |
| `hermes-workflow/agent-debate`（937 行）与 `multi-model-debate`（186 行） | 用途重叠 | 择一保留，另一份归档 |
| `engineering-change-protocol`（2181 行） | 体量大，但仍是 5 份文档引用的总入口 | 保留；可拆分但不急 |
| `devops/ftseek-hk-governance`（107 行） | 港股交易 2026-09 已停用（`DEB-20260910-logging-observability-batch.md:1819`），但 `app/web_dashboard/hk_order_service.py` 在 2027-01-01 的提交 `e964a1f9e` 中仍被修改 | 与港股代码的处置一并决定，不单凭「已转美股」退役 |

### F08 · P2 · 入口文件有三处与事实不符

1. `AGENTS.md:6` 写「CLAUDE.md 本批未建」，实际 `CLAUDE.md` 已存在（提交 `d46408bb7`）。→ 改为「已建，仅作指针」。
2. `AGENT.md:38` 写零引用验证「必须覆盖五个调用面」，而现行技能是六面（第六面为调度器与字符串面）。→ 按技能实载回写。
3. `AGENT.md:4` 时效行停在 2026-12-04，写「仓内尚无 OKR-2026-12」。今日仍无 OKR-2026-12，11 月 OKR 已届期一个月。→ 刷新日期；「是否立新 OKR」属用户裁决，不在本 DEB 代裁。

### F09 · P2 · 长期记忆里有会误导下一个会话的内容

| 位置 | 问题 |
|---|---|
| `.qoder/scheduled_tasks.json` | 一条 2026-11-17 的一次性核验，被写成每年 11-17 重跑的周期任务，提示词日期已过期 |
| Hermes `ftseek/memory/us.json:35` | 把「OKR-2026-11 生效中」记为现行事实 |
| Hermes `MEMORY.md:37` | 建议「钩子需确认时用 `--no-verify` 并注明已批」——与 Git 安全惯例冲突，等于教智能体绕过钩子 |
| Qoder 记忆（`opt-ftseek`、`opt-ftseek-FTSeek-US` 两项目下） | 子审计报告 68 篇引用了已不存在的仓内路径。**该计数是二手结论，复核已发现至少一例不成立**：`app/strategy/` 与 `app/plan/` 实际存在，只有 `app/voting/`、`scripts/signal_gate.py` 确已删除。引用前必须逐条重核，68 这个数字不可直接采用 |
| Qoder 记忆 2 篇 | 仍把已作废的「八月终裁框架」当现行规则，其中一篇修改时间晚于作废日 |
| Qoder 记忆 1 篇 | 写 `systemctl restart ftseek.service`；该单元现为 masked，现行是 `ftseek-us.service` |
| `/root/.qoder/knowledges/` | 唯一一份 wiki 是 RFC-060 热修复，仓内已无该 RFC |

建议：过期周期任务直接删除；`us.json` 的 okr 字段改为已届期；`MEMORY.md:37` 改为「钩子失败时先修根因，绕过须用户当次明确授权」；Qoder 记忆中对象已删除的「必须存在」类条目批量标注失效，不逐篇重写。

### F10 · P3 · `financial-data-query` 技能去留待定，且有明文密钥

该 Claude 技能 2026-06-26 后未更新，未被任何治理文件或定时任务引用；`FINANCIAL_DATA_API_KEY` 以明文写在 `/root/.bashrc:5`。建议：用户决定是否还用它；不用则退役并撤销该密钥；保留则把密钥移出 `.bashrc`。

### F11 · P3 · 四条 ERROR 告警任务可合并为一条

同一脚本 `error_alert_carrier.py` 被拆成四个时间窗各一条任务，合计每天 68 次触发（周一 32 次、周二至周五 68 次）。可合并为一条 `*/15 0-8,16-23 * * 1-5`（每天 68 次，多出的周一凌晨触发为空跑）。属可选优化，不影响正确性。

### F12 · P3 · 一个 MCP 服务配置指向不存在的可执行文件（复核轮新增）

同一启动日志 `:2162` 有 `Failed to connect MCP server 'code-review-graph' ... ENOENT: posix_spawn '/root/.crg-venv/bin/code-review-graph'`，状态为 `connect parked`。即代码审查图谱 MCP 已配置但从未连上。建议：确认是否还要用它；不用则从 MCP 配置删除，要用则修复虚拟环境路径。

## 三、建议的处理顺序

| 步骤 | 内容 | 前置条件 |
|---|---|---|
| 1 | 修 F02：同步 5 个漂移脚本、处置 4 个未入库脚本，让对账测试转绿 | 逐个确认哪一侧是现行版本 |
| 2 | 修 F01：修正或删除两个加载失败的智能体定义 | 读到两条错误原文 |
| 3 | 修 F08：三处入口文件文字订正（纯文档，不需重启） | 无 |
| 4 | 修 F09：删过期周期任务，订正记忆里的现行事实 | 无 |
| 5 | 清 F03：删除 13 个关闭任务 | 每个任务对应的 DEB 已结案，且无消费方等待重开 |
| 6 | 清 F04：22 个无调用方脚本做六面零引用审计后归档 | 步骤 5 完成，避免审计时仍有残留引用 |
| 7 | 更新技能（F07）、补技能索引（F06）、处置失效 MCP 配置（F12） | 步骤 6 完成 |
| 8 | F10、F11 由用户决定 | 用户裁决 |

**不做的事**：不批量删除技能（`DEB-20261213` F10 的结论仍适用——技能应按负例验收，不按数量精简）；不改动任何交易链逻辑；不新增定时任务。

## 四、待用户裁决

1. 13 个关闭任务是否全部删除，还是保留某几个等待重开。
2. 两个加载失败的智能体：尝试修复，还是删除后只保留 `kimi-reviewer`。
3. `financial-data-query` 技能与 `/root/.bashrc` 里的明文密钥如何处置。
4. Qoder 729 篇自动记忆：只标注失效，还是整体归档后让各项目从空记忆重建。
5. 是否为 2026-12 及以后立新 OKR（`AGENT.md:4` 的时效行依赖此决定）。

## 五、独立复核轮（2027-01-01，跨厂商复核者）

复核方式：独立重跑计数与同步测试、读启动日志与任务执行日志、抽查路径存在性，并给出新增发现。结论为「原稿关键事实有误，不宜直接提交」，以下为逐条处置，原判断保留在对应条目中。

| 复核意见 | 处置 |
|---|---|
| 任务计数应为 43 / 30 启用 / 13 关闭，原稿写 31/12；F03 表格本身列了 13 行且与关闭集合一致 | 已把三处汇总数字改为 30/13；属作者汇总数字笔误，非漏列任务 |
| F04 的 22 个无调用方脚本（8+14）可复现，且仓内 `scripts/`、`ops/`、`app/` 未见 import 或执行调用 | 成立，维持；仍须走六面零引用审计后才可归档 |
| F02 同步测试确为 1 failed / 2 passed；其中 `ftseek_weekly_checkpoint.py` 仓内副本更新（12-28）且移除了已 KILLED 的 fee-gate 推送，线上版停留在 11-07 | 成立；补充说明：漂移方向并不一律是「线上改了没回库」，也可能是「仓内改了没部署」，同步前必须逐个判断哪侧是现行版本，本条建议已写明 |
| F05 四个脚本实际存在于 DA 技能包，且最近一轮日志 rc=0 | 撤回 F05，理由与教训写入该条 |
| F09 的 `app/strategy/` 实际存在，68 篇计数为二手结论 | 已改写该条，明确计数不可直接引用 |
| F11 触发次数是每天 68 次，不是约 384 次 | 已更正，并给出合并后的次数 |
| 新增：`code-review-graph` MCP ENOENT | 采纳为 F12 |
| 复核者未覆盖：F06、F08、F10 及 Qoder 记忆的逐篇内容 | 仍为作者单方核查，未获独立确认 |

## 六、执行记录（2027-01-01，用户裁「请执行落地并反馈」）

用户该指令即对本 DEB 方案的落地授权。执行拆成三路并行（运维脚本与任务表、智能体与记忆、技能文档），主会话负责入口文档与索引；完成后主会话逐项复验。**未提交 commit、未重启服务、未改 `app/` 与 `config/`、未触碰交易链与在途持仓。**

| 项 | 已执行 | 复验结果 |
|---|---|---|
| F02 脚本同步 | 4 个仓内→线上（`alpha_backfill_run.py`、`ftseek_weekly_checkpoint.py`、`insider_signal_carrier.py`、`weekly_scorecard_carrier.py`，仓内 12-28 版本较新），1 个线上→仓内（`nomination_lift_weekly.sh`，线上 12-21 较新）。两侧 SHA256 一致，覆盖前均有 `.bak-20270101-framework-cleanup` | `tests/test_ops_scripts_sync.py` **3 passed**。另更正原稿措辞：4 个「未入库」脚本本就在测试的 `LEGACY_EXCLUDE` 豁免清单里（旧部署遗产），不是漏收编 |
| F03 关闭任务 | 备份 `jobs.json.bak-20270101-framework-cleanup` 后删除 13 个，删除前逐个断言 `enabled=false` | 任务表 **27 个、27 启用、0 关闭**，无启用任务被误删 |
| F11 告警合并 | 四个 ERROR 告警任务脚本一致、prompt 仅窗口说明不同，保留 `9a97c815cf6a` 改为 `*/15 0-8,16-23 * * 1-5`，其余三个删除 | 结构化对比确认其他存活任务零变化。合并后的首个自然触发窗口未观察 |
| F04 脚本归档 | 22 个候选中 **18 个**过六面审计后归档：仓内 `git mv` 至 `ops/hermes/archive/`，线上移至 `/root/.hermes/scripts/archive/`；`ops/hermes/README.md` 补归档说明。**4 个跳过**：`deb0815_stoploss_monitor.py`（被契约测试直接加载）、`ue_truncation_readout.py`（被 token 报表测试按原路径读取）、`open_hour_verify_20260908.py`（被 UTC 棘轮测试按原路径读取）、`futu_channel_adjudication_run.py`（被探针脚本做存在性核验） | 仓内顶层 46→28 个脚本；启用任务对已归档脚本的引用为 0；18 对归档文件双侧一致 |
| F01 智能体注册 | `glm-verifier` 模型名改为 `GLM-5.4`、`qwen-architect` 改为 `Qwen4-Max` | `qodercli agents list` 不再报 `errors loading agent configs`，三个自定义智能体全部注册 |
| F12 失效 MCP | 从 `/root/.qoder/settings.json` 移除 `code-review-graph` 条目 | 配置文件内该字符串计数为 0，JSON 合法 |
| F09 记忆与过期任务 | 删除 `.qoder/scheduled_tasks.json` 的过期年度任务（现 `tasks=[]`）；`us.json` 的 OKR 字段改为已届期且无新 OKR；`MEMORY.md:37` 改为「钩子失败先修根因，绕过须用户当次明确授权」；四篇 Qoder 记忆在文首插入失效说明，正文保留 | 三份 JSON 均通过解析；记忆改动只加标注不删历史 |
| F07 技能修正 | `deep-stock-analysis` 两处失效路径改指现行 bridge adapter 与 `config/playbook_horizon.yaml`；`ftseek-cron-health-check` 修两处失效引用并新增「Hermes 任务面」一节（含只读统计 `jobs.json` 的示例）；`ftseek-troubleshooting-playbook` 核 35 条路径、修 7 条失效路径与 2 条过期命令；`deep-python-codebase-audit` 失效报告改标历史归档；`playbook-project` 无活跃引用，归档至 `/root/.hermes/skills/.archive/playbook-project/` | 抽核四处均生效。原稿「约 20 条失效路径」以现版为准为 7 条，其余在旧版已消失 |
| F08 入口文档 | `AGENTS.md:6` 改为 CLAUDE.md 已建；`AGENT.md:38` 改为六面零引用并指向仓内技能；`AGENT.md:4` 时效行刷新至 2027-01-01 | `git diff --check` 通过 |
| F06 技能索引 | 新建 `docs/references/agent-skills-index.md`，`AGENTS.md` 指针段加一行 | 索引按实际目录扫描生成 |

**未执行（需用户另行决定）**：§四第 4 项 Qoder 729 篇自动记忆的整体处置（本次只标注了 4 篇确证过期的）；第 5 项是否立新 OKR；F10 `financial-data-query` 技能去留与 `/root/.bashrc` 明文密钥处置（撤销外部密钥不可逆，不在本批）；两组重叠技能的合并（`karpathy-coding-guidelines` 并入 ECP、`agent-debate` 与 `multi-model-debate` 择一）。

**回滚**：任务表用 `jobs.json.bak-20270101-framework-cleanup` 恢复；线上脚本用各自 `.bak-20270101-framework-cleanup` 恢复；归档脚本 `git mv` 回原路径并把线上副本移回 `/root/.hermes/scripts/`；入口文档与索引为纯文本改动，可逐文件 revert。

**遗留风险**：合并后的 ERROR 告警任务尚未经过自然触发窗验证；归档脚本若在仓外未核到的地方被引用，需按上节回滚；`tests/test_db_connection_chokepoint.py` 有 1 个既存失败（指向 12-25 的两个审查脚本，与本批无关，未代改）。

## 凭据与复跑

- 基线：分支 `fix/20261225-source-quality-observability`，HEAD `f35eb298b`；工作区有其他智能体的在途改动，本 DEB 未触碰。
- 定时任务清单：读取 `/root/.hermes/cron/jobs.json` 的 `jobs`，按 `enabled`、`script`/`prompt` 中的脚本名、`/root/.hermes/cron/output/<id>/` 最新输出时间逐条核对。
- 脚本对账：`PYTHONDONTWRITEBYTECODE=1 venv/bin/python -m pytest tests/test_ops_scripts_sync.py -q` → 1 failed / 2 passed。
- 智能体加载：`qodercli agents list` → `2 errors loading agent configs`。
- 智能体加载：`qodercli agents list` → `2 errors loading agent configs`；根因日志 `/root/.qoder/logs/runs/2027-01-01T19-32-31-702+08-00-jcvvme-p2938182/qodercli.log:2042–2043`（模型名不在目录）、`:2162`（MCP ENOENT）。
- 服务单元：`systemctl list-unit-files | grep ftseek` → `ftseek.service` masked、`ftseek-us.service` enabled。
- 撤回项复验：`ls /root/.hermes/skills/deep-stock-analysis/scripts/`、`logs/deep_analysis_review.log:1,5,23`。
- 未验证：`financial-data-query` 远端服务连通性；Qoder 729 篇记忆未逐篇通读，失效路径计数未获独立确认；F06/F08/F10 未获独立复核；合并 ERROR 告警任务后的空跑成本未实测。
