---
title: RFC-238 链路减法——调度去重、影子 legacy 分段、报告与日志减耗
status: implemented
approved_by: 用户
approved_at: 2027-01-01
related_deb: DEB-20270101-subtraction-and-duplication-audit
updated: 2027-01-01
---

# RFC-238：链路减法（调度去重 / 影子 legacy 分段 / 报告与日志减耗）

## 授权与范围

用户 2027-01-01 裁「按建议执行落地」，批准 `docs/debates/DEB-20270101-subtraction-and-duplication-audit.md` 的 B1/B2/B4/C1。

本批为**工程与观测面减法**：调度去重、影子文件读取分段、报告生成前查重、日志状态化、删除不可达代码、建表索引去重。**不改变任何交易门限、风控判断、报价新鲜度语义、下单/出场行为与推送正文**。

## 变更清单

1. 调度：实盘对账由系统 cron 单独执行，盘后复盘 runbook 只读产物；两条独立周报 cron 行注释保留，由周日综合复盘统一执行；`archetype_bars_ensure` 05:35→05:25（须在 05:47 replay 之前）；`--da-feed` 提前至 ET 07:30。
2. 存储：`exit_staging_shadow.jsonl` 的 352,500 行无 `trade_id` legacy 前缀切至 `data/shadow/archive/`，结算器按 legacy→hot 顺序分段读取，写侧不变；`event_stream` canonical 增加 400 天保留能力（**生产未执行 DELETE**）；新库不再创建与 UNIQUE 约束重复的 `idx_snap_decision`（既有库不自动 DROP）。
3. 报告与日志：周报先核回执与输入指纹再生成，迟到成交触发的订正版、冷却与上限语义不变；对账与取价降级日志状态化加 600s 汇总，异常计数保留；VIX 正常心跳降 DEBUG；删除周报失败分支 `return` 后的 101 行不可达块（不恢复任何周度增强功能）。

## 明确不做

裁停 KILLED/无注册采集（逐项另裁）；regime 双取数（`publish_cache=False` 的新鲜度语义需单独取证）；8 个零 import 模块归档；推送旁路收口；生产库的 DELETE/VACUUM/DROP INDEX；P5 内存帽沿用 12-12 批次。

## 验证

- 切分前后两段拼接 SHA256 与原文件一致；结算报告除 `generated_at` 外逐字节一致（`/tmp/exit_staging_pre_split.json`、`/tmp/exit_staging_post_split.json`）。
- 主会话合并复跑 10 个测试文件 97 passed；`tests/test_ops_scripts_sync.py` 3 passed。
- 重启 MainPID 2952622，启动冒烟 8/8，重启后 error/traceback 计数 0，AAPL14/ASML1/TSM6/NET2 四个未平仓一致，无在途出场。

## 回滚

- crontab：`/tmp/crontab.bak-20270101-subtraction-b1`（另 ERROR 兜底修正备份 `/tmp/crontab.bak-20270101-error-alert-merge`）。
- 影子文件：`/tmp/exit_staging_shadow.jsonl.bak-20270101-pre-split` 恢复单文件，结算器保留分段读取亦兼容。
- 代码：revert 本提交后按 AGENT.md 重启并跑启动冒烟。

## 自然窗待验证

合并 ERROR 告警与四条兜底不双扫；05:25 ensure→05:47 replay 的 no_bars 不增；周日综合复盘独立产出两份周报；周报输入未变时不重建、迟到成交仍能触发订正版。
