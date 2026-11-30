---
title: DA 杠杆 ETF/ETN 与中文产品名前置过滤补口
status: 已实施，待下一自然 DA tick 验证
module: deep-stock-analysis / candidate_selection
related_code: /root/.hermes/skills/deep-stock-analysis/scripts/pipeline.py, tests/playbook/da_selection_driver.py, tests/playbook/test_da_candidate_selection.py
related_okr: OKR-2026-11
tags: [candidate-discovery, leveraged-etf, etn, prefilter, contract-test]
updated: 2026-11-30
---

# DEB-20261130 · DA 杠杆产品前置过滤补口

## 1. 裁决与范围

用户在本轮筛选/发现诊断后裁「按照建议执行」。按一次一变量，本批只落地确定性最高的**杠杆 ETF/ETN 与中文产品名前置识别**；主体错配、盘前流动性/报价质量仍留作只读后续项，不捆绑进同一行为变更。

不改来源配额、主池 topN、UE/盘前异动上限、最低价格、ATR 阈值、入场/退出参数；不新增配置键，沿用 `universe_expansion.da_skip_leveraged_etf` 回滚。

## 2. 实证病灶

- 2026-11-27：BRZL/BRZD 的名称分别为 `MicroSectors™ 3× Long Brazil ETNs` / `MicroSectors™ -3× Short Brazil ETNs`，进入完整深析后才由 LLM 判 SKIP/BLOCK。
- 2026-11-30：SKHU 名称为 `2倍做多海力士-ProShares`，同样进入完整深析后才 SKIP/BLOCK。
- 三者均未进入 bridge/DB，故本病灶是**前置过滤漏拦与分析资源浪费**，不是已发生错误下单。
- 原实现 `_is_leveraged_etf_name` 要求名称同时含字面 `ETF` 与杠杆关键词：ETN 不含 ETF；中文名不含 ETF；BRZL/BRZD 的 Unicode `×` 也不能被 `2X/3X` 命中。

## 3. 实施

生产文件：`/root/.hermes/skills/deep-stock-analysis/scripts/pipeline.py`。

1. 产品范围由仅 ETF 扩为 ETF/ETN。
2. 名称大写归一前，将 Unicode `×`、全宽 `Ｘ` 归为 `X`。
3. 中文 `2/3倍`（含中间空格形态）必须与 `做多/做空/杠杆` 组合才命中，避免普通公司名仅含“2倍”被误伤。
4. 既有配置开关、拒绝原因 `leveraged_etf` 和来源漏斗结构不变；被拒产品不占盘前异动预算，由后续合格候选补位。
5. `_ckpt_policy_version` 新增过滤器 `version` 与 `enabled`，防止同日 resume/回滚混用不兼容缓存。

备份：`pipeline.py.bak-20261130-leveraged-product-prefilter`；修前/备份 SHA256=`4f38df79149ee4ba37aa6a75ed6722138c753015324b11c916416aba5fe34c3c`，修后 SHA256=`c1e7bc9fdbc0fcdf377fd6cfcb933373135293df2d14d837ab6326f92e10b6f6`。

仓内仅新增测试改动：`tests/playbook/da_selection_driver.py` 与 `tests/playbook/test_da_candidate_selection.py`。测试通过子进程和伪造 data_collector/market_scanner 运行，零网络、零 LLM、零生产行情/订单调用。

## 4. 红绿证据与完整回归

- 修前 focused 契约先红：真实 ETN/中文名称未被识别，漏拦产品占据盘前异动名额。修正测试夹具自身的非法 symbol 后，仍为 **2 failed / 2 passed**（过滤识别与预算补位红；普通名称与开关回滚绿）。
- 修后 focused：**5 passed**。
- 修后完整候选筛选：`79 passed`。
- 综合 DA：命令 `PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -m pytest tests/test_da_*.py tests/playbook/test_da_candidate_selection.py -q`，结果 **892 passed / 1 failed**。失败为 `tests/test_da_output_contract.py::test_enforce_off_is_fully_silent`：`res._prompt_hash=911f7768209a` vs `L.PROMPT_HASH=c7444d67ce58`；隔离单跑同红，且发生在本次新增候选测试之前。本批未改 `llm_synth`，不为修绿改测试/判据。
- 全棘轮家族：`39 passed / 2 failed`；既有读数 except:pass 897→901、pipeline.py 3700→3793，与 11/29 pristine 记录一致，未抬基线。
- 生产 pipeline `compile()` 通过；仓内 scoped `git diff --check` 通过。

## 5. 部署、回滚与未验证

- 仓外 skill 由下一 DA cron fresh-import 生效；无仓内 app/config 改动，**不重启 ftseek-us**。
- 不重跑 2026-11-30 DA：避免重复 LLM 费用、覆盖当日 bridge/checkpoint 和污染自然批次。
- 回滚：恢复上述 `.bak-20261130-leveraged-product-prefilter`，或将既有 `universe_expansion.da_skip_leveraged_etf` 置 false；后者保留代码但恢复不过滤行为。checkpoint 指纹会隔离开关前后缓存。
- **未验证**：下一自然生产 tick 尚未发生；全球杠杆产品命名集合不可能由本批穷举；无收益提升断言。主体错配（如 BRZL profile→Adapti Inc）与盘前低流动性/报价稳定性仍需独立只读方案。
- 下一自然批次核查：`candidate_funnel.jsonl` 中同类产品应 `status=REJECT / reasons=[leveraged_etf]`，不占 mover 预算；普通公司和宽基 ETF 不得新增误伤。

## 6. 后续队列（不在本批激活）

1. 主体错配 record-only 标记与来源状态披露。
2. 盘前成交额、spread、报价稳定性和数据充分性分层，先影子再决定是否形成前置门。
3. 按来源×模型/prompt cohort 持续报告 selected→published→triggered→closed net，不以小样本收益重新分配来源配额。
