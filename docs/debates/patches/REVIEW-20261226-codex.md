# 复审 R1（codex，2026-12-26，qwen4-max via codex-cli 0.179.0）

> 由 Hermes 捕获 stdout 落盘。首轮同一路径错误前提（Hermes 简报写错路径），R2 已撤回。

## R1 首轮（含错误前提）

1. 复算：`data/da_crosssection_replay.jsonl` 不存在（FileNotFoundError），三合计无法复现；grep 证实 `:1630 tripwire_checker_enforce: false`。
2. 需修正前提：①"17 日回放"证据文件缺失 ⇒ 表格降级为不可核验；②"false⇒影子"不严谨——只证明不强制执行，也可能是全关，record-only 有产出需另证。RFC-192 引用忠实：VOID 三理由、重启门槛写死（覆盖率≥95%＋20 交易日影子＋实盘口径重标）一致，未夸大为永久封死。
3. 判定：A' 成立；B 需修正（先证 tripwire 确有记账产出）；C 需修正（须预注册"待裁决策项"口径防仪式化）。排序 **A'→B→C**（前提=证据链断裂）。
4. 最大遗漏：①回放证据链断裂本身；②B 的结算口径（交易日 deadline、费用计法）与 n≥30 的 MDE 未预注册；③覆盖率 86%→95% 无负责人、无验收 SQL。
5. 只保留 A'：唯一与既有裁决完全一致、零新风险。

## R2（路径修正后）

1. 已按正确路径实跑：17 行；net_pick/net_mech/net_all = -1044.52/-107.17/-1224.88。**撤回**错误路径导致的否定结论。
2. 绊线脚本与 crontab 均存在；**撤回**"未部署/未接线"。
3. enforce=false：只能判"已接线、未强制"，不能称拦截已生效。
4. 日志"待检 0 条"仅示当前无待检；DB 10 条 TRIPWIRE_INVALIDATED 属历史，不证明本次 cron 触发或拦截。
5. 修订结论：数值已核实；绊线有接线但未强制，当前无待检、历史有失效记录。

## R3（排序澄清，含正确前提）

"B > C > A'; keep B — code-adjudicated, record-only, reuses existing tripwire_checker (highest leverage, lowest risk, charter-aligned); A' ranked first only via the now-retracted path error."
