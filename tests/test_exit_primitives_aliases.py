"""pipeline facade 拆分：公开别名与共享状态不得漂移。"""
from app.playbook import pipeline
from app.playbook.pipeline_parts import exit_primitives as primitives


def test_exit_primitive_aliases_and_shared_stall_state():
    assert pipeline._extract_invalidation_price is primitives._extract_invalidation_price
    assert pipeline._track_bar_peak_trough is primitives._track_bar_peak_trough
    assert pipeline._sl_fallback_exit_reason is primitives._sl_fallback_exit_reason
    assert pipeline._BAR_STALL_SINCE is primitives._BAR_STALL_SINCE
    assert pipeline._sl_fallback_exit_reason(-5.0, "", "short") == "SL_INITIAL"
