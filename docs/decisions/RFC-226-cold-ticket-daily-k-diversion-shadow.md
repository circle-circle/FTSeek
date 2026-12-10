---
title: RFC-226 冷票基准宇宙日K分流 · 三选项取舍与影子先行（r1 修订版 · 待用户裁决）
status: draft
module: cross
related_code: scripts/refresh_daily_bars.py, app/data/daily_bar_cohort.py, app/data/twelvedata_provider.py, app/data/market_data_router.py, scripts/verdict_outcomes_ledger.py
tags: [data, quota, benchmark, shadow, prereg]
updated: 2026-12-10
---

# RFC-226: 冷票基准宇宙日K分流 · TD备用源 / 轮换子集 / censored 三选项取舍 ＋ 影子先行（r1 修订版 · 待用户裁决）

> **状态**：**draft · r1 修订版 · 待用户裁决**。批0 = 纯 `.md`（12-09 起草＋12-10 按 DEB §18.3 修订清单修订），**零生产改动**（无 code/config/cron/env/注册表改动，未 commit）。起草/修订 ≠ 实施 ≠ 分流成立；影子采集与生产接线均须签批后另批。
> **日期**：2026-12-09 起草；2026-12-10 r1 修订（逐项回应 §17.2/§17.4 全部阻断项，映射见 §8）
> **承接**：`DEB-20261209-full-chain-no-fill-and-data-quota-audit.md` **§10.4**（容量决策点＝基准宇宙冷票源/频率）＋ **§14**（额度活体 300/300）＋ **§15**（404 来源/分层：有优先级、无分流）＋ **§17/§18**（两轮独立复核 NEEDS_REVISION，r1 即按其 §18.3 修订清单修订）＋ **§19.3**（12-10 PDD 持仓日K饥饿反噬 canary 结算）。
> **取代关系**：不取代任何现役 RFC。A批活跃 cohort 优先（12-09 13:05 已部署）保留不动；本 RFC 处理 A批**未做**的「分流/降频」段。
> **变更类型**：数据面容量治理 ＋ **潜在度量口径变更**（选项 B/C 改变基准组成/定义）。**非交易门变更**；任何生产接线须过影子门后**另立 RFC ＋ 用户裁**（一次一变量）。

---

## 0. 用户裁向记录（2026-12-09）

1. 用户问「为什么拉取 404 票全量日K？是否有筛选范围和重点？」→ 已只读核查并答（DEB §15）：404＝历史累积缓存文件数，非 curated 交易宇宙；冷票有真实基准消费，不是纯浪费；现状＝有优先级、无分流。
2. 用户「要」＝ **批准起草本待裁方案**（冷票日K分流：TD 备用源 vs 降频 vs censored 取舍 ＋ 复权一致性验证 ＋ 一次一变量影子先行）。
3. **治理边界（钉死）**：「批准起草」≠「批准分流」≠「批准改基准口径」。三选项的取舍、影子预注册阈值、KR4 编额路由、生产接线，全部仍待用户逐项裁决；agent 不自动实施任何一项。
4. **复核与修订（r1）**：12-09 两轮独立复核判 `NEEDS_REVISION`（DEB §17/§18；当时用户仅令复查，原文未动）。12-10 用户「按建议执行合理根源优化方案」＋复核报告建议 F3「走 RFC-226 修订」⇒ 按 DEB §18.3 修订清单执行**纯 .md 修订**（本 r1，逐项映射见 §8）。**修订≠签批**：取舍/阈值/KR4/批1批2 仍全部待裁。

## 1. 问题与事实基线（全部已实测，代码锚点可复跑）

### 1.1 结构性 mismatch：404 全量 × 300 槽共享池

- `data/replay_bars_daily/US_*.json` 实测 **404 个文件**＝历史累积（110→281→404，约 20 个研究/shadow/backtest 脚本陆续写入），**不是交易名单**。`refresh_daily_bars.py::do_refresh` **L210** `glob("US_*.json")` 刷全部缓存文件。
- Futu 历史K线额度 **300/300 已耗尽**（12-09 15:47 CST 活体 `get_history_kl_quota`，零槽消耗探测；明细 `/tmp/futu_kl_quota_detail_20261209.json`）。cap＝**账户档位函数**（官方 api-authority；9-30 曾 1000），**SIM/本仓 config 不可提升**；释放＝首次占用＋7×24h，`requestTime`＝最后访问非首次 ⇒ 精确排程不可知，估 bulk ~12-15 起。
- 日K与分钟K**共享同一额度池**（12-08 06:11 pangan 一分钟 263 槽为最大单一消费方）。404 全量刷新＋分钟K宇宙共享 300 池 ⇒ 冷票饥饿是**结构性**，非单点 bug。
- A批（12-09 13:05 部署）`_prioritize_daily_files` **L191** ＋ `app/data/daily_bar_cohort.py`：POSITION=0 → MANUAL=1 → 未过期 PLAN/SCAN/INTRADAY_ALERT=2 → 冷票=99。**只排序、不排除**：仍扫全 404，冷票到达时照样发 `request_history_kline`（有槽耗槽/无槽被拒）。优先级只助稀缺槽分配，**不创造容量、不减少冷票扫描量**。

### 1.2 冷票的真实用途＝研究基准（不是下单必需，也不是纯浪费）

- 今日实测分层：404 文件中 **364 个不在活跃池**（冷票）；活跃池 **44**（POSITION 3＋MANUAL 20＋当日 PLAN/SCAN/INTRADAY 21）；**4 个活跃名连 replay 文件都没有**（refresh 只刷已有文件 ⇒ 这 4 名是相邻缺口，见 §6 边界）。真 7 日 selected=**80**（DEB §9.1）。
- 冷票消费方：`scripts/verdict_outcomes_ledger.py` **L614** `load_bars_daily()`（symbols=None 读全部）→ **L215** `class Universe`「同窗口全宇宙等权均值（n≥20 才算）」→ **L18/L26** 选择力 `excess_dir = sign(方向) × (标的收益 − 全宇宙均值)`。
- ⇒ **砍冷票名单 = 砍基准样本**，不是免费午餐。分流方案必须先回答「基准怎么办」。

### 1.3 度量完整性关键事实：滞后冷票会被**静默剔出当日基准**

- `Universe.daily_ret(day, horizon, min_names=20)`（L240 起）：对**当日有 bar 的票**等权均值，`if not days ... continue` ⇒ 冷票若滞后/缺当日 bar，**自动被排除出当日均值**，无任何标记。
- ⇒ 降频或 censored 冷票会**改变基准均值的样本组成**（趋向热池）：「相对大盘」悄悄变成「相对热池」，`excess_dir` 引入**选择偏差**。`min_names=20` 地板仍会过（活跃 44/selected 80 ≥20，不会返回 None），**但口径已经变了**——这不是「换源」，是**判据口径变更**。
- 先例警示：C10 日K按字母序取数撞额度墙 ⇒ 521/902 偏大盘子集（市值中位 42B vs 缺失 23B），已登记为偏差声明。基准组成偏移是同族风险，须影子量化，不得拍脑袋说「影响不大」。

### 1.4 TD 备用源能力（已核代码；一处对前轮会话笔记的勘误）

- **勘误**：前轮会话笔记称「TD 只返回指标 dict，分流需新写 raw-bar adapter」——**不成立**。`app/data/twelvedata_provider.py` **L369** `get_daily_bars(symbol, count=30)` **已存在**：返回原始 bar 列表 `[{time, open, high, low, close, volume}]`，升序、time 归一化 `YYYY-MM-DD`、`outputsize=max(count,30)`、1 credit/票、内存缓存 60min。`app/data/market_data_router.py` **L216** `get_daily_bars` 已有 **Futu LV3 → TD fallback** 链（Finnhub `/stock/candle` 免费版 403，不能作日线 fallback；RFC-176 symbol 单键缓存＋60 根地板）。
- **真正的缺口**（不是 raw adapter）：
  1. **存储面不通**：provider/router 缓存是**内存 60min TTL**，而 Universe 读的是 `replay_bars_daily` **JSON 持久存储**。分流需要一个 **scripts-only 的增量 merge 写路径**（TD 最近窗 bar → replay 缓存尾段），现不存在。
  2. **复权口径不一致风险（未实测）**：Futu refresh 用 `AuType.QFQ`（前复权，分红＋拆股；L254），且 refresh 只追加尾行、全序列 QFQ 重基线是已知独立任务（脚本头注 L12-13）。TD 请求**无 adjust 参数**（L395-400/L521-527），默认复权口径（拆股/分红处理）**未实测**⇒ 把 TD 尾行静默 merge 进 QFQ 序列，可能在分红/拆股事件处产生**序列内口径断裂**。DEB §8.3/§14.5 已登记「TD 复权未抽样」。**一致性未过门前，禁止写生产 replay。**
  3. **容量与排程（r1 按 §17.2.7/§17.4.3/§17.4.5 修订）**：TD 免费 **8 credits/min**（provider L43，7.5s/credit）＋ **800 次/天**（`scripts/api_limit_monitor.py` L60）。364 冷票×1 credit ≈ **46 分钟/天**，800 内可容但**与其他 TD 消费方共享**（12-09 实测已用 47/800，`data/api_limit_state.json`）。四个硬约束：①8/min 令牌桶是 **provider 实例内状态**（L47-82/L99-114），跨进程不共享；②共享账本按**宿主机 CST 日**重置（L212-225），TD 服务端重置时区**未核**，不得把 47/800 当完整 ET 日余量；③耗尽 800 触发 `_switch_to_finnhub` **全进程共享开关**（L341-355），而 Finnhub 日线 candle 免费版 403 ⇒ **生产 Router 日线 fallback 同时失效**——影子/分流消耗的是生产共用预算，不是无生产影响，须硬预留交易 fallback 余量；④记账在成功解析后（provider ~L404），**无请求前原子预留**，预算须按尝试次数计并防并发超额。**窗口勘误（§17.4.5）**：raw `get_daily_bars` 默认 **count=30**（L369，outputsize=max(count,30)），「~60 根」是 Router 地板/get_time_series 口径，raw 路径须**显式 count**。TD 窗**不能替换 5 年历史**，只能增量 merge。

## 2. 三选项取舍（提案 · 全部待裁）

| 维度 | **A：TD 备用源**（冷票走 TD，Futu 300 槽专供交易必需） | **B：轮换子集＋其余 censored**（r1 重述；原「周更÷5」容量声称**已撤回**） | **C：显式 censored**（冷票剔除＋标记，基准改「活跃宇宙均值」） |
|---|---|---|---|
| 基准组成 | **不变**（冷票保持日新鲜）⇒ 唯一保口径选项，**前提是复权一致＋全量覆盖**（§17.2.4） | 偏移：轮换子集外冷票被 `daily_ret` 剔除 ⇒ 组成趋向热池＋轮换子集 | 偏移且**显式承认**：基准定义改为活跃宇宙 |
| 度量风险 | 复权断裂风险（§1.4），须 S1 **修正后**验收（§3.1） | `excess_dir` 选择偏差，须 S2 as-of/final 双读数量化 | 同 B 偏差；**历史 excess_dir 与新口径不可混算**（九律#2，须 point-in-time cohort 分段） |
| 容量账 | **日K refresh 需求** 404→~44/80（**仅此口径，非全账户 Futu 总需求**，§17.2.8）；全账户容量须按全消费方 7 日 distinct 台账验证（quota detail 分区：replay_only 11／1m_only 2／both 19／neither **268**，§18.2 勘误）；TD +364 credits/天（800 共享池内，~46min，须硬预留生产 fallback 余量） | **÷5 撤回（§17.2.1）**：租约按 user+symbol distinct、首次占用 7×24h、重读不续期 ⇒ 364 冷票周更在任一滚动 7 天窗仍需 **364 distinct 槽**。重述后容量＝每滚动 7 日窗仅刷 **K 个 distinct 冷票**（K＝300 − 全消费方非冷票 7 日 distinct 需求 − 安全余量，**须实测，当前可能≈0**），其余显式 censored ⇒ 容量有界但**不是容量根治** | Futu 槽需求最小；零外部依赖 |
| 实现面 | merge writer＋复权校验/修正层＋**sidecar 血缘**（不得加第 6 列，§4.1）＋冷热迁移/单写方锁/原子 merge；**若修正需 TD adjust 透传则涉 app/ 改动，不再纯 scripts-only**（§17.2.6） | 轮换子集门＋censored 标记＋基准口径修订（治理同 C） | 基准口径修订＋`ADJUDICATED-CRITERIA` 同步＋censored 标记落库 |
| 治理性质 | 换源（口径不变时）＝数据面变更 | **判据口径变更**（组成偏移）⇒ 须判据字典同步＋用户裁 | **判据口径变更**（定义改变）⇒ 须判据字典同步＋用户裁 |
| 未验前提 | TD 复权一致性（修正后）、TD 全量覆盖/缺口桥接、TD 实际可用容量、merge 正确性 | K 的可测剩余容量、偏差幅度、point-in-time cohort 可重建性 | 偏差幅度、point-in-time cohort 可重建性、历史样本分段处置 |

**共同结论（r1）**：B 重述后与 C 同族——B/C 都不是「省槽小技巧」，是**改变选择力度量的基准**；A 不是「接根线」，是**带复权校验＋全量覆盖验证的换源**。三者都须影子先行量化，不得直接生产接线。若 S1 证伪 TD 一致性（或覆盖不足 INSUFFICIENT）且 S2 证伪 B/C 偏差可容忍性 ⇒ 正解回到**外部账户档位恢复**（§14.4 杠杆①，用户动作），agent 不造第四选项。

## 3. 推荐路径：影子先行（record-only，两臂量化，预注册读前写死）

> 范式镜像现役 `overnight_gap_budget_shadow` / `playbook_event_risk_shadow`：cron 自动采样＋record-only＋预注册常量读前写死＋样本门∧ET 日门或死线结算＋**零下单/零交易DB写/零推送/零模型券商调用**＋回滚＝注释 cron＋.env 置 0（无需重启）＋生产接线须过门后另立 RFC＋用户裁。

### 3.1 S1 臂：TD vs Futu 复权/价格一致性（r1 按 §17.2.3/§17.2.4/§17.4.1/§17.4.5/§17.4.6 重写）

- **单源钉死（§17.4.1）**：TD 侧**直调 `TwelveDataProvider.get_daily_bars`，禁经 Router**（Router 恒先 Futu，有槽时形成「Futu 对 Futu」零差伪 PASS 且耗槽）；采集器断言实际来源=TD＋`API_LIMIT_MONITOR_ENABLED=True`（防导入失败后无门无记账，§17.4.7）。Futu 侧真值＝该票 `replay_bars_daily` **既有历史 bar**（零新 Futu 请求、零槽消耗）。
- **显式 count（§17.4.5）**：raw 默认 count=30，本臂**显式 count=60（提案）**；缓存末日早于 TD 窗的票（实测最旧 SKYT 07-30 等）30/60 根可零重叠 ⇒ **单列 `non_bridgeable/censored`，不计入 60 票门**，不得让新鲜票独自凑门。
- 抽样（提案）：冷票**固定种子随机 ≥60 唯一可桥接票**＋活跃对照 ≥10 票（缓存新鲜者）；每票重叠日 ≥5（提案）；不预设公司行动清单，大差异票-日事后逐例归因（拆股/分红/源错误/其他），归因规则预注册。
- **主读数去重（§17.2.3）**：按唯一 `(symbol,date)` 计；重复拉取只作稳定性副读数。读数＝逐重叠日 `|Δclose|/close` 分布（中位/p99/超阈率，**按 tick-size 分层**防低价票 p99 敏感）＋>50bps 票-日占比＋归因完备率＋open 副读数；**另比 eod/t1/t3 收益差（统一交易日历）与 Universe 均值/excess_dir 符号影响**（只读重算，不写交易 DB），不只比 OHLC 价位。
- **修正后验收（§17.2.3，替代原「除外」口径）**：公司行动大差异须**应用预注册修正后再计残差**——修正层正确性本身是验收对象，不再「除外后只证普通日」。事件覆盖门：窗内公司行动事件 **≥5（提案）** ∧ 修正成功率 **100%**；排除率上限：被排除/修正票-日占总票-日 **≤10%（提案）**；事件不足 ⇒ **INSUFFICIENT，不得判 A 可行**。
- **预注册门（提案值，签批即冻结，改＝重裁）**：修正后残差 p99 ≤5bps ∧ >50bps 票-日占比 ≤0.5% ∧ 归因完备率 100% ∧ 残差唯一票-日 **n≥600（提案）** ∧ **日聚类 95% CI 上界 ≤5bps（等价判据，MDE 进门；点估计过阈≠统计等价，§17.4.6）** ⇒ S1 PASS（A 可议，修正层生产化另批）；任一不满足 ⇒ FAIL；覆盖/事件/样本不足 ⇒ INSUFFICIENT（留档不复活）。
- **缺数显式化（§17.2.4）**：TD 无效票、零重叠窗、超限停采日、单日缺失均入 `INSUFFICIENT/censored` 台账，**不得从分母消失**。
- **TD 预算硬限（§17.2.7/§17.4.3）**：≤70 credits/天**按尝试次数计**（请求前原子预留＋单进程 flock，防并发超额；provider 记账在成功后，不可依赖）；共享账本余量 **<200 credits（生产 fallback 硬预留，提案）**当日停采不补；日界＝共享账本 CST 日（TD 服务端重置时区未核，保守余量兜底）；是否独立 TD key 由用户另裁。
- 样本门（提案）：**≥60 唯一可桥接冷票 ∧ ≥10 ET 日 ∧ 唯一票-日 ≥600 ∧ 公司行动事件 ≥5**；任一不足 ⇒ INSUFFICIENT。

### 3.2 S2 臂：轮换/censored 的基准组成与偏差（r1 按 §17.2.2/§17.2.5/§17.4.4/§17.4.7/§18.2.3 重写；纯本地，零 API）

- **一次性只读重算（§18.2.3 采纳）**：在**覆盖合格历史窗**（如 2026-11 全月 20 交易日×399 文件；**排除 degraded 日**，如 12-08 仅 30/404）上重算，**不必先攒 20 个新 ET 日**；「既有 replay as-is＝全量基线」只在覆盖合格日成立。
- **统一交易日历（§17.2.2）**：t1/t3 horizon 用统一交易日历固定，**不用 `_nth_trading_day` 的「该票自身现有 bar」语义**（删中间日会把 t1/t3 拉成下周/三周）。
- **as-of/final 双读数（§17.2.2）**：真实 refresh 从缓存末日拉到当天 merge 整段缺口＋台账 `INSERT OR REPLACE` 回补 ⇒ 每臂分别报「当时可见 as-of」（verdict 时点可见 bar，忠实模拟缺口与回填前可见性）与「回填后 final」两套读数，不得只报其一。
- 臂定义（r1）：基线＝覆盖合格日全量基准；**B 臂＝轮换子集＋其余 censored**（每滚动 7 日窗仅 K 票有新鲜 bar，其余被 `continue` 剔除，忠实模拟现状代码行为）；C 臂＝冷票全剔（活跃宇宙均值）。**每臂新建 `Universe` 实例**（防 `_cache_daily` 跨臂污染，§17.4.7）。
- **C 历史 cohort＝point-in-time（§17.2.5）**：逐日重建当日活跃池，**不得用当前池倒填过去**（pool `save()` 截断重写无历史快照）；无法重建 ⇒ **`DESIGN_INCOMPLETE`，不做容差 PASS**。
- **断供日 None 显式化（§17.4.4）**：活跃有 bar 票 <min_names=20 的日子（如 12-08 仅 11 名）C 臂返回 None ⇒ 记 **INSUFFICIENT 计入样本门分母**，不得静默剔除；「活跃44/selected80⇒地板仍过」不适用断供日。
- 读数（提案）：逐日 Δ基准均值（bps，B/C×as-of/final 各一）＋组成 n 分布＋近期 verdict 行 `excess_dir` **符号翻转率**（只读重算，不写交易 DB；分母＝可判日，INSUFFICIENT 日单列）；按日聚类报值＋MDE（九律#9，禁 pooled t）。
- **预注册门（提案值）**：|Δ基准| 日聚类均值 ≤2bps ∧ **95% CI 上界 ≤2bps（等价判据）** ∧ excess_dir 符号翻转率 ≤1% ⇒ 该臂偏差可容忍（B/C 可议，口径修订另批）；否则该臂 FAIL；覆盖/cohort 不足 ⇒ INSUFFICIENT/DESIGN_INCOMPLETE。**min_names=20 地板通过≠口径未变**，读数必须带组成报告。
- 样本门（提案）：**≥20 个覆盖合格 ET 交易日**（历史窗即可，覆盖 ≥2 个完整轮换周期）；B/C 臂另须 point-in-time cohort 可重建。

### 3.3 影子纪律与注册（签批后批1，本批不做）

- 死线（提案）：**2027-01-31**（对齐现役影子）；到期无结论自动 KILLED，不无限期观测、不 retroactive 延长。
- 产物：`data/shadow/cold_ticket_k_diversion/{latest.json,samples.jsonl}`；env 开关 `COLD_TICKET_K_DIVERSION_SHADOW` 缺省 false；**cron（r1 提案）`30 6 * * 2-6` CST**——在 watchdog `25 6` 之后、RFC-188 结算 `39 6` 之前，**避开 verdict `10 6`**（原 06:10 提案与 verdict 撞车且早于 watchdog，「06:25 之后」表述自相矛盾，已撤回，§17.2.7）；S1 ~70 credits×7.5s≈9min，06:39/06:43/06:56 结算为本地计算无 TD 争用；独立 `flock`＋`timeout 900`（不接入 refresh 的 timeout 900 进程）。S2 为一次性只读重算，**无需 cron**。回滚＝注释 cron＋.env 置 0，每轮现读无需重启。
- 预注册常量（RULE_VERSION/阈值/样本门）写死在采集器＋契约测试钉死（镜像 `prereg-20261208-v1` 范式）；**读数前冻结**。
- **KR4 编额路由（须用户裁）**：现役 ~40 活跃实验已超编（RFC-220 §5.1 临时豁免先例）。本影子注册进 `app/playbook/shadow_registry.py` 前，用户须裁**豁免编额**或**腾位**；agent 不自动注册、不自动退役任何现役项。
- 到期结算入注册表（军规：判据 FAIL ≠ 采集自动停，先查消费方再动 cron）；零推送，结算状态变化若需推送须走 `app/push/` hub 另批。

## 4. 签批后实施分批（一次一变量，本批＝批0）

| 批 | 内容 | 门 |
|---|---|---|
| **批0（已完成）** | 纯 RFC 草案（12-09）＋r1 修订（12-10，按 DEB §18.3 清单）＋落档指针 | 用户「要」＝已批准起草；12-10「按建议执行合理根源优化方案」＝已执行修订（纯 .md）；**取舍/阈值/KR4/批1批2 仍待裁** |
| 批1 | 影子采集器（scripts-only）＋预注册常量＋契约测试＋注册表项＋cron＋env flag；S1 直调 TD 单源＋尝试计数硬限＋生产余量预留；S2 一次性只读重算 | 用户签批本 RFC §3（r1）阈值＋KR4 路由裁；TD 调用走既有限速门＋§3.1 预算硬限 |
| 批2 | **生产分流**（三选一，单变量）：A＝merge writer＋sidecar 血缘＋复权修正层＋冷热迁移/单写方锁/原子 merge＋全量覆盖验证（§4.1）／B＝轮换子集门＋censored 标记＋口径修订／C＝censored 标记＋基准口径修订＋`ADJUDICATED-CRITERIA` 同步＋point-in-time cohort 分段 | S1/S2 对应门 PASS（INSUFFICIENT≠PASS）＋**另立 RFC＋用户裁**；B/C 还须判据字典修订裁；**A 若需 TD adjust 透传则涉 app/ 改动＋重启治理，不再纯 scripts-only**（§17.2.6） |

### 4.1 A 选项工程设计要点（r1 新增，§17.2.6/§17.4.2/§17.4.7；批2 前置，未实施）

1. **血缘＝sidecar／版本化 schema，不得加第 6 列**：`historical_robustness_check.py` L96/L136-137 精确五元解包；refresh 新行五元组整文件 merge 重写会丢同日 source；实测 COCO/LSCC/QQQ/TSCO 已 5/6 列混排。须先普查位置索引/定长解包消费方，再定 sidecar（每票 source/adjust 元数据独立文件）或版本化 schema。
2. **冷热迁移**：活跃池每日变化，冷→热/热→冷会在同一 replay 文件交替写 Futu/TD ⇒ 须定义迁移时复权基线重对齐规则＋**单写方锁（flock）＋原子 merge（tmp+rename）**。
3. **路由读坏 fail-close**：pool `save()` 为截断重写（非原子，`app/utils/daily_active_pool.py` L199-211）⇒ 成员路由读坏须 fail-close/重试，**不得沿用 refresh 排序的「回退字母序」**（防瞬间全走 TD 或全走 Futu）。
4. **全量覆盖验证（§17.2.4）**：生产 A 须先验证**全部拟分流名**的 TD 覆盖与缺口桥接能力；TD 失败时不得静默缩基准（否则与「A 保组成」矛盾）。
5. **独立排程与依赖**：364 票≈46min，不接入 refresh `timeout 900`；独立锁/超时；verdict 依赖＝分流完成后再跑（或 verdict 显式读 as-of 标记）。
6. **TD 预算**：生产硬限＋交易 fallback 余量预留（同 §3.1 机制）；800 耗尽全进程切 Finnhub 的反噬（§1.4）须在容量账中显式扣除。

**明确不做**：不砍 404 名单（冷票有真实基准消费）；不放宽任何交易门/新鲜度容差；不动四锁（AUTO_TRADE_ACCOUNT=sim / ALLOW_REAL_TRADING=false / futu_simulate / 毕业门 fail-close）；不 retroactive 改写历史 `excess_dir`；不在 remain=0 期间宣称容量恢复；不绕 `should_use_twelvedata()`/provider 限速门；不为影子新占 Futu 槽。

## 5. 与「今晚正常交易」的关系（诚实边界）

- **本节事实为 12-09 as-of（r1 注）**：33 活跃名 12-08 日K缺口（replay 0/33、provider 5/33）是额度外部约束，分流是**中期容量治理**，不是救急。
- **12-10 现状更新（DEB §19.1/§19.3）**：required cohort 43 ⇒ 9 fresh/34 stale（symbol×store 对 37→56→**70** 持续恶化）；**PDD 新持仓不在 7 日租约 ⇒ quota-blocked，日K停 12-07**，并直接反噬 RFC-225 PDD2014 canary 结算（需 12-10 bar）。A批优先排序只助稀缺槽分配，不创造容量。**r1 修订同样不解决当前饥饿**；额度释放估 ~12-15（外部档位约束）。
- 今晚救急杠杆只有：①外部账户档位恢复（用户动作，agent 无权限）；②零历史额度 `subscribe(K_DAY)+get_cur_kline` 路径（订阅额度/根数/复权前提**未实测**，未验前不接线，另批）。抬 SIM 预算（已 5%→10%）**不解决日K饥饿**。
- 4 个活跃名无 replay 文件＝相邻缺口（refresh 只刷已有文件），分流不修这个；如需修，另批（一次一变量）。

## 6. agent 不做清单

不自动实施分流/轮换/censored（r1 修订≠批准）；不自动注册影子（KR4 路由未裁）；不改 `ADJUDICATED-CRITERIA`（B/C 口径修订须用户裁）；不写生产 replay（S1 未过门）；不宣称 TD 复权一致/偏差可容忍（未实测）；不触碰他人 WIP（CONTROL-LOOP-LEDGER、DEB-20261204/1205 追加段、obsidian_vault、3 个未归属 probe）；不重启服务（本批纯 .md）；不推送。

## 7. 凭据 / 验证 / 未验证 / 回滚

- **凭据**：本 RFC（纯 `.md`，untracked）12-09 起草＋12-10 r1 修订＋ handoff 条目＋ DEB §16/§17/§18/§19.5 指针。HEAD 基点 `18fad802c`；r1 修订轮零 code/config/cron/env/注册表改动、未重启、未 commit（app/scripts 仅既有他人/前批 WIP＋F1-b 报告脚本，本 RFC 修订未碰）。
- **验证（可复跑）**：
  - 额度：`PYTHONPATH=. ./venv/bin/python -c "from futu import OpenQuoteContext; c=OpenQuoteContext('127.0.0.1',11111); print(c.get_history_kl_quota(True)); c.close()"`（零槽消耗）。
  - 分层：`ls data/replay_bars_daily/US_*.json | wc -l`=404；活跃池 44/冷票 364/4 活跃名无文件（`data/daily_active_pool.json` × 文件集差集，只读）。
  - TD 用量：`data/api_limit_state.json`（今日 47/800，current_source=twelvedata）。
  - 代码锚点：refresh L191/L210/L254（QFQ）；cohort `active_bar_cohort`；verdict L18/L26/L189/L215/L240/L614；TD provider L43/L369/L503（无 adjust 参数）；router L216（Futu→TD fallback）；api_limit_monitor L60（800）。
- **未验证**：TD 复权一致性（S1 待采）；TD 实际可用容量（800 共享池动态）；B/C 基准偏差幅度（S2 待采）；精确释放排程（API 不给首次占用）；具体降档原因（无账户权限）；get_cur_kline 前提；今晚自然成交与各门实际拦截。**不得据本 RFC 宣称额度已恢复、今晚数据已新鲜、或任一分流选项已成立。**
- **回滚**：本批纯 `.md`，删除/`git revert` 即可，无服务回滚/配置项/数据迁移。批1/批2 回滚届时另列（影子＝注释 cron＋env 置 0；生产分流＝单变量还原＋重启冒烟）。

## 8. r1 修订记录（2026-12-10，逐项回应 DEB §18.3 修订清单）

> 授权链：12-09 用户「要」＝批准起草；12-09 两轮复核 NEEDS_REVISION（DEB §17/§18，当时仅令复查、原文未动）；12-10 用户「按建议执行合理根源优化方案」＋复核报告建议 F3「走 RFC-226 修订」⇒ 本轮执行**纯 .md 修订**。**修订≠签批**：三选项取舍、阈值、KR4 路由、批1/批2 授权仍全部待用户裁。

| 阻断项（DEB §17.2/§17.4/§18.2） | r1 修订位置 |
|---|---|
| 17.2.1 B 容量÷5 撤回 | §2 表 B 列重述为「轮换子集＋其余 censored」，K 须实测（当前可能≈0）；§3.2 B 臂同步 |
| 17.2.2 S2 非忠实周更反事实 | §3.2 as-of/final 双读数＋统一交易日历固定 t1/t3 |
| 17.2.3 S1 可伪 PASS | §3.1 修正后验收＋事件≥5/修正成功率100%/排除率≤10%/残差n≥600＋唯一(symbol,date)去重＋eod/t1/t3与Universe/excess副读数 |
| 17.2.4 缺数不得消失 | §3.1 INSUFFICIENT/censored 台账；§4.1.4 生产全量覆盖验证 |
| 17.2.5 基线覆盖与 C cohort | §3.2 覆盖合格历史窗（11月399）一次性重算＋point-in-time cohort，不可重建⇒DESIGN_INCOMPLETE |
| 17.2.6 A blast radius | §4.1 sidecar/冷热迁移/单写方锁/原子merge；§2/§4 adjust 透传⇒涉 app/ 非纯 scripts-only |
| 17.2.7 TD 限速/排程 | §1.4 四硬约束；§3.1 尝试计数硬限＋余量预留；§3.3 cron 改 `30 6`（避 verdict `10 6`/watchdog `25 6`）＋独立 flock/timeout |
| 17.2.8 44/80 口径 | §2 表 A 容量格限定「日K refresh 需求」＋全消费方 7 日 distinct 台账验证 |
| 17.4.1 TD 单源直调 | §3.1 直调 provider 禁 Router＋来源断言 |
| 17.4.2 source 第6列 | §4.1.1 sidecar/版本化＋混宽4文件＋消费方普查 |
| 17.4.3 TD 日界/生产反噬 | §1.4 CST 日界/服务端时区未核/800→Finnhub 全进程反噬；§3.1 余量<200 停采；独立 key 用户裁 |
| 17.4.4 断供日 C 臂 None | §3.2 None⇒INSUFFICIENT 计入分母 |
| 17.4.5 count=30 勘误 | §1.4 窗口勘误；§3.1 显式 count=60＋陈旧边界单列 non_bridgeable |
| 17.4.6 统计门 n/排除率/MDE | §3.1/§3.2 唯一票日n/事件数/排除率上限/日聚类CI等价判据（提案值待签） |
| 17.4.7 实施健壮性 | §4.1.3 fail-close 禁字母序回退；§3.1 API_LIMIT_MONITOR_ENABLED 断言；§3.2 每臂新建 Universe |
| 18.2.1 249→268 勘误 | §2 表 A 容量格分区 11/2/19/268（伴报重叠19） |
| 18.2.3 S2 历史窗一次性重算 | §3.2 采纳，无需先攒 20 新 ET 日 |

**未修订/仍待裁**：三选项取舍、全部阈值（仍为提案值）、KR4 编额路由、批1/批2 授权、独立 TD key、外部档位恢复（用户动作）。**r1 落档≠任一选项成立；不得据本 RFC 宣称额度已恢复/分流已批准。**
