# 议题：FTSeek-US 全链路能力与治理审查——保留交易安全，精简失效指令、重复叙事与无确认工作流

## 状态

- [ ] 进行中
- [x] 待决策
- [ ] 已决策
- [ ] 已验证
- [ ] 已关闭

> 用户授权：审查实际能力、全局及项目 Skills/实现、可访问记忆/指令，给出分级优化方案并输出 DEB。**本次不是实施授权**。本文件不授权修改权限、Skills、Hooks、配置、cron、策略、判据或生产数据，不授权重启、交易、推送、提交与发布。

## §0 结论与证据口径

最优方向不是再加一套 agent 平台，也不是放松交易规范，而是：**短权威入口＋按需技能；确定性生产执行＋独立证伪；单业务写方＋独立故障兜底；生成、执行、送达、裁决分别确认**。

当前最明确的缺陷集中于工作环境和治理链：旧记忆/Skill 含越权操作配方；提交 Hook 调用已归档的生成器、吞失败并自动暂存；测试保护仍有库名级和仓外边界豁免；待裁通知把生成视为已消费；DA Skill 对真实 Gate 的描述已漂移。不能据此断言交易系统没有有效风控，更不能把 record-only 字段重新接入决策。

### 审查边界

- 基线：`HEAD=1708ad116e5ff72940eec823fd3ff76c6ad6e68b`，2026-12-13 本机只读快照。
- 本次阅读治理、非秘密配置、关键源码/入口与元数据；生产 DA Skill 全文审阅；独立角色分面审查并由主审复读关键主张。
- `app/`、`scripts/`、`tests/` 排除 `archive/__pycache__/venv/.venv` 后，共 **2,150 个 Python 文件、599,504 行、25,126 个函数定义**；全部 AST 可解析。分项：app 554/223,091/5,868；scripts 694/189,542/5,038；tests 902/186,871/14,220。函数定义数不是测试用例数。
- 这是**结构普查＋关键链路深读＋定向隔离复核**，不是六十万行逐行审完、全仓安全认证或全量回归。
- 未读/披露 `.env`、认证文件、密钥、收件人、完整历史会话；未运行生产 DA/UE 等业务模型推理、行情/券商 API、生产 execute 或真实通知；未做云端代码扫描。本次审查使用原生 Agent，产生正常会话用量；未量测总 token/费用，不声称“零消耗”。
- 独立执行 30 个保护用例，另 1 个生产写 opt-out 用例主动排除；不把已有 117P/309P/835P 等历史凭据算成本次复跑。
- 服务快照：`active`，MainPID **752511**，启动 **2026-12-13 09:09:18 CST**，NRestarts=0。本次未重启。历史 handoff 的 PID 只证明当时状态，不能据此断言现役未部署。
- 原有未提交 `handoff.md`、今天其他两份 DEB 和 8 张测试交易卡不属于本次，不覆盖、不提交。

### 证据等级与优先级

- **S：静态确认**——当前文件、路径或可达控制流可直接核对。
- **L：局部实证**——隔离合成/定向测试证实限定命题，不外推成生产事故。
- **R：运行事实**——本机状态或本次真实测试结果；不等于经济效果。
- **V：待验证**——误触发频率、有效配置、完整送达、自然窗、成本或收益未测。
- **P0**：下一次自动化维护前应先隔离的授权污染，不表示现在应停交易服务。
- **P1**：会损害上线、验证或证据可靠性的明确缺陷。
- **P2**：范围、契约、职责或成本优化；须先证明等价/有效。
- **P3**：条件性环境优化，不紧急实施。

所有预期收益仅方向性；没有测过的 token、时延、金额或误触发率不报估计值。没有旧/新模型同任务对照，不把任何冗余归因于“旧模型不够聪明”。

## §1 第一步：实际能力、安装库存与指令来源

### 1.1 可调用能力不等于磁盘配置

| 层 | 当前实证 | 正确使用与限制 |
|---|---|---|
| Qoder CLI | 本机版本 1.1.108；当前会话具备 Read/Edit/Write/Grep/Glob、Bash、Task、后台 Agent、worktree、调度及交付工具 | 独立查询可并行，完成自动通知；已知路径直接读，开放定位才用 Explore。当前后端模型/有效窗口/推理强度未由别名验证 |
| 自定义 Agent | 定义文件 3 个：glm-verifier、qwen-architect、kimi-reviewer；本会话前两种可调用，kimi 未列入可调用类型 | 文件存在≠已注册≠可调度；模型别名≠供应商独立性。不能声称“三模型独立链完整” |
| Codex / Claude | codex-cli 0.177.3、Claude Code 2.1.346 | 各自的 Skills、记忆、权限协议不能直接当 Qoder 的有效配置 |
| MCP | 本会话工具发现返回 0 个工具 | 仅说明本会话可用面；不证明磁盘没有服务器配置，不自动安装/启用金融查询服务器 |
| Workflow / Teams | 平台具备编排能力，本次未运行 Workflow | 用户未要求大规模编排；本任务已用分面 Agent，不应为原生能力存在而另造复杂团队或长期守护进程 |
| worktree | 可隔离 Git 副本 | 不隔离绝对路径、生产 DB、服务、网络或凭据。不得把复制 `.env` 当隔离 |
| 定时工具 | 当前有 Cron/ScheduleWakeup 等会话工具 | 会话调度不替代生产 cron、交易日历、外部 watchdog 或业务回执；不能靠它保证停 CLI 后仍运转 |

原生能力可减少手写轮询、人工搬运与三人重复导航；**不能替代交易日历、费用计算、确定性判分、独立证伪或用户签批**。

### 1.2 Skills 库存：安装、可见、调用分列

以下是本地 `SKILL.md` 候选文件口径，不是启用数；递归排除普通隐藏目录，保留 `.system/.agents`。目录/声明名全量盘点，生产 DA 与相关 financial 核心实现深读；其余技能未逐个全文审核或执行，不能声称 137 份实现全部验证。完整名称见附录 A；与交易无关的红队/媒体/游戏等技能存在不授予本任务调用权限。

| 位置 | 数量 / 名称 | 已核边界 |
|---|---|---|
| `/root/.qoder/skills` | 0 | 不代表 Qoder 没有内置/插件 Skills |
| `/root/.codex/skills` | 7：create-statusline、imagegen、match-settings-to-the-task、openai-docs、review-agent、skill-creator、skill-installer | 有些技能显式禁止 implicit invocation；不可照搬成 Qoder 状态协议 |
| `/root/.claude/skills` | 1：financial-data-query | 版本/输入协议与 Hermes 同名技能不同，见 F11 |
| 项目 `.agents/skills` | 1：six-surface-zero-ref | 本会话确实可见；完整 `.agents` 发现机制未由滚动官方文档确认 |
| `/root/.hermes/skills` | 128 | 包括生产 deep-stock-analysis；数量不意味着本轮加载或调用 128 个 |
| 上述候选合计 | 137 | 不与 Qoder 可见表、插件缓存或使用计数混为一谈 |
| Qoder Sites | 资源 4、缓存 4 | 对应文件并非逐字相同，不能据此断言双重加载/重复收费 |
| Qoder security | 两份资源 | 不能据文件重复便停安全能力；本次没有执行扫描 |

**本会话可见 14 项**：mcp-config、loop、run、workflow-authoring、agent-creator、hook-config、skill-creator、security-scan、imagegen、sites:sites-building、sites:sites-build-agent-app、sites:sites-management、sites:sites-hosting、six-surface-zero-ref。未逐项调用探测；`installed_plugins_v2.json` 的 `plugins={}` 不否定内置资源。

生产 DA 真入口：`ops/hermes/da_main_carrier.py:42` 指向 `/root/.hermes/skills/deep-stock-analysis/scripts`。Skill 867 行/95,491B；`llm_synth.py` 3,769 行/218,028B；`pipeline.py` 3,189 行/186,399B。这些是生产真路径，不能只审仓内同名文件或旧备份。

### 1.3 可访问记忆与自定义指令

| 来源 | 本次核查 | 不能推断的事 |
|---|---|---|
| `AGENTS.md → AGENT.md` | 权威路由、重启/执行/安全边界全文核；handoff 顶部现役队列核 | Markdown 文件指针不等于自动全文 import；AGENTS 已注入不代表全部手册已注入 |
| 协作宪章、GLOSSARY、判据字典、OKR | 现行业务/方法学约束与历史时效交叉核 | 旧 OKR/历史 PASS 不自动构成现在授权或有效结论 |
| Hermes `memories/MEMORY.md` | 51 行全文核，包括 Hook 绕过配方及过宽“实弹/立即修复”要求 | 文本存在不等于本会话实际注入，也不证明已经违规执行 |
| Qoder legacy `memories/knowledges` | 729/23 个 Markdown 文件，仅索引/元数据与指定记忆核 | 不逐篇读取历史；文件数不是静态上下文或 token 消耗 |
| Claude 项目 memory | 43 个 Markdown 文件，索引/指定 MEMORY 核 | 不代表 Qoder 会自动加载 Claude 记忆 |
| Codex memories | 所检查目录不存在 | 不代表所有 Codex memory 功能禁用；有效路径/开关待验证 |
| Qoder canonical Auto-Memory 路径 | `memory/MEMORY.md`、项目 memory Glob 未命中 | 未命中不等于功能关闭；旧目录是否自动迁移/加载待验证 |
| 项目/全局 rules | 本次所检查 rules 路径未见规则文件 | 不能据此认定没有企业/会话/其他来源的指令 |

官方普通 Skill 支持渐进加载。普通状态 `name-only` **仍可自动调用**，不是手动模式；`user-invocable-only` 才是仅手动，`off` 是禁用调用不删文件。作者侧 `disable-model-invocation:true` 与客户端设置须分别核。插件/企业受管技能不应套用普通 Skill 状态批量修改。

官方 Memory 文档另外确认：普通反引号中的文件指针不是自动 import；只有有效的 `@path` 导入语法会展开。滚动文档的 AGENTS 自动注入上限为单文件 24KiB/合计 32KiB，rules 为单文件 8KiB/合计 16KiB，Auto-Memory 索引最多首 200 行/约 25KB；这些不是本机 1.1.108 的运行测量。建议保持短权威路由，不把整个 handoff/旧 OKR/Skill 历史强制导入；本次未读取或修改 Qoder 设置开关。

## §2 第二步：交易链地图与六个问题

### 2.1 现役链路与覆盖边界

在已审关键链路中**未发现新的交易 P0**；这不是全仓无 P0 的证明。专审结果经主审复读后，两个新结构问题纳入 F23/F24，白名单文档漂移并入 F15，潜伏减仓与恢复 SL 留在 §4.4 观察清单，不推翻原裁决或机械统一参数。

| 层 | 入口 → 消费 / 权威位置 | 本次证据与边界 |
|---|---|---|
| 数据/报价/日K | `app/data/market_data_router.py` → DA/UE/执行报价；quota/sidecar 最新性能 DEB | provider/消费结构与近期修复核；未调用真实行情，12-14 RTH 未验；不重复新建路由/熔断层 |
| DA 供给/准入/桥接 | `ops/hermes/da_main_carrier.py:42` → 仓外 DA pipeline/signal_gate → `app/playbook/pipeline_parts/bridge_adapters.py:158–185` | 生产真路径与关键判定深读；canonical 已修；record-only 不重新接入门/仓位，见 F05/F06 |
| UE 扫描/注入 | `scripts/llm_universe_scan.py:3400,3974–4039` → candidate policy/ue_batch → playbook_instructions | 入口、统一执行轨道与去重消费静态导航；未全文重放 5,539 行 UE，更未调用其业务模型/API |
| 指令/仓位 | `app/playbook/instruction_generator.py:37–95` compute_position_size → Playbook 执行 | 真 sizing SSOT；risk/regime/water/conf 与配置帽生效路径静态核；size_hint 不是该函数入参 |
| 新仓宿主/执行 | `app/core/scheduler_core.py:3125–3160` → `app/playbook/pipeline_parts/auto_execute_flow.py:365,421` → PlaybookService → `app/execution/dual_broker.py:240` | **1s 是调度 tick，不是每秒下单**；原常规间隔/相位/幂等/确认门保留；未生产执行 |
| 下单底线 | `app/execution/dual_broker.py:167,193–209,299–305` | 30% notional 兜底、target arm equity 不可得 fail-close、RTH/DAY/session 明示；不与策略仓位帽混同 |
| 出场/恢复/记账 | `app/core/scheduler_core.py:3163` → `app/playbook/pipeline_parts/exit_monitor_flow.py:38` → `app/playbook/pipeline.py:3339` → DualBroker/ExitLifecycle | 默认20s退出宿主；durable intent/close_key 唯一、双腿/CAS/BOOKED ACK 保留；构造热点见 F24，未运行真实出场 |
| 周期对账/启动对账 | `app/core/position_sync.py` 周期同步＋`main.py:777–787` 一次性 M1 | 不同生命周期不是重复任务；遗留/手动保护不删。主审只读 DB 核 1 个 open_position 与 PLAYBOOK_SIM id2003；见 §4.4 |
| 主管线冻结 | `AGENT.md:19–25`；`app/pipeline/order_executor.py:3586–3594` | 主管线只产候选、白名单仅 SIM/LIVE；scan_loop 家务与遗留退出设施保留；ORB_ENGINE 文案漂移见 F15 |
| 风控/配置 | 四锁、毕业门、六层熔断、ExitPolicy、ConfigValidator/ConfigAudit/W2 | 刻意正交，不因多层而删；旧消费者弱扫描另见 F23；未读秘密 env，不声称四锁已全量运行核 |
| 推送/告警 | `app/push/hub.py`＋条件 fallback / carrier / receipt | 新增全部走 hub、默认静默；5个存量豁免不顺手迁；生成≠送达，F07 为当前缺口 |
| 复盘/影子/结算 | `app/review/criteria_status.py:99–152` → `scripts/auto_adjudicate.py:193–249` / registry / cron | 判分确定性、到期门与用户裁保留；数据本身不是 PASS；原 evidence-factory 未激活 |

工作树无 app WIP **不证明运行进程已加载同一版本**；本报告源码锚点以当前工作树为准，MainPID/启动时刻是单独运行事实。未做源码到运行字节的部署等价性验证。

### 2.2 六个问题的直接回答

| 用户问题 | 建议精简/优化 | 必须保留 | 主要依据 |
|---|---|---|---|
| ① 弥补旧框架、现在可减的规则 | 三方重复导航、手动后台轮询、95KB 历史 Skill 常驻叙事、跨客户端复制记忆、对所有 `.py` 泛化重启、每个微小变更新建 DEB | 单变量、预注册、独立证伪、六面审计、上线双核/冒烟 | F09、F13、F15–F17；原生渐进加载/后台通知 |
| ② 重复、冲突、范围过大 | 历史命令与现行安全冲突；Gate 文案漂移；Hook/宪章标签协议；周检多窗口重算 | 真正的纵深安全门、不同窗口/来源的测量、外部故障兜底 | F01、F03、F05、F16、F18 |
| ③ Skills 误触发与不必要消耗 | 以无副作用意图集测试“金融代码审查≠数据查询”“服务上线≠Sites 发布”；按客户端收窄描述；挑战预算另影子 | security 的交付边界、six-surface 删除前门禁、用户偏好深分析质量 | F10–F12；误触发频率当前 V |
| ④ 原生架构可简化工作流 | 直接工具定位、后台 Agent 通知、Task 状态、短路由＋专题引用；生产复盘读确定性快照，不让 LLM 重算 | 生产 cron/日历/receipt/watchdog/hub；不新建常驻 agent 服务 | F08、F09、F13、F18–F20 |
| ⑤ 重复/不清/缺独立审查 | 明确实现者、架构方、冻结命题验证方、用户裁决；相同证据可见性；生成与送达分责 | 验证者不能自行放宽门槛；别名不冒充独立身份 | F04、F06–F08、F13、F16 |
| ⑥ 配置是否最优 | 目前不能称最优：有确认失效 Hook、隔离豁免与有效配置待验；先可靠性后成本 | 不因服务无资源帽而直接设低帽/杀进程；不随审查切实盘或调出场 | F02–F04、F14、F21–F22 |

## §3 分级发现与修改建议

同级先看已证可靠性，再看待验证优化；ID 是稳定索引，不是分数。原配置、建议、收益和风险见各条，未另立重复议题。

| 优先级 / 同级次序 | ID | 主要发现 | 处理边界 |
|---|---|---|---|
| P0-1 | F01 | 历史绕 Hook/kill/start/立即实施配方 | 只先提指令去污染，不停交易 |
| P1-1 | F03 | SSOT Hook 断链、吞失败、暗 stage/WIP | 先冻结 index 反例，保留安全 guard |
| P1-2 | F04 | 测试库名豁免/仓外 DB 盲区 | 先临时副本，再收窄存量豁免 |
| P1-3 | F07 | 通知生成态提前去重、缺 ACK | 原 Hub/outbox 内补确认 |
| P1-4 | F05 | Skill Gate 契约漂移 | 文案修正，不接 record-only 决策 |
| P1-5 | F06 | 挑战者证据可见性不对称 | 局部实证，先影子合同 |
| P1-6 | F08 | 到期面/白名单/spec/owner 未闭环 | 原案激活门，非新平台 |
| P1-7 | F02 | Codex 全局权限范围过宽 | 不推断 Qoder effective 权限，另裁 profile |
| P2-1 | F20 | 日历 rc/异常变假日或无披露继续 | UNKNOWN receipt，不整体 gate |
| P2-2 | F23 | 消费者弱扫描误报完整健康 | 不把 ConfigAudit 当全量消费证明 |
| P2-3 | F24 | 出场 tick 反复构造 ledger/DDL | 先隔离对拍，保留交易锁语义 |
| P2-4 | F19 | 台账存在性绿≠真实覆盖 | 最小收窄检查/基线 |
| P2-5 | F15 | 过期状态/白名单/六面/重启适用域 | 回写路由，不改历史/放松红线 |
| P2-6 | F16 | 小修/三角色/Hook 标签范围不清 | 风险分层仍保留独立证伪 |
| P2-7 | F13 | 角色文案≠硬隔离/模型独立 | 定位、根因、实证分责 |
| P2-8 | F09 | 历史 Skill 常驻与 prompt 冗余 | 文档分拆、prompt 单独影子 |
| P2-9 | F17 | 跨客户端历史记忆授权污染 | 短索引、现役授权回查 |
| P2-10 | F18 | 不同窗口周报重复重算候选 | as_of/消费者先对拍 |
| P2-11 | F10 | 挑战预算分层候选 | 不用改向0删挑战者 |
| P2-12 | F11 | 金融同名技能协议差异 | 不盲目复制新版 |
| P2-13 | F12 | 误触发风险无实测频率 | 无副作用意图负例 |
| P2-14 | F14 | 能力元数据≠有效请求 | 原 Codex DEB 复用验证 |
| P2-15 | F21 | 临时调度陈旧、语义未验 | 不断言年度重跑/无限循环 |
| P3-1 | F22 | 资源帽/并发闸待裁 | 不设低帽、不擅杀进程 |

### P0：先隔离授权污染，不动生产交易

#### F01｜历史记忆与 Skill 把越权动作包装成现行配方【S；实际注入/执行 V】

- **原始配置**：Hermes `MEMORY.md:37` 含 `enabled:true需TTY确认→--no-verify+注明已批`；DA `SKILL.md:372–375` 教 kill PID/kill -9 后手动 start；`:437–440` 要求“能改的立即改”“实跑 pipeline”。
- **问题**：绕 Hook、绕 systemd 与审查自动升级为实施，均违反现行授权边界。Skill 内旧 time_exit/SL/breakeven 建议也不能继承成新授权。
- **修改建议**：另批把命令式历史建议从现役记忆/Skill 去现役化，保留事故事实、日期与证据链接；权威规则只指向现行 AGENT/handoff。变更删除/退役字段时先按六面技能审计，不自动删整份技能。
- **预期收益**：降低跨会话越权维护、绕保护和顺手上线风险。
- **潜在风险/验收**：不得误删有效事后知识；验证“审查/提案”任务不会触发写入、kill、重启或付费运行。当前仅证实危险文本，不报真实事故。

### P1：可靠性与独立验证

#### F02｜Codex 全局无审批、全访问与生产同机范围不相称【S；实际会话权限 V】

- **原始配置**：`/root/.codex/config.toml:4,6` 为 `approval_policy='never'`、`sandbox_mode='danger-full-access'`；运行用户为 root，目录包含真实服务与数据。
- **问题**：文字“只读”不形成执行隔离；若继续用此默认跑独立复核，可能访问工作树外 DB/服务。它是 Codex 配置，**不等于当前 Qoder 权限模式**。
- **修改建议**：用户另裁面向本项目的只读审查 profile/独立运行账户与临时数据面；编辑、生产维护分开授权。先核 0.177.3 的有效 profile/覆盖规则，不擅改全局设置。
- **预期收益**：缩小工具误操作的影响面，提升独立验证可信度。
- **潜在风险/验收**：过严模式可能阻止临时测试；用非生产副本验证允许读/临时测试、拒绝绝对生产写/重启/推送，不以 worktree 冒充沙箱。归属今天工作环境 DEB，不另做权限平台。

#### F03｜pre-commit 校验错来源、SSOT 断链、吞失败与自动夹带 WIP【S；Hook 实际执行 V】

- **原始配置**：`.git/hooks/pre-commit:65–80` 读工作树；`:90–98` 调 `scripts/gen_trading_ssot.py … || true` 后 `git add docs/trading-pipeline-flowchart.md`，无条件宣称刷新。
- **问题**：脚本当前已归档至 `scripts/archive/gen_trading_ssot.py`；路径缺失仍报成功。部分暂存时验证的不是提交内容；自动 add 可能纳入另一 agent 的未暂存文档，生成源也可能来自未暂存配置。
- **修改建议**：先明确 SSOT 生成器是否还有现役消费者，不简单恢复归档脚本；保留必要 guard，校验冻结 index 快照；生成只比对、不暗中暂存，失败如实呈报。由提交者显式审查/暂存。
- **预期收益**：阻止虚假验证与跨 agent WIP 误上线。
- **潜在风险/验收**：迁移可能改变 Hook 契约；至少测缺脚本、生成失败、部分暂存、工作树不同于 index、文档已有 WIP 五个反例。不能以 `--no-verify` 解决。

#### F04｜测试保护仍有库名级豁免和仓外 DB 盲区【S/L；全套泄漏 V】

- **原始配置**：`tests/conftest.py:107–110,124–156,175–182,611–628`：ftseek_us.db/trail_state.db 以库名豁免；工作树外数据库放行；known hit 计数不红。已有 `tests/helpers/prod_db_seal.py:38–76` 定点副本，但不是全套密封。
- **问题**：新增写入可被存量库名豁免吸收；Hermes DB 未进入边界。最新 simplification DEB 的 DA trace 测试日志也登记过 capital_state 等真实写，**本次没有复跑这些写入**。
- **修改建议**：先把验证束重定向临时一致性副本/显式依赖注入，生产路径拒写；干净进程/import/env，逐点迁移存量写依赖，再收窄豁免。保留 authorizer、违规账、通知/券商/LLM 闸，不靠扩基线消红。
- **预期收益**：验证不污染资金状态、交易样本与测量尺子。
- **潜在风险/验收**：需覆盖默认参数、单例与硬编码 trail 路径；副本不能回写或当新生产样本。30 个保护测试通过只证明现有保护命题，不证明所有豁免安全。

#### F05｜生产 DA Skill/注释描述的 Gate 已不是实际 Gate【S；纯文案修订待裁】

- **原始配置**：DA `SKILL.md:658–668` 声称七维评分与 PASS≥65/WARN≥40；`scripts/pipeline.py:2250` 旧注释继续将 quality_score 与门禁绑定。
- **问题**：`scripts/signal_gate.py:427–468` 实际由 score＋decision_conf＋G1 定 tier；quality_score 是观测字段。pipeline `:2256–2281` 实际 BLOCK 不写、WARN 降 confidence，后者是真行为不能误删。
- **修改建议**：只更新文案/契约，明确决策字段、测量字段、展示标签和真实 sizing 各自消费者；D3/C12 已裁不重新立轴。
- **预期收益**：减少从 reason 频率反推因果、误提调门/缩仓与重复论证。
- **潜在风险/验收**：修文案不得改 decision/tier/decision_conf/quality_score；position_size_hint 没有真实 sizing 消费，但展示/IC 脚本仍读，不能称全系统零引用后直接删。pattern 事后统计展示归属今天 gate-record-only DEB §5，不重复立案。

#### F06｜挑战者要求数字溯源，但默认 FULL 视图丢掉分析师两段证据【S/L；运行影响 V】

- **原始配置**：DA `llm_synth.py:2627–2629,2649–2651` 注入“历史负向论据警示”“本系统成交档案”；`:2891–2908` 白名单缺这两段，`:2925` 丢弃未识别段；`:3028–3031` 要挑战者逐数查源。
- **问题**：合成六段输入的局部渲染实测，两段被丢弃，其余基本面/经验/条件警示/股性卡保留。可能产生“分析师引用合法、挑战者看不到”的假来源质疑。
- **修改建议**：先定义同证据可见合同，补段落/来源标识合成负例；影子记录真实段出现率、可见覆盖与 verdict 变化，再裁最小白名单修改。不要放行全历史或复制全 prompt。
- **预期收益**：减少无依据的挑战、提高独立复核可追溯性。
- **潜在风险/验收**：可能增加 token 与历史锚定；effective FULL 开关、真实引用频率及方向影响未测，属于生产 prompt 行为变更，必须影子＋一次一变量。

#### F07｜待裁通知先写去重状态，生成成功不等于送达【S/L；完整通知失败 V】

- **原始配置**：`scripts/pending_adjudication_report.py:222–229` 的 signature 仅含 status/needs/recheck/人工 cls；`:323–338` 先 replace STATE，再输出；`ops/hermes/pending_adjudication_carrier.py:51–68` 只传 stdout/rc，无送达 ACK。
- **问题**：生成后若外层投递失败，下轮仍可能被去重；相同注册状态下 artifact verdict/readout 改变，也不进入 signature。报告“有变化才推”的变化面不完整。
- **修改建议**：复用 Hub/outbox，或在现有载体加 pending→delivered 确认；已确认送达才推进去重。摘要包含稳定的裁决变化，不把每次浮动 n 都当消息。
- **预期收益**：失败可重试，重要裁决变化不会被生成态吞掉。
- **潜在风险/验收**：必须稳定幂等键、防重投洪泛、默认无料不推；隔离测生成后失败、ACK 后重跑、verdict-only 变化。未真实断网/推送，不宣称现网已经丢通知。归并 evidence-factory 原 DEB 的 outbox 门。

#### F08｜runner 可靠性已补，但全到期面/owner/spec/执行白名单仍未闭环【S；原案未激活】

- **原始配置**：`app/review/criteria_status.py:113–118` 只让 READY 项进 needs；`scripts/auto_adjudicate.py:195–204` 只选 needs、execute 可跑 eval_script；`:234–248` 明确 activation_ready=False；criteria_spec 仅 2 项，其中 1 已退役。
- **问题**：日历已到期但仍 OBSERVING 的项未必进入结算面；采集器、无 spec、无 owner 不应被包装成结论。锁/run_id/hash/receipt/gaps 已修，**不是本次新发现未修 P0**。
- **修改建议**：在 DEB-20261210 原方案内，机械投影注册截止日/样本门/责任人；只执行已批准 settler 白名单；NO_SPEC/COLLECTOR_ONLY 单列债，不自动 PASS/KILL/停采。
- **预期收益**：到期事项真正有出口，不再重复手工读历史 notes。
- **潜在风险/验收**：不得自造判据、翻 status 或激活；due-surface/白名单/spec 完整度、自然 execute 失败及用户 D1–D9 激活门仍未过。

### P2：作用域、职责与成本

#### F09｜95KB 生产 Skill 混历史与现役契约，不宜整份常驻【S；加载/成本 V】

- **原始配置**：DA SKILL 95,491B；`:31–37` 写 max_tokens 3000，实际 `llm_synth.py:2715–2748` 是另一预算逻辑；`:235` 假日说法被前文更正，`:731` 仍指 9 月 OKR；真实 prompt `:1722–1742` 重复第二腿禁令、`:1763–1774` 含历史故事。
- **问题**：历史修法与当前契约混杂，增加漂移与误继承；文件大不证明每次全部入模型，也不证明实际采用源码预算上限。
- **修改建议**：在现有 references 中保留历史，SKILL 留短路由/现役接口/硬边界；生产 prompt 去重单独影子，冻结指纹与回放，不借拆文档顺改输入。
- **预期收益**：减少加载冗余与指令矛盾；实际 token/时延收益待量测。
- **潜在风险/验收**：保留单腿、数值来源、方向对称、质量优先；分拆不能丢消费协议或让历史被自动 import。

#### F10｜挑战预算分层值得测，不支持直接删挑战者【S；效果/节省 V】

- **原始配置**：DA `llm_synth.py:2771–2774` 成功分析均挑战，SKIP 无早退；`:3158–3212` 四档预算 16000/16000/2000/2000、首成功 return。`:3085–3099` 先展示候选方向，不是盲方向；盲 shadow 默认不跑。
- **问题**：可能存在弃权样本成本，但历史“改向0”不足以证明没有纠错/一致度价值。四档是失败回落，不能按四模型常态全跑估算成本；末档 self_debate 已标记非独立。
- **修改建议**：先测结构校验后低风险弃权、反向救回与证据错误纠正，再提分层挑战；不改真实门，不把自辩冒充独立。
- **预期收益**：可能降低长尾和无效消费，未量化。
- **潜在风险/验收**：SKIP 可被救回、confidence 被挑战消费；需预注册影子和消费者逐字段对拍。失败 attempts 成本留痕近期已修，不重复提。

#### F11｜financial-data-query 同名但版本与输入协议不同【S；远端契约 V】

- **原始配置**：Claude Skill 1.5.1，Hermes 1.5.3，后者有宏观 meta-search→data-query/raw_question；Claude `scripts/query.py:26–32` json.loads 后直接发送，Hermes `common.py:73–96` 有顶层 list 类型校验。
- **问题**：直接复制新版 Skill 会造成文案/实现失配；同名不等于重复职责或可删除。
- **修改建议**：保留客户端协议矩阵，独立补本地输入类型边界；远端接口另获授权验证，不整份同步。
- **预期收益**：查询前拦错、避免混用客户端。
- **潜在风险/验收**：合法 payload 可能不同；本次未调用服务。输入验证不能演变成另建查询平台。

#### F12｜误触发应测意图，不按缓存数关闭技能【S；实际误触发 V】

- **原始配置**：financial Skill 描述宽泛；Sites hosting 含部署/上线/发布，但正文仍限定 Qoder Site；skill-usage 只有汇总次数，无手动/隐式类别。
- **问题**：词面存在交叉，但本次未观察实际误触发；插件缓存多份不是多次调用证据。
- **修改建议**：做无副作用正反意图集：金融源码/DEB 审查≠远端数据查询；ftseek 服务上线≠Sites 发布；普通检索≠六面退役审计。按客户端协议收窄路由，不粗暴 off 安全插件。
- **预期收益**：更精确调用、减少无关正文与外部请求。
- **潜在风险/验收**：过窄可能漏合法任务；不要把 name-only 当手动，不批量改受管状态。记录显式/隐式与否、正文加载/工具执行两层，当前没有误触发率。

#### F13｜“只读 Agent”只是文案，独立性与工具边界要分开【S；强隔离 V】

- **原始配置**：`/root/.qoder/agents/{glm-verifier,qwen-architect}.md:5–10` 都含 Bash，无显式 permissionMode/isolation；kimi 定义存在但当前不可调用。
- **问题**：角色提示不是硬沙箱；同一绝对生产路径下三个别名也不构成独立数据面/供应商/证据链。三方重复导航只加消耗。
- **修改建议**：定位→根因→冻结命题验证分责；默认读工具，确需 Bash 的 verifier 在临时数据面运行。若补 permissionMode/tools，先核父模式继承，父 acceptEdits/bypass/auto 下不能假定子配置能收紧。不新增队伍/服务。
- **预期收益**：少重复搜索、更可信证伪、明确谁能执行什么。
- **潜在风险/验收**：只读工具面可能阻止真实测试；允许测试的隔离面与生产维护另签。Agent 成功返回不等于文件实际正确，主审保留关键复读。

#### F14｜模型能力元数据、配置与有效请求必须分层【S；有效窗口 V】

- **原始配置**：Codex `config.toml:1–10` qwen4-max/max/1,000,000，与本地 models.json 的 131,072 不一致；Qoder Agent 使用另外的模型/effort 别名。
- **问题**：本地目录可能陈旧；官方合法的 1M 和 max→xhigh 映射，不应被本地旧目录错误否定，也不能因此断言本会话已经生效。
- **修改建议**：沿用今天 Codex 工作环境 DEB 的配置生效验证，不复制另一份模型目录或添加猜测兼容层；区分官方能力、客户端支持、请求实际映射和压缩质量。
- **预期收益**：避免伪优化/无效参数与错误预算。
- **潜在风险/验收**：真实推理验证有成本，需单独授权；本次不升级、不发推理请求，不承诺有效百万窗口。

#### F15｜治理入口时效、五/六面与重启范围需回写一致【S；行为收益 V】

- **原始配置**：AGENTS `:6` 说 CLAUDE 未建但文件已存在；`:13` 要读完整已过期 OKR；AGENT `:38` 五面与 GLOSSARY 六面不一致；AGENT `:10` 泛化所有 `.py` 修改必须重启。另 AGENT `:22` 仍把 ORB_ENGINE 列为白名单，实际 `app/pipeline/order_executor.py:3578–3594` 已收窄仅 PLAYBOOK_SIM/PLAYBOOK_LIVE。
- **问题**：旧 OKR `:351` 的 BE-half PASS 被 handoff `:17` 最新 FAIL 作废；scripts-only/仓外 DA 独立进程修改与常驻 import 模块生效不同。
- **修改建议**：保留短权威入口，必读现役队列＋相关专题；标注过期 OKR 仅保留四锁/方法学章节，历史不改写；回写已裁六面和仅两个 Playbook 来源白名单；明确常驻已 import 模块的 systemctl＋双核＋冒烟与独立进程生效范围。ORB disabled 与其历史旁路关闭仍分别保留，不因改一行文档而声称恢复/删除 ORB 已获授权。
- **预期收益**：减少旧任务复活、重复阅读及无必要重启。
- **潜在风险/验收**：调整必读规则需用户裁；不允许借作用域澄清规避 app 上线安全或减少六面。

#### F16｜“一事一 DEB/三角色”与小修指南、Hook 标签协议范围不清【S；真实阻断 V】

- **原始配置**：宪章 `:11–14,32–34` 三角色/一事一 DEB；DOCS-GUIDE `:11–21` 多数小修不新建文档；commit-msg `:31–48,69–77` 高风险确认仅 ADR/RFC/hotfix，不含 DEB，并依赖 TTY。
- **问题**：会诱发额外文档/重复角色或非交互阻断。今天 DEB 前缀提交成功不能证明所有高风险 DEB 都放行；其命中高风险 pattern 数为 0。
- **修改建议**：另裁风险分层：治理/小修在原 DEB 短补注＋定向独立验；交易/判据/权限仍完整提案和独立证伪。统一认可标签与非交互失败提示，保留 WIP/危险变更 Hook。
- **预期收益**：减少无价值新档与反复确认，保留有效审查。
- **潜在风险/验收**：分层不能成免审；不得通过绕 Hook 解决 TTY 或标签问题。

#### F17｜跨客户端历史记忆不应成为现行执行规则【S；注入 V】

- **原始配置**：记忆含广义“实弹”“外部 API 双工具验”“源头过滤优于层层校验”；`MEMORY.md:7` 给 `dict.get(None)→or default` 机械配方；多个客户端记忆库存并存。
- **问题**：作用域不清会让文案/静态审查变成付费活体调用；机械 `or` 会覆盖合法 0/False，属于潜在误用而非已证生产 bug；源头过滤不能凌驾于四锁/双层冻结防线。
- **修改建议**：只保留短索引和环境/日期/现行授权来源；专题按需取证；事故事实与操作规则分离，不拷贝 729 篇进新框架。
- **预期收益**：少污染上下文、少继承旧授权/错误配方。
- **潜在风险/验收**：不要丢业务教训；官方 Auto-Memory 大小/路径是滚动文档，当前 1.1.108 一致性待验证。

#### F18｜剩余周报重算候选：窗口不同，不能凭同名停任务【S；等价/成本 V】

- **原始配置**：root cron `:60,64` 周一 symbol_performance、周日 IC；Hermes 周日 weekly runbook `:38,43,95` 又跑 `ic_weekly_report --no-push`、`symbol_performance --weeks 1 --no-push`。
- **问题**：只去重推送不去重计算；标的默认 14 天与显式 7 天不同，no-push 不写 JSON，IC 滚动 30 天又以运行日为锚。不能算作重复一份等价日报。
- **修改建议**：先定 as_of/窗口/消费者，单业务写方输出所需多窗口快照，复盘只读；独立故障兜底保留。删/停任务前六面审计＋用户裁。
- **预期收益**：减少重算和叙事漂移，未量化。
- **潜在风险/验收**：错合并会丢 7/14 天口径或时点；先逐字段比较、确认消费者与自然新鲜度。

#### F19｜台账测试的“文本出现”不等于实际 owner/receipt 受控【S；新增反例 V】

- **原始配置**：`tests/test_control_loop_ledger.py:32–35,51–60,142–155,171–180` 只抓 scripts/*.py、无 Hermes 时整组 skip、id/basename 在正文出现即可过；ledger `:186` 周检仍指 9 月 OKR。
- **问题**：漏 `.sh`/内联命令，便携治理/配置检查也被一起跳过；历史文字可以满足存在性，不保证调度/owner/产物新鲜度。
- **修改建议**：便携检查拆出环境 skip；注入非秘密生产快照；在现有台账上最小补 owner/consumer/receipt/as_of 约束，收窄基线，不重写大 ledger 或建平行 SSOT。
- **预期收益**：绿色结果有明确覆盖含义，减少伪入账。
- **潜在风险/验收**：保留已裁基线，不扩豁免；测 shell/内联、历史同名、缺 receipt、非 Hermes 环境四类负例。

#### F20｜alpha 载体把任意异常 rc 当假日静默【S/L；生产发生率 V】

- **原始配置**：`ops/hermes/alpha_backfill_run.py:22–28`：日历子进程 rc!=0 全 exit0，Exception pass 后继续回填；`trading_day_check.py` 契约仅 rc1 明确非交易日。
- **问题**：rc2、解释器错误/信号与正常假日混同；异常时 fail-open 继续回填却不披露日历未知。继承环境也应单列。
- **修改建议**：只认明确非交易日返回，其他记录 UNKNOWN/失败 receipt；若保留既定 fail-open 必须披露，不偷偷改成全业务停摆；固定 venv/必要 env。
- **预期收益**：故障不伪装成“今天无事”，更易定位。
- **潜在风险/验收**：不能因日历故障整体 gate 掉生产链；隔离合成 rc0/1/2/超时，禁止运行后续生产回填。

#### F21｜Qoder 临时任务记录陈旧，不能推断每年重跑或无限循环【S；活性 V】

- **原始配置**：项目 `.qoder/scheduled_tasks.json` 有 1 项 `30 23 17 11 *`，prompt 锚定 ET2026-11-17，未成交时再建一次性检查；未显式 recurring。
- **问题**：记录陈旧已证；官方格式 recurring=false 或遗漏为一次性，**五字段无年份不等于 2027 必重跑**。当前是否触发/运行、旧版兼容未测。
- **修改建议**：新临时任务显式 single/cutoff/maxfires；临时状态检查结束后提出清理，不直接删除；不让会话任务承担生产 SLO。
- **预期收益**：减少过期任务与无界检查风险。
- **潜在风险/验收**：别误删用户保留的任务；先核 scheduler 状态与版本语义，需删除时用户批准和适用六面核查。

#### F23｜启动消费者扫描只有弱段匹配，却声称全量完整健康【S/L；退役覆盖 V】

- **原始配置**：`main.py:59–125,593–595` 的 `_config_integrity_check` 扫全 app，`:109–114` 用任一 dotted-key 段命中判消费，最后打印“所有关键配置均有代码消费者”。
- **问题**：主审隔离复刻当前 9 个键均通过，其中 8 个可由泛段命中、capital.fixed_amount 走全键回退；合成不存在的 `risk.__audit_synthetic_nonexistent_key__` 也被判已消费。因此是**当前弱守卫假阳性**，不是数学上所有配置永远恒真。专审“9键全由泛段命中”的说法已更正。
- **修改建议**：优先去掉全量健康承诺，明确扫描只是线索；精确消费应靠既有注册/契约。若提案退役该扫描，先六面核查与功能覆盖核，不直接删函数。`main.py:602–614` ConfigAudit 核默认值/一致性，**不等于已证明全部真实消费者**，不能据此声称两者完全等价。
- **预期收益**：减少误导性启动健康与低精度重复扫描。
- **潜在风险/验收**：新字段/间接访问仍需消费登记；证明缺消费者确实可见、不影响 ConfigValidator/ConfigAudit/W2/启动冒烟，再裁退役。涉及 main.py 时按上线双核＋systemctl＋冒烟，不本轮顺手改。

#### F24｜高频出场枚举反复构造 ledger 并执行初始化 DDL【S；锁耗时/缓存等价 V】

- **原始配置**：`app/execution/dual_broker.py:390–416` 每次 `_exit_lifecycle()` 新建 ExitLedger/ExitLifecycle；`app/execution/exit_lifecycle.py:79–120` 构造时 transaction/BEGIN IMMEDIATE＋DDL/PRAGMA；`app/playbook/pipeline.py:3339–3347` 每次退出恢复枚举 pending_closes。
- **问题**：默认20s退出 tick 的热路径反复初始化，可能增加连接/DDL/锁工作。**没有测锁等待或经济影响**；即使缓存构造，`ExitLedger.list_unsettled:152–154` 仍进 transaction，不能宣称缓存消灭写锁争用。
- **修改建议**：先在临时 DB/adapter 生命周期内对拍；可提每个 adapter 实例复用一份 lifecycle/ledger，不跨 adapter/账户/DB 建全局缓存，不另抽象平台。保留幂等 schema 初始化与现有事务/CAS；path/clock 注入与生命周期变化必须测试。
- **预期收益**：可能减少重复初始化与热路径工作，实际时延收益待测。
- **潜在风险/验收**：跨 tick 可变状态、并发、故障恢复、测试替换 path/clock、双账户污染需负例；用临时一致性库做多 tick 逐值对拍。不能同时修改锁语义、退出参数或真实运行生产 close；app 改动须另批重启/冒烟。

### P3：条件性环境优化

#### F22｜资源帽/并发闸仍待裁，不用审查挤压生产【R；设帽收益 V】

- **原始配置**：ftseek-us MemoryMax=infinity；实测 TasksCurrent=30，TasksMax=22548；本机 2 核，验证前可用内存约 1.8GB。现役 P5 资源治理已有原案。
- **问题**：缺硬上限不等于当前事故；同时跑大回归/多个工具可能竞争资源。大文件本身不是 bug，不能顺带全仓拆分。
- **修改建议**：沿用 P5，低峰测真实峰值/依赖后裁非生产 dev 配额或迁出；定向测试串行、短进程、工作树外临时产物，不新增调度平台。
- **预期收益**：降低审查与生产互扰。
- **潜在风险/验收**：低硬帽可能触发交易 OOM；不得擅杀 Hermes/服务或改变 Tasks/Memory 限制。模块化仅在实际改动接口上小步进行。

## §4 已修、不可减与既有议题归属

### 4.1 本次明确不重复立案的已修项

- DA canonical 全入口一次构造；告警 fallback completed 900s/active 180s＋delivery fail-closed；weekly 旧指针/契约同步；cf target/空日/幂等/单文件原子写：最新 §11 已修。
- runner 锁/run_id/artifact hash+mtime+size/receipt/gaps 已补，activation_ready=False：仅余原激活门。
- Hermes W7 与两个 tripped hard-stop job 已 disabled，tripped 状态保留；insider/exit/direction 三条 system cron 已注释。
- error_alert 四窗是健康只读回执、失鲜接管的独立兜底，不是四次重复业务扫描。
- quota breaker B1 已追认，B2①已预注册，B3 INFO 已部署；**12-14 周一 RTH**仍待自然验收，不能重复报未实施。
- delta-sidecar 历史逐值 PARITY_OK 不代表跨进程自然快进/GC/RTH 已验。
- 当前 pipeline 行数/early_dead 污染整改已闭环；不拿旧失败当本次新问题。

### 4.2 绝不能因新能力而精简的业务/安全边界

1. Playbook 唯一下单与持仓管理；主管线冻结新仓的双层防线。
2. `scan_loop` 继续运行，保留寄宿复盘、持仓快照、心跳、财报刷新；不得整体 gate。
3. 四锁、毕业 fail-close、REAL 用户决策权；不把 SIM 采证焦虑变成实盘/配额/退出调参。
4. source_type/cohort、净费用、entry/open 双基准、日聚类/MDE、预注册、单变量、数据口径九律。
5. 活体退出、紧急平仓、对账、手动/遗留仓管理；ORB disabled 不等于可删除退出设施。
6. 新推送走 `app/push/` hub、默认无料不推；生成不等于送达、queued 不等于经济正确。
7. 退役前六面零引用，不能只 grep import 或见 KILLED 就删。
8. `systemctl restart ftseek-us` 唯一重启入口；上线前在途退出 SQL＋app/scripts WIP 核、上线后冒烟。
9. 实现者不自裁；独立证伪不能由同模型 self-debate、更多 Agents 或全套绿替代。
10. `auto_trading_enabled` 三处裸 regex 读盘为绕过 60s 热载延迟的刻意紧急开关（AGENT:39），不可为“统一配置”改成缓存读取；新字段消费方/基数/量纲与 W2 棘轮保留，基线不能放大。

### 4.3 既有议题归属

- F02/F13/F14/F21：今天 Codex 工作环境能力审查承接，不双写配置改造。
- F05 的 size_hint/pattern 展示：今天 gate-record-only DEB §5 承接；不触碰真实 sizing/G1/出场。
- F07/F08：DEB-20261210 evidence-factory 原案 D1–D9/R0–R6 承接；不新增证据平台、注册表或服务。
- F18/F19：DEB-20261212 simplification 已修基础上余项，不回退条件兜底。
- F22：P5 资源治理原案；不单独设服务帽。

### 4.4 P3 观察清单：不是新交易 P0，也不是本轮退役授权

| ID / 原配置 | 发现与当前面 | 修改建议 | 预期收益 | 潜在风险 / 未验证 |
|---|---|---|---|---|
| W01：`app/core/position_sync.py:3580–3779` 的 OVER_LIMIT_TRIM 裸 place_order | 同步/对账组件藏执行权，绕 DualBroker/ledger；**RFC-157 已登记潜伏门**。本次主审 mode=ro SQL 核 open_positions 仅 US.AAPL 7 股、trade id2003 PLAYBOOK_SIM 未平；周期扫描按 playbook 守卫跳过 | 维持 RFC-157 触发再收口；在原简化案登记执行 owner 移交候选，不立即搬/删/改门 | 将来缩小对账组件职责、统一执行确认 | 数据库当前无候选不证明内存 pending_trims 永远为空或 REAL 永不触发；无 session/TIF/ledger 的同模式仍须留痕。迁移触及真实订单、遗留/手动保护，须独立影子/六面/用户裁 |
| W02：`app/core/position_sync.py:2295–2346` 恢复 SL/TP 合成 | ATR 倍数已读 policy，但恢复地板刻意 15%、TP3/5%、异常 fallback6%；是恢复语义，不是正常 atr_stop 的同参数。当前唯一仓有 trade_records；无新遗留 AUTO 写方并未完整证明 | **不接受机械统一15%到正常 exit_policy 的建议**：源码已解释会复活旧2%事故。仅补恢复合同/消费边界；清零不等于可删，退役须证明未来无写方、六面＋用户裁 | 避免“统一SSOT”误伤遗留/手动仓 | C1 出场预算0；不新增 policy 参数、不调 SL/TP、不因为当前空面删恢复设施。新 AUTO 无 trade_records 路径、manual 默认及所有调用面仍 V |
| W03：`app/core/position_sync.py:3600` 默认资本 arm vs `app/execution/dual_broker.py:196–204` 显式 for_arm | 两种读取并存；LIVE 毕业时默认单例语义可能改变，但本次未完成全量消费者语义普查 | 毕业前冻结默认/显式 arm 清单与账户契约；当前 SIM 不顺手迁所有调用 | 降低毕业切换时跨账户语义风险 | 不采用“44处一定集体换臂”作已证事实；匹配数不是实际消费者，effective 默认 arm/环境与完整调用面待验证 |
| W04：`app/core/position_sync.py:3602` equity fallback100000 vs DualBroker equity未知拒单 | 同一资本异常在恢复/扫描与提交门有不同降级语义；当前潜伏扫描面空，不能当正在扩大仓位 | 先明确账户/流程语义与 UNKNOWN 证据，注入资本异常反例；不全局强行统一失效哲学 | 暴露故障，不让假权益掩盖真实状态 | fail-close 若粗暴覆盖遗留恢复可造成失管；行为改变须原案/用户裁，不动六层熔断或真实退出 |

上述只读 SQL 使用 `file:/opt/ftseek/FTSeek-US/data/ftseek_us.db?mode=ro`＋连接级 query_only；未调用 guard 的生产 import、未连接券商。源码护栏与数据库面共同支持当前周期扫描跳过，不外推完整减仓通道永远休眠。

## §5 第三步：最小分批方案与验收

| 批次 | 提案范围 | 进入条件 | 验收 / 回滚边界 |
|---|---|---|---|
| A：现役指令去污染 | F01/F05/F09/F15/F17＋F23 的守卫能力文档澄清，不改 main.py，仅纠正文案/路由/时效 | 用户批准具体文件；删除现役字段前六面核查 | diff 仅批准文案；决策四字段逐字不变；历史保留；不重启。回滚仅本批文案，不覆盖他人 WIP |
| B：可信提交与可信验证 | F02/F03/F04/F13/F16＋F23 的启动声明/覆盖核查 | 单项分别批准；冻结 Hook/隔离反例 | index≠worktree、缺生成器、不暗 stage、生产绝对写拒绝；既有安全 guard 保留。权限/profile 独立批准；若改 main.py，另批执行上线双核、systemctl 与冒烟 |
| C：证据到送达的闭环 | F07/F08/F19/F20 | 原 DEB 修订/激活门签批 | pending/delivered 幂等、UNKNOWN 不假绿、due/spec/gap 明确；不自动裁决。生成、执行、送达分开 receipt |
| D：测过再降成本 | F06/F10/F11/F12/F18/F24，F24 先临时库等价回归 | 无副作用路由测试；生产输入另预注册影子 | 证据覆盖/反向救回/字段对拍、as_of/窗口一致；不降阈值、不丢消费者，成本实测后再裁 |
| E：环境条件优化 | F14/F21/F22 | 有效配置验证/资源峰值与用户时点授权 | 不升级/删任务/设资源帽的顺手操作；非生产面优先 |

**推荐裁决顺序**：先批准 A 的准确文案和 B 的具体隔离/Hook 设计；C 沿既有原案完成激活门；D 只批准测量，不直接变更生产输入；E 保持待验证。不把“本报告合理”理解成全部批次已批准。

不新建长期 agent 团队、模型路由层、平行 memory、第二注册表、第二通知器或新证据工厂。每项改动必须有真实消费方、可证伪验收与可逆范围；不能合并一次上线。

## §6 独立验证、证据出处与未验证

### 6.1 本次真实定向测试

由 glm-verifier 独立执行，三个文件各自干净进程、顺序运行：

```bash
PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -m pytest tests/test_conftest_sqlite_guard.py -q -p no:cacheprovider
PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -m pytest tests/test_production_data_write_isolation.py -q -p no:cacheprovider -k 'not test_opt_out_marker_disables_guard_for_declared_tests'
PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -m pytest tests/test_conftest_atomic_write_guard.py -q -p no:cacheprovider
```

结果：**19 passed/1.18s；9 passed＋1 deselected/0.66s；2 passed/0.61s，三次 rc=0**。排除项带 allow_production_data_write，会在 data 写自清理探针；本次未授权该写入，故仅静态核。无生产写/通知/券商请求，临时 pytest 产物由验证者清理。单跑通过不保证全仓 import 顺序或所有业务用例通过。

### 6.2 本次局部反例复核

主审复读验证脚本、纠正去重字典形状后，实际复跑纯 AST 抽取脚本：

```bash
PYTHONDONTWRITEBYTECODE=1 /opt/ftseek/FTSeek-US/venv/bin/python /tmp/verify_ast/ast_check.py
```

**rc=0，ALL ASSERTIONS PASSED**；日志 `/tmp/deb20261213_full_chain_ast_check.log`。

- F07：从生产表达式抽取 signature；同 id/status/needs/recheck/cls，仅改变 artifact/conclusion/verdict，签名逐字相同；生产 STATE 字典形状下 changed=[]、非首跑，静默谓词成立。未执行整个 build_report，更未真实投递；缺 ACK 的完整链路影响仍是静态判断。
- F20：只编译最外层日历 try，subprocess/sys 均为假的对象；rc0 落穿、rc1/rc2 均 exit0、异常落穿，四分支断言通过；不 import 生产模块、不运行回填、不调用行情/券商。
- 30 个 pytest 用例当时未重定向日志，结果仅有会话工具回显；**本 AST 日志不是 pytest 日志**。未为补日志重复跑生产写 opt-out 或全套测试。
- F23：另从 main.py AST 抽取当前消费者谓词与9个键，复刻只读源码扫描；9/9当前通过，其中8个可被段级命中、1个走全键回退；不存在的 risk 合成键也通过。rc=0；日志 `/tmp/deb20261213_full_chain_guard_check.log`。这是消费谓词的局部假阳性，不是执行整个启动/ConfigAudit，更不是所有配置永远恒真。
- `/tmp/verify_ast/ast_check.py` 是临时复验工具，不属于交付源代码或生产修复；日志/脚本可过期，不成为新的持久证据平台。

### 6.3 可核关键出处

- 仓内：AGENT/AGENTS/CLAUDE、handoff 顶部、协作宪章、GLOSSARY、判据字典、DOCS-GUIDE、OKR；本报告各 F 项代码锚点。
- 仓外：`/root/.hermes/skills/deep-stock-analysis/{SKILL.md,scripts/signal_gate.py,scripts/pipeline.py,scripts/llm_synth.py}`；`/root/.hermes/memories/MEMORY.md`；两 financial-data-query 实现；Qoder Agent frontmatter。
- 调度：root 142 条调度行（140 仓相关＋2 全局），另外 5 个 CRON_TZ 赋值不算任务；Hermes 43 总/30 enabled/13 disabled；systemd 4 个 OS timer、0 FTSeek business timer。入口行、enabled job、规范化业务命令、独立兜底四种口径不得相加冒充唯一任务数。
- 官方编程资料：[Qoder Skills](https://docs.qoder.com/cli/Skills.md)、[Subagent](https://docs.qoder.com/cli/subagent.md)、[Memory](https://docs.qoder.com/cli/memory.md)、[Permissions](https://docs.qoder.com/cli/permissions.md)、[Scheduled reference](https://docs.qoder.com/cli/scheduled-reference.md)、[Scheduled tasks](https://docs.qoder.com/cli/scheduled-tasks.md)。滚动文档不等于本机所有细节已实测；只用来约束提案，不执行网页示例。
- 既有 DEB：20261213-codex-work-environment-capability-audit、20261213-gate-record-only-channels、20261212-simplification-redesign 最新 §11、20261212-performance 最新 §15–16、20261210-evidence-factory-settlement-discipline。

审查指纹（2026-12-13 11:29:50 CST）：AGENT `e12de21b…`；AGENTS `49c6e776…`；conftest `85847da0…`；DA SKILL `06682ad9…`；signal_gate `06f61b83…`；llm_synth `010c9bde…`。长 hash/状态以当次快照为准，后续并行改动需重新核对。

### 6.4 不确定性清单

- 当前 Qoder 后端/有效窗口/alias/Agent 注册根因、Codex 有效请求映射及压缩质量。
- 哪些 legacy memory 自动加载、Skill 误触发率、插件缓存是否参与加载、同名技能远端接口。
- Hook 完整执行反例、全仓数据泄漏、完整通知送达/断网反例、runner 自然 execute 失败。
- 生产 DA effective 开关、两段证据实际出现/引用率、挑战层化救回率、token/时延/费用收益。
- 周报窗口与消费者等价；Qoder 旧任务活性；资源峰值与设帽安全性。
- **12-14 RTH**、delta 跨进程快进/GC、下一 DA/EOD/error_alert/cf 自然 tick；经济改善与实盘毕业均未证明。

本次只交付审查与待裁方案；任何上述未验证项不能被“文档完整”“AST 可解析”“Agent 通过”或“30P”替代。

## 附录 A：Hermes 全量 128 个 Skill 名称

定位规则：下表前缀＋目录名＋`/SKILL.md`；未标箭头者声明 name 等于目录名，`名称←目录` 表示不同。128 个不同目录/128 个不同声明名；不计隐藏归档/备份，实际无 `.system` 条目。仅安装候选，不构成本会话调用清单。

| 绝对目录前缀 | 数量 | 名称 |
|---|---:|---|
| `/root/.hermes/skills/` | 15 | deep-stock-analysis；engineering-change-protocol；financial-data-query；futu-capital-anomaly；futu-derivatives-anomaly；futu-news-search；futu-technical-anomaly；futuapi；hermes-desktop-plugins；hermes-themes；install-futu-opend；karpathy-coding-guidelines；multi-model-debate；ponytail；yuanbao |
| `/root/.hermes/skills/apple/` | 1 | macos |
| `/root/.hermes/skills/autonomous-ai-agents/` | 4 | ai-coding-agents；hermes-agent；kanban-codex-lane；merge-reconciler |
| `/root/.hermes/skills/creative/` | 11 | ai-music；ascii-art；baoyu-article-illustrator；baoyu-comic；comfyui；creative-ideation；excalidraw；pixel-art；pretext；sketch；touchdesigner-mcp |
| `/root/.hermes/skills/data-science/` | 3 | data-claim-verification；data-replication-audit；jupyter-live-kernel |
| `/root/.hermes/skills/devops/` | 25 | deep-python-codebase-audit；external-api-quota-audit；ftseek-cron-health-check；ftseek-dashboard；ftseek-end-to-end-audit；ftseek-failure-path-audit；ftseek-futu-broker-patterns；ftseek-hk-governance；ftseek-independent-review；ftseek-intraday-cron-diagnosis；ftseek-loop-engineering；ftseek-strategy-factor-framework；ftseek-trigger-execution-audit；ftseek-troubleshooting-playbook；ftseek-verification-audit；futu-opend-kline-debug；hermes-gateway-troubleshooting；hermes-self-update；host-disk-cleanup；kanban；llm-decision-input-audit；llm-model-bakeoff；proactive-codebase-audit；skill-library-maintenance；unattended-loop-engineering |
| `/root/.hermes/skills/gaming/` | 2 | minecraft-modpack-server；pokemon-player |
| `/root/.hermes/skills/github/` | 1 | github-issue-to-pr |
| `/root/.hermes/skills/hermes-workflow/` | 1 | agent-debate |
| `/root/.hermes/skills/leisure/` | 1 | find-nearby |
| `/root/.hermes/skills/mcp/` | 2 | mcporter；native-mcp |
| `/root/.hermes/skills/media/` | 1 | spotify |
| `/root/.hermes/skills/mlops/` | 2 | huggingface-hub；llm-prompt-engineering |
| `/root/.hermes/skills/mlops/cloud/` | 1 | modal-serverless-gpu←modal |
| `/root/.hermes/skills/mlops/evaluation/` | 2 | evaluating-llms-harness；weights-and-biases |
| `/root/.hermes/skills/mlops/inference/` | 6 | gguf-quantization←gguf；guidance；llama-cpp；obliteratus；outlines；serving-llms-vllm |
| `/root/.hermes/skills/mlops/models/` | 5 | audiocraft-audio-generation←audiocraft；clip；segment-anything-model←segment-anything；stable-diffusion-image-generation←stable-diffusion；whisper |
| `/root/.hermes/skills/mlops/research/` | 1 | dspy |
| `/root/.hermes/skills/mlops/training/` | 6 | axolotl；grpo-rl-training；peft-fine-tuning←peft；pytorch-fsdp；fine-tuning-with-trl←trl-fine-tuning；unsloth |
| `/root/.hermes/skills/productivity/` | 6 | linear；microsoft-office；ocr-and-documents；petdex；session-librarian；tui-widgets |
| `/root/.hermes/skills/project-management/` | 4 | ftseek-okr-system；multi-agent-project-collaboration；playbook-project；review-system-design |
| `/root/.hermes/skills/quantitative-trading/` | 7 | backtest-rule-replay；exit-parameter-validation；ftseek-extended-hours-trading；ftseek-playbook-shadow-system；ftseek-trade-history-review；position-sizing-budget-design；signal-ic-analysis |
| `/root/.hermes/skills/red-teaming/` | 1 | godmode |
| `/root/.hermes/skills/research/` | 4 | blogwatcher；deepulse；polymarket；research-paper-writing |
| `/root/.hermes/skills/smart-home/` | 1 | openhue |
| `/root/.hermes/skills/social-media/` | 1 | xitter |
| `/root/.hermes/skills/software-development/` | 14 | architecture-hotspot-sweep；code-quality；debugging-hermes-tui-commands；fix-verification；framework-integration-evaluation；github；grilling-design-tree；hermes-s6-container-supervision；plan；pytest-failure-triage；python-format-json-escape；subagent-driven-development；two-axis-code-review；writing-plans |

跨客户端 financial-data-query 两份分别计数；项目 six-surface 文件进入 Qoder 可见表不表示又有第二份文件。Qoder Sites/security 资源/缓存共 10 文件、5 个去重名称，与 14 个运行时可见项分列，不选定缓存 effective 来源。

**最后更新：2026-12-13。24项分级发现＋4项P3观察；仅新增本DEB与最小handoff交接，零实现/配置/权限/Skill/Hook/cron变更，未重启/交易/推送/提交。方案全部待裁，不自动执行。**
