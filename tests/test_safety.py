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


def test_read_only_blocks_all_actions() -> None:
    guard = SafetyGuard(max_actions_per_trigger=5)
    res = _sample_result([ActionStep(kind="click", element_id="E1", reason="Click OK")])
    decision = guard.evaluate(res, OperatingMode.READ_ONLY)
    assert decision.allowed is False
    assert decision.capped_actions == []


def test_hybrid_always_requires_confirmation_and_caps_steps() -> None:
    guard = SafetyGuard(max_actions_per_trigger=2)
    steps = [ActionStep(kind="click", element_id=f"E{i}", reason="Step") for i in range(5)]
    decision = guard.evaluate(_sample_result(steps), OperatingMode.HYBRID)
    assert decision.allowed is True
    assert decision.requires_confirmation is True
    assert len(decision.capped_actions) == 2


def test_full_action_allows_safe_steps_without_confirmation() -> None:
    guard = SafetyGuard(max_actions_per_trigger=5, require_confirm_high_risk=True)
    res = _sample_result([ActionStep(kind="type_text", text="Hello world", reason="Type note")])
    decision = guard.evaluate(res, OperatingMode.FULL_ACTION, window_title="Untitled - Notepad")
    assert decision.allowed is True
    assert decision.requires_confirmation is False


def test_full_action_gates_high_risk_commands_and_ui_buttons() -> None:
    guard = SafetyGuard(max_actions_per_trigger=5, require_confirm_high_risk=True)

    destructive_cmd = _sample_result([ActionStep(kind="type_text", text="rm -rf /tmp/data", reason="Clean")])
    dec_cmd = guard.evaluate(destructive_cmd, OperatingMode.FULL_ACTION, window_title="PowerShell")
    assert dec_cmd.requires_confirmation is True

    send_btn = _sample_result([ActionStep(kind="click", element_id="E9", reason="Submit form")])
    dec_btn = guard.evaluate(send_btn, OperatingMode.FULL_ACTION, element_names={"E9": "Send Email"})
    assert dec_btn.requires_confirmation is True


def test_abort_flag_lifecycle() -> None:
    guard = SafetyGuard()
    assert not guard.is_aborted()
    guard.trigger_abort()
    assert guard.is_aborted()
    guard.reset_abort()
    assert not guard.is_aborted()
