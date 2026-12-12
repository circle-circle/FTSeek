# DEB-20261212 · UBER 31秒往返事件：核查、账务修复与执行链修复批

- 触发：用户「美股 uber 在2分钟内完成卖出买入 也没有推送成交记录，请核查逻辑」→「如无误 执行优化落地」。
- 状态：账务修复**已执行**（用户批准）；代码修复 A/B/C/E＋D 仪器**已实施待部署**；F 竞态根因**留另批**（行为变更须影子+裁）。

## 1. 事件时间线（2026-12-11，ET）

| 时刻 | 事件 | 证据 |
|---|---|---|
| 09:53:56→09:54:06 | UBER SHORT 64 入场单 8459444 成交 @60.52（inst 5972，DA 信号） | 券商 history_order_list_query FILLED_ALL |
| 09:54:37 | **主线组合止损 FLAT_ALL 触发**（净值 95,712 vs 峰值 99,999.5 = −4.29% ≥ stop 3%）→ 平 UBER（当时主线监控列表唯一仓） | logs「组合止损·trigger」；capital_state |
| 09:54:37 | LIMIT BUY 64 @61.73（8459447）提交，注册 OrderTracker | logs |
| 09:54:38 | PositionSync 补录 trade 2023（入场迟成交证据回灌）——**晚于 FLAT_ALL 1 秒** | logs「US Sync·P3 补录」 |
| 09:54:46 | LIMIT 8s 未确认 → 撤单（dealt_qty=0）→ MARKET 兜底 BUY 64（8459448）提交，**未注册 OrderTracker** | logs＋券商 CANCELLED_ALL |
| 09:55:09 | MARKET 兜底**成交 @60.58**（23s，超出 4s 快速确认窗）→ 无人追踪 | 券商 FILLED_ALL dealt_avg_price=60.58 |
| 09:55:39 | PositionSync 判「真幽灵仓」删 open_positions 行（_today_orders 缓存时点兜底单未成交→只剩入场 SELL→方向不匹配；且 MARKET price=0 病灶） | logs |
| 09:59:10+ | PlaybookExitFastLoop 管理幻影空单（trade 2023 未平）；23:30 创建退出意图→preflight `exit_position_ownership_conflict` **fail-closed 拦截，无裸多** | exit_intents HELD＋代码核 |
| 00:00 | 滞留意图告警推送（EXIT_HELD/滞留30min）——用户收到的告警非成交推送 | logs PushHub |

**用户观察核实**：卖出（SHORT 入场）→买入（平仓）实际间隔 **31 秒**（非2分钟）；无成交推送属实（入账链断裂）。

## 2. 缺陷清单（A–F）

- **A（主因）**：order_executor MARKET 兜底单不注册 OrderTracker → 成交永不追踪/入账 → 无推送。
- **B**：PositionSync ①成交价取 `price`（MARKET=0）而非 `dealt_avg_price`；②真幽灵判据不认今日补录未平 trade → split-brain（trade 未平、仓位行被删）。
- **C**：FLAT_ALL 硬停仅日志无推送（重要风控事件用户不可见）。
- **D（设计缺口）**：入场闸查 capital_safety 水位（green）不查出场环组合回撤态 → 组合已处 −4.29% 硬停区仍开新仓，31 秒后被平白付双费。
- **E**：reason_map 缺 PORTFOLIO_DRAWDOWN_* 映射 → fallback 冒 TRAILING_STOP（标签失真）。
- **F（竞态根因，未修）**：FLAT_ALL 平 playbook 仓——`is_playbook_open_position` 护栏查 DB，补录晚 1 秒 → 护栏空窗。R7 排他性不变量测试如实抓到（本批单行审计豁免）。**修法提案**：FLAT_ALL/REDUCE_50 循环按内存 strategy_id/owner_strategy 归属跳过 playbook 仓（与 R7 语义一致，不依赖 DB 时点）；行为变更须影子先行＋用户裁，另批。

## 3. 账务修复（已执行，用户批准）

- `scripts/repair_uber_2023_exit.py`：券商历史订单**现查核验 fail-closed**（三单状态/方向/数量全核）→ sqlite 在线备份 → 补录 trade 2023：exit 60.58 @09:55:09 ET、reason=PORTFOLIO_DRAWDOWN_HARD_STOP、realized −3.84、fees 4.4567（SSOT fee_model 往返估费）、**net −8.2967**、pnl_pct −0.2142%、holding 0.0175h；审计元数据（原值/券商证据/备份路径/mfe-mae 不伪造注记）；幂等（ALREADY_BOOKED）。
- hub 补推 TRADE_EXIT（push_sent=true）；幻影意图经 **RFC-128 release_unsettled** 既定机制归档释放（close_key 空出，证据在档）。
- 损失量级勘误：初估 −$75~80 按 LIMIT 价 61.73 推算错误——实际 MARKET 成交 60.58，净损 **−$8.30**。

## 4. 代码修复批（已实施，测试绿，待部署）

- A：MARKET 兜底注册 OrderTracker＋追踪指针切换（"持仓不足"回退分支语义保持）。
- B：dealt_avg_price 回退 price＋真幽灵分支今日未平 trade 前置检查（参数化 SQL，检查失败 fail-open 保持原行为）。
- C：FLAT_ALL 触发点 hub RISK_ALERT HIGH 推送（dedup 30min 桶，异常隔离，变量作用域已核）。
- D：`_entry_portfolio_state_shadow` 入场组合回撤态 record-only 仪器（env 默认关）——D 门变更的证据前置。
- E：`_EXIT_REASON_MAP` 模块级＋PORTFOLIO_DRAWDOWN_HARD_STOP→HARD_STOP / REDUCE→RISK_CUT。
- R7 测试：单行审计豁免（仅 2026-12-11 US.UBER 一行，注释引本 DEB，棘轮其余不放宽）。
- 验证：tests/test_uber_roundtrip_fixes.py 9 例＋tests/risk **424 passed**＋position_sync 4 文件绿；test_playbook_service 8 失败＝既存 DirectionGateC 簇（批前全量在档，非本批）。

## 5. 待裁/另批

- **F 竞态根因**（FLAT_ALL 内存归属跳过）：行为变更，影子先行＋预注册＋用户裁。
- **D 门变更**（入场闸共享组合回撤态）：仪器采样 ≥3 ET 日后结算等价/影响窗，另批＋用户裁。
- 部署：systemctl restart＋冒烟 8/8（凭据见 handoff）；回滚＝git checkout 本批 app 文件＋重启＋冒烟。
- 本批不产生 REAL/加仓/放宽风控授权；SIM 新仓制度不变。

## 6. 收盘后独立复核追加（2026-12-12）

- **账实已核**：trade2023 净 −$8.2967 与本 DEB 一致；当前仅 AAPL 一仓，exit_intents=535 全 BOOKED、无活动在途腿。部署后尚无同类自然事件，不能宣称复发预防已获实战证明。
- **D REAL 路由仍未闭环**：`playbook_service.py:62-68` 虽选择 `_tenv=0/1`，连接却固定 `data_dir/'ftseek_us.db'`；REAL 会在 SIM 库查 trade_env=0。须改既有 `get_trade_records_db_for_arm(target_env)` 并钉 PRAGMA 实际连接文件，SIM 当前不受影响。
- **A 链新增静默点**：`order_executor.py:5178-5179` 的 `tracker.update_order_state(...FILLED)` except:pass 可能使追踪状态更新失败再次不可见；`playbook_service.py:81-82` D 仪器也整段静默。当前 except-pass 棘轮 930→932。
- **日志守卫**：A 注册失败 warning（`:5161`）与 C 推送失败 warning（`position_exit_monitor.py:722-723`）缺 exc_info；D 字面路径同时触发 DB chokepoint。当前相关复核 **52P/3F**，详见 `DEB-20261211-update-optimization-closure-review.md §8.3`。本复核只登记，未改代码/重启。

## 7. 离场授权完成批（2026-12-12）

- D 已改 `get_trade_records_db_for_arm(target_env)`，REAL 测试钉实际连接 `ftseek_us_live.db`；OK/ERROR落行并带实际db_path。A 注册与FILLED同步失败、C推送失败均补exc_info，FILLED except:pass已清除；D整段异常改为ERROR落行。
- 新增 REAL 路由、ERROR样本与生产库密封回归；UBER套件 **11 passed**，risk/VIX/registry/event合跑 **597 passed**，完整守卫 **113P/2F（仅原既存pipeline/early_dead）**。
- 最终 MainPID **663694**、冒烟8/8，AAPL不变、nonBOOKED=0。完整凭据见 `DEB-20261211-update-optimization-closure-review.md §9`；未commit/push。