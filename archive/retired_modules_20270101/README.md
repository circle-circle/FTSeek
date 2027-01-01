# retired_modules_20270101

DEB-20270101-subtraction-and-duplication-audit §五 C2 / §11 的归档批次。以下是**退役留存，不是可导入包**：生产代码、调度与测试不得 import `archive/`。活跃 pytest 的 `testpaths=tests`，因此本目录内测试不参与收集。

## 模块台账

| 原路径 | 归档前消费者 | 归档原因 | 对应归档测试（原路径） |
|---|---|---|---|
| `app/catalyst/postmarket_review.py` | 历史唯一生产调用方 `scripts/post_market_audit.py` 已移除调用，仅余注释；`tests/test_review_exit_day_date_fn.py` | 催化生产输入键不存在，六面无生产消费者 | `tests/test_postmarket_review.py`（`tests/test_review_exit_day_date_fn.py`） |
| `app/recommendations/price_calibrator.py` | `tests/test_recommendations.py`；`tests/test_provider_singleton.py` 源码契约；`recommendations.price_calibration` 空配置锚 | 无生产 import；空配置锚和源码契约已同步解除 | `tests/test_price_calibrator.py`（`tests/test_recommendations.py`） |
| `app/news_v2/processor/llm_classifier.py` | `tests/coordinator/test_llm_features.py`、`test_llm_chain_fixes.py` | news_v2 已退役，无生产 import | `tests/test_news_llm.py`（上述两个测试文件） |
| `app/news_v2/processor/event_signal_generator.py` | `tests/coordinator/test_llm_features.py` | 默认关闭且没有上游生产调用 | `tests/test_news_llm.py`（`tests/coordinator/test_llm_features.py`） |
| `app/risk/exit_reason_registry.py` | `tests/regression/test_trade_storage.py` | 生产归一化使用 `app/risk/exit_reasons.py`，不是本模块 | `tests/test_exit_reason_registry.py`（`tests/regression/test_trade_storage.py`） |
| `app/news_v2/quality/embedding_matcher.py` | `tests/coordinator/test_smart_relevance.py` | 可选 embedding 层无生产 import | `tests/test_embedding_matcher.py`（`tests/coordinator/test_smart_relevance.py`） |
| `app/utils/symbol_lock_registry.py` | `tests/coordinator/test_p0_p1_p2_fixes.py` | 生产协调器使用其他锁实现，本注册表无生产 import | `tests/test_symbol_lock_registry.py`（`tests/coordinator/test_p0_p1_p2_fixes.py`） |

`app/execution/options_selector.py` **未归档**：六面核对发现 `.git/hooks/commit-msg` 的活跃 `HIGH_RISK_PATTERNS` 引用；其 `tests/execution/validate_option_code_fix.py` 也保持原状。

## 恢复

先重新做消费者与配置审查。恢复单模块时，将表中归档文件用 `git mv` 移回原路径，例如：

```bash
git mv archive/retired_modules_20270101/app/risk/exit_reason_registry.py app/risk/exit_reason_registry.py
```

随后把对应归档测试用例移回表列原测试文件。配置锚也须按模块恢复：`postmarket_review` → `catalyst.postmarket`；`price_calibrator` → `recommendations.price_calibration` 及 `tests/test_provider_singleton.py` 目标项；`llm_classifier` / `event_signal_generator` → `llm.features.news_classifier`、`llm_features.news_classifier`、`news_multilang`、`news_signal_gen`；`embedding_matcher` → `news_relevance.embedding`。恢复后运行原定向测试与 `tests/test_ops_scripts_sync.py`，部署由主会话统一执行。

## 遗产测试的收集约定（2027-01-01 主会话补）

`tests/conftest.py` 以 `collect_ignore_glob=["test_*.py"]` 让这批用例默认不被 pytest 收集：它们按旧 `app.*` 路径 import，直接收集会报 ModuleNotFoundError 并污染全仓测试。用例保留作复原凭据，活跃面零 import 的约定不变。
