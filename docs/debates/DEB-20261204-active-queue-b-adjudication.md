# DEB-20261204 · 现役队列 B 一次性裁决与执行回执

> **状态**：九项均已由用户在 2026-12-04 一次性选择推荐方案；安全子集已实施，生产高爆炸半径项只落 RFC/契约。
> **边界**：不接实盘、不放大、不终止 DA SIM、不授权自动全平；fee_gate 仍等到已批准的 12-05 执行窗。

## 1. 裁决总表

| B 项 | 用户裁决 | 当前执行状态 |
|---|---|---|
| 12 月开跑会 / §6 + KR4 | 正式选② EXT；DA 继续 SIM；11 月 KR4 未达标；12 月五槽 | 已写 OKR-2026-11 §13 和 handoff；原始注册表计数不冒充五槽已收敛 |
| 注册表终态归账 | `eod_depth_gate` / S1 / `risk_size_tier_forward` 归终态；采集停不停另案 | 三项已 KILLED；config/cron/采集未停；BE-half 记 PASS_DESIGN_ONLY |
| FLAT_ALL Part B | 账户级峰值 3%、SIM/LIVE 一致；Playbook 纳入计量/停新；legacy 不直接全平 Playbook | 已建 RFC-223；仅 Phase 0 对账/契约，生产阈值/路由未改 |
| 盘后 SIM | 新独立 Playbook 入场循环恢复 RTH 上界；不用 telemetry 继续容纳污染 | 已建 RFC-224；当前未加闸，激活另批 |
| C10 历史补库 | 不做；strict 臂只走新前瞻 | 已从关键路径关闭并回写 RFC-220 |
| capital full | 不做 full、不重复付费；生产 capital 正确性修复保持 ON | 已分析既有 pilot 并回写 DEB-20261129 §45 |
| QCOM / EXT 黑名单 | 激活 `EXT_BLACKLIST_GUARD=1`，依据全局禁止语义而非收益 | `.env.us` 已改；EXT 下一 fresh-import tick 生效；已有 QCOM 持仓不因此强平 |
| GC P3/P4 | P3 关闭；P4 只做资源治理方案 | P3 未写 env、已关闭；P4 当前仅方案，未杀进程/改 cgroup |
| fee_gate 层 2 | 批准 12-05 staged 停 cron→观察一周→再议代码退役 | 已批准但未提前执行；12-04 两条 cron 仍在 |

## 2. §6 与 12 月五槽

- 自然 11 月 OFFICIAL：DA n=159、净 −31.1761bps、KR1 `NOT_MET`；KR2 22.0126% `MET`。
- 2026-12-03 rolling/post 只作后续评估：post n=68<120，净 −22.1117bps、CI 含 0，功效不足；不宣称新模型已证伪。
- 正式选择②表示把新毛 edge 的希望放在 EXT 新前瞻，不用整体组合或 EXT 历史尾部冒充 DA 已转正。
- 五槽：`ext_revival_forward` / `staged_lock` / `entry_confirm_forward` / `da_frequency_cap_pivot_shadow` / `be_half_at_arm_d`。
- 永久安全/数据质量仪表不借分类扩张 alpha 实验；非五槽项目不再新增裁决/开发工作。存量写方必须按消费方六面路由，不能批量停。

### 五槽当前证据边界

- `entry_confirm_forward`：treatment/holdout resolved=161/49、paired=16 日，但覆盖率 89.44%/89.09%<95%，故 `INSUFFICIENT`；旧 §3.5 立即停门已由 §10.4 取代，不能据单侧小样本自动关门。
- `da_frequency_cap_pivot_shadow`：as-of 12-02 为 10/30 日，cap2/cap3 的 cap_day_mean 均为负；原 12-28 死线不变，不追样。
- `be_half_at_arm_d`：prospective n=89、保守 Δ+$2.789/笔、日聚类 t=3.274、剔 top3 +$1.86/笔，预注册门全过；但当前 close 路径不支持部分平仓，故只做执行可行性/成本设计，不上线。
- `staged_lock` 主桶 paired_n=0；EXT 判据窗 12-08 才开始，当前 n=0 均非失败。

## 3. 注册表终态与新增测量修复

### 3.1 三项归账

- `eod_depth_gate`：10-14 已不可逆 `GATE_NOT_WORTH`；B19 要求的状态变更另裁已由本次用户选择满足。仅 OBSERVING→KILLED，采集/结算/cron/config 不变。
- `s1_short_after_open`：12-03 n=39、净 −$74.72/−4.80bps，触发 S1 n≥15 且净<0 的预注册停止；转 KILLED / `S1_STOP_TRIGGERED_NO_DEPLOY`。实臂本为 false，无生产停机。
- `risk_size_tier_forward`：12-04 只读复跑 `/tmp/risk_size_tier_forward_20261204.json`：R1 Δ−$13.32；R2 已到期失败；ge2/product 全窗正值但后半窗 $0/−$14.29，且禁止事后改挑臂。用户裁整体 `NO_DEPLOY`，真实 size 从未改变，停采另走消费方路由。

### 3.2 回归暴露并修复 generic latest.json 误配

首次把 S1 转终态后，`test_baseline_is_clean` 抓到一个消费方告警，但列出 45 个脚本。核源确认是 `check_artifact_consumers()` 对 `latest.json` 只按 basename 匹配，把所有其他 latest 产物误算成 S1 读者。

修复：对 `latest.json/latest.jsonl` 要求父目录名与文件名在同一代码体内同时出现，兼容 `REPO / "data" / "s1_cohort" / "latest.json"` 分段写法；非通用文件名逻辑不变。新增双向契约：真实父目录读者仍告警，只有 basename 的其他脚本不误报。没有用 `_CONSUMER_ACK` 掩盖问题。

## 4. 其余裁决的证据

### Capital

- 既有 pilot 60/60 units completed，本次零新增 LLM/费用。
- OFF 5/10 组、ON 5/10 组在同臂 temp0 重复中发生翻转；OFF/ON 多数票只有 1/10 不同，且 ON 为三方平票，没有明确方向翻转对。
- 29 对 analyst score 的 ON−OFF 均值 −0.0517；pilot n=10 不作显著性/经济结论。
- full 另需约 $14–44，且信息价值不足；故不做。产物 `run_summary.json` sha256=`7855d0b6c55c53123568b6ddea6cdfb9a7612aab101de98f0d40ba9a9d4ccc8e`。

### QCOM

- 首命中=`2026-12-03T07:02:10-05:00`，盘前/盘后均有自然影子记录。
- 历史 4 笔 QCOM EXT 全盈利 +$75.66 仍并陈；激活只为消除全局黑名单的通道绕过，不宣称收益。
- 当前已有 US.QCOM 持仓仍在正常持仓清单；本开关只管新候选，不发平仓指令。

### GC

- 当前主交易进程 RSS≈48MB，P3 拟议 150–200MB 线仍不可达，故关闭而非制造永不触发开关。
- 宿主 3563MB、available≈1354MB、swap used≈1173MB；Hermes/qodercli 各约647MB、Claude约343MB，ftseek-us MemoryCurrent≈68MB。
- 保留生产 Hermes；P4 仅规划非生产 dev 进程资源上限/低峰运行/迁出或扩容，具体动作另给回滚，不擅杀进程。

### fee_gate

- 12-04 日志仍每日采集并产出陈旧“进入10/11终裁”诊断，`pushed=False`；终态后没有生产读方。
- 用户批准 12-05 staged 停 cron。当前未提前执行；数据、代码和生产 fee_gate/fee_floor 不动。

## 5. 验证与部署

- 注册表/黑名单/fee/OKR/启动契约首轮：354 passed / **1 failed**（S1 generic latest 消费方误配）。
- 根因修复后同面：**357 passed**。
- 棘轮家族：**44 passed / 2 failed**；两红为既有 except 906>897 与 pipeline 3793>3700，未改基线；修改文件 py_compile 通过。
- 受控重启前：7 个持仓、exit legs 全 TERMINAL；未归属 probe 脚本不被主服务引用。
- `systemctl restart ftseek-us` 后 MainPID=979750，启动冒烟 **8/8 PASS**。
- 重启后注册表=125（KILLED54/OBSERVING65/GRADUATED2/SUPERSEDED4），consumer/intent warnings 均空；7 持仓逐字保持。
- QCOM env 已实读 `EXT_BLACKLIST_GUARD=1`；下一 EXT 自然 tick 的拦截记录尚未发生，不宣称自然激活已验收。
- 未跑全仓 pytest；未提交/推送。

## 6. 回滚

- 注册表/消费方守卫：revert 对应 `.py` 与测试，重启+冒烟；历史裁决不删。
- QCOM：`.env.us` 改回 `EXT_BLACKLIST_GUARD=0`，EXT 下一 tick 回旧供给面。
- RFC-223/224 当前纯文档，无生产回滚面。
- fee_gate 到 12-05 才执行；执行后的回滚=恢复两条 cron，数据不删。

## 7. fee_gate 层 2 staged 停 cron — 执行记录（2026-12-07，逾期 2 天补执行）

> 批准依据：本 DEB §4 fee_gate 节（12-04 用户裁「全部按推荐」，执行窗 12-05）。12-05/12-06 交接均未执行，12-07 核查发现两条 cron 仍在 ⇒ 本日按批准路由补执行。唯一变量=停两条 record-only 影子 cron；数据/代码/生产 fee_gate/fee_floor 逐字不动。

### 7.1 六面零引用审计（six-surface-zero-ref skill，停前完成）

搜索词：`fee_gate_shadow` / `fee_gate_shadow.py` / `fee_gate_shadow_report.py`（裸名+路径两形）。

| 面 | 实际命令 | 命中 | 分类/访问结果 |
|---|---|---|---|
| ①仓内引用 | `grep -rn fee_gate_shadow app/ scripts/ config/ tests/ --include='*.py/*.sh/*.yaml/*.json'` | shadow_lexicon.py:183；shadow_registry.py:785/3233；okr_2026_11_settlement_runner.py:89/94；playbook_fee_gate_audit.py:18；gate_ledger.py:175；risk_cap_shadow_eval.py:31；test_shadow_artifact_consumers.py:228-239 | 注册/词典定义（保留）；11月历史结算清单（非活跃）；arm_stats import=按需读方，**模块保留故不受影响**；标签映射/常量注释；_CONSUMER_ACK 豁免表契约只断言注册表成员资格、不断言 cron 存在，注册表未改 ⇒ 不受影响。**活跃 cron 消费方=0** |
| ②crontab | `crontab -l \| grep fee_gate_shadow`；`grep -rn fee_gate /etc/crontab /etc/cron.d/`；`grep fee_gate docs/references/crontab-loop-baseline.txt` | 322/324 两行=停采目标本身；/etc 面 0；控制环基线 0 命中 | 目标定义排除后 0 |
| ③systemd | `systemctl cat ftseek-us \| grep -i fee_gate`；`grep -rln fee_gate_shadow /etc/systemd/system/` | 0 / 0 | 零 |
| ④Hermes prompt | `grep -o 'fee_gate[a-z_]*' /root/.hermes/cron/jobs.json`（文件可读 141956B，mtime 12-07 16:01） | 0 | 零（非不可读） |
| ⑤git hooks | `grep -rln fee_gate_shadow .git/hooks/`（排除 .sample） | 0 | 零 |
| ⑥调度/动态字符串 | auto_adjudicate.py:92-152 eval_script subprocess 路径；shadow_board.py:731-751 新鲜度哨兵 | fee_gate eval_script=scripts/fee_gate_shadow.py（脚本保留，按需实跑面完好，不依赖 cron）；KILLED 属 terminal ⇒ 停采后不触发「生产者停摆」误报 | 无依赖 cron 的活跃消费方 |

### 7.2 执行与验证

- 备份：`/tmp/crontab_backup_20261207_feegate.txt`（466 行）；新文件 `/tmp/crontab_new_20261207.txt`。
- 改动=仅 322/324 两行加注释前缀（含日期/批准出处/回滚说明），`crontab` 安装。
- 验证：`crontab -l | wc -l`=466 不变；`grep -n fee_gate_shadow` 两行均以 `# [2026-12-07 staged停采执行…]` 开头；活跃行 142；S0 行 313（afterhours_da_lane --days 45）逐字未动；diff 仅 2 行。
- 观察一周至 **12-14**，再议代码退役（届时更新注册表 collection_retired/note）；本批不改 shadow_registry.py（KILLED 终态，哨兵无误报面）。
- 回滚=去掉两行注释前缀（或还原备份），数据不删。未重启（cron 每 tick 新进程，服务不 import 该两脚本）；未下单。
