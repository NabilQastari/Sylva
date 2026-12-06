"""Safety guardrails, risk classification, and Emergency Stop coordination."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from sylva.brain.base import ActionStep, AnalysisResult
from sylva.config import OperatingMode

SENSITIVE_TEXT_PATTERN = re.compile(
    r"\b(rm\s+-rf|del\s+/|remove-item\b.*-recurse|format\s+[a-z]:|"
    r"drop\s+table|truncate\s+table|git\s+push\s+--force|"
    r"shutdown|taskkill\s+/f|reg\s+delete)\b",
    flags=re.IGNORECASE,
)

HIGH_RISK_UI_PATTERN = re.compile(
    r"\b(delete|hapus|remove|pay|bayar|checkout|purchase|beli|"
    r"transfer|send|kirim|submit\s+order|uninstall|format)\b",
    flags=re.IGNORECASE,
)


@dataclass(slots=True)
class SafetyDecision:
    """Decision on whether actions can auto-run, need confirmation, or are blocked."""

    allowed: bool
    requires_confirmation: bool
    reason: str
    capped_actions: list[ActionStep]


class SafetyGuard:
    """Evaluates AI action plans against mode rules, step limits, and risk heuristics."""

    def __init__(self, max_actions_per_trigger: int = 8, require_confirm_high_risk: bool = True) -> None:
        self.max_actions_per_trigger = max(1, max_actions_per_trigger)
        self.require_confirm_high_risk = require_confirm_high_risk
        self.abort_event = threading.Event()

    def trigger_abort(self) -> None:
        """Signal any active action loop to stop immediately."""
        self.abort_event.set()

    def reset_abort(self) -> None:
        """Clear abort flag before starting a new approved execution."""
        self.abort_event.clear()

    def is_aborted(self) -> bool:
        return self.abort_event.is_set()

    def evaluate(
        self,
        result: AnalysisResult,
        mode: OperatingMode,
        window_title: str = "",
        element_names: dict[str, str] | None = None,
    ) -> SafetyDecision:
        """Decide execution policy for proposed_actions under current mode."""
        actions = list(result.proposed_actions[: self.max_actions_per_trigger])
        if not actions:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                reason="Tidak ada aksi UI yang perlu dijalankan.",
                capped_actions=[],
            )

        if mode == OperatingMode.READ_ONLY:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                reason="Mode Read-Only aktif; aksi UI dinonaktifkan.",
                capped_actions=[],
            )

        detected_high_risk, risk_reason = self._detect_high_risk(
            result=result,
            actions=actions,
            window_title=window_title,
            element_names=element_names or {},
        )

        if mode == OperatingMode.HYBRID:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                reason=risk_reason or "Mode Hybrid memerlukan konfirmasi user.",
                capped_actions=actions,
            )

        # OperatingMode.FULL_ACTION
        if detected_high_risk and self.require_confirm_high_risk:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                reason=risk_reason or "Aksi berisiko tinggi membutuhkan konfirmasi.",
                capped_actions=actions,
            )

        return SafetyDecision(
            allowed=True,
            requires_confirmation=False,
            reason="Aman untuk dieksekusi otomatis di mode Full Action.",
            capped_actions=actions,
        )

    def _detect_high_risk(
        self,
        result: AnalysisResult,
        actions: list[ActionStep],
        window_title: str,
        element_names: dict[str, str],
    ) -> tuple[bool, str]:
        if result.risk_level == "high_risk":
            return True, result.risk_reason or "Model menandai rencana aksi sebagai berisiko tinggi."

        if HIGH_RISK_UI_PATTERN.search(window_title):
            return True, f"Jendela aktif berpotensi sensitif: '{window_title}'."

        for step in actions:
            if step.text and SENSITIVE_TEXT_PATTERN.search(step.text):
                return True, f"Teks/perintah terdeteksi destruktif: '{step.text[:60]}'."
            target_label = element_names.get(step.element_id or "", "")
            combined_hint = f"{target_label} {step.reason}"
            if HIGH_RISK_UI_PATTERN.search(combined_hint):
                return True, f"Aksi menyentuh elemen berisiko tinggi: '{combined_hint.strip()[:80]}'."

        return False, ""
