# DEB-20261203 · Futu OpenD/SDK 版本与 12 月美股夜盘扩容核查

## 状态

- [x] 官方来源与本地版本核查完成
- [x] 本系统影响面盘点
- [ ] 隔离环境升级验证（未执行）
- [x] 夜盘影子时段/交易日/持仓覆盖（已实施，record-only）
- [ ] 全局 MarketPhase 迁移（刻意不动，见 §6）
- [ ] 夜盘交易启用（不在本议题授权内）

## 1. 官方版本事实

### 当前生产

- OpenD：`10.9.6918`（进程路径 `/opt/ftseek/Futu_OpenD_10.9.6918_Centos7/.../FutuOpenD`）。
- Python SDK：`futu-api 10.9.6908`。

### 最新官方发布

- PyPI `futu-api` 最新为 **10.12.7208**，上传时间 **2026-10-29**。
- 官方 `fetch-lasted-link?name=opend-centos` 302 到
  `https://softwaredownload.futunn.com/Futu_OpenD_10.12.7208_Centos7.tar.gz`。
- 官方文档标题已是 Futu API v10.12。

因此 OpenD/SDK 均有新版，当前落后 10.10、10.11、10.12 三个 minor 系列。

### 升级内容边界

官方 changelog 可读条目包含 10.10 的命令行配置去账密等；官方页面尚未完整列出 10.11/10.12 的详细发布说明。

对官方 PyPI 10.12.7208 包做只读源码 diff（未 import/执行下载代码），相对当前 10.9 的主要差异包括：

- InitConnect 新增可选连接鉴权 token；
- RSA 密钥长度/密文块处理增强；
- 新增部分市场状态和财报发布时段枚举；
- 财报类型枚举字符串兼容与输出归一。

未发现 10.9→10.12 之间专门面向 12 月新增夜盘的必要协议改动。当前 SDK 已有：

- `Session.RTH / ETH / ALL / OVERNIGHT`；
- `subscribe(..., session=Session.ALL)`；
- 夜盘排行与 `overnight_*` 快照字段；
- 下单 `session=RTH/ETH/OVERNIGHT/ALL`。

注意：`futuapi.com` 搜索结果的页面自述为 **Unofficial Rust implementation**，本 DEB 未将其当作官方发布证据。

## 2. 12 月扩容事实

- NYSE 官方 FAQ：首个 Overnight Session 为 **2026-12-06（周日）21:00 ET**，成交归入 **2026-12-07（周一）交易日**。
- Nasdaq 官方 23/5 页面与富途资讯：新增 21:00→次日 04:00 ET 夜盘；与既有盘前 04:00–09:30、RTH 09:30–16:00、盘后 16:00–20:00 组合成约 23 小时交易日。
- 每日 20:00–21:00 ET 为维护/暂停窗；周五 20:00 后至周日 21:00 前不开新交易周。
- 北京时间首个新夜盘起点 = **2026-12-07 10:00 CST**，04:00 ET=17:00 CST。

扩容首先是市场数据/风控问题，不等于应立即增加夜盘交易。报道也指出夜盘流动性和集中度风险，不能用 RTH 的量能/点差假设直接外推。

## 3. 本系统影响面

### 3.1 当前不会因扩容意外下夜盘单

- `app/execution/dual_broker.py:295-307`：主 Playbook 下单显式 `TimeInForce.DAY + Session.RTH`。
- `scripts/extended_hours_entry_executor.py:4452`：EXT 入场显式 `Session.ETH`，不是 OVERNIGHT/ALL。
- `app/execution/exit_lifecycle.py:807`：退出只在 RTH/ETH 间选择。
- 官方文档明确：**美股模拟交易不支持夜盘**；夜盘全时段交易仅支持限价单和 DAY/GTC。不能假设升级后 SIM 就能做夜盘成交验证。

现有真实交易路径无需为“防误开夜盘”紧急修改。

### 3.2 需要补的是时段与交易日语义

- `app/core/scheduler_triggers.py:84-153` 当前把 20:00–04:00 全部归为 `OVERNIGHT` 深度休眠，周日全天又是 WEEKEND。
- 新增 21:00–04:00 活跃交易后，若简单把 OVERNIGHT 映射 TRADING，会让 RTH 策略、VWAP、日 K、退出和下单语义混在一起；应新增独立 `OVERNIGHT_TRADING` 相位，由各消费方显式选择只读/执行。
- 周日夜盘需按官方下一交易日记账；现有 `scripts/us_overnight_shadow.py` 的 `session_date` 是采集会话分桶，不等于官方 `trade_date`，后续若供交易/收益使用必须同时存 `trade_date`。
- 盘前/盘后/RTH 的 change、prev_close、VWAP、量能分母、holding time 和 `mfe/mae` 不应直接复用到新夜盘。

### 3.3 当前夜盘采集不足

`scripts/us_overnight_shadow.py` 已是 record-only，且文档知道 12/6 前后不能混算，但：

- 当前默认仍 `US_OVERNIGHT_START=20:00`，12/6 后应切 21:00；
- 注册表 `us_overnight_shadow` 注明**仅手动采集、未挂 cron**，所以没有自动连续覆盖；
- 固定 WATCH 只含 NVDA/SPY/AAPL/TSLA/AMD/AMZN，需考虑动态并入实际持仓（只读）才能覆盖夜盘风险观察；
- 扩容前后的行情制度不同，必须按制度分段，不做跨段收益推断。

## 4. 推荐方案（按优先级）

### P0：升级评估，不直接上生产

1. 在隔离目录/测试环境成对升级 OpenD 与 Python SDK 至 10.12.7208。
2. 验证握手、quote、snapshot、K_1M、订单查询、重连与现有 608 项执行/数据回归。
3. 仅做只读/SIM 常规时段验证；夜盘不下单。
4. 保留当前 10.9 二进制和 venv 回滚点。升级不是 12/7 的强制前提，不应为赶日期跳过验收。

### P1：扩容前完成只读适配

1. 新增独立 `OVERNIGHT_TRADING` 相位，不修改现有 TRADING/EXT 的下单含义。
2. 夜盘采集默认起点按制度切至 21:00；记录官方 `trade_date`。
3. 将实际持仓并入只读夜盘观察池，记录 spread、点差年龄、成交量、报价完整性和与 RTH close 的偏离。
4. 新 cron/持续采集须用户另行明确授权；本批未创建。

### P2：任何夜盘交易另行立项

必须先确认 Futu SIM 夜盘支持，或明确真钱验证的用户授权与预算；仅允许限价、独立小尺寸、独立退出与风险预算。不得直接设置 `Session.ALL`，也不得把 RTH 策略收益当夜盘 edge。

## 5. 本轮动作边界

只读网络查询、官方包源码 diff、本地代码/配置核查和文档落档；未升级、未重启、未改代码/配置、未下单、未新增 cron。无盈利改善主张。

## 6. 用户确认不升级后的局部实施（2026-12-03）

用户明确 OpenD/SDK 暂不升级。按 §4 P1 实施不依赖新版本的夜盘影子改造，全部在 `scripts/us_overnight_shadow.py`：

1. **21:00 自动切换**：未设置 `US_OVERNIGHT_START` 时，2026-12-06 起自动使用 21:00；旧 ATS 会话仍 20:00。20:00–21:00 维护窗不误采，午夜跨日不回退旧制。显式 env 覆盖仍可用于回滚/测试。
2. **官方交易日**：每条新增 `trade_date`；周日晚间归下一交易日，午夜后归当日；保留 `session_date` 作为采集文件分桶，二者不再混称。
3. **制度标签**：新增 `session_phase=OVERNIGHT_TRADING` 和 `market_structure=ats_overnight|exchange_overnight`，防扩容前后混算。
4. **实际持仓只读覆盖**：从 SIM/LIVE `trade_records` 以 `mode=ro + PRAGMA query_only` 查未平仓 US 标的，去重后加入夜盘快照池。生产实测返回 AMZN/BABA；失败只影响观察覆盖并 stderr 告警，不影响交易。
5. **不动全局 MarketPhase**：当前调度器把 OVERNIGHT 当休眠是大量 housekeeping 的共享语义，直接改全局相位会扩大爆炸半径。本批只在独立夜盘影子内标 `OVERNIGHT_TRADING`，不驱动入场、退出或订单。

验证：`tests/test_us_overnight_shadow.py` **8 passed**，覆盖维护窗、自动切换、跨午夜、周五排除、官方 trade_date、制度标签、实际持仓去重与只读读取。未调用行情、未写生产 DB、未重启、未新增 cron、未提交/推送。

后续若需要自动连续覆盖，须另行明确授权调度；任何夜盘下单仍须另立 RFC。
