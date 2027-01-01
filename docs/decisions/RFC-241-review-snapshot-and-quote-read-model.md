---
title: RFC-241 复盘快照与共享报价读模型
status: implemented
approved_by: 用户
approved_at: 2027-01-01
related_deb: DEB-20270101-chain-architecture-review
related_rfc: RFC-239
updated: 2027-01-01
---

# RFC-241：复盘 ReviewSnapshot 与共享 QuoteSnapshot

## 授权与范围

用户 2027-01-01 要求基于多智能体评审做架构优化并「继续」实施。本批为**读模型工程**，不改任何交易门限、信号、确认判定、下单与出场行为。

## 内容

1. `app/review/review_snapshot.py`：同一 ET 复盘日、同一交易库/WAL/journal 指纹，只在一个 SQLite 读事务里采集一次，分别投影为日报行集与 Orchestrator 的 LLM 输入行集；指纹变化即换版，异常回退旧查询。语义不同的资金、指令数与 RichContext 查询不强行合并；「已存日报只补发不重建」策略不变。
2. `app/data/quote_snapshot.py`：统一报价读模型（价格 USD/股，received_ts/age_seconds 为秒，stale 严格大于调用方阈值，未知为 None，降级原因由调用方传入），不新增取数、不设新门。仅接入既有 cheap 双源报价影子；确认主路径、reprice、退出路径未接入（盘口回退与报价龄口径不同，无法证明纯重构）。
3. 配套修正（Kimi 复核发现）：`portfolio_heat` 读取失败时同时作废旧缓存与明细，失败返回 `UNKNOWN`；`loss_decomposition_report` 零名义额分桶除零保护，并新增 `net_unknown_gross_sum` / `net_unknown_notional` 披露。

## 验证

- 快照：旧路径与快照路径完整日报 JSON 逐键一致、推送正文逐字一致、周报黄金文本一致；同指纹只构建一次，迟到成交生成新版本。
- 报价：16 项适配器测试通过，entry_confirm/quote_path 选择器 193 项通过；影子记录字段映射一致。
- 主会话复跑：快照+损耗+风险+周报 32 passed，daily_review/orchestrator/review_bundle 8 passed。
- 部署：MainPID 2965528，启动冒烟 8/8，四个未平仓一致，无在途出场。

## 不做

不切换确认取数路径（须走既有影子攒样后裁决）；不做 DA/EXT 提交权威统一、入场函数拆分、退出恢复并发；不改任何推送正文语义。

## 回滚

revert 对应提交后按 AGENT.md 重启并跑启动冒烟；两个新模块均为新增文件，消费方保留旧查询回退。
