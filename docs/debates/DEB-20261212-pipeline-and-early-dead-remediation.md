# DEB-20261212 · pipeline 行数与 early_dead 生产污染整改

- 状态：**已实施、已验证、已部署**。
- 用户授权：先说明两问题可否优化，随后「按建议执行」。
- 范围：两项独立修复；不改交易门、阈值、仓位、REAL授权、数据源或任何判据。

## 1. early_dead：可逆隔离生产测试污染

### 1.1 隔离前事实

- `data/early_dead_signal_shadow.jsonl` 共 **2578** 行。
- 与 `tests/test_production_data_write_isolation.py` 同一判据：`symbol in _TEST_SYMBOLS or not symbol.startswith('US.')`，命中 **1758** 行，均为 `symbol=""`；缺 `trade_id/final_pnl_net/final_exit_reason` 等结算字段。
- 有效形态 **820** 行：settled=818、pending=2；checkpoint15=470、checkpoint30=350。
- 原文件 SHA-256：`09033cb182caaf14dc030bc789360b744500f0ec113d4ebf913c1cdf95a04515`。

### 1.2 实施

新增 `scripts/quarantine_early_dead_empty_symbols.py`（默认 dry-run）：

- 分区前逐行 JSON 校验，坏 JSON 中止；
- quarantine 目录必须不存在，禁止覆盖；
- 先写 `original.jsonl`、`polluted_rows.jsonl`、`valid_rows.jsonl`；
- 写生产文件前再次校验源哈希，防止覆盖并发新增；
- 同目录临时文件 + fsync + 原子 replace，写后校验有效前缀及追加行合法性；
- 生成 `manifest.json` 记录原/新哈希、计数、路径和验证方式。

产物：`data/_quarantine/20261212_early_dead_empty_symbol/`。

- 原件：2578 行，哈希与原文件一致。
- 污染行：1758 行，SHA-256=`e90eb65991d3af2345ea5987e38b6d092c76985d692cea3efb875e9e0fef3b71`。
- 生产/有效行：820 行，SHA-256=`ecb5914a88c3814c3f94ad501d40e8be07331c07774ee20782c79e0355b62574`；与隔离前有效子集逐字节一致。
- `manifest.created_at_utc=2026-12-12T07:50:38.005482+00:00`。

**未修改守卫、基线或测试判据。**

### 1.3 验证与回滚

- 隔离脚本契约：dry-run 零写入、原件保留、坏 JSON 中止、目标目录拒绝覆盖，**4 passed**。
- `test_early_dead_shadow_has_no_fixture_rows` 通过；有效行 settled=818/pending=2、空 symbol=0。
- 回滚：以 `original.jsonl` 为基线，先合并隔离后新增的有效行，再恢复；禁止直接覆盖后续新证据。

## 2. pipeline.py：小范围 facade 迁移

### 2.1 实施

新增 `app/playbook/pipeline_parts/exit_primitives.py`，迁移：

- `_track_bar_peak_trough`（117行）
- `_extract_invalidation_price`（24行）
- `_sl_fallback_exit_reason`（30行）

`app.playbook.pipeline` 继续 re-export 三个函数及 `_BAR_STALL_SINCE`，字典对象共享；`_load_horizon_config` 与 `_is_overnight_position` 保留懒加载，避免循环 import。`exit_monitor_flow` 的依赖注入面不变。两处异常日志按现行 W4/W6 规矩补 warning+exc_info，不新增静默吞异常。

结果：`pipeline.py` **3842→3676 行**，低于 3700 棘轮上限 24 行；未上调 BASELINE。

### 2.2 行为与对照验证

- 新增 `tests/test_exit_primitives_aliases.py`：别名身份、共享 stall dict、SL fallback 行为。
- SL fallback/Futu K线/MOM flow/exit-session/pipeline size：**96 passed**。
- 完整棘轮/根锚点/生产隔离/控制环/DB/raw freshness/early_dead/quarantine：**143 passed、零失败**。
- 扩大 Playbook+risk 回归：迁移后 **2117P/52F/12E**；干净 HEAD worktree 同命令 **2112P/54F/12E/3skip**。
- 对照差集仅 `test_blacklist_merge_guard.py::test_topup_role_semantics_themselves_unchanged` 出现在迁移后失败面，但该用例在两棵树单跑均通过，属顺序依赖的既有测试波动；未发现迁移引入的持久新失败。其余失败/错误仍是原测试腐化面，未借本批宣称全量绿。

### 2.3 部署与回滚

- 重启前：AAPL一仓、nonBOOKED=0。
- 部署后 MainPID **681833**（16:13:29 CST），启动段16:13:35、**8/8 exit0**；日志 `/tmp/ftseek_restart_smoke_20261212_pipeline_early_dead.log`。
- 重启后 AAPL不变、nonBOOKED=0，journal无 Traceback/CRITICAL/ERROR。
- 回滚：恢复 pipeline.py 中原函数并删除 exit_primitives.py；保持相同 re-export/共享状态，重启+冒烟。

## 3. 边界与交付状态

- 本批不自动 commit/push；生产数据与 quarantine 属运行时证据，DEB 是仓内变更凭据。
- 未处理其它全量测试腐化簇，也未修改任何既有失败判据。
- 当前两项机械红均已清零；后续新增逻辑仍应进 `pipeline_parts/`，不得再回流 facade。
