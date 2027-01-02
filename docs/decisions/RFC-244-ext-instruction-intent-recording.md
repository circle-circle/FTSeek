---
title: RFC-244 EXT 复用 playbook_instructions 记录意图（只记录）
status: implemented
approved_by: 用户
approved_at: 2027-01-02
related_deb: DEB-20270101-chain-architecture-review
updated: 2027-01-02
---

# RFC-244：EXT 复用现有指令表记录意图（只记录，不切下单）

## 授权与范围

用户确认「不重复造轮子、不新增一套流程」后的第一步：EXT 复用 `playbook_instructions` 记录意图。**不新增表、不新增编排层、不新增常驻任务**；EXT 的时段、准入、撤单、数量与下单路径不变；DA 行为不变。

## 内容

- 映射：`EXT-日期-symbol-session` → `decision_id`；方向、计划价、SL、数量入原列，TP 为 NULL，其余入 `raw_instruction_json`。
- 状态：`PENDING→SUBMITTED→FILLED_UNBOOKED→BOOKED`，券商状态另存；零成交记 SKIP；**只有真实成交且建仓成功后才 `executed=1`**，避免历史幻影（指令 5923）重演。
- 接入：EXT 执行器的下单前、接单、成交/撤单、建仓与恢复成功点；记录失败只 warning，不影响下单；同一 `decision_id` 重放幂等不重复插行。
- 消费方：DA 候选 SELECT 默认排除 EXT，按 id 直调也会被 `PlaybookService` 拒绝；PositionSync、预算、LLM 历史、reentry、Shadow/IC、组合配额、日周报与 DA 审计均不计 EXT 计划或成交，EXT 仍独立披露。

## 验证

- 记录故障前后业务结果一致、订单 kwargs 逐项一致；同 did 重放不增行，DA 不覆盖 EXT。
- 主会话复跑 EXT 执行器与配额身份套件 **59 passed**；实现方记录/恢复/订单相关 20 passed。
- 复跑发现的 4 个旧配额测试失败，根因是 **2026-12-18 已存在**的 `_rebuild_opened_today_from_ledger()` 覆盖测试注入值（测试桩未隔离），与本接入无关；已在测试侧显式打桩并新增反例：5 条 EXT BOOKED 指令 + 1 条真实成交，配额仍只计 1。
- 部署 MainPID 3033391，启动冒烟 8/8，四个未平仓一致。

## 不做

不切换 EXT 下单到 Playbook；不做历史指令的全量回填；不改 EXT 时段与策略门；不为 EXT 新增出场或预算规则。

## 下一步（另批）

真实自然窗核 EXT 意图与实际成交逐笔对齐；之后再评估是否让 EXT 复用统一的提交/恢复路径，仍须影子与裁决。

## 回滚

revert 对应提交后按 AGENT.md 重启并跑启动冒烟；已写入的 EXT 指令行带有明确身份，可由只读报表排除，不影响 DA。
