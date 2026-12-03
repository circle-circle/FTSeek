# RFC-222: EXT 盘前入场报价龄 record-only 测量（复查做空+复用逻辑的落地项）

> **状态**：**已实施（2026-12-03，用户裁「请复查做空和复用逻辑，如合理且有效可用则直接落地」）**。record-only 零交易行为变更；EXT 执行器 cron 每 tick 新进程，改动下一 tick 生效，**无需重启**。
> **性质**：只读测量字段采集（C4 影子先行；不改任何入场/下单闸）。

## 1. 复查结论（对 Explore 能力映射的纠偏）

| 候选 | 复查结论 | 处置 |
|---|---|---|
| ① EXT SHORT 借券检查复用 DA `borrow_pool_gate` | **伪缺口**。EXT 已有**券商侧真实借券检查**：`acctradinginfo_query.max_sell_short` + `get_margin_ratio.is_short_permit`（`extended_hours_entry_executor.py:4404-4416`），任一不过即 `short_borrow_unavailable` 拒单——比 DA 静态 borrow pool 更权威。 | **不落地**（已覆盖） |
| ② EXT 报价新鲜度门（复用 RFC-185） | **真缺口**：EXT 入场快照完全不读 `update_time`（全文 0 命中），盘前入场价新鲜度零可见性。但 DA 报价龄门量的是 LV3 push（`lv3_quote_age_ms`），EXT 用批量快照 ⇒ 不能直接复用，须用快照 `update_time` 算龄。 | **落地 record-only 测量** |
| ③ EXT TCA/入场追价 bps 落库（复用 RFC-152） | **≈已覆盖**：EXT 已记 `metadata.execution.slippage_bps`（arrival-vs-fill，`:4218-4225`，MRNA 实证 −10.44bps）。M3 保真不被阻塞；仅缺 execution_tca 聚合，低价值。 | **不落地**（低价值） |

**做空逻辑复查**：合理。研究臂（非财报动量，`calendar_missing` 人群）LONG-only = 延续 thesis；严格臂（财报催化）≥3% fade SHORT = 过度反应回归 thesis（RFC-099 r=−0.006）。两人群互斥无同票冲突，跨臂方向影子已在量化。fade-short 是最佳腿（n9 WR100% +57.69bps）但小样本，方向过滤轴 C12/C15 已封不宜改。**做空侧借券可得性检查已存在（非缺口）；借券成本/费率未入 fees_est 才是 M3 测量缺口**（归 M3 批）。

## 2. 落地内容（record-only）

EXT 盘前入场 pretrade 反事实记录新增报价新鲜度测量：
- `_quote_from_snapshot_row`（`:1708`）：quote dict 捕获 `quote_ts`（快照 `update_time`）。
- `_quote_age_seconds`（新增）：`现在ET − 快照 update_time(ET)` 秒数；取不到/非法 fail-open None。
- `_batch_quote_counterfactual`（`:2199`）：记录 `quote_age_s`。**不改任何判定**（live_passed/would_change 不受龄影响）。

价值：盘前陈旧价入场风险此前零可见性；为 EXT 复活前瞻执行保真（M3 族）提供报价新鲜度实测。**不设门**（盘前 genuine 龄远大于 RTH 30s 悬崖，B20 实测 P95 千秒级，阈值须盘前校准；本批只测不拦）。

## 3. 验证

- 新契约测试 `tests/test_ext_entry_quote_age_shadow.py` **12 passed**（quote_ts 捕获/龄计算/None+非法 fail-open/反事实记录龄且判定面不变/无 batch quote 不误产龄）。
- EXT 执行器回归面 **594 passed / 12 failed**——**12 红全部为存量夹具债**，三重甄别：①干净基线（stash 本改动）复跑代表 3 红同失败；②旧死线 env 覆盖复跑仍失败；③`test_ext_admission_attribution` did_format 是静态源文本断言（与字段无关）。本改动零新增红、零 except:pass/continue 贡献。
- `py_compile` OK。EXT 执行器 cron 每 tick 新进程，改动下一 tick 生效，无需重启、无下单、无冒烟需求（非 ftseek-us 服务内代码）。

## 4. 未验证 / 回滚

- **未验证**：盘前真实 `update_time` 分布/alias 洗白（B20 先例）待自然样本；报价龄对成交质量的区分度未测（本批只采集）；不设门、不宣称执行改善；全仓 585 pytest 未跑（EXT 面+新测试已跑）。
- **回滚**：revert `extended_hours_entry_executor.py` 两处编辑（quote_ts 字段 + quote_age_s 记录 + 龄函数）+ 删测试，下一 tick 生效；产物留档不删，无数据迁移。

## 5. 凭据

生产 1 文件 `scripts/extended_hours_entry_executor.py`（quote_ts + quote_age_s + 龄函数）＋测试 `tests/test_ext_entry_quote_age_shadow.py`＋本 RFC＋handoff。起点 HEAD=`7ff275108`（origin/main 已含 EXT 实施批）。未 commit/push 待授权。
