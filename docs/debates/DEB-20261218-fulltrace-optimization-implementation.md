# DEB-20261218 · 全链路审查建议实施批（控制、恢复、度量与运行保障）

- **状态**：已实现并完成隔离回归；**未提交、未重启、未做 REAL 券商端到端验收**。
- **实施授权**：用户「按照建议执行优化调整落地」。
- **来源**：`docs/debates/DEB-gpt6.3-fulltraceadvice.md` 的逐项独立复核与实施。
- **边界**：未改策略/模型/Prompt、预注册判据、仓位参数、四重实盘限制、cron 或交易数据库；未调用真实券商。

## 1. 实施结果

| 故障域 | 已落地修复 | 核心不变量 |
|---|---|---|
| 用户撤销 | `SKIPPED_BY_USER` + 条件 UPDATE + 存量迁移 + 重生成防复活 + 自动执行过滤 | 用户先撤销则自动不可认领；自动先认领则用户不得收到虚假成功 |
| Kill Switch | RUNNING/HALTED/UNKNOWN 三态；空文件/读取异常/超时删除失败 fail-closed；DualBroker/EXT 最终提交门 | 只有明确不存在才 RUNNING；退出、对账、恢复不被阻断 |
| REAL 手动订单 | 统一 ACTIVE/TERMINAL/UNKNOWN；撤单等待终态；保护数量与父单持久化；安全替换及重启恢复 | 撤单 ACK≠完成；父单终态且覆盖完整才出队；旧腿未终结禁止重建 |
| 退出 ACK | 全腿严格恢复证明 + 独立短事务标注，commit 后 ACK；普通外部平仓与历史减仓分流 | 不放宽 immutable 身份；不提交共享连接；缺证据不 ACK、不重复经济账 |
| EXT 恢复 | 明确拒单零成交免无效查询；无腿 ETH 跨时段失效；owner 已平禁止新腿；安全归档 | 恢复事实≠恢复交易决定；旧限价不得跨时段重发 |
| EXT 补录 | 预提交决策快照；券商时间；未归因旧单；持久成交账重建日配额 | 快照只恢复身份，券商决定成交事实；无快照不再伪造 strict/B；重放不重复计数 |
| 行情与风险 | 日K所有降级出口重新验证缓存；VIX 双层有限值校验 | 被拒绝缓存不得复活；NaN/Inf/非正值不得放行或解封 |
| 收益度量 | 零净收益进入期望分母；胜负样本与期望样本分离；净额统一合同扩展到逐笔/周/月报 | 未知净额不补0、不用毛额顶替；真实0保持可核 |
| 周报 | 本周最后交易日实际收盘点 + 休市/重启补偿 + 周五持久去重 | 半日市不漏发，休市/下周一可补发，不重复投递 |
| 告警 | 扫描水位 + 逐15分钟槽补扫；推送失败不推进水位 | 恢复业务覆盖，不只恢复任务运行；失败槽不得越过 |
| 备份 | 临时批次、expected/actual manifest、完整性校验、原子替换 | 部分失败不得冒充完整批次，上一份完整备份保留 |
| 复盘判词 | 可核净样本<30禁止生成校准失效行动；逐笔未知净额不可测 | 零有效样本不生成策略学习结论 |

## 2. 验证凭据

### 功能束与干净 HEAD 对照

- 当前工作树完整功能束：**1428 passed / 14 failed / 1 skipped**，日志 `/tmp/fulltrace_optimization_tests.log`。
- 干净 HEAD `785632ea3` 对照：**1340 passed / 17 failed / 2 skipped**，日志 `/tmp/fulltrace_head_baseline_tests.log`。
- 当前14个失败全部在 HEAD 已存在：Playbook 服务8个 MagicMock/OKR 用例、EXT 执行3个、EXT 研究2个、月报生产前提1个。HEAD另有4个复盘测试失败已不存在于当前树。**新增失败集合为空**。
- 根目录/锚点契约：**79 passed**。
- Dashboard 全套：**218 passed**。
- 退出生命周期 + ETH 影子：**147 passed**。
- 外部 ACK/全腿恢复：**37 passed**。
- 告警补偿：**53 passed**。
- 备份：**12 passed**。
- 日K：**72 passed**。
- Kill Switch/最终提交门：**70 passed**。
- 用户撤销生命周期：**32 passed**。
- 周/月报新增用例通过；月报文件仍有 HEAD 已有的6笔 gross-only 生产前提失败，未改生产数据或放宽该断言。

### 静态与棘轮

- 修改的53个 Python 文件全部 `py_compile` 通过；`check_undefined_names.py` 无输出；`git diff --check -- app scripts tests` 通过。
- `pipeline.py` 从整改中3749行降至 **3676行**，保留 re-export；W456/W2/根目录契约通过。
- 本次新增的固定 UTC−5 与 W6 告警缺栈已清零。
- 仍存在的登记存量：EXT 旧测试固定 UTC−5（1项）、`except:pass 930→932`、配置3死键；未抬基线、未修改无关 WIP。

## 3. 未验证 / 激活边界

1. **未重启主服务**：当前工作树含其他 Agent 的未提交 WIP，按 AGENT.md 不顺带激活，故 app 侧改动尚未生产生效。
2. scripts-only 项（EXT、备份、告警、评分/复盘脚本）可随对应自然任务生效；需核对实际自然 tick，不把代码落盘等同自然验证。
3. REAL 手动订单仅完成假券商/临时 SQLite 验证；**未调用真实券商，未做 REAL 激活或端到端验收**。
4. 未跑全仓 pytest、未做生产全量日志审计、未做异机恢复演练、未验证新自然竞态。
5. 复盘其他旧消费者仍可能含历史 `COALESCE` 口径；本批已修报告指出的逐笔、周/月报和零有效样本路径，不宣称所有报告已完成统一快照。

## 4. 部署与回滚

- 部署前单独核对在仓/在途出场及 `git status --porcelain -- app/ scripts/`，只激活本批和已经确认的 WIP；随后使用 `systemctl restart ftseek-us` 并运行 `PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`。
- REAL 激活必须另做真实历史订单、部分成交、撤单、重启恢复和保护覆盖验收；不因为本批隔离测试通过而放行 REAL。
- 回滚仅反向本批对应 hunks；禁止整文件 checkout `pipeline.py`、`executor.py`、`extended_hours_entry_executor.py`、`daily_review.py` 或 `overnight_gap_budget.py`，以免删除他人 WIP。
- 已生成的 metadata/决策快照/备份 manifest 属审计事实，回滚代码不删除、不改写历史账。

## 5. 重启激活记录（2026-12-18 16:05 CST）

- 重启前仅 FCX SHORT 34 股在仓，未结出场意图0；其他 Agent 的文件改动均早于前次启动且已为当前运行版本，没有新增第三方 WIP 被顺带激活。
- 执行 `systemctl restart ftseek-us` 与 `PYTHONPATH=. ./venv/bin/python scripts/startup_smoke_check.py --wait 90`，**8/8通过、exit=0**。
- 新 MainPID **1423928**，active/running、NRestarts=0；启动后 `journalctl -p err` 无条目。FCX 持仓不变，非 BOOKED=0。Dashboard socket active/listening（127.0.0.1:8901）。
- 只读运行探针：Kill Switch=`RUNNING`；VIX NaN→`(True,'vix_data_invalid')`；12-24半日市、12-25休市和12-28补偿均得到正确周报窗口并共用去重周。
- 本记录仅代表代码激活和启动健康，不代表 scripts-only 自然 tick、REAL 券商验收、经济收益、全仓测试或异机恢复已证。实现及本记录已提交 **f23530e21** 并推送 `origin/main`；未调用真实券商。
