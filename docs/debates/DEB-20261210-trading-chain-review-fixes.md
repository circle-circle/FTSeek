---
title: 2026-12-10 全链复核发现项修复
status: deployed_natural_windows_pending
module: cross
related_code: app/playbook/pipeline.py
updated: 2026-12-10
---

# DEB-20261210 · 全链复核发现项修复

## 1. 授权与范围

- 用户在前一轮只读复核报告后明确指示：「按照建议执行修复优化和调整」。
- 本批只修已定位的正确性、安全性、数据新鲜度与可观测性问题；不调整策略阈值、不开启 E3/E5、不实施 RFC-226、不改变 REAL 权限、不猜补 qwen4-max 价格。
- 现有 SIM `max_peak_drawdown=0.10` 是此前用户单独裁决，本批不再改动。

## 2. 预登记安全不变量

1. 可选 overnight partial intent 只有在接近收盘、明确零成交、达到最小年龄且现有 ledger 归档守卫通过时才可释放；任何成交、未知成交量或活动在途腿均 fail-closed。
2. 外部平仓的剩余腿数量优先采用券商实际成交数量；已有 partial event 而实际数量不可得时不得用陈旧内存数量猜算。
3. 外部平仓 metadata 读取、合并与更新须在同一写事务中；partial 落账与外部平仓交错不得覆盖事件或重复数量。
4. partial 已成交但宿主交易已被外部平仓时，只允许在身份及剩余数量精确匹配的条件下合并恢复；不得伪造费用或净额。
5. quota 错误不中止其他标的扫描，但每票最小节流仍然存在；瞬时频控与七日额度分类不得混同。
6. 持仓日 K 刷新必须回读证明 last_bar 或 fetched_at 前进；旧缓存返回不等于 fetched。
7. 共享入场快照的报价龄须包含取数后 elapsed；缺原始交易所龄时维持既有 fail-open 语义，不虚构。
8. regime 快照走既有 3 秒有界入口；超时/失败不得改变 DA 供给门跳过决策。
9. 诊断预算证据只采用当前 ET 日，SIM 预算只读 `trade_env=1`；风险简报动态显示实际 SIM 峰值回撤阈值。
10. 报告排除次日开盘前已经退出的伪隔夜样本；date-only 退出时间不猜具体时刻。

## 3. 实现与验证

### 3.1 实现面

- **退出安全**：新增可选 partial 的盘前零成交释放器，复用现有 archive/delete 守卫；`_resume_playbook_exits` 仅在释放成功后移除 blocked。`pipeline.py` 保持 3842 行，未净增长。
- **外部平仓/部分减仓账务**：实际成交数量优先；metadata 合并使用 `BEGIN IMMEDIATE`/SAVEPOINT 与数量 CAS；新增 closed-trade late-partial 严格恢复；归因仅合并 `attribution` 键，保留 canary events；blocked/write-failed 不冒充 duplicate/success。
- **日 K**：quota 与其他票统一 1.2 秒 pacing；required cohort 缺文件可 bootstrap；非 quota 错误有界聚合；provider quota 不重复 WARNING；holdings 回读验证并单列 stale fallback；POSITION+MANUAL 纳入 provider cache 刷新；D5 增加活池 timestamp 门并去除 cohort 抖动签名。
- **入场/regime**：共享快照增加 monotonic 取数点，有效报价龄包含 elapsed；每轮重新 arm；regime 使用既有 3 秒有界入口。
- **诊断/报表**：预算日志按 CST→ET 日过滤，SIM 资本查询限定 `trade_env=1`；风险简报动态阈值及绝对回撤触线；canary 排除次日开盘前退出，naive/date-only 不猜时刻。

### 3.2 主会话实际复跑

| 测试面 | 真实结果 |
|---|---|
| 日 K（refresh/quota/gate/watchdog/holdings/pangan/provider） | **150 passed** |
| 退出、partial 释放、外部平仓、late-partial、费用与恢复 | **108 passed** |
| 入场报价龄、regime、风险简报、诊断、生成供给门 | **250 passed** |
| 相邻运维、canary report、ACB/SIM 预算 | **176 passed** |
| W456 日志卫生棘轮 | **16 passed** |
| 其余棘轮（except/UTC-4/naive-now/W2/control-loop） | 通过；`pipeline_size` 仍为既存 **3842>3700**，本批净增 0、未改基线 |

- 全部修改生产 `.py` `py_compile` 通过；`check_undefined_names.py` 通过；focused `git diff --check` 通过。
- 三份 intraday 诊断载体 sha256 一致：`a3ea0070f8e4eb22c0c888c50cccea6d7529c6025044294aa6359d952334c782`。
- 自然只读 canary 复跑：AMZN/GOOG 合法样本合计 +10.9618 不变，MSFT excluded，PDD pending；风险简报 `--dry` 实际显示 10% 停新线。
- 未跑全仓 pytest；未做真实券商/外部平仓故障演练；未发外部行情请求。

## 4. 部署与回滚

- 独立终审初判可部署；两项残留随后收口：blocked 外部平仓用既有 `exit_reason=external_close_reconcile_blocked` 留机器可读冲突；无 order_id 重放按 entry identity 去重。最终退出/账务＋W456 **125 passed**；跨链集成 **123 passed**。
- 11:40 CST 部署前：GOOG2001=7、AAPL2003=7、PDD2014=29；两个 exit DB 均零未结算 intent、零活动腿；无其他未审 app WIP 被夹带。
- 11:40:39 CST `systemctl restart ftseek-us` → MainPID **336158**、NRestarts=0；`startup_smoke_check.py --wait 90` **8/8 PASS**；启动后 journal err=0，max trade_id 仍 2014，三仓数量不变、在途出场 0。
- 10:29 CST 的非本批中间态重启不作为本批验收凭据；最终部署以 11:40 这次为准。
- **未验证**：下一次日 K 自然 tick 的 quota 成功/节流与 bootstrap；今晚 regime 供给门自然写入；真实 partial HELD、外部平仓交错和共享报价超龄的自然事件；任何经济改善。上述均以隔离反例验证，不制造真实事故。
- 回滚按文件/批次还原；任何 app 代码回滚或上线均须 `systemctl restart ftseek-us` 并跑启动冒烟。无 REAL 授权。

## 5. 提交记录

- 用户完成 qwen4-max 价目更新后明确要求执行 commit。
- 主提交 **`6bb6aafe9`**：`[RFC-225] [DEB-20261210] 全链安全与数据新鲜度修复，补全qwen4-max成本价目`；43 文件，含本轮代码、测试与治理记录；未 push。
- Obsidian 自动生成笔记与三个历史研究探针未混入提交。
