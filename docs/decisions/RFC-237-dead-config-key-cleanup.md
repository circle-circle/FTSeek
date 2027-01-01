# RFC-237 · 配置死键清理批（RFC-236 建议 5）

## 状态

- [x] **已实施**（2027-01-01，用户裁「建议5继续处理」）
- 类型: 纯配置清理 + 普查工具补盲区 + 注册表/基线维护，**零运行时行为变更**（删除的均为零读者键；yaml 解析树 diff = 75 删 / 0 增 / 0 改）。
- 回滚: `git revert` 本提交（配置、census 工具/注册表/基线同一提交，无跨提交依赖）。

## 1. 结论

- 按 2026-12-27 普查的 61 个 orphan 键逐个跨载体 + 仓外复核后，**删除 75 个叶子**（61 orphan 里 4 个是仓外 Hermes 真读开关、保留；1 个 `execution.slippage.check_enabled` 实际被 `config/config_loader.py` 读取、非死键；其余 56 个 leaf 名 × 多处出现 + 2 个 options 死类字段 + 6 个 definition_only 键；并将 7 个「父路径零读者」的整块删除）。
- 发现并修复普查工具 **config/ 盲区**：`SCAN_DIRS` 只扫 `app/ scripts/ *.py`，漏了 `config/config_loader.py`（ConfigContainer 的 legacy 导出层，`config_container.py:481` 直接 import），导致 `execution.slippage.check_enabled` 这种真消费被误判 orphan（若照单清理会删掉真消费键）。
- 新增 dataclass 字段定义识别（`_FIELD_DEF_TEMPLATE`），避免 `config_loader.OptionsConfig` 死类字段把无读者键误判 referenced。
- 退役 `reasoning_effort` 普查哨兵（原 `LEAF_EXEMPT`）：语料出现同名 API 参数 `scripts/da_model_ab_replay.py:356 body["reasoning_effort"]="high"` 后 census 判 referenced，哨兵「须非 referenced」条件不再成立；键**保留勿删**（GLM-5.3 thinking 必传，见先例 [[ue-thinking-ab-control-arm]]），注释写明若未来翻 orphan 须重新登记豁免。
- 基线（`tests/fixtures/config_key_census_baseline.json`）随清理缩容：non_referenced **94 → 25**（unified_config 68→4，剩余 4 个全是 EXTERNAL_CONSUMED 仓外开关）。

## 2. 复核方法（删除前）

对 61 个 orphan leaf 名做跨载体扫描，命中分类：

| 命中来源 | 处置 |
|---|---|
| `/root/.hermes/skills/deep-stock-analysis/scripts/{pipeline,llm_synth}.py`（4 键：claim_negative_prompt_enabled / da_skip_leveraged_etf / symbol_card_prompt_enabled / trading_card_prompt_enabled） | **保留**（EXTERNAL_CONSUMED，仓外真读；测试钉住键必须存在） |
| `config/config_loader.py:302`（execution.slippage.check_enabled） | **保留**（真消费；修 census 后判 referenced） |
| `config/config_loader.py:144/147`（options.preferred_dte / stop_loss_ratio，仅死类 OptionsConfig 字段） | 删（definition_only） |
| `/opt/ftseek/FTSeek/**`、docs、tests/fixtures、cron/jobs.json | 同名但非本仓配置消费（另一项目/文档/注册表），不构成消费者 |

其余键确认：仓内 `.py`（含 config/）零非注释出现、全文件类型（.sh/.service/.js/.html）零命中、`/root/.hermes/{skills,scripts,plugins,cron,hooks}` 零消费、crontab/jobs.json 仅泛词（enabled/attribution/premarket）无关命中。

整块删除（父路径本身零读者，含 census 按叶名误判 referenced 的通用名子键）：
`llm_budget.per_module`(3)、`news_v2.observe`(4)、`options.quick_exit`(3)、`options.short_strategy.market_condition_overrides`(4)、`diagnostics.statistical_validator`(1，模块已删)、`observability.metrics`(1)、`strategies.fast_lane`(2)。

## 3. 删除清单（75 叶子，按顶层节；完整逐条见提交 diff）

- **options**（17）：max_cost_pct / preferred_dte / quick_exit.enabled / quick_exit.trailing_stop / quick_exit.trigger_profit / short_strategy.default_method / short_strategy.market_condition_overrides.earnings_season / short_strategy.market_condition_overrides.high_volatility / short_strategy.market_condition_overrides.low_liquidity / short_strategy.market_condition_overrides.normal / short_strategy.simulated_mode_force_options / short_strategy.stock_short.borrow_cost_gate.hard_to_borrow_action / short_strategy.stock_short.borrow_fee_max_pct / short_strategy.stock_short.require_borrow_availability / short_strategy.stock_short.squeeze_detector.high_days_to_cover / stop_loss_ratio / time_decay_warning
- **strategies**（12）：coordinator.audit_arbitration / coordinator.unified_dispatcher_enabled / defaults.degraded_confidence_offset / defaults.degraded_strength_offset / defaults.signal_expire_seconds / fast_lane.capital_pct_of_main / fast_lane.capital_source / trend_first.capital_pct_of_main / trend_first.capital_source / trend_first.sector_max_age_hours / trend_first.trail_activation_atr / trend_first.trail_atr_mult
- **news_v2**（7）：immediate_scan.allow_keyword_match / observe.data_dir / observe.log_passed / observe.log_rejected / observe.report_interval / quality_gate.relevance.force_pass_geo / quality_gate.relevance.force_pass_immediate
- **risk**（7）：capital_safety.safety_guards.max_daily_turnover_pct / capital_safety.safety_guards.slippage_check / long_direction_filter.bull_regime_exempt.consecutive_up_days_min / long_direction_filter.bull_regime_exempt.spy_above_ma50 / market_regime_filter.short_exempt_critical / p1_regime_gate.vwap_threshold / strategy_health.data_accumulation_days
- **data_sources**（4）：alphavantage.rate_limit_per_day / alphavantage.rate_limit_per_min / finnhub.rate_limit_per_min / twelvedata.rate_limit_per_min
- **news_sources**（4）：rsshub.instances[0].verify_ssl / rsshub.instances[1].verify_ssl / rsshub.instances[2].verify_ssl / rsshub.retention_hours
- **llm_budget**（3）：per_module.attribution / per_module.premarket / per_module.weekly_proposal
- **llm_features**（3）：emergency_review.negative_news_threshold / emergency_review.price_drop_5m_threshold / emergency_review.vix_spike_5m_threshold
- **pipeline**（3）：market_context.cache_ttl_minutes / market_context.vix_threshold / use_modular_stages
- **catalyst**（2）：reverse_catalyst.quick_debate_rounds / sources.cls_interval_minutes
- **live_readiness**（2）：pilot.size_shares / risk_pct_per_trade
- **news_relevance**（2）：embedding.hf_mirror / smart_engine.relevance_threshold
- **broker**（1）：futu_us.platform_fee
- **diagnostics**（1）：statistical_validator.n_simulations
- **dual_mode**（1）：default_aggression
- **llm**（1）：defaults.voting_timeout_seconds
- **observability**（1）：metrics.collect_interval
- **paths**（1）：trade_records_json
- **pre_market_ranker**（1）：sector_etf_lookback
- **scheduler**（1）：event_day_interval_minutes
- **service**（1）：api.external_url

（表中为去掉顶层前缀后的相对路径；每个删除点就地插入 `# 2027-01-01 RFC-237 死键清理` 注释，沿用 2026-10-20 减法批风格。）

## 4. 工具/注册表/基线改动

| 文件 | 改动 |
|---|---|
| `scripts/config_key_census.py` | ①`SCAN_DIRS` 增 `config/`（补 config_loader 盲区）②新增 `_FIELD_DEF_TEMPLATE` dataclass 字段按定义行跳过 ③`LEAF_EXEMPT` 摘 `unified_config.yaml:reasoning_effort` 哨兵并写明保留原因 |
| `tests/test_config_key_census.py` | 新增 dataclass 字段定义分类用例 |
| `tests/fixtures/config_key_census_baseline.json` | `--update-baseline` 缩容 94→25（unified_config 68→4 仓外键） |

## 5. 验证

- `python scripts/config_key_census.py --gate` → ✅ 门禁通过（哨兵 6 键异常 0 / 悬空 0）。
- 普查：unified_config `845 叶 → 779`，`referenced=775 / definition_only=0 / orphan=4`（剩余 4 个即 EXTERNAL_CONSUMED）。
- yaml 解析树 diff：75 删 / 0 增 / 0 改（无值变化、无空父块新增）；`ConfigContainer.get_dotted` 探针：被删路径返回 `<MISSING>`（读取方均有默认值或本就不读）。
- 测试：`tests/test_config_key_census.py tests/test_config_key_reverse_census.py tests/test_config_container.py` → 65 passed；`tests/test_position_sizer_default_parity.py tests/test_config_validate_quick.py tests/test_config_drift_alert.py tests/test_dead_code_tombstones.py tests/test_config_consistency_batch_d_contracts.py tests/strategy/test_trend_first.py` → 66 passed。
- `scripts/config_validate.py`（旧粗略校验器）失败数为既有的 313 未用/136 缺失噪声（与本次删除无交集），非本次引入。

## 6. 部署回执

- 纯配置清理，无代码行为变更；服务未重启（HotReloader 覆盖 config 变更；删除键零读者，运行中模块读取路径均有默认值）。
