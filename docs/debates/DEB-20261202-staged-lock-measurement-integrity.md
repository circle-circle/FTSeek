# DEB-20261202 · RFC-188 分段保护仪器完整性修复

## 状态

- [x] 已实施（测量/采集/注册层）
- [ ] 自然前向样本验收
- [ ] 经济判据裁决

## 1. 立案原因

用户要求按“先修测量、再做受控动态优化”的建议落地。只读复查发现 RFC-188 虽在采集，但注册缺失、结算产物停留在 11-06，且旧结算器存在会让错误经济结论进入裁决的结构性缺陷。

## 2. 实证问题

对 `data/shadow/exit_staging_shadow.jsonl` 只读复跑旧
`scripts/exit_staging_shadow_settle.py`：

- 352,500 行被折叠成 897 个所谓仓位，768 个被标“持仓中”；
- 混全退出原因、未覆盖路径与模糊价格配对后，输出 `READY_TO_ADJUDICATE`；
- `top1_share=-0.219`，证明旧的 `max(abs(delta))/sum(delta)` 不是有效集中度；
- 文件实测 125MB；2026-11-12 有 347,244 行，其中 346,684 行为空 symbol/无效行；
- 旧行均无 `trade_id`，多夜仓会按 ET 日拆成多笔；
- 影子线未触发时被直接赋值为真实出场，Δ=0；但新规则本可能在真实 BE 后继续持仓，属于 censoring，不是零效应。

旧产物与原始 JSONL 均保留，不删除、不改写历史。

## 3. 修复设计

### 3.1 新采集契约

`app/playbook/exit_staging_shadow.py` 新增：

- `trade_id`：正整数标识符，bool 明确非法；
- `decision_id`：可选身份辅助；
- `mae_pct`：百分比（1.0=1%），截至快照的累计最大不利 excursion，LONG/SHORT 同向归一。

### 3.2 结算器 v2

`scripts/exit_staging_shadow_settle.py`：

1. 流式读取；无身份、空 symbol、坏行只进 intake 隔离计数。
2. 只按 trade_id 连接 DB，并核 symbol/entry/source；同仓跨日不重复计数。
3. 真实出场前未破线且实际价未越最终线 ⇒ `censored`，禁止伪记零差。
4. 主判据严格限定真实 `SL_BREAKEVEN` 且 DB `mfe_pct∈[0.3,0.8)`。
5. `pnl_net` 优先，旧行才用 `realized_pnl-fees_est`；反事实净额在同股数下同费平移。
6. top1 按标的净美元贡献/总净差计算；MAE 缺值、净额缺失、censoring、身份冲突均阻止 READY。
7. 经济阈值保持 RFC-188 §5 原值，未调任何交易参数。

## 4. 注册与运行

- 注册表新增 `staged_lock`，计数轴=`primary.paired_n`，而非 JSONL 行数。
- 首次尝试每日 cron 时通用授权不足而被拒绝；随后用户在明确询问中选择「授权每日自动结算」，现已新增 `39 6 * * 2-6`，只读 DB+影子 JSON、不交易、不推送。注册表随之 `eval_on_demand=False / stale_expected=False`。
- 复跑：

```bash
PYTHONPATH=. ./venv/bin/python scripts/exit_staging_shadow_settle.py \
  --out /tmp/exit_staging_after_20261202.json
```

实测旧数据：`INSTRUMENT_RESET`，identified positions=0；346,684 无效行与 5,816 无身份旧行均不进入裁决。

## 5. 验证

```bash
PYTHONPATH=. ./venv/bin/python -m pytest \
  tests/test_exit_staging_shadow.py tests/test_exit_staging_shadow_settle.py -q
```

覆盖：身份、多夜仓、censoring、净额回退、主桶、MAE 缺失、top1 集中度、LONG/SHORT 单位和注册轴。合并 C2/路由回归结果见 handoff。

## 6. 未验证与边界

- 新 trade_id/MAE 字段需重启后才有自然生产行；未重启前不能声称已生效。
- 当前没有有效 v2 前向样本，无任何经济改善结论。
- censored 仓若要结算，必须另补真实平仓后的前向路径与完整规则状态机；不得用简单“持有到收盘”冒充现役其余规则。
- 本批不改入场、SL/TP/BE/trailing/W_WEEK、仓位或 LIVE 开关。
