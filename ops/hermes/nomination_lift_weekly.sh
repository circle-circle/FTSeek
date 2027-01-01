#!/bin/bash
# 提名选择性（Lift）周报 — DEB-20261105 执行项, record-only
# 1) 用 Futu K_DAY 补齐最近 10 天日线 + 落反事实行 (静默) 2) 只打印白话摘要 (--brief)
set -uo pipefail
cd /opt/ftseek/FTSeek-US || exit 1
export PYTHONPATH=.
./venv/bin/python scripts/non_nominated_counterfactual.py --refresh-bars --days 10 >/dev/null 2>&1 \
  || echo "[warn] bars refresh/capture 失败, 以下读数基于既有缓存"
./venv/bin/python scripts/non_nominated_counterfactual.py --report --brief