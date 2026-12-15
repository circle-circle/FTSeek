---
title: Codex 工作环境能力适配审查
status: draft
created: 2026-12-13
updated: 2026-12-13
---

# DEB-20261213 · Codex 工作环境能力适配审查

> **状态：报告已形成，优化方案待用户裁决；未实施任何配置优化。**
> 授权范围：全面审查工作环境，先输出 DEB；保留个人偏好、业务规范、安全边界和权限要求。
> 本轮仅读取配置、公开官方资料及数据库结构/计数，运行无模型推理的 CLI 诊断，写本报告与最小交接记录。未改 app/config/env/cron/Skills/Agents/MCP/Hooks/权限；未调用券商、未修改交易数据库、未重启、未推送、未提交。

## 1. 结论与能力边界

**建议先修“配置是否生效、权限是否有约束、独立复核是否真的可用”，再精简文案。** 不能把本次审查概括成“新模型足够强，所以删除旧规则”。

1. **实际有三套环境，不能混用配置结论。** 当前审查由 Qoder 执行；磁盘 Codex 是 `0.177.3`，配置 DashScope 的 `qwen4-max`；Claude Code 又使用自定义模型路由。Qoder 保存的 `qmodel_latest` 是别名，不足以证明当前具体后端、实际推理强度或上下文。这里不以界面名称推断模型版本。
2. **Qwen4-Max 的 1M 声明不是虚构，`max` 不是非法参数。** 阿里云官方确认 1,000,000 上下文，Responses 的 `max` 映射为 `xhigh`。问题是本地 `models.json` 仍把上限写成 131072。与已安装版本相同的官方发布源码会取配置值和目录上限的最小值，故此配置按源码会被限制；真实会话最终值仍待验证。
3. **最强模型也不能替代操作权限和独立证据。** root 下 `never + danger-full-access` 没有工作区沙箱，也不靠 Codex 逐项审批拦住动作；交易锁、用户授权、统计口径、确定性评分、六面零引用及独立重跑必须保留。
4. **可精简的是适用范围与加载方式。** 低风险工作不必机械启动三模型、全量重跑同一套检查、整读历史 handoff/过期 OKR；但裁决、资金链路和口径变更不能降格为作者自审。
5. **没有证明 Skills 已发生误触发。** 磁盘缓存数量不等于加载数量；三个看似宽泛的 Codex 系统技能实际上已经禁止隐式调用。优化应依据负例测试和触发记录，而不是批量关闭。

**本轮实测能力**：可读取全局/项目配置；运行 `codex --help/features/mcp/debug prompt-input`；并行调用只读定位、根因审查与独立实证角色；核对官方发布源码。**未测能力**：真实模型推理质量、长上下文有效召回、压缩后约束保持、付费多模型端到端路由。没有同任务旧/新模型基准，不能宣称模型升级已经带来某个百分比收益。

## 2. 环境盘点

### 2.1 指令与入口

| 项目 | 实际状态 | 审查口径 |
|---|---|---|
| 全局/祖先指令 | 本轮检查的 `/`、`/root`、`/opt`、`/opt/ftseek`、`~/.codex` 未发现 AGENTS/override；`~/.qoder/AGENTS.md` 也不存在 | 不等于没有会话自定义指令或其他客户端记忆 |
| 项目入口 | `AGENTS.md` 30 行/2095B；`AGENT.md` 43 行/7716B；`CLAUDE.md` 5 行/376B | AGENT 权威，另外两份仅路由；Codex 本地 prompt-input 实测含项目 AGENTS |
| 必读材料 | handoff 现役队列、协作宪章、已届期 OKR、相关 DEB；术语/判据按需 | 业务约束不能因文档过期而丢掉；历史待办不自动继承 |
| handoff | 999 行/369651B；前 76 行已有 32615B | 需要分段读取，不宜静态全量注入 |
| 项目规则目录 | 未发现项目 `.qoder/rules`、`.qoder/agents` 或 `.codex` 配置目录 | 当前主要依靠入口、全局 Agent 和会话约束 |

### 2.2 模型、权限、上下文与记忆

| 环境 | 原配置/实测 | 不能据此推出什么 |
|---|---|---|
| Codex | 0.177.3；`model=qwen4-max`；provider=dashscope；Responses；effort=max；context=1000000；自定义目录；approval=never；sandbox=danger-full-access | 配置值不等于实际会话窗口；自定义供应商不等于 OpenAI 模型 |
| Codex 模型目录 | glm-5.2/qwen4-max/qwen3.8-max 三项；qwen4-max context/max=131072、effort low/medium/high、text-only、search=false；基础指令/模板为空 | 目录陈旧已证；所有字段对运行时影响尚未逐项测定 |
| Codex feature | memories=false；multi_agent 为 deprecated 且 true；multi_agent_v2=false；daemon_auto_start=false | feature 的默认 true 不等于本次已经使用；新版不能照抄旧字段 |
| Codex 记忆数据库 | `stage1_outputs=0`、`jobs=0`；threads 的历史 memory_mode 有 enabled | DB 行标记不证明记忆已经生成或注入；历史线程不是现行配置 |
| Qoder | 1.1.108；保存 `qmodel_latest` 与多项 1M preferences；信任项目；开启 security-scan；plan.enabled=false | preferences 是否仍被当前版本消费、真实后端及压缩阈值待验证 |
| Claude Code | 自定义 API 路由；主模型 `kimi-k3.1-pro[1m]`；默认子 Agent 为 `deepseek-v4.1-flash` | “Claude 审查”不自动等于另一厂商/另一模型；`[1m]` 不是各客户端通用窗口开关 |
| 可访问记忆 | Claude 项目 MEMORY.md 44 行；Qoder legacy memories/knowledges 目录存在 | 目录存在不等于自动读取；本轮没有合并、迁移或改写记忆 |

供应商地址、API Key、令牌、历史对话正文均不纳入报告。读取配置时凭据已脱敏。

### 2.3 Skills、MCP、Hooks、自动化与多 Agent

- **Codex 系统技能 7 个**：create-statusline、imagegen、match-settings-to-the-task、openai-docs、review-agent、skill-creator、skill-installer。`create-statusline / match-settings-to-the-task / review-agent` 的 `agents/openai.yaml` 已设置 `allow_implicit_invocation: false`。
- **当前 Qoder 可见技能 14 个**：mcp-config、loop、run、workflow-authoring、agent-creator、hook-config、skill-creator、security-scan、imagegen、四项 Sites、six-surface-zero-ref。技能描述可见不等于正文已激活；本轮未调用这些技能。
- **项目共享技能**：`.agents/skills/six-surface-zero-ref/SKILL.md`；针对退役/停用/删除，排除了普通检索，触发范围合理。
- **Claude 用户技能 1 个**：financial-data-query；覆盖真实金融数据查询，不能只因讨论交易代码或金融词汇就调用外部数据服务。
- **缓存**：Codex 插件缓存中发现 549 份 SKILL.md；是缓存盘点数，不是 549 个已启用、已加载技能，不计为当前上下文负担。
- **MCP**：项目 `.mcp.json` 定义 code-review-graph；可执行文件 `/root/.crg-venv/bin/code-review-graph` 缺失。Codex 配置已注释该服务，`codex mcp list` 无服务；Qoder 仍将项目服务列入批准名单。批准、定义、连接是三种不同状态。
- **Hooks**：实际 Git pre-commit/commit-msg；Qoder security 插件存在两份内容不同的 hook 描述；用户/项目 settings 中未发现自定义 hooks 不等于运行时没有插件 hooks。
- **自动化**：root crontab 盘点 142 条非注释调度；项目 Qoder scheduled_tasks 有 1 条，Claude 有 0 条。未逐项审计 142 条生产任务，也未全量核对 Hermes 作业和运行日志；不宣称已证明调度去重或生产自动化全健康。
- **自定义 Agent**：磁盘 glm-verifier、qwen-architect、kimi-reviewer；前两者在本会话可调度并已完成只读审查，kimi-reviewer 不在本会话可调用类型里。文件存在、列表显示和实际可调度不可混为一谈。

## 3. 按优先级排序的发现与建议

分级：**P0** 操作安全边界；**P1** 配置/证据链可靠性；**P2** 工作流和上下文效率；**P3** 文案/版本维护。优先级不代表已经发生事故。以下建议全部为提案，预期收益为方向性判断，未量化承诺。

### F01 · P0 · 权限与自然语言红线没有同等强度的执行约束

- **原配置**：`~/.codex/config.toml:4-6` 为 `approval_policy="never"`、`sandbox_mode="danger-full-access"`；信任 `/root` 及项目。Claude 项目本地设置 `:4-24` 允许通用 Python、sqlite3、systemctl start/restart、git add/commit/stash/rm。
- **问题**：root 身份下，错命令能超出项目并影响生产；自然语言的“仅此批授权”不是沙箱。Python/sqlite 的宽许可也不能表达只读数据库约束。现状可能是用户有意选择的自动化权限，不能静默改掉。
- **建议**：用户确认后分成“只读审查 / 工作区编码 / 明确批准的运维”三种启动模式；前两者采用可用的只读/工作区沙箱及适当审批，运维保留现有必要权限但限具体服务和任务。不要只把 `never` 改成另一字符串就宣称安全；核验沙箱外读写、敏感路径及网络的实际边界。
- **预期收益**：降低误操作爆炸半径，而非改善模型智力。
- **风险**：测试、共享目录读取、服务诊断可能被拦，增加审批；须保留当前模式作为显式选择，而非默认偷偷收权。
- **依据/状态**：配置已证；任何权限修改**待用户批准**。官方配置与 Qoder memory 文档均区分说明性指令和执行权限。[S1][S6]

### F02 · P1 · 自定义模型目录与供应商现行能力不匹配

- **原配置**：`config.toml:1-10` 选择 qwen4-max/max/1M；`models.json` 对同模型写 131072/131072、low/medium/high、text-only、search=false。
- **问题**：本地目录陈旧；已安装 0.177.3 对应发布提交 `58a34cdec07973026e933ce8ee6d436df11d22b9` 的 `codex-rs/models-manager/src/model_info.rs:20-28` 用 `min(configured_context, max_context_window)`。因此不能以 TOML 的 1M 宣称实际获得 1M，也不能以目录没列 max 判其非法。
- **建议**：先在脱敏、明确成本上限的短会话核验供应商实际模型、effort 与 CLI 有效窗口，再更新单个模型元数据。官方 1M 包含输入/输出预算，不能写成“可输入整整 1M”；官方默认支持 thinking，max 映射 xhigh。图像、搜索、工具支持逐项接入验证，不因官方支持就全部打开。
- **预期收益**：减少错误窗口限制/模型告警，避免以假能力安排长任务。
- **风险**：窗口放大增加费用与压缩延迟；原生搜索/API 工具兼容性可能不同；模型模板/基础指令为空的影响也须单列验证，不能盲填或复制其他模型隐藏指令。
- **依据/状态**：文件矛盾、官方能力、同版本源码已证；当前实际会话最终窗口与 max→xhigh 请求映射**待运行验证**。[S2][S3]

### F03 · P1 · Git Hooks 存在绕过提示、自动补暂存与假成功风险

- **原配置**：`.git/hooks/pre-commit:9-20` 阻止 .env 但提示 `--no-verify`；`:90-99` 生成交易 SSOT 文档并 `git add`，命令带 `|| true`；读取当前工作树而非暂存快照。`commit-msg:31-48` 要 ADR/RFC/hotfix 标记并提示绕过；两 hook 有 `/dev/tty` 交互。
- **问题**：秘密保护不应同时教绕过；自动生成/暂存可能带入别人的 WIP；生成失败仍显示成功。无人值守交互和治理文档允许的 DEB/提交格式范围也需协调。没有实际运行 hook，未断言已有污染提交或一定挂起。
- **建议**：保留秘密、治理锚点和 stale-index 保护；移除默认绕过建议。生成步骤只验证并列出必要文件，或基于明确冻结的暂存输入，禁止悄悄追加暂存；必须检查退出码。交互在非 TTY 下明确拒绝并说明人工批准路径；确认 DEB 标记是否应被承认，不放宽敏感变更要求。
- **预期收益**：提交范围可追溯、失败真实暴露，减少 agent 因 hook 障碍走旁路。
- **风险**：旧提交工作流会受影响；更严格 hook 可能阻塞提交，应先在隔离仓库测试秘密/生成失败/非 TTY/部分暂存/WIP 五类反例。
- **依据/状态**：静态实现已证；实际触发行为、维护范围和改法待批准。不能因新模型更强而删除确定性 hook。

### F04 · P1 · 独立复核角色有“文件在、调用入口不在”的缺口

- **原配置**：`~/.qoder/agents/kimi-reviewer.md:3-11` 声明 Kimi-K3.1-Pro/high，文件注释记有旧模型导致静默注册失败；本会话可调用类型未列 kimi-reviewer。Claude 默认子 Agent 又被路由至 deepseek-v4.1-flash。
- **问题**：不能据文件存在宣称三角色架构完整，也不能据“Claude/Codex”名字宣称不同源。本轮独立实证中“配置未出现 kimi”并非注册失败的充分证明，注册根因仍未知。
- **建议**：先做不含业务数据的注册/可调度诊断；若需实际推理则另定极小预算并记录供应商返回模型。为高风险任务指定非作者的独立角色和最小复现范围；不可用就明确挂起独立结论，不静默换同源自审。
- **预期收益**：避免形式上三模型、实际同源盖章或末道审查缺失。
- **风险**：多厂商发送仓库内容涉及数据边界，且有费用/延迟；先用合成样例，禁止自动升级订阅或扩大模型权限。
- **依据/状态**：文件与当前可调用表差异已证；实际注册根因、IDE 侧状态、响应模型**待验证**。

### F05 · P1 · 安全插件 hook 描述存在版本分歧，不能假定有效链路

- **原配置**：`~/.qoder/security/.qoder-plugin/qoder-hooks.json:3-23` 为同步 SessionStart/120s、普通 review；`~/.qoder/security-resources/security-scan/.qoder-plugin/qoder-hooks.json:3-34` 为异步/15s、L1 编辑审查并含 push 的 L3 hook。settings 已启用 security-scan。
- **问题**：两份可能是部署副本和资源副本，而非两套同时执行。现有证据不能证明重复扫描，也不能证明新 push 扫描已经有效；启动开销和实际扫描覆盖均未知。
- **建议**：从插件注册信息/运行日志确定有效路径、版本及事件触发；只在必要时通过官方更新机制对齐，不手改受管副本。保留 L1/L2/L3、安全扫描 skill 和交付边界；不得为省 token 关闭。
- **预期收益**：查清安全 coverage 与启动延迟来源。
- **风险**：误把部署副本当冗余删除会失去扫描；自动更新也可能改变策略。
- **依据/状态**：文件分歧已证；重复执行/有效层级/性能影响全部**待验证**。本輪未手动调用 qodersec。

### F06 · P2 · MCP 仍获批准，但服务实际上不存在

- **原配置**：项目 `.mcp.json` 使用缺失的 `/root/.crg-venv/bin/code-review-graph`；Qoder 全局 settings 批准 code-review-graph；Codex 已注释，CLI 无配置服务。
- **问题**：容易把“批准过”误认成“能提供图谱/影响半径”；失败重试浪费时间。没有证据表明本次曾自动重试。
- **建议**：默认使用已可用的 Grep/Glob/Explore；只有确有图谱消费者且收益超过成本才恢复服务。否则在用户批准及六面审计后取消陈旧声明/批准，保持无 MCP 也能完成普通代码任务。
- **预期收益**：减少假依赖与不必要环境维护。
- **风险**：若某工作流依赖图谱会退化，先查消费者；恢复服务涉及供应链与版本校验，不应随便重新 pip install。
- **依据/状态**：文件缺失、Codex mcp list 已独立实测；具体恢复/停用待裁。[S9]

### F07 · P2 · “一事一 DEB / 三角色”缺少风险准入范围

- **原配置**：宪章 `:11-12` 三角色及独立重跑；`:32-35` 一事一 DEB/交接/记忆。`DOCS-GUIDE.md:11-21` 又规定大多数小修不建独立文档。
- **问题**：不是简单相互矛盾：DEB 管议题裁决，DOCS-GUIDE 管设计文档；但没有写清普通小修是否构成议题，容易机械增档、三模型重做所有测试。
- **建议**：用户批准后明文分层：高风险（资金/生产行为/判据/评分基线/结算）完整作者→证伪辩论→非作者独立复核；中风险分析/尺子/shadow 改动仍保留独立关键复算，按需配置辩论；低风险无行为文案由作者自查加必要校验。已有 DEB 的后续复核仍写回原案，判据和阈值一律不能用“小修”豁免。
- **预期收益**：减少低价值多 Agent 和文档，不丢业务审查。
- **风险**：误分级可能绕过落档；这项本身是治理规则变更，需要用户裁决，不能只让模型自行降级。
- **依据/状态**：根因 Agent 独立核对后认定是范围未划界；分层是提案，不是已通过规则。新模型编码能力与九律的统计陷阱正交。

### F08 · P2 · 启动材料应渐进读取，而非持续复制历史状态

- **原配置**：AGENTS 路由 AGENT、handoff、宪章、已届期 OKR；handoff 全文约 361KiB，现役部分也约 32KiB；Qoder 官方静态 AGENTS 单文件/总量有预算限制，普通 Markdown 链接不是自动 import。
- **问题**：整读历史会消耗上下文并复活旧 pending；把所有指针改成 `@` 全量导入反而更坏。32KiB 的 handoff 活跃段也不适合作为所有任务固定前缀。
- **建议**：保留小路由和必读 AGENT；按标题读取 handoff 的当前边界、相关队列和当前 DEB。过期 OKR 只为明确业务任务读取，四锁/预注册/影子规则由现行权威摘要指向原文，不再重复复制全月表格。治理准入调整前仍遵守现有必读要求。
- **预期收益**：减少静态前缀与旧任务干扰，更快定位。
- **风险**：过度摘要会遗漏跨模块约束；小摘要不能成为第二份判据真源，相关生产任务仍须读原条款。
- **依据/状态**：文件量独立复测；官方强调短、可作用域指令与按需记忆。[S4][S6]

### F09 · P2 · 多客户端记忆需要区分“历史知识”与“现行授权”

- **原配置**：Claude MEMORY.md 留有旧 kimi-k3[1m]、旧 CLAUDE 已删除、历史 OKR 和旧生产状态；Qoder legacy memories/knowledges 存在；Codex memories=false 且生成表空。
- **问题**：可访问不等于自动注入；历史记忆若当现行操作指令会越过 handoff。线程 memory_mode=enabled 也不能证明 Codex 已记住项目。
- **建议**：记忆条目标日期、适用环境、原证据和“现行授权查 handoff”。只维护一个短的个人偏好/稳定约束索引，各客户端薄引用；不复制完整手册，不同步凭据、不自动导入历史对话。是否开启新的自动记忆单独裁决，先测实际写入/读取/删除边界。
- **预期收益**：减少过期上下文，保留“简单交易链、不要复杂账本、一次一变量”的偏好。
- **风险**：跨客户端合并会丢历史或泄露信息；默认不迁移、不删除，过时标注不能静默改写历史事实。
- **依据/状态**：索引与生成计数已证；各客户端实际注入路径**待验证**。[S6]

### F10 · P2 · Skills 应做负例验收，不应凭数量批量精简

- **原配置**：三项 Codex 系统技能已有禁止隐式调用；Qoder Skills 渐进加载；Claude financial-data-query 描述覆盖“任意金融标的数据”；Sites/run/imagegen/security/six-surface 描述分别有范围限制。
- **问题**：业务关键词可能造成潜在误判，但没有触发日志证实；把缓存当激活技能、把技能出现当正文消耗是错误口径。
- **建议**：以 8 类合成任务验收：纯 DEB、金融代码审查、真实行情请求、普通搜索、明确退役、Qoder Site 发布、非 Sites 项目、显式 skill。普通审查不得启动行情/图像/部署；退役与交付安全流程必须命中。罕用配置/生成技能按需求设手动调用，不默认全关。
- **预期收益**：只减少真正错误激活的正文和外部调用。
- **风险**：过窄会漏技能；尤其不能关闭 security-scan 或六面审计，不能把 Sites 发布授权自动扩到普通项目。
- **依据/状态**：Codex 用 `agents/openai.yaml` 的 `policy.allow_implicit_invocation`；Qoder 用自身 skillOverrides/手动调用控制，不互抄字段。实际误触发率**待验证**。[S5]；本地 Codex `skill-creator/references/openai_yaml.md:47-49`。

### F11 · P2 · 多 Agent 分工应减少重复劳动，但保留独立关键复现

- **原配置**：qwen-architect 根因；glm-verifier 独立实测；kimi-reviewer 逐条复核全部完成声明。宪章要求辩论方和复核方独立重跑数据；Codex multi_agent 已 deprecated，V2 未开，无自定义 Codex agents/profiles。
- **问题**：若三方都全量扫描并重复同套 pytest，会增加资源压力、污染风险和上下文；异会话不是自动不同模型。本轮也未测多 Agent token 成本，不能声称架构已节省预算。
- **建议**：主 Agent 负责理解/决策/编辑；Explore 只定位；architect 只查根因和影响；verifier 只复现冻结的关键声明/反例。独立验证可以重算核心数字，但不必重复所有导航检索。作者与复核错开全量 pytest；禁止复核写实现、禁止竞争暂存。普通可独立读工具并行即可，不升格成 Workflow/Agent Teams。
- **预期收益**：减少重复搜索和全套执行，保持证伪独立性。
- **风险**：验证范围太窄会漏问题；高风险先登记关键断言/反例和覆盖边界。Codex V2 仅隔离试验后决定，不能因 stable 就直接迁移。[S7][S8]
- **依据/状态**：角色说明及 feature 实测已证；实际成本改善、V2 与自定义 provider 兼容性待验证。

### F12 · P2 · 三客户端的模型/上下文设置没有共同语义

- **原配置**：Codex model_reasoning_effort/model_context_window；Qoder model.preferences 下保存 1M 和高推理偏好；Claude 使用 `[1m]` 模型名后缀；全局/项目/本地设置同时存在。
- **问题**：不能把同名 high/max、别名和窗口字符串当跨客户端一致。Qoder preferences 是否为当前受支持字段尚无充分官方证据；设置优先级也可能让修改表面有效、实际未消费。
- **建议**：做短的“客户端→有效配置→证据”表，不造统一配置引擎。Qoder 按官方 `model.reasoningEffort/model.contextWindow` 和运行时检查；Codex 按当前 schema/目录；Claude 按供应商实回和该客户端规范。高推理偏好保留，仅简单任务自愿选低档。
- **预期收益**：减少错改/无效改动，能准确归因成本与质量。
- **风险**：改成新键可能覆盖已有偏好，故先诊断，不批量替换。
- **依据/状态**：文件已证；有效值及 alias→后端映射待验证。[S1][S10][S11]

### F13 · P2 · 旧的一次性任务记录可能成为下一年的过期触发

- **原配置**：`.qoder/scheduled_tasks.json` 一项 `30 23 17 11 *`；prompt 固定 ET 2026-11-17，并含无交易则另建 90 分钟任务的指令；`.claude` 对应 tasks 为空。
- **问题**：五字段 cron 没有年份，业务 prompt 已过期；但这份记录是否仍被实际 scheduler 激活、是否有生命周期限制未验证，不能直接宣称会在 2027 重跑或已无限循环。
- **建议**：先确认 scheduler 活跃状态、一次性语义和剩余 fires；用户确认已结束且六面审计后再停用/归档。新临时任务明确单次、截止时间、最大次数、只读动作和失败终态，禁止旧任务无限自建。
- **预期收益**：降低过期任务与重复付费风险。
- **风险**：错误停用会丢提醒；不能顺带清理 root 的 142 条或 Hermes 生产作业。
- **依据/状态**：陈旧记录已证；实际续跑行为**待验证**。

### F14 · P2 · 压缩应验证“约束保持”，不能只追求大窗口

- **原配置**：Codex 未显式设置 model_auto_compact_token_limit；目录 effective_context_window_percent=95；Qoder 保存 1M，没有已确认的生效压缩阈值。
- **问题**：缺少显式值不代表未压缩；未测当前默认阈值/压缩摘要。随意加大窗口或推迟压缩会增加费用，也不能解决整读历史造成的约束混淆。
- **建议**：先修 F02、F08，再用合成任务验证压缩前后：当前授权、不可触碰文件、业务红线、待裁状态、测试真实结果都保持。必要时按客户端官方支持设置阈值；不要同时改模型、窗口、压缩和任务流程，不启用 async_compaction/context_management 开发中功能来碰运气。
- **预期收益**：降低压缩丢失重要状态，减少长任务失控。
- **风险**：阈值过低频繁压缩，过高超预算；不预设一个“通用最佳 token 数”。
- **依据/状态**：显式设置/feature 已盘点；当前默认阈值和压缩效果**待验证**。[S1][S6]

### F15 · P3 · 入口中的历史说法应追认既有事实，而非创造新规则

- **原配置**：`AGENT.md:38` 五面；`GLOSSARY.md:84-86` 与专项技能已六面；`AGENTS.md:6` 仍称 CLAUDE 指针“本批未建”，而 CLAUDE.md 实在。
- **问题**：五面不是两条判据争执，而是已有第六面裁决没回写操作清单；CLAUDE 是陈旧陈述。测试例数/冒烟断言数量等也有硬编码漂移可能。
- **建议**：后续纯文档批追认六面并保留出处，更新 CLAUDE 指针事实；动态数量改指权威测试/清单，历史时点的数字不改写。不要按今天文件总数否定 DOCS-GUIDE 的历史 69 份计数，时间/目录口径需先核对。
- **预期收益**：避免下一个 Agent 漏 scheduler 字符串面或重复创建入口。
- **风险**：很低，但仍可能误改历史引文；改操作性陈述，不重写历史轮次。
- **依据/状态**：两处已独立确认；其他数字漂移待逐项核口径。纯 .md 不触发服务重启。

### F16 · P3 · 官方已出补丁版，但不应为“最新”盲升级

- **原配置**：Codex 本机 0.177.3；version.json 上次检查 12-12 03:29 UTC。官方 0.177.4 发布于 12-12 21:59 UTC；本轮对照含 access-program/composer 相关改动。
- **问题**：比官方晚一个补丁属实，但没有证明补丁会解决本报告的模型目录、记忆、MCP 或 hook 问题。
- **建议**：先保存版本/脱敏配置、核 release diff，在隔离环境验 CLI schema、provider Responses、技能发现和无推理诊断后再选择升级。daemon_auto_start=false 有历史 Unix socket 故障理由，remoteControlEnabled=false 也有意关闭，不因新版就启用。
- **预期收益**：兼容性维护和明确版本基线。
- **风险**：滚动文档/新版默认值可能改变 agent/权限；用户确认升级，保留已安装版本回退路径。
- **依据/状态**：版本与官方 tag/API 已证；必要性与 provider 回归待验证。[S12]

## 4. 哪些可精简，哪些必须保留

### 4.1 可利用原生能力简化的候选

| 候选 | 推荐替代 | 前提与限制 |
|---|---|---|
| 重复复制同一业务规范到多个客户端 | 单一权威文件 + 很短的客户端路由 | 实测发现/读取；不静态导入整份 handoff |
| 每次先全仓枚举、再三模型重复检索 | 已知路径直接 Read/Grep；开放定位给 Explore；独立工具调用并行 | 主 Agent 不再复做已委托搜索；不委托理解/决策 |
| 每个文案小修都三角色/新 DEB | 风险分层，已有议题追加原 DEB | F07 先获裁；业务判据和资金路径不豁免 |
| 冗长“先复述、再编号、最后再总结”的重复模板 | 保留“声明→证据→结论→未验证”短结构 | 独立复算不能变成只读作者总结 |
| 罕用 skill 的自动选择 | 客户端支持的显式调用/手动范围 | 负例先验；安全/退役强制技能不削弱 |
| 为普通检索维护失效图谱 MCP | 原生搜索 + 必要的专门定位 Agent | 确认没有图谱消费者后再停用 |

这些是**旧流程的冗余候选**，不是已被证明“旧模型能力缺陷”的规则。没有旧/新同任务对照，因此不做能力因果归因。

### 4.2 明确保留的个人偏好与红线

- 简单交易链路；不要新增复杂账本、平行治理平台、常驻服务或重复证据库；一次一变量。
- Playbook 唯一下单/持仓管理路径；主管线新仓冻结；scan_loop 保留寄宿巡检，不能整体 gate。
- 重启仅 `systemctl restart ftseek-us`，先核在途出场与 app/scripts WIP，随后启动冒烟；不得手动 start.sh/python main 重启。
- 四锁、实盘用户签字、影子先行、阈值预注册、不同窗口/策略分组、entry/open 基准、净盈亏口径、日聚类/MDE、样本门均不因编码模型升级而松绑。
- 确定性评分/日期计算、测试隔离、棘轮族、stale-index/秘密保护、六面零引用与生产 prompt 消费契约保留。
- 无料不推；新增推送只走 app/push hub；不擅自扩大外部模型的数据上传范围。
- 未经用户要求不 commit、不 push；未明确批准不部署/改权限/停任务；不同 Agent 的在途 WIP 不顺带上线。
- 独立复核必须独立重算核心数据；无法验证就标待验证，不能用三方投票替代证据。

## 5. 最小优化顺序、验收与回滚

**本节是待裁方案，不是执行队列；不得自动启动。**

| 批次 | 范围 | 验收 | 回滚/批准边界 |
|---|---|---|---|
| A：纯文档追认 | F15 两处既有事实；统一现行/历史指针 | 六面名称一致、CLAUDE 路由真实、权威判据逐字不变 | 单文件 diff 可回退；零重启；不在本轮顺带实施 |
| B：生效性诊断 | F02/F04/F05/F06/F12/F14 | 注册/有效路径/窗口/effort 有可核结果；未测试的明确 unknown | 无推理诊断优先；真实调用另定预算，不发送生产秘密 |
| C：权限与 Hooks | F01/F03 | 隔离样例证明越权动作被阻、授权运维可达、失败不假绿、不自动夹带 WIP | 用户批准权限方案；备份原设置；不在真实生产仓试危险操作 |
| D：上下文与分工 | F07/F08/F09/F10/F11 | 对照同类任务的读取量/调用次数/正确性/反例漏检；高风险独立复现不减 | 先纯文档/合成样例；分别变更；恢复原路由/技能设置 |
| E：退役/升级 | F06/F13/F16 | 六面消费者审计、调度生命周期和版本回归完成 | 停用/删除先调用 six-surface-zero-ref；升级用户明确批准，保持回退版本 |

**统一负面验收**：不能自动启动交易/重启/推送/新增调度；不能从旧 handoff/记忆继承授权；不能把“运行完成”记成“经济收益已证”；不能擅自移除业务安全检查。性能收益以实际对照记录为准，不提前承诺节省比例。

## 6. 独立复核记录与修正

### 第一轮 · 路径与官方配置交叉核对

- Explore 只做路径/计数定位；qoder-guide 核 Qoder 官方配置与发现机制。主审没有将全部插件缓存当成当前启用技能，也没有将 Qoder preferences 当确定生效值。
- Qoder memory 文档明确权限/hooks 才是执行约束；普通 Markdown 指针不是 `@path` 导入。为避免预算问题，本报告**不建议把所有指针改成自动全量导入**。

### 第二轮 · 根因/治理证伪式审查

- qwen-architect 独立读取治理文件，确认“五/六面”为既有裁决未回写操作清单，“CLAUDE 未建”为陈旧陈述；DEB 与 DOCS-GUIDE 不是可直接判为互斥的规则，问题在适用范围。
- 独立建议保留完整高风险三角色，不能删九律与业务 prompt 消费约束。
- 该审查提到 DOCS-GUIDE 历史数量与今天总量差异；主审因时间/目录口径未对齐，**不把它作为已证错误**。

### 第三轮 · 实证复现

- glm-verifier 未沿用主审数字：复测 TOML/目录关键字段、Codex features/mcp、无推理 `debug prompt-input`、memory 表计数、MCP 路径、AGENT/AGENTS/handoff 字节与行数。
- `codex debug prompt-input "verify"` rc=0，结构中含 AGENTS 指针和 host_skills；只统计结构，不展示完整模型可见提示。此诊断不证明指针文件全文已经自动导入。
- `codex mcp list` 输出无服务，缺失 MCP executable 独立成立；memories=false 与生成表为空独立成立。
- **修正一**：官方阿里云证实 max→xhigh，不能判 max 非法/无效；主审已据此修正。
- **修正二**：最初仅核官方 main 的窗口钳制；随后主审解析 0.177.3 tag，核相同发布提交，F02 的源码证据与本机版本对齐。仍未声称真实推理会话已跑。
- **修正三**：独立实证把 kimi 没在 settings 文本中当作未注册证据，推论过强；本报告只认“文件存在但本会话可调用表缺失”，原因待验证。

独立 Agent 检查的是上述事实/适用范围，不是对最终全部建议进行无条件签批。本报告的建议与风险分层仍由用户决定。

## 7. 可复现检查与未验证范围

### 已执行的安全检查

```bash
codex --version
codex --help
codex features list
codex mcp list
qoder --version
```

另外：脱敏解析 TOML/JSON；SQLite `mode=ro` 查询表名和 COUNT；文件 stat/行数；官方 GitHub tag/API 与固定发布源码；无推理 prompt-input 结构诊断。没有运行会生成/暂存文件的 Git Hooks，没有运行生产脚本。

报告复核可用：

```bash
git diff --check
git diff -- handoff.md
git status --short
```

**未验证**：供应商当前账户/区域的实际能力与计费；Codex 当前会话有效窗口和 effort 请求体；压缩质量；Qoder 别名/旧 preferences 的实际消费；kimi 注册根因；安全插件实际执行路径/层级/延迟；MCP 恢复的收益；Hooks 运行反例；旧定时任务是否活跃；全部 root/Hermes 作业的运行与去重；Skills 实际误触发率；任何性能改善。本轮不读取历史对话/日志正文来拼接“使用表现”，也不做生产经济效果评估。

## 8. 官方依据与资料时效

访问日期：2026-12-13。部分 OpenAI 网页直接访问返回 403，目录/标题可搜索；涉及关键实现的结论改用官方**已安装版本源码**补证，不仅靠搜索摘要。滚动官方文档与本机版本不同的行为保持待验证。

- **[S1] Codex 配置参考**：[官方配置参考](https://learn.chatgpt.com/docs/config-file/config-reference)；对应发布源码的 `codex-rs/core/config.schema.json` 为补证入口，不把未知字段照抄到其他客户端。
- **[S2] 0.177.3 同版本窗口钳制源码**：[model_info.rs](https://github.com/openai/codex/blob/58a34cdec07973026e933ce8ee6d436df11d22b9/codex-rs/models-manager/src/model_info.rs#L20-L28)。
- **[S3] Qwen4-Max 官方规格与 effort 映射**：[阿里云模型说明](https://help.aliyun.com/en/model-studio/qwen4-max)。含 1M、最大输入/输出、Responses 与 max→xhigh；真实网关仍须实测。
- **[S4] Codex AGENTS 发现机制**：[AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md)；本机 prompt-input 独立诊断补证。
- **[S5] Qoder Skills**：[Skills](https://docs.qoder.com/cli/Skills.md)。说明渐进加载、手动调用和技能状态控制。
- **[S6] Qoder 指令与记忆**：[Memory](https://docs.qoder.com/cli/memory.md)。说明位置、作用域、大小预算、导入、自动记忆与权限边界。
- **[S7] Codex 子 Agent**：[Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)；本机 feature 状态作为现状证据。
- **[S8] Qoder 子 Agent/Teams**：[Subagent](https://docs.qoder.com/cli/subagent.md)、[Agent Teams](https://docs.qoder.com/cli/agent-teams.md)。Teams/Workflow 不是普通并行的默认升级路径。
- **[S9] Qoder MCP**：[MCP reference](https://docs.qoder.com/cli/mcp-reference.md)。配置批准与连接可用必须分别确认。
- **[S10] Qoder 设置与优先级**：[Settings reference](https://docs.qoder.com/cli/settings-reference.md)、[Settings](https://docs.qoder.com/cli/settings.md)。
- **[S11] Qoder 模型设置**：[Model](https://docs.qoder.com/cli/model.md)。客户端模型字段不与 Codex/Claude 后缀混用。
- **[S12] Codex 补丁版**：[0.177.4 release](https://github.com/openai/codex/releases/tag/rust-v0.177.4)、[0.177.3…0.177.4 diff](https://github.com/openai/codex/compare/rust-v0.177.3...rust-v0.177.4)。

**待裁结论**：推荐先批准 A 的纯文档追认与 B 的低成本诊断，再分别决定权限/Hook、分工/记忆/技能及停用/升级；本报告不授权这些动作。
