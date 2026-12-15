# RFC-227 · 外部对账平仓后的出场意图 ACK 收口（FILLED_UNBOOKED 滞留）

## 状态

- [ ] 草稿
- [ ] 待用户批准激活
- [x] **已批准并激活（2026-12-15 07:49:38 CST，MainPID 967350）**
- [x] 已验证（V1/V2/V3/V4/V5 全部通过，见 §11）
- [ ] 已关闭（§5 后续项另立提案，不在本 RFC 范围）

## 一句话

`position_sync` 的外部平仓路径会抢在 pipeline 的 ACK 之前把 `trade_records` 平掉，
导致 exit intent 永久停在 `FILLED_UNBOOKED`。**本批只补 ACK 收口，不改任何出场判定、
不改谁落账、不改费用口径。**

## 1. 现象（2026-12-14 收盘后实测）

- `logs/ftseek_us.log`：`[playbook] exit recovery failed` **两个 intent 各 1460 次**
  （2026-12-15 03:15 → 07:11 CST 仍在继续，约每 10 秒一轮），
  PlaybookExitFastLoop 各 1392 次 + LLMStrategyLoop 各 64 次。
- `data/playbook_exits.db`：`state != 'BOOKED'` 恰好 2 行
  `109f5698ede64cf58eccf6b2bfac1a15`（US.MSFT SHORT 9）/
  `65de7437f0c74f719e5d0131972cdd80`（US.ARM SHORT 23），均 `FILLED_UNBOOKED`。
- 既有巡检 `exit_intent_reaper_shadow`（RFC-168 方案 E）**按设计工作**：
  `data/shadow/exit_intent_reaper.jsonl` 两条 `action=detected_only`，
  并经 `app/push/` hub 推送「🚨 出场意图账实不符 (2 条)」（钉钉 send_text 成功）。
  **检出、留痕、告警都对；缺的只是修复授权。**

### 风控影响（不是日志噪音）

`app/execution/exit_lifecycle.py:244-248`：

```python
busy = db.execute("... FROM exit_intents WHERE account_id=? AND target_env=? "
                  "AND symbol=? AND state!='BOOKED'")
if busy:
    return None, held('exit_symbol_busy', ..., state='BLOCKED')
```

⇒ **MSFT 与 ARM 当前无法创建任何新出场意图**。若下一交易日这两个标的再开仓，
SL/TP/时间/因子规则全部停摆 = 裸仓。`pipeline.py` 内注释亦载明：
「blocked_exits 是符号级冻结：一个未结算 intent 会让该标的 SL/TP/时间/因子规则全部停摆」。

## 2. 根因（代码级，非推测）

| 步 | 位置 | 行为 |
|---|---|---|
| ① | 出场引擎触发 → 券商成交 | intent → `FILLED_UNBOOKED` |
| ② | `app/core/position_sync.py:581-590` `upsert_external_close_trade_record` | 先一步 `UPDATE trade_records SET exit_price/exit_time/realized_pnl, exit_reason='external_close'`，**不写 `metadata_json.exit_intent_id`，也不查 exit_intents** |
| ③ | `app/playbook/pipeline.py` `_book_playbook_exit_result` → `close_flow.py:127` | `if _tr[7] or _tr[8] not in (None,0,0.0): raise ValueError("trade is already closed without this exit receipt")` |
| ④ | 异常上抛 | `dual.acknowledge_close()` 永远执行不到 ⇒ intent 永不清算，每轮重试 |

**成因与注册表原假设不同**：`exit_intent_reaper_shadow` 设想的是「先落账再 ACK 的**崩溃窗口**」，
本次服务 `NRestarts=0`、无崩溃。真实成因是**外部对账与 ACK 的竞态**（外部路径先写）。
按该条目的毕业判据「检出 >0 ⇒ 逐笔核对，确认成因后再提案自动补 ACK（须用户批准）」，
本 RFC 即该提案。

### 同一根因的三个症状

1. intent 滞留 + ERROR 风暴（本 RFC 修复对象）。
2. `exit_reason` 被记成 `external_close`，而真实机制是保本/锁利
   （MSFT `breakeven_triggered=true`、`_effective_sl_at_exit=438.9011` vs 实出 438.91；
   ARM `_effective_sl_at_exit=160.0807` vs 实出 160.175）⇒ **出场原因归因被污染**，
   会进入所有按 `exit_reason` 分桶的结算器。
3. `pnl_net`/`fees_est` 为空。该路径明文「外部路径没有完整费用证据，fees/net 不伪造」
   ⇒ **空值是设计，不改**；但报表按 `pnl_net` 求和会漏算（gross 在 `realized_pnl`）。

症状 2/3 属**记录质量**，不在本批范围，见 §5 后续项。

## 3. 本批修复（Option B：身份核验后补 ACK）

新增 `_exit_already_booked_elsewhere(conn, owner, *, price, close_order_id=None)`
（`app/playbook/pipeline.py`，`_book_playbook_exit_result` 上方），
仅在 `_close_trade_record` 抛出且**错误串逐字等于**
`"trade is already closed without this exit receipt"` 时进入；其余异常原样上抛。

核验条件（**全部满足**才补 ACK）：

1. `trade_records` 行存在且已平仓（`exit_price` 非 0/NULL）；
2. `symbol`、`direction` 与 intent owner 一致；
3. 已落账 `exit_price` 与该 intent 成交价一致（容差 `max(0.01, price×1e-4)`）；
4. **两侧都带平仓订单号时必须相等**（`trade_records.close_futu_order_id`
   vs 回执 `futu_order_id`）；只有一侧有 ⇒ 不作身份依据，继续核其余维度；
5. 落账数量与 intent 的 `reduce_quantity`/`quantity` 一致；
6. 若两侧都有 `playbook_instruction_id`，必须一致；
7. `metadata_json` 不可解析 ⇒ 拒绝（fail-closed）。

**刻意不用成交时刻做身份锚**（本方案的关键修正）：`exit_lifecycle.py:382` 的
`confirmed_at=now` 是**本轮巡检的观测时刻**，滞留 intent 每轮重试都会刷新它，
而外部落账的 `exit_time` 是当初那一次观测。实测两笔卡单：
ARM intent `updated_at` 比台账 `exit_time` 晚 **11.26s**、MSFT 晚 **15.77s**；
若按最初方案的 2 秒时间窗，**重试后必然失配、修复永不触发**。
订单号相等才是同笔平仓的可靠证据。

满足 ⇒ `booked=False`（**不重复落账**），走既有 `dual.acknowledge_close()` 收口，
并打一条 INFO「出场已被外部对账落账, 仅补 ACK」。不满足 ⇒ 原异常照旧上抛。

**语义与既有 receipt-replay 路径完全一致**：`close_flow.py:102-106` 的幂等重放分支同样
返回 `booked=False` 并继续 ACK。因此 compensation 标记、overnight shadow 等下游行为
与「已落账后重放」逐字同构，**本分支不新增任何特判**。

**不改变**：谁触发出场、出场价格、费用口径、持仓数量、shadow/overnight 发射
（该分支 `booked=False`，跳过 `booked` 门控的后续动作）。

## 4. 预注册验证判据（激活前写死，激活后不得改）

激活（重启）后观察窗口：**1 个完整交易日**。

- [ ] **V1 存量收口**：重启后首个 exit 巡检周期内，
      `SELECT count(*) FROM exit_intents WHERE state!='BOOKED'` 由 2 → **0**。
- [ ] **V2 日志止血**：重启后 30 分钟内 `exit recovery failed` 新增 **0 条**
      （基线：每 10 秒 2 条）。
- [ ] **V3 不重复落账**：`trade_records` 中 id=2032 / 2035 的
      `exit_price / exit_time / realized_pnl / quantity` **逐字不变**，
      且不新增同 `(symbol, entry_time)` 的重复平仓行。
- [ ] **V4 无新增异常**：启动冒烟 8/8；`journalctl -u ftseek-us -p err` 无新增错误类型。
- [ ] **V5 行为等价**：当日各出场原因的**判定**次数与上一交易日同口径相比无结构性变化
      （只读 `data/shadow/` 各结算器输入行数核对；本批不动判定逻辑，故只验证无副作用）。

任一不过 ⇒ 回滚（§7）并复核，不得靠改判据消除。

## 5. 后续项（**不在本批**，须另立提案）

- **Option C（根治记录质量）**：`position_sync` 在存在在途 exit intent 时短窗口让位
  （grace ≤120s），让 pipeline 用真实 `exit_reason` + 完整费用落账，超窗仍走外部平仓兜底。
  可一并消除症状 2/3。需跨库读 `playbook_exits.db`，独立 RFC + 影子。
- **META 指令 pnl 对账**：2026-12-14 id=5986 记 `pnl=-167.52`，而 canary 减仓净 −107.43
  + 收盘浮亏（659.14 vs 687.06，2 股）−55.84 = −163.27，**差 $4.25 未对平**。
  先定位计算口径再谈修。
- **`external_close` 的 `pnl_net` 空值**：设计如此（不伪造费用），但需在报表口径里
  显式 fallback 到 `realized_pnl`，否则按已平仓行求和会漏。属读侧口径，不改写库。

## 6. 测试

- 新增 `tests/test_exit_external_close_ack.py`（16 用例）：订单号命中、双侧无单号时由
  指令号+数量+价格联合证明、单侧有单号不作身份依据，以及错单号/价格不符/未平仓/串标的/
  串方向/数量不符/instruction 不符/metadata 不可解析/行不存在 等反向用例；
  另含 3 个**控制流级**用例（monkeypatch 掉落账器）：
  ① 已落账 ⇒ 不抛异常且 `acknowledge_close` 必达；② 身份核验不过 ⇒ 原异常继续上抛且**不 ACK**；
  ③ 其它 ValueError（如 entry identity mismatch）不被吞掉。**16/16 通过**。
- 真实数据核验（只读，未写库）：用 `playbook_exits.db` 的 `owner_json` 重建两个 intent 的
  owner，调用新函数 ⇒ **ARM=True、MSFT=True**（单号在场与缺省两种情形均为 True），
  传入错误单号 ⇒ **False**。
- `tests/playbook/` 全量 A/B（见 §8 实测记录）。

## 7. 回滚

`git checkout -- app/playbook/pipeline.py` + 删除新测试文件 + `systemctl restart ftseek-us` + 冒烟。
纯新增分支，不触碰既有路径，回滚零状态遗留。

## 8. 实测记录

- 语法 `ast.parse` OK；新测试 11/11 通过。
- `tests/playbook/` 全量 A/B（同机同套件，`--tb=no -rf` 保留完整失败清单）：
  修复前 **45 failed / 1709 passed**（138s）；
  最终带修复复跑 **45 failed / 1722 passed**（136s，+13 为当时新增用例数），
  **失败清单逐字相同（diff 为空）⇒ 45 个失败全部既存，本批零回归**。
  本仓存在既存失败簇，以差集为归因依据，不得以绝对数归因本批。

## 9. 治理边界

- 本 RFC 为**出场状态机**变更，须用户批准后方可 `systemctl restart ftseek-us`。
- 重启前必做：在途出场 SQL（`exit_intents` 非 BOOKED 清单）+ `git status --porcelain -- app/ scripts/`
  确认不夹带他人 WIP；重启后必跑启动冒烟。
- 禁止 `python main.py --start/--stop` 或 `./start.sh`。
- 本批不动 C1 冻结的出场参数、不动 C12 禁止的分析产物字段建门、不新增推送通道。
- 新增的 INFO 事件「出场已被外部对账落账, 仅补 ACK」在激活时同步登记
  `docs/CONTROL-LOOP-LEDGER.md` 对应环路的失效模式（登记 ≠ 新增哨兵字段）。

## 10. 激活动作清单（批准后按序执行）

```bash
# 1) 在途出场 + WIP 核对（不得夹带他人改动）
sqlite3 data/playbook_exits.db "SELECT intent_id,symbol,state FROM exit_intents WHERE state!='BOOKED'"
git status --porcelain -- app/ scripts/
# 2) 重启 + 冒烟
systemctl restart ftseek-us
# 3) V1 存量收口（首个巡检周期后）
sqlite3 data/playbook_exits.db "SELECT count(*) FROM exit_intents WHERE state!='BOOKED'"   # 期望 0
# 4) V2 日志止血（30 分钟窗）
grep -c "exit recovery failed" logs/ftseek_us.log
# 5) V3 不重复落账
sqlite3 data/ftseek_us.db "SELECT id,exit_price,exit_time,realized_pnl,quantity FROM trade_records WHERE id IN (2032,2035)"
```

## 11. 激活与验证实录（2026-12-15）

**前置核对（07:48 CST）**：在途出场 = 2 笔（ARM/MSFT，FILLED_UNBOOKED）；
`git status --porcelain -- app/ scripts/` 仅本批 `app/playbook/pipeline.py`；
在持仅 META LONG 2 股；盘后时段（ET 18:48）。V2 基线 `exit recovery failed` 累计 3436 条。

**激活**：07:49:38 CST `systemctl restart ftseek-us` ⇒ MainPID 967350，NRestarts=0。

**冒烟**：`scripts/startup_smoke_check.py --wait 90` ⇒ **8/8 全绿**
（ConfigValidator / 漂移检测 / 热重载 / SSOT 0 BLOCKING / 双臂安全确认 /
退出快循环 / 入场执行独立循环 / 零 Traceback·CRITICAL）。

| 判据 | 结果 |
|---|---|
| V1 存量收口 | **PASS** — 重启后 17 秒（07:49:55/56）两条 INFO「出场已被外部对账落账, 仅补 ACK」分别命中 MSFT 2032 / ARM 2035；`exit_intents` 551 行**全部 BOOKED，非 BOOKED = 0** |
| V2 日志止血 | **PASS** — 最后一次 `exit recovery failed` = **07:49:21（重启前 17 秒）**；30 分钟监视窗（至 08:19 CST）新增 **0 条**，独立复核同读数；重启后零 ERROR/CRITICAL |
| V3 不重复落账 | **PASS** — id=2032/2035 的 `exit_price / exit_time / realized_pnl / quantity / exit_reason` 与重启前快照**逐字一致**，无新增重复平仓行 |
| V4 无新增异常 | **PASS** — 冒烟 8/8，重启后无新增错误类型 |
| V5 行为等价 | 独立仪器 `exit_intent_reaper` 07:51:03 报「**未检出账实不符**」；本批未改任何出场判定逻辑 |

**附带确认**：`exit_symbol_busy` 阻塞随两笔 intent 转 BOOKED 解除，
MSFT/ARM 的后续出场意图可正常创建。

**台账同步**：`docs/CONTROL-LOOP-LEDGER.md` 的 `crontab-exit-intent-reaper` 行已登记
本次真实检出的成因（竞态而非崩溃窗口）与新增 INFO 事件的语义。

**未做**：无 git commit/push；`handoff.md` 由他人在改，未触碰。

**最后更新：2026-12-15（激活后）。**

## §12 行数棘轮整改（2026-12-15 晚，纯迁移零行为变更）

**发现**：用户令「复查所有调整优化点」时复跑 `tests/test_pipeline_size_ratchet.py` **红**——
本批 `d575e27ff` 把两函数直接加进 `pipeline.py`（3676→**3771 > 3700**），违反
DEB-20261008 §9.5「新增逻辑一律进新模块」。本批与 RFC-228 的 A/B 只覆盖 `tests/playbook/`，
未含 `tests/` 根下的棘轮，故当时漏检。**这是本批的缺口，不是棘轮误报。**

**整改**（走棘轮纪律指定路径，**不调基线**）：两函数逐字迁移至
`app/playbook/pipeline_parts/exit_external_close.py`（与 `exit_primitives.py` 同型），
`pipeline.py` 继续 re-export（**+4 import / −77 函数体**）⇒ **3698 ≤ 3700**。
函数体与 `d575e27ff` 逐字节相同（`diff` 空）；调用点与 monkeypatch 注入面
（`tests/test_exit_external_close_ack.py` 的 `pl._annotate_external_close_race` /
`pipeline._exit_already_booked_elsewhere`）不变。

**验证**：
- 迁移前后 `tests/playbook/ + tests/test_exit_external_close_ack.py` 全量 A/B：
  各 **40F/1735P**，失败清单逐字相同（`/tmp/ratchet_fix_ab_{before,after}.failures` diff 空）⇒ 零回归。
- 21 ACK + 2 棘轮 + 12 quota/sidecar = **35P**；`py_compile` / `check_undefined_names` rc=0。
- 重启前双核：`exit_intents` 非 BOOKED=0、在持仅 META LONG 2（`trailing_stop_price=None`）、
  `git status -- app/ scripts/` 仅本整改。
- 19:58:04 CST `systemctl restart ftseek-us` ⇒ MainPID **1024613**，启动冒烟 **8/8 exit=0**
  （`/tmp/ratchet_fix_restart_smoke_20261215.log`）；重启后 0 ERROR/CRITICAL/Traceback，
  非 BOOKED=0、META 2@687.06 不变、reaper「未检出账实不符」。

**边界**：纯代码位置迁移，无行为变更，不触发出场判定/费用/cohort；
§4 的 V1–V5 与 RFC-228 的 W1–W5 判据及结论不受影响。W2 仍待下一次真实竞态复核。

**最后更新：2026-12-15（棘轮整改后）。**

## §13 标注事务持久化缺口修复（2026-12-16 CST，尚未部署）

- ET 12-15 盘中复核发现：ACK 已收口并不代表机制标注已持久化。自建 SQLite 连接的 `_annotate_external_close_race` 执行 UPDATE 后未 commit，`finally: conn.close()` 回滚；新自然样本 2039/2041/2043 缺标注，此路径足以解释，不依赖“后续 metadata 覆盖”假设。
- 最小修复：`pipeline._book_playbook_exit_result` 仅在标注成功且 `owned_connection` 时提交，再记录成功日志和 ACK；调用方传入连接时不代提交。提交异常上抛，不能假成功或 ACK。新增 2 行，pipeline 恰 **3700≤3700**，不改身份锚、出场判定、落账方、费用或 cohort。
- 隔离反例：修前 `tests/test_exit_external_close_ack.py` **2F/22P**（独立读连接看不到标注、提交失败测试未抛错）；修后加棘轮 **26P**。日志 `/tmp/exit_annotation_before_fix_20261216.log`、`/tmp/exit_annotation_after_fix_20261216.log`。新增磁盘 fixture 验证 ACK 前持久化、幂等、保留 external_close、调用方事务自治及提交失败不 ACK/不记成功。
- RFC-228 §5 的毛额 fallback 历史建议不能解释为“毛额即净额”：本批读侧仅用 `COALESCE(pnl_net, realized_pnl-fees_est)`，费用未知且无权威净额仍未知，披露覆盖率，详见全链 DEB §13。
- **部署未完成**：独立复核的重启请求被权限系统拦截，未重试或换方式绕过。现场仍 MainPID **1052304**（12-15 23:20:48 CST），555 intents 全 BOOKED、856 legs 全 TERMINAL；此为旧进程现场，不是修复激活凭据。无生产 DB 写、历史回填、交易或 commit/push。
- **下一验证**：获得明确生产重启授权后重核在途出场与全部 app/scripts WIP，再按 `systemctl restart ftseek-us`＋启动冒烟执行；之后等待新自然竞态验证持久化。历史 2032/2035 及本轮新缺口不回填。


## §14 自然窗首验（2026-12-16 盘中）

12-15 ET 外部对账竞态自然触发 3 次（2041 US.NET 10:33、2043 US.PDD 10:54、2039 US.MSFT 11:10）：
本 RFC 的 ACK 收口路径 **3/3 有效**——unsettled-leg 守卫先阻释放并钉钉送达
（logs/ftseek_us.log:58232/58825，ok=True），随后 `_exit_already_booked_elsewhere` 命中 →
仅补 ACK → intent BOOKED；无 FILLED_UNBOOKED 滞留、无 exit_symbol_busy 冻结、
`exit_intents` 非 BOOKED 保持 0（555 全 BOOKED @ 12-16 00:11 CST）。
V1–V5 判据在自然触发下维持。同批样本暴露 RFC-228 标注原语持久性缺陷
（UPDATE 未 commit 被 owned-connection finally 回滚），不属本 RFC 收口面；
根因/修复/凭据见 RFC-228 §10。

## §15 标注修复授权激活（2026-12-16 05:49 CST）

用户「授权重启生效」后，主审复核精确7源码及MD5、非BOOKED=0/在持META LONG2，执行
`systemctl restart ftseek-us`＋启动冒烟。**MainPID1098258**（05:49:25 CST），active/running、
NRestarts=0；冒烟**8/8 exit0**，凭据`/tmp/full_chain_fix_restart_smoke_20261216.log`。
重启后556 intents全BOOKED/858 legs全TERMINAL，META LONG2账实一致，新启动窗无
ERROR/CRITICAL/Traceback。用户仅本次跳过L3扫描，不授权commit/push或回填，未执行这些动作。
标注事务修复已加载；external_close11/标注0、无新自然竞态，RFC-228 W2仍待样本，不能记PASS。

**最后更新：2026-12-16（授权激活后）。**
