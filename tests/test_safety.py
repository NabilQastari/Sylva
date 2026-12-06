"""Tests for SafetyGuard risk heuristics, step caps, and Emergency Stop."""

from __future__ import annotations

from sylva.brain.base import ActionStep, AnalysisResult
from sylva.config import OperatingMode
from sylva.system.safety import SafetyGuard


def _sample_result(steps: list[ActionStep], risk_level: str = "safe") -> AnalysisResult:
    return AnalysisResult(
        summary="Test summary",
        full_answer="Test full answer",
        proposed_actions=steps,
        risk_level=risk_level,  # type: ignore[arg-type]
    )


def test_read_only_blocks_all_actions_and_risk_helper_flags_destructive() -> None:
    guard = SafetyGuard(max_actions_per_trigger=5)
    res = _sample_result([ActionStep(kind="click", element_id="E1", reason="Click OK")])
    decision = guard.evaluate(res, OperatingMode.READ_ONLY)
    assert decision.allowed is False
    assert decision.capped_actions == []

    destructive_cmd = _sample_result([ActionStep(kind="type_text", text="rm -rf /tmp/data", reason="Clean")])
    is_risky, _reason = guard._detect_high_risk(destructive_cmd, destructive_cmd.proposed_actions, "PowerShell", {})
    assert is_risky is True


def test_abort_flag_lifecycle() -> None:
    guard = SafetyGuard()
    assert not guard.is_aborted()
    guard.trigger_abort()
    assert guard.is_aborted()
    guard.reset_abort()
    assert not guard.is_aborted()
