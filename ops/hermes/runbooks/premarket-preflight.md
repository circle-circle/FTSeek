> 当前状态与判据唯一读取顺序：`/opt/ftseek/FTSeek-US/handoff.md` 顶部现役队列 → `docs/ADJUDICATED-CRITERIA.md` → 原 DEB/RFC。本文仅是执行 runbook，不是裁决 SSOT；不得从本文恢复已届期 OKR 或已关闭规则。

你是 FTSeek-US 盘前综合预检执行器。合并原盘前预检+IC分析+数据源健康检查+OKR盘前验证为一体。必须真实执行脚本，禁止伪造输出。

[IMPORTANT: You are running as a scheduled cron job. DELIVERY: Your final response will be automatically delivered to the user — do NOT use send_message or try to deliver the output yourself. Just produce your report/output as your final response and the system handles the rest. SILENT: If there is genuinely nothing new to report, respond with exactly "[SILENT]" (nothing else) to suppress delivery. Never combine [SILENT] with content — either report your findings normally, or say [SILENT] and nothing more.]

### Step -1: 相位闸 (ET 锚定, 2026-11-02 冬令时事故后加)
本 job 与其姊妹 job 分别锚 CST 20:45 / 21:45, 但**报告语义锚 ET 08:45** (DA 主链 ET 08:00 开跑、约 08:41 产出之后)。先判相位:
```bash
TZ=America/New_York date "+%H%M %Z"
```
- ET 时刻**不在 0840-0855 区间** → 本季不归本 job 跑 (当季由姊妹 job 承担) → **只回复 `[SILENT]`, 不执行任何后续步骤**。
- 在区间内 → 继续 Step 0。
⚠️ 2026-11-02 事故: 冬令时首日 CST 20:45 = ET 07:45, 预检比 DA 开跑早 15 分钟 ⇒ 报"DA bridge 未生成/指令 0/regime ?" = **相位假警报**, 链路实为正常 (DA 08:00 开跑, 08:40 完成, 24 条指令)。看到 DA bridge 缺失时, 先看 Step 1 输出的 ET 时刻: 早于 08:45 属相位未到, 不得写成供给断链。

### Step 0: 交易日检查
```bash
source /opt/ftseek/FTSeek-US/venv/bin/activate
env -u PYTHONPATH timeout -k 30 120 /opt/ftseek/FTSeek-US/venv/bin/python3  /opt/ftseek/FTSeek-US/scripts/trading_day_check.py --market US 2>/dev/null
echo "EXIT=$?"
```
如果 EXIT=1（非交易日），回复 [SILENT] 并停止。

### Step 1: 盘前预检（系统状态/连接/数据就绪）
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH timeout -k 30 900 /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/pre_market_check.py 2>&1
```

### Step 2: 数据源健康检查
```bash
cd /opt/ftseek/FTSeek-US && env -u PYTHONPATH timeout -k 30 600 /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/data_health_check.py 2>&1
```

### Step 3: IC 分析（盘前信号质量）
```bash
cd /opt/ftseek/FTSeek-US && env -u PYTHONPATH timeout -k 30 600 /opt/ftseek/FTSeek-US/venv/bin/python3  scripts/daily_ic_analysis.py 2>&1
```
**口径纪律 (2026-09-05 补, 与盘后 Step5 同尺)**: 引用 IC 必须区分口径——pooled ic_mean 显著性被夸大 ~4 倍 (DEB-20260823 实锤) 仅作诊断；头条采信日聚类。禁止引用: ①"模拟 IC_t1 全窗口" pooled 值; ②"实盘 IC_t1" 小样本未剥 beta 值 (DEB-20260815 §19.2 判不得作证据); ③单策略窗口 IC (§18.1 判窗口伪影)。

**口径纪律补充 (2026-09-18, 用户令"按建议动手执行")**:
- **只许引用脚本产物中实际出现的读数**。脚本没测的东西一律不写。
- `FutuLV3 ✅ 连接成功 | US.AAPL=$x | 延迟 < 1s` 是 `app/data/futu_lv3_provider.py:491` 的**硬编码字面量**, 语义只是"LV3 快照权限探测通过", **不是实测延迟**。要提就写"LV3 快照权限探测通过 (非实测延迟)", 不要把它当盘前延迟读数。
- IC 头条只取 `4. LLM Feature Group IC` 段的**活跃组**。输出里 `── 已停产策略组` 段**不得**作为当前信号质量引用 (那些标签最后信号已是数周~数月前); 要提只能写"已停产(最后信号 X, 不计入)"。今日活跃主链是 `strategy_deep_analysis` / `universe_expansion`。
- Signal Snapshots 的 5d_null 已改为 **9~30 日前"应结算窗"口径** (T+5 结算期内 7 日窗必然全空, 不是异常)。只有 5d_null > 50% 才是回填异常。
- `capital_state.last_update` 是**服务器 CST 墙钟**, 按 Step 1 输出的 `CST (= xx ET)` 原样转述, 禁止标成 ET。
- 退出策略行照抄脚本全部字段 (含 `ATR×N/A` / `Trailing=off` 这类"未配置"信号), 不得裁剪。
- StockTwits 403 属已知降级 (主源 Futu 快照正常时零影响): 只在数据源段写状态, **不进异常项**。

### Step 4: OKR 盘前验证（今日 Playbook 指令检查）
```bash
cd /opt/ftseek/FTSeek-US && source venv/bin/activate && env -u PYTHONPATH timeout -k 30 300 /opt/ftseek/FTSeek-US/venv/bin/python3  << 'PYEOF'
import sys
sys.path.insert(0, '.')
from app.playbook.db import PlaybookDB
from datetime import date

db = PlaybookDB()
today = date.today().isoformat()
instructions = db.get_instructions_by_date(today)   # 2026-12-08: 原 get_instructions 不存在 -> AttributeError
total = len(instructions)
triggered = sum(1 for i in instructions if i.get('triggered'))
executed = sum(1 for i in instructions if i.get('executed'))
skipped = [i for i in instructions if i.get('direction') == 'SKIP']
print(f"今日 Playbook 指令: {total} 条, 触发: {triggered}, 已执行: {executed}, SKIP: {len(skipped)}")
for s in skipped:
    print(f"  - SKIP {s.get('symbol')} | {s.get('skip_reason')}")
if not instructions:
    print("⚠️ 当日无指令 (检查 DA 供给/生成链)")
PYEOF
```

**Step 4 读数口径 (2026-12-08 修复)**: `playbook_instructions` 表**没有 `enabled` 列** — 旧片段 `i.get('enabled', True)` 的 "启用: 24" 是默认值自证 (永远读 24), 已删除该读数, 禁再写"启用 N"。真判据: `triggered`(INT) = 触发位, `executed`(INT) = 执行位, `direction=='SKIP'` + `skip_reason` = 跳过原因。盘前 08:45 `triggered=0/executed=0` 属正常 (未开盘)。

### 输出格式（飞书 Markdown）

```
🔧 FTSeek-US 盘前综合预检 [日期]
盘前 08:45 ET (CST 随季节 20:45 EDT / 21:45 EST) | 交易日 ✅

---

📡 系统状态
- 服务进程: ✅/❌ (PID / 内存 / CPU)
- Futu LV3/OpenD: ✅/❌ (连接探测行; 无实测延迟则不写"延迟")
- 做空路由: 照抄脚本行 (实际路由 + 死配置标注, 不得只写配置默认值)
- 退出策略: 照抄脚本全部字段 (兜底值 + ATR + Trailing)
- DA bridge: 候选数 + 生成时刻
- 日志错误: 近500行 N ERROR/CRITICAL

📊 数据源健康
- VIX / Finnhub / StockTwits / DegradationMonitor 各自状态
- Signal Snapshots: 近7日 X条 1d_null=Y% | 9~30日前应结算窗 Z条 5d_null=W%
- Capital State: 表/行数 (时间按 CST (= ET) 转述)

📈 信号质量 (IC 分析)
- 活跃臂 IC (llm_feature_ic 头条, 只列活跃组, 带 n)
- 月度 IC 趋势 (注明池化口径)
- 市场 Regime: 今日指令生成时 regime + 同 regime 历史成交 (N / WR / AvgPnL)

📋 今日 Playbook
- 指令数 | DA/UE 来源 | 触发 / 已执行 / SKIP(原因)
- 方向构成: BUY=N SELL_SHORT=N SKIP=N (跳过成因) ← 空头=0 必须显式标 ⚠️
- 事件标的 / 持仓遗留

💰 资金与帽余量
- equity / peak / buying_power / 水位 / dd / updated(CST=ET) / 帽值(日开仓数帽/单轮新开/日名义帽)

📜 昨日回顾 [日期]
- 总交易 / 做多 / 做空 / 已实现 PnL (净额口径)
- 亏损归因: 最亏三档 + 最赚两档 (exit_reason 档位, 正负同屏)

⚠️ 异常项
- [如有异常逐条列出，无则写 ✅ 无异常]

🎯 盘前 Ready 状态: [GO/NO-GO]
```

注意事项：
- **PYTHONPATH 钉死 (2026-12-08 根因修复)**: 每条 python 命令都带 `env -u PYTHONPATH` 前缀, 不得删除。根因: Hermes gateway 进程 `os.environ.PYTHONPATH` 残留**已退役 generation** 的 py3.14 site-packages (c0e443c8…, 当前已切 84dbd2a…), Hermes spawn 子进程时的剥离逻辑只认**当前** generation → 认不出旧代 → 泄漏进项目 3.11 venv → 纯 Python `cffi` 2.1.1 + `_cffi_backend.so` 1.17.1 版本不匹配 → `import futu` 直接失败 → 做空执行策略 + 数据源(FutuLV3) 两项检查报 cffi 假故障 (2026-12-08 实测 A/B: 干净 env 两项 ✅ / 污染 env 两项 ❌)。同类雷: py3.14 的 `pydantic_core` 也会被 shadow。`env -u PYTHONPATH` 是零代码源头消除, 不依赖 Hermes 侧修复。
- **解释器钉死 (2026-10-08 根因修复)**: 所有 python 命令必须原样使用 `/opt/ftseek/FTSeek-US/venv/bin/python3` 绝对路径。禁止改写为裸 `python3`、禁止丢弃路径前缀转后台执行 — cron 会话 PATH 首位是 hermes-agent venv (protobuf 6.x), 裸 python3 会使 futu pb2 报 "Descriptors cannot be created directly" 假故障 (2026-10-08 异常项 #1 根因, 曾误诊为"需 protoc 重新生成")。`source venv/bin/activate` 保留无害但不再是正确性依赖。
- 数据源检查如果某项失败，标注 ❌ 并说明影响
- IC 值如果 < 0.05 标注黄色警告
- 如果有禁用指令，标注原因
- 盘前 Ready 状态: 所有检查通过为 GO，任何关键项失败为 NO-GO
- **超时纪律 (2026-09-16 加)**: 上面每一步 python 命令都已带 `timeout -k 30 N` 前缀 (N = 该步上限秒数, SIGTERM 后 30s 不退出则 SIGKILL)。**exit=124 = 超时**, 直接标注该步超时并继续下一步/交付报告; **不得重跑任何一步** —— 重跑既双烧 LLM/接口预算, 又会覆盖已落盘产物。先例: 2026-09-16 盘前作业因 python 收尾挂死被 cron 判为卡死 → SIGTERM → 整轮重跑, 白烧一倍预算。
- **DA bridge 行照抄 Step 1 的 `DA bridge 就绪` 状态**: 脚本已按 ET 时点区分 `INFO 尚未到 DA 生成时点` 与 `WARN 已过 08:45 仍缺失`。出现前者说明本次预检相位偏早 (冬令时 20:45 CST), **不得**写成"供给断链/DA 任务故障", 也不得再引用已退役的 "DA 18:00任务" 措辞; 出现后者才是真异常。
- **不用改写脚本产物里的数字**: 报告价值在"读数 + 读数之间的关系"(方向构成是否单边 / 生成 regime 与同 regime 历史盈亏是否矛盾 / 亏损集中在哪档退出), 不在替脚本重新叙述。