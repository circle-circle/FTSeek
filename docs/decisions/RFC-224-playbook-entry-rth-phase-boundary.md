# RFC-224 · Playbook 独立入场循环 RTH 相位边界

> **状态**：设计方向已于 2026-12-04 获用户批准（现役队列 B「两项按推荐」）；**本 RFC 只定义补丁与测试契约，当前不直接改生产**。
> **目的**：恢复旧宿主的 RTH 执行语义，防止 RTH 遗留指令在 AFTER_HOURS 以不同微观结构成交并污染 SIM/TCA/RFC-188 基线。
> **出处**：`DEB-20261202-entry-execution-host-and-cutoff.md` §8D。

## 1. 现状与边界

- 独立 `run_playbook_auto_execute` 循环只以 WEEKEND 休眠和 open-floor 下界限制入场；AFTER_HOURS 可继续复评 `triggered=1 ∧ executed=0` 的非 MOM 指令。
- C4 14:00 cutoff 只拦新触发；`after_entry_cutoff` 仅 MOM 使用；RFC-185 报价新鲜度在盘后仍可能放行。
- 旧宿主只在 TRADING 分支复评；LIVE 已有 `market_phase != TRADING ⇒ LIVE_MARKET_PHASE_REJECTED` 硬闸。
- 12-03 自然盘后 80 轮零订单只证明当期未发生，不消除结构性可达性。

## 2. 已批准的目标补丁

在共享 `app/playbook/pipeline_parts/auto_execute_flow.py::run_playbook_auto_execute` 的入场执行入口、bridge/preflight/券商查询之前：

1. 读取 `get_market_phase()`；仅 `MarketPhase.TRADING` 允许继续。
2. AFTER_HOURS / OVERNIGHT / PRE_MARKET / WEEKEND：直接返回结构化 skipped 结果，写 `entry_phase_not_trading` 遥测；不逐票取价、不触发订单。
3. 相位读取异常：**fail-close**，拒绝本轮新入场并 warning(exc_info=True)，不得退回可执行。
4. open-floor、C4、entry-confirm、预算和全部既有闸保持原顺序/阈值；本门是最外层时段上界，不替代它们。
5. `force=True` 不得成为生产盘后绕过后门；测试通过 monkeypatch 相位构造各分支。
6. 只影响 Playbook 独立/旧宿主共用的这个函数；**不得全局 gate `scan_loop`、退出监控、EXT executor 或 LIVE 既有硬闸**。

## 3. 开关与实施纪律

- 未来实施增加独立配置 `playbook.entry_rth_phase_gate_enabled`，先默认 false 做契约/影子差分；激活须另一次用户批准。
- 激活前至少比较一个 AFTER_HOURS 自然窗：ON/OFF 只应有「遗留指令是否继续进入执行链」这一差异，无其他输入/退出变化。
- `.py` 改动后必须 `systemctl restart ftseek-us` + 启动冒烟；重启前核在途出场和 app/scripts WIP。

## 4. 必过测试

1. AFTER_HOURS 有 RTH 遗留可复评指令：零 bridge/preflight/broker 调用、零订单，遥测 reason 正确。
2. TRADING 同一夹具：既有执行结果逐字不变。
3. PRE_MARKET/OVERNIGHT/WEEKEND 与相位异常：均 fail-close，不进入执行链。
4. `force=True` 不绕过 RTH；open-floor/C4/entry-confirm 既有契约不回归。
5. EXT 与 LIVE 测试面零变化；scan_loop housekeeping 和退出链不被 gate。
6. 变异测试：移除相位判断后，AFTER_HOURS 契约必须转红。

## 5. 当前状态与回滚

当前仅 RFC，无代码/配置/cron 变更，未重启。未来回滚=`entry_rth_phase_gate_enabled=false` + 重启冒烟；历史遥测保留。
