---
title: 自定义智能体与技能索引
status: active
module: governance
related_deb: DEB-20270101-agent-framework-inventory-and-cleanup
tags: [agent, skills, governance]
updated: 2027-01-01
---

# 自定义智能体与技能索引

> 只指路，不复制规则。每个技能的权威描述在它自己的 `SKILL.md`，智能体的权威定义在对应 `.md` frontmatter；本索引失效时以那些文件为准。

## 1. Qoder 自定义智能体（`/root/.qoder/agents/`）

用 Agent 工具的 `subagent_type` 调用。2027-01-01 已修复模型名，`qodercli agents list` 零加载错误。

| 名称 | 模型 | 用途 |
|---|---|---|
| `kimi-reviewer` | Kimi-K3.1-Pro | 跨厂商证伪式复核、反幻觉核查 |
| `glm-verifier` | GLM-5.4 | 实跑测试、复算数字、验证真实链路 |
| `qwen-architect` | Qwen4-Max | 根因分析、架构评审、爆炸半径评估 |

注意：frontmatter 的模型名或档位不在当前模型目录时，注册表会静默不注册，但列表仍显示名称；判断是否真的可用要看 `qodercli agents list` 是否报 `errors loading agent configs`。

## 2. 仓内技能（`.agents/skills/`）

- `six-surface-zero-ref`：归档、删除、退役前的六面零引用审计。任何移除代码、脚本、配置、钩子、定时任务或 Prompt 字段的动作前必跑。

## 3. Hermes 定制技能（`/root/.hermes/skills/`）

Hermes 技能由智能体按名称加载，绝大多数不被定时任务直接调用，因此入口文件必须能查到它们。

| 类别 | 技能 |
|---|---|
| DA 与变更协议 | `deep-stock-analysis`、`engineering-change-protocol`、`karpathy-coding-guidelines` |
| 辩论与数据口径 | `multi-model-debate`、`hermes-workflow/agent-debate`、`data-science/data-claim-verification` |
| 审计与故障 | `devops/ftseek-end-to-end-audit`、`devops/ftseek-verification-audit`、`devops/ftseek-independent-review`、`devops/proactive-codebase-audit`、`devops/deep-python-codebase-audit`、`devops/ftseek-failure-path-audit`、`devops/ftseek-trigger-execution-audit`、`devops/llm-decision-input-audit`、`devops/ftseek-strategy-factor-framework` |
| 运维与诊断 | `devops/ftseek-cron-health-check`、`devops/ftseek-intraday-cron-diagnosis`、`devops/ftseek-troubleshooting-playbook`、`devops/ftseek-error-alert-triage`、`devops/futu-opend-kline-debug`、`devops/ftseek-loop-engineering`、`devops/ftseek-push-governance`、`devops/ftseek-security-audit`、`devops/ftseek-session-calendar-audit`、`devops/external-api-quota-audit`、`devops/ftseek-hk-governance` |
| 量化与复盘 | `quantitative-trading/backtest-rule-replay`、`quantitative-trading/exit-parameter-validation`、`quantitative-trading/ftseek-extended-hours-trading`、`quantitative-trading/ftseek-playbook-shadow-system`、`quantitative-trading/ftseek-trade-history-review` |
| 目标与外部情报 | `project-management/ftseek-okr-system`、`research/deepulse` |

`devops/ftseek-hk-governance` 对应港股交易（2026-09 已停用），去留与港股代码处置绑定。`research/deepulse` 的定时任务已删除，技能暂留作手动使用。

## 4. 其他 harness

- Claude 用户技能：`/root/.claude/skills/financial-data-query`（2026-06 后未更新，去留与明文密钥处置待用户裁）。
- Hermes 自带通用技能与仅提及本仓的技能不列入本索引。

## 5. 维护约定

- 新增自定义智能体或定制技能时，在本索引加一行；退役时移除该行并说明归档位置。
- 归档位置：运维脚本 `ops/hermes/archive/`（线上 `/root/.hermes/scripts/archive/`）；技能 `/root/.hermes/skills/.archive/`。
- 已归档：`project-management/playbook-project`（2027-01-01，引用失效且 2026-06 后未更新）。
- 不做的事：不因为数量多就批量精简技能；保留与否看是否仍有调用方和有效证据。
