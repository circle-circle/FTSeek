# DEB-20261223 · 报表内容版本与推送回执一致性

> 状态：**已激活；独立复核阻断项已关闭；自然投递窗待观察**。
> 用户约束：「同意，不重复，也不要出现矛盾不一致的推送」。
> 范围：只改报表投递与回执，不改交易、风控、Prompt、实验判据、REAL 授权，不新增日报种类。

## 1. 目标与不变量

1. 同一 `report_date + content_sha256 + channel` 已确认送达后，重跑不得再次调用通道。
2. 单通道失败只补该通道；不得把任一通道成功写成全部成功。
3. 同一日期业务内容变化时，必须明确标为「订正版」并关联被替代版本，不能伪装成另一份独立日报。
4. 生成时间变化、一次性催办文案被消费，不构成业务内容变化。
5. `send=False`、异常或回执缺失不得写成功；报告文件存在只代表 GENERATED，不代表 DELIVERED。
6. 每日告警保持按钉钉/飞书分别投递；复盘判决书保持主通道成功后不重复走备用通道。
7. 无待裁/无状态变化继续静默，不新增测试推送或垃圾消息。

## 2. 实施

- `app/push/hub.py`：新增可选 `target_channels`，只用于显式分通道回执；缺省路由、交易广播与关键告警语义不变。
- `app/push/reporting.py`：业务内容指纹排除生成时间；订正版展示当前版本与替代关系。
- `scripts/daily_alert_summary.py`：直连 webhook 收敛到 Hub；先原子保存报告及版本化副本，再投递；按通道保存 sent/failed/already 回执。
- `scripts/review_bundle.py`：以规范化 bundle JSON 作为业务身份，避免一次性催办文案造成假改版；旧日期回执只迁移基线，不盲目重推；保留版本化 Markdown。
- `app/core/scheduler_triggers.py`：日报从日期回执升级为日期+内容版本；只改渲染时间不重推，业务订正明确替代，失败继续使用已存报告补发。
- `scripts/shadow_board.py`：改走 Hub `sync=True` 指定飞书；`False` 不再写已推送，下一自然轮可补发。
- `tests/test_push_report_versioning.py`：新增端到端内存通道反例；未向真实钉钉/飞书发送任何消息。

## 3. 定向验证

- 推送、日报与相邻可靠性联合回归：**748 passed**。
- 棘轮与根目录锚点家族：**87 passed / 1 skipped / 3 failed**；三项失败为交接已登记的存量 `except:pass 934>930` 与 UTC−4/−5 两项，本批未新增命中。
- `py_compile`、`scripts/check_undefined_names.py`、推送相关 scoped `git diff --check`：通过。
- 全仓 `git diff --check` 仅命中既有 Obsidian 生成物 trailing whitespace；未修改这些文件。
- 未跑全仓 pytest；未做真实通道投递、REAL 验证或交易行为测试。

## 4. 实证覆盖的反例

- 同内容连续运行只发一次；只改变生成时间不发送。
- 钉钉成功、飞书失败后，仅补飞书；双通道确认后第三轮零调用。
- 一次性催办被消费后仍识别为同一业务版本。
- 业务内容变化生成订正版，展示替代关系并保留版本化证据。
- 旧无哈希回执迁移时不重推。
- `shadow_board` 首次 `False` 不写回执，下一轮补发，再下一轮静默。
- 指定通道失败不得偷偷改投未请求通道。

## 5. 边界与后续

- 本批统一的是投递身份与回执，不宣称已经把所有报表重写成同一个经济快照。新的学习链指标应继续接入 `review_bundle` 的证据合同，不能在渲染层另算一套。
- 外部 webhook 无法提供跨进程绝对 exactly-once 证明；本批以持久回执、进程锁和同步结果消除正常重跑、失败补发及已知旧回执场景的重复。
- 独立复核、重启冒烟和下一自然窗结果待追加；在验证完成前不手工触发真实日报或告警。

## 6. 独立复核与激活回执（2026-12-23 19:15 CST）

- 独立复核先后指出：回执失败重复、慢快照覆盖、未送达版本假订正、备用通道丢版本、看板并发、失败修订丢失最后成功版本、canonical 被旧快照回写、stale 假绿等边界。逐项修复并增加反例后，终审确认其余阻断项关闭；最后的 stale/conflict 状态文案也改为非成功。
- 关键收口：`snapshot_seq` 顺序门；每通道 `last_delivered` 独立于最近尝试；`on_latest` 在 stale/conflict 检查后才更新 canonical；主服务进程内版本守卫+flock；看板检查—发送—回执同锁。
- 最终联合回归 **748 passed**；核心复核反例 **67 passed**。干净 HEAD 隔离 worktree 复跑全链驱动同样 2 个 `publish_cache` stub 失败，确认非本批回归；本批推送与隔离扩展回归不含这两项。
- `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`：启动冒烟 **8/8、exit=0**。MainPID **1910046**、NRestarts=0、启动 err=0、Dashboard 8901 LISTEN；AAPL 14 股与 618/618 BOOKED 不变。
- 未手工触发真实日报或告警，未提交或推送。下一自然投递窗仍需验证：同版静默、失败只补失败通道、订正版替代及 canonical 一致性。

## 7. ET 2026-12-23 自然收盘复核（2026-12-24，只读）

### 7.1 交易与退出

- DA 7 条指令：TSLA/CAT 成交 2 条；UBER/PDD 确认放弃；RIVN 费率地板、BWXT/ORCL 证伪门未成交。TSLA 指令 388.83→实成 388.92，CAT 575.11→575.24，均约 2bp 不利偏移。5 条未成交 PENDING 不是券商挂单。
- EXT 3 笔新仓：baseline AMZN；X1 META/GOOG。META 已平净 +$4.79，AMZN/GOOG 未平；X1 日增 2 笔不变，RFC-220 累计 `x1_excluded=5`、原 cohort n=36，未混入判据。
- 全平 2 笔：META 净 +$4.79；TSLA 毛 +$12.88、外部平仓净费未知。全平已知净额只能报 +$4.79，不能把 TSLA 毛额或未知净额并入。
- 隔夜预算部分减仓：AMZN 净 -$15.7495、GOOG -$6.4960、CAT -$71.9449，合计 -$94.1904；故当日合计已实现可核为 **-$89.4004**。3 个 canary 次夜结局仍 pending，未进入原 6 夜/5 日聚合，不提前评价。
- 当前未平 4 只：AAPL 14、AMZN 9、GOOG 7、CAT 3。CAT 16:00 毛 MTM -$33.48；其余水深仅作台账描述，不冒充可成交净额。出场意图 623/623 BOOKED、958/958 腿 TERMINAL，无重复成交。

### 7.2 自然投递

- `daily_alert_summary_2026-12-23.push.json`：内容 `977f0bf8355e…`，钉钉 sent；飞书未请求，沿用 Hermes `--no-feishu` 防重复设计。
- `daily_review_push_state.json`：内容 `fa0bdf9db574…`，16:32 ET 一次确认，无 supersedes；日志仅一条当日投递记录。
- review_bundle 默认不推；其 05:02/06:36 两份版本化证据不是两次推送，canonical 以 06:36 为准。未发现重复发送、stale/conflict 假绿或回执与文件身份不一致。

### 7.3 新发现问题（不与交易链闭合混同）

1. **未知净额被切片渲染成实际 0**：TSLA 在 headline 正确列待核，但 regular 切片和 research core 显示净 $0、胜率 0%。应改为 N/A（净额未知），未知不得进入胜率和均值分母。
2. **初始线被标为实时有效止损**：CAT 日志在 22:58 的动态 early-tight 为 589.045，复盘表格仍显示 602.72。核代码确认 early-tight 每轮动态计算，并非已证实实际保护回退；`open_positions.current_sl` 是初始参考线。展示应改为“初始止损”，另列动态有效线，不能混称。
3. **运行健康**：日报 0 ERROR/132 WARNING；有 30–31 秒取价降级。05:01 出现 gen1 13.519s GC 停顿、约 12s 整体停摆（另有 3.864s 事件）。当前未见因此造成的错单/漏账证据，但不能写“全程正常”；应沿既有 GC/内存任务单独核查，不将其归因于本推送批。
- 权益桥：账户权益 -$120.62 ≈ 权益归属毛 +$21.79 + 未平当日 -$124.51，残差 -$17.90（容差 $50）。TSLA 费用和 3 个 canary 次夜结局仍待后续自然证据。
- 本轮只读 SQL/日志/报告/版本回执复核；未改代码/config/cron/交易数据，未重启、未下单、未手工推送。建议先修报表 N/A 与动态线展示，再跟踪 GC；不据单日结果改入场、退出或 canary 参数。

## 8. 报表口径修复实施（2026-12-24，用户「完成修复」）

- `app/review/bundle_builder.py`：全待核 headline、阶段切片和 research core 的净额/胜率改为 `None`；空交易日仍保持既存零值，真实零收益不受影响。`initial_stop` 与 `effective_stop` 独立保存，动态线仅接受 `_effective_sl_observed`，缺失不拿初始线回填。
- `app/review/bundle_render.py`：`_money/_ratio` 对 `None` 统一输出 N/A；持仓表改为「初始止损 | 动态有效止损」两列。`app/review/stage_stats.py` 同步修复全待核净额显示。
- `tests/review/test_da_cohort_risk.py`：覆盖全待核、真实零收益、空交易日、有/无动态线及 Markdown 渲染，确保未知不补 0、动态缺失不冒名。
- 定向报表测试 68P；推送/报表/隔离联合 **812 passed**。棘轮/根目录 **87P/1S/3F**，三项仍为已登记存量，本批无新增命中；py_compile、undefined-names、scoped diff-check通过。
- 真实 12-23 只读回放在 `/tmp/ftseek-review-20261223-fix.HJsGrt/REVIEW_2026-12-23.md`：regular=`N/A | +$12.88 | N/A`，research core=`净 N/A / 胜率 N/A`；CAT 两列均 602.72 是 early-tight 30 分钟窗口结束后的真实动态回线，不是初始线覆盖动态线。未覆盖生产历史报告，未手工推送。
- 独立终审 **No blockers**。GC/内存问题不在本次参数修复范围，继续沿既有任务观察，未做未经验证的 GC 参数调整。`systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90` 通过：MainPID **1994917**、启动冒烟 **8/8**、NRestarts=0、启动 err=0、Dashboard 8901 LISTEN；AAPL14/AMZN9/GOOG7/CAT3 与 623/623 BOOKED 不变。未回推历史日报，下一自然报告使用新口径；未提交或推送 Git。

## 9. 第二轮独立代码复核（2026-12-28）

- 修正长驻进程跨日伪订正：昨日 `_last_review_content_sha256` 只在
  `_last_review_date == 当日` 时参与替代关系，次日首报不再错误显示【订正版】或“替代同日此前版本”。
  已在 `test_scheduler_same_content...` 增加 12-22→12-23 的永久反例。
- “未知不填0”扩展到 gross/fees/fee_to_gross：全未知行的毛额、费用、费毛比及阶段 gross
  均为 N/A；全未知净额不再与 `$0` 毛费同屏。`review_backfill_anchor.py` 同步支持 None，
  不再把该行报成“构建失败”。空研究臂/空交易日仍保持真实零值。
- 联合功能回归（含推送、复盘、R0、RFC-232、RFC-233、SMC及EXT夹具）→ **968 passed / 1 skipped**；
  新增本段相关的跨日推送、全未知毛费反例均通过。`py_compile`、undefined-names、scoped diff-check通过。
- 完整棘轮/治理守卫 **105 passed / 1 failed**：唯一失败为已登记的
  `app/playbook/db.py` 等存量 `except:pass 934>930`；本批新增脚本未增加计数，UTC固定偏移棘轮已恢复绿色。
- 本轮未提交/推送，未主动重启；工作期间有其他进程重启主服务，不能视作本最终补丁的部署回执。
  下一自然报告仍需验证跨日首报无伪订正、全未知毛费为 N/A；未跑全仓 pytest。

## 10. 全量推送盘点扩展（2026-12-28 第二轮）

- 从日报/判决书扩展到全部主服务、系统 cron、Hermes 推送：152 条 cron 非注释行、43 个 Hermes job。
- 回执、重复周报、退役段、空内容、日周月报净额与周/月内容版本的完整实施及未闭环项见
  `docs/debates/DEB-20261228-push-inventory-and-delivery-cleanup.md`。
- 新结果：定向+邻近 **664 passed / 1 skipped**；完整棘轮 **106 passed**；未触发真实通知。
- 实现提交 `3e56ae457` 已推送至 `origin/fix/20261225-source-quality-observability`；本回执文档另行提交。
