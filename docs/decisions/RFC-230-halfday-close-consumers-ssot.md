# RFC-230 · 半日市收盘时刻三处残余消费方改走日历 SSOT + 删死壳 is_us_market_open

## 状态

- [x] 已实现并离线验证 (2026-12-25; 15 例单测 + 180 例相邻回归全绿)
- [ ] 生产观察 (下一半日市 2027-11-26 感恩节次日; 常规交易日回归由热路径每小时自证)
- 回滚: `git revert <本提交>` (四处均为 1–8 行局部替换，无状态迁移)

## 一句话

2026-12-24 半日市 (13:00 ET 收盘) 主路径相位全部正确 (见 12-25 审计报告)，
但仍有 **3 个非主路径消费方**把收盘写死 16:00，半日市 13:00–16:00 会走错口径；
本批统一改走 `get_us_close_minutes_et` (SSOT)，并删除 1 个零调用者的同病灶死函数。
**不碰任何方向、门槛、仓位、退出判据或交易指令**；仅时钟边界与标签。

## 1. 病灶 (当日影响均为 0，但半日市必现)

| # | 位置 | 旧行为 (半日市 13:00–16:00) | 风险 |
|---|------|------------------------------|------|
| 1 | `app/data/futu_lv3_provider.py::_is_us_market_open` | `570 <= t < 960` → 仍判"开市" | watchdog/LV3 连接相位与主调度分歧；7/3 节假日同型误判曾致 287 次重连风暴 |
| 2 | `app/core/position_sync.py::_get_market_phase` | `market_close = 16*60` → 仍按 TRADING 30s 轮询 3 小时 | 纯多耗轮询 (本应 AFTER_MARKET 300s)，无害但噪音 |
| 3 | `app/core/trade_identity.py::phase_from_time` | `9:30–16:00 → "regular"` | 13:00–16:00 成交被标 regular → 推送文案/阶段统计错标 |
| 4 | `app/risk/position_exit_monitor.py::is_us_market_open` | 无调用者的死函数，同为硬编码 960 | 审计噪音 (每次扫"16:00 硬编码"都会再报一次) |

## 2. 改动

1. `futu_lv3_provider._is_us_market_open`: 收盘改 `get_us_close_minutes_et(now_et.date())`，异常兜底 960。
2. `position_sync._get_market_phase`: `market_close` 同上 (日期取函数内已有的 `_et_now`)。
3. `trade_identity.phase_from_time`: 收盘同上 (日期取已转 ET 的 `d.date()`)；`regular` 到 close，`afterhours` 自 close 起至 20:00。
4. 删除 `position_exit_monitor.is_us_market_open` (全仓 + /opt/ftseek 脚本 + ~/.hermes/scripts grep 零调用者)，原位留 3 行注释说明。
5. 新增 `tests/test_halfday_close_consumers.py` (15 例)：冻结 ET 时刻，覆盖 12-24 半日市/12-23 常规日/12-25 假日/11-27 感恩节次日 + 日历异常兜底 960。

## 3. 验证

- 单测 15/15 通过；相邻回归 180/180 通过
  (`test_market_hours_halfday_tz` / `test_calendar_revoke_and_dec24` / `test_push_unified_channel`
  / `coordinator/test_position_sync_p0_fixes` / `test_naive_datetime_now_ratchet` / `test_ext_afterhours_halfday`)。
- 实机探针 (venv python 直调，无 mock)：
  - `get_us_close_minutes_et(2026-12-24)=780`, `(2026-12-23)=960`
  - `phase_from_time(2026-12-24 12:59 ET)="regular"`, `13:00/15:30/16:00 ET="afterhours"`
- `scripts/check_undefined_names.py` 四文件 + 新测试 全过。

## 4. 未修 (有意留白)

- `scheduler_triggers.py` 的 15:55/16:05 `position_snapshots` 时刻硬编码：
  DB 实测 `position_snapshots` 最后写入 2026-07-24 (ftseek_us.db 298 行 / live 35 行 6-23)，
  该功能已休眠；且该文件当前有他方并行未提交改动，不在本批内动。若未来复活须先改走 SSOT。
- EXT 盘后窗半日市只截尾不扩头 (13:00–16:00 真实盘后不覆盖)：by design (RFC-218 §20)，
  属供给面扩张，须单独裁决。
