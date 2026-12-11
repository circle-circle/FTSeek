"""web_dashboard 域生产库写入密封 (2026-12-11, DEB-20261210-netcap-speedup §12.2 逐域推广).

全量归因命中本域 (capital_state/earnings_calendar/idempotency_keys/trail_state)。
一致性副本读语义不变、写落副本; 单例双向密封见 tests/helpers/prod_db_seal.py。
"""
import pytest

from tests.helpers.prod_db_seal import prod_db_seal  # noqa: F401


@pytest.fixture(autouse=True)
def _seal_web_dashboard_prod_writes(prod_db_seal):
    yield prod_db_seal
