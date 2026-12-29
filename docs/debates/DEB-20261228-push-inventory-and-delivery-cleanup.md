# DEB-20261228 · 全量推送盘点、回执真实性与内容减法

> 状态：**已实施第一批清理并验证；自然投递窗待验。**
> 用户要求：核查所有推送事项的过时、重复、无效、不可用与复杂内容，并调整优化。
> 边界：不改交易判据、下单、仓位、REAL 权限或实验阈值；不触发真实钉钉/飞书消息。

## 1. 盘点证据与口径

- 当前系统 `crontab -l`：152 条非注释行；`/root/.hermes/cron/jobs.json`：43 个 job（32启用、11停用/完成）。
- 逐项映射了主服务事件、系统 cron、Hermes 盘后/盘前/周报、待裁面、REAL 成交、告警与报告回执。
- Hermes `deliveries.db` 最近非静默事项均有 delivered 回执，pending/delivering=0；最近失败停在 2026-11-07 及更早。
  未用外部聊天正文逐笔对账，因此“多路由”不自动等于“已发生重复消息”。
- 停用 job、record-only 文件产物和仅代码能力但无调度入口的项目不计入现役推送。
- 主服务当前工作树含未提交改动，不能把工作树测试通过写成最终补丁已激活。

## 2. 已修：失败不得记成功或消耗幂等

| 事项 | 修复 |
|---|---|
| DA bridge | `push_text_safe=False` 记 `push_failed`，下一窗口可补发；不再直接写 `pushed`。 |
| DA 供给 RED 对账 | `sync=True`；RED 只有确认送达才 `_mark_done`，dry-run/回测不写状态。 |
| Playbook 盘后 | `None`=无内容，False=发送失败；失败保留补发，不再无条件 `_evening_push_mark_sent`。 |
| Playbook 周报 | 发送改同步；失败不写周标/内存完成位，后续分析仍继续。 |
| REAL 对账 | `_alert` 返回真实 bool；记录 `alert_delivered`，最新失败直接要求补报，成功同态不刷屏。 |
| VIX 级别告警 | False 不写 24h 冷却。 |
| 健康检查/业务心跳 | 两处裸 webhook 迁入 Hub；确认送达后才写 30min 冷却。 |
| 数据新鲜度 D1-D4 | 改 Hub 同步；失败不写内容冷却。 |
| 活性探针、DA 链路健康、LLM 成本周报 | 直连 notifier 改 Hub 同步并显示真实结果。 |
| 锚点周报 | 新增独立 `trigger_gate_anchor_push.json`；history 不再兼任送达回执，失败可补发。 |
| 穿透里程碑、切档预检 | 回退通道也检查 bool，失败不消耗里程碑/冷却。 |
| Hub `target_channels` | 字符串/未知通道 fail-closed；按目标集合隔离 dedup；指定目标绕过聚合；失败记录目标集合。显式多目标必须全部送达，部分成功返回 False。 |

新增/更新反例覆盖 DA bridge 失败重试、DA 供给 RED 完成标记、Playbook 同步语义、REAL 最新失败重试、
多目标部分失败、锚点独立送达状态。新增回执路径已同时登记 `tests/conftest.py` 与
`tests/playbook/offline_chain_driver.py`；importlib 别名测试另有显式沙箱。

## 3. 已修：重复、退役与空内容

- **IC 周报、标的表现周报**：默认只打印/归档，独立 cron 不再默认自推；仅人工显式 `--push`
  才经 Hub 独立发送。常规用户交付由周日综合复盘统一负责，计算与 JSON 证据保留。
- **RTH fade**：已 FAIL 且 `collection_retired=True`，从 `shadow_board` 活跃段移除；
  不再把停采误报为“记录器停摆/待转正”。
- **fee_gate_shadow**：已 KILLED，从现役周检推送移除；注册表同步 `collection_retired=True` 并移出
  “终态但仍采集”的 `_CONSUMER_ACK`，与 12-07 已注释的采集/报告 cron 一致。历史核算函数和数据留档。
- **盘后催化回看**：模块已 TOMBSTONE 且输入键不存在，取消每日空调用。
- **weekly_scorecard**：rc=0 的空输出不再渲染 `(空输出)`；全空时整轮静默，异常仍输出。
- **内部人日报**：rc=0 且当日完整 JSON 明确 `total_signals=0` 时仅归档；缺档/坏档不冒充零信号。
- **alpha-backfill**：明确 `deliver=local` 只是本地执行记录，不是用户推送；交易日检查异常 fail-closed。

## 4. 已修：日/周/月报净额口径与内容减法

### 4.1 净额与行动项

- 当前 JSON 的 `total_pnl_net=None` 表示不可核，不是旧 JSON 缺字段：日/周/月报均显示 N/A，
  不再回退毛收益冒充最终净额。旧 JSON 仍保留明确的历史毛口径标签。
- 周/月报平均每笔净额改用 `net_measurable_n`，不再除以含待核行的已平仓数。
- 旧 JSON 的“胜率达标/目标胜率/执行正常”不再机械照抄：月报 formatter 与生成器共用
  `build_next_month_plan(performance)`；净亏损优先于高胜率，胜率不设 60% 目标。
- 周报净亏损优先提示核查亏损来源；净收益为正时直接显示可核净额与待核数。

### 4.2 手机摘要保留与移除

保留：已平仓/可核/待核、毛/已记录费用/全平净、计划成交/主动放弃/其他未成交/EXT、
资金快照、最多三条行动项、来源前三+其他合计。

移除手机端：六维评分、市场 regime、五因子退役块、拒绝明细、逐笔全量明细、旧 RFC-061 A/B、
方向×环境、unknown 策略桶、投票均值。详细 JSON/Obsidian/DEB 证据不删除。

真实归档 dry-run（不发送）：
- 日报 2026-12-25：428 → **217 字符**（13行）。
- 周报 2026-12-21~25：1152 → **593 字符**（31行），净均值按可核分母纠正。
- 月报 2026-11：保留 389 字符/22行，但“胜率达标”已替换为净亏损与 PF<1 行动项。
- 六维/五因子/逐笔/RFC-061/方向稳定性/unknown/目标胜率/投票分析均机器断言不存在。

### 4.3 周/月内容版本回执

- 周报：`week_end + content_sha256 + supersedes_sha256`；同版静默，实质修订标订正版。
- 月报：新增 `monthly_review_push_state.json`；旧 `.last_monthly_review` 仅作首次迁移基线。
- 旧无哈希回执只迁移，不为新算法补发历史报告；不新增日报/周报/月报类别。

## 5. 验证

- 推送定向束：**150 passed / 1 skipped**。
- 邻近通知脚本与看门狗：**514 passed**；合计 **664 passed / 1 skipped**。
- 完整棘轮/治理守卫：**106 passed**，未抬 except/UTC/naive-now/pipeline 等基线。
- 全部改动 `py_compile`、`bash -n`、undefined-names、scoped `git diff --check` 通过。
- 仅使用内存替身、临时目录与 dry-run；未触发真实通知、未下单、未跑全仓 pytest。

## 6. 未闭环项与下一批边界

1. **Hermes 生成器预写签名**：intraday 两段、dual_caliber、meta_audit、pending_adjudication、
   factor_weight、decision_gate 等仍在真实 delivery 前写状态。当前回执全绿不能消除下一次失败漏报。
   需要统一的 pending→delivered 对账/outbox，不宜逐个假装修复。
2. **REAL 成交多生产面**：LiveDeal Hub 与 PositionSync 直发存在重复风险，但 PositionSync 另有
   `_dup_skip`；须先按 deal_id 实证，不能为去重误删手动仓/外部平仓提醒。
3. **其余存量旁路**：Edge 周报、PositionSync、Dashboard、UE/RSSHub、备份与部分紧急回退尚未全部迁移；
   失败回退可以保留，但必须补真实回执，不应一刀切删除安全兜底。
4. **报告哈希尾换行**：未做全局规范化迁移，避免改变已持久回执并制造一次性伪订正版。
5. **部署与自然窗**：实现提交 `3e56ae457` 已推送至 `origin/fix/20261225-source-quality-observability`；
   未改 crontab/Hermes jobs、未做真实投递，本回执文档另行提交；§7 已重启激活并冒烟8/8。
   scripts/cron 新进程可加载新代码；主服务最终补丁激活与自然日报/周报/月报回执仍待验。

## 7. 重启激活回执（2026-12-28 12:54 CST）

- 重启前：CAT SHORT 3、AVGO LONG 6、PDD LONG 31 未平；633 条出场意图全部 BOOKED、
  972 条腿全部 TERMINAL；`git status --porcelain -- app/ scripts/` 为空。
- 执行 `systemctl restart ftseek-us && PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`：
  **8/8 通过**。MainPID **2356505**、NRestarts=0、Dashboard 8901 LISTEN、启动优先级错误 0。
- 重启后三仓与 633/972 账本不变，启动对账一致；日志可见 PushHub 路由、入出场快循环、
  VIX/订阅与持仓对账正常。当前 `AUTO_TRADE_ACCOUNT=sim`、`ALLOW_REAL_TRADING=False`。
- 未手工触发推送或下单；下一自然报告/投递窗仍待验。
