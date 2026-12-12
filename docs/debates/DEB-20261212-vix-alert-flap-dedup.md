# DEB-20261212 · VIX 级别告警防抖批(A per-level 冷却 + D 口径透传)

- 状态: **已部署并抖动自然窗复核通过**(09:29 重启 MainPID 646275 冒烟 8/8;10:06 病灶序列复现推送 0)
- 裁决: 用户 2026-12-12「要动手」(批 A+D;B 防抖确认轮可选未做;C 非交易时段守卫另批)
- 承接: DEB-20261211-vix-fetch-frequency-and-log-dedup(同日上午部署批)、RFC-190 §15

## 1. 病灶实证(2026-12-12 09:21 CST 核查)

用户报「非交易时间持续推送 VIX 警戒告警」。日志逐条核:

- **推送 8 条**(05:04/05:29/06:21/07:13/07:34/08:02/09:04/09:19 CST),每条前都有一次
  WARNING→NORMAL→WARNING 翻转;05:04 起级别翻转 15 次。
- **两个口径打架**:FRED 真值 **26.23**(as_of 12-10,T-2)≥25 → WARNING;FRED 间歇
  10s 超时回落 VIXY 代理 **18.13** → NORMAL。0.85 代理系数在 backwardation 下系统性
  低估(vix_monitor.py 早已声明的局限);真值 26.23 与昨日跳变估计 26.05 吻合 ⇒
  **告警内容本身为真,病灶在投递**。
- **冷却被抖动击穿**(修前 scheduler_core `_should_send_vix_level_alert`):单级别状态,
  `state.level != level → 立即推`;NORMAL 落盘后下一个 WARNING 恒算"级别跳变"绕过
  24h 冷却。旧契约测试 `test_level_change_and_normal_rearm` 把此行为钉为预期 ——
  该契约在源抖动下即病灶,本批重写(理由在此,非偷改判据)。
- **非交易时段照跑**:`sleep_if_market_closed` 只在 WEEKEND 相位休眠
  (scheduler_triggers.py:190),AFTER_HOURS/OVERNIGHT 循环照跑照推。
- **因果归因**:推送逻辑/源序/守卫在 12-11 降噪批均未改;FRED 昨晚起恢复可达(网络
  时变)+ 16:00 ET 收盘后源序切 fred_first ⇒ 真值首次浮出,激活既有设计缺陷。
  与部署时间巧合,非降噪批代码引入。

## 2. 本批改动(推送侧,零口径/零取数变更)

| 项 | 文件 | 改动 |
|---|---|---|
| A | app/core/scheduler_core.py | 冷却状态改 **per-level 映射**(`{"levels":{LEVEL:{pushed_at_epoch,...}}}`):同级 24h 不重推,短暂反向级别不重置冷却;真正新级别(HIGH/CRITICAL 首现)仍立即推;v1 单级别旧格式兼容读;损坏 fail-open 不变;NORMAL 不再落盘 |
| D | app/risk/vix_monitor.py | `check_vix_level` 结果附加 `source`/`as_of`(纯加法,level/message 语义不变) |
| D | app/core/scheduler_core.py | 告警文本追加「口径: {source} @ {as_of}」行,读值人可辨真值/代理与 T-2 滞后 |

不变项:取数频率/源序/0.85/阈值/守卫相位/跳变告警语义/`vix_data.json` 既有字段。
已知取舍:WARNING 推过后 24h 内即使真实回落再冲高也不重推(防抖代价);升级到
HIGH/CRITICAL 不受此限。

## 3. 验证

- 契约测试重写 `tests/test_vix_alert_persistent_dedup.py` 7 例(防抖核心/新级别即时/
  per-level 互不挤占/NORMAL 不落盘/v1 兼容/损坏 fail-open/口径透传)。
- VIX 十文件 **123 passed**;冷却函数消费方仅 scheduler_core+测试(grep 全仓 .py/.js/.html)。
- **部署凭据(09:29 CST)**:重启前核 — 在途出场 0、持仓 AAPL(PDD 已正常平仓)、WIP 与 12-11 用户已裁同批四文件。MainPID **646275**,冒烟 **8/8 exit0**。
- **首道自然窗(09:30:02)**:重启首轮 WARNING(26.23)检出但**推送 0** —— 09:19 的 WARNING 冷却经 v1 兼容读生效,状态文件未被无谓重写。
- **抖动自然窗复核(决定性,10:06)**:病灶序列原样复现 — 09:30:02 WARNING(26.23) → 10:00:56 NORMAL(18.13,FRED 超时回落代理) → 10:06:04 WARNING(26.23)。修前此序列必推一条;**实测推送 0**,状态文件未动。防抖对真实抖动生效。
- **未验证**:跨日 24h 到期重推;D 口径行随下次真实推送的展示。

## 4. 部署与回滚

- 部署:重启前核(在途出场+git status)后 `systemctl restart ftseek-us`+冒烟。
- 回滚:还原 scheduler_core 两函数+推送文本、vix_monitor 口径两行、测试文件;
  v2 状态文件对 v1 代码不可读 ⇒ 回滚后首推 fail-open 一次(可接受,删状态文件即可)。

## 5. 后续(未授权,不自动续做)

- **B 可选**:级别翻转需连续 2 轮(10min)确认才推(与 A 叠加)。
- **C 另批**:VIX 监控循环在 AFTER_HOURS/OVERNIGHT 的跑/推策略(守卫行为变更,影响面大)。
- **口径议题留观**(RFC-190 既有):backwardation 下代理低估、FRED T-2 滞后、盘前
  last_price vs prev_close 差异 —— 均不属本批。

## 6. 收盘后独立复核追加（2026-12-12）

- 09:29 重启 MainPID646275 与10:06 WARNING→NORMAL→WARNING 推送0的自然证据仍成立；FRED 后续仍有间歇10s超时，防抖有效不等于外部源恢复，跨日24h重推和D口径行仍待自然窗。
- **W6 契约冲突**：`vix_monitor.py:259-260` 连续失败单行 warning 不带 exc_info，是降噪设计的一部分，但与 W6「告警必须带栈」现行判定直接冲突，当前守卫实红。须统一「首次带栈、重复单行是否允许」的契约并修代码/测试，不得仅靠基线豁免或宣称全绿。
- 详见 `DEB-20261211-update-optimization-closure-review.md §8.3`；本复核只登记，未改代码/重启。

## 7. 离场授权完成批：W6 契约统一（2026-12-12）

- 连续失败不再以无栈 WARNING 绕过 W6：首次仍 WARNING+exc_info；重复改 **INFO+streak** 并注明首警已带栈。测试明确1 WARNING+1 INFO，保留失败可见性且不重复全栈。
- 相关定向 **94 passed**；risk/VIX/registry/event **597 passed**；完整守卫 **113P/2F（仅原既存pipeline/early_dead）**。最终 MainPID663694、冒烟8/8。详见 `DEB-20261211-update-optimization-closure-review.md §9`；未commit/push。