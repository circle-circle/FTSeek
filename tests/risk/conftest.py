"""tests/risk 全域生产库写入密封 (2026-12-11, DEB-20261210-netcap-speedup §12.2).

风控守卫单例 (pdt/capital/earnings/trail_store) 是进程级全局: 定点密封会随
单例创建顺序漂移归因 (打地鼠)。本域每个测试模块自动密封: 一致性副本读语义
不变、写落副本, 单例 setup 重置/undo 还原 (双向防泄漏)。模块级而非会话级:
补丁不得泄漏到域外测试。其余测试目录按同模式逐域推广 (全量归因见 DEB)。
"""
import pytest

from tests.helpers.prod_db_seal import prod_db_seal  # noqa: F401


@pytest.fixture(autouse=True)
def _seal_risk_prod_writes(prod_db_seal):
    yield prod_db_seal