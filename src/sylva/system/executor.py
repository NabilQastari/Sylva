"""DPI-aware Windows UI action executor with Emergency Stop support."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import pyautogui
import pyperclip

from sylva.brain.base import ActionStep
from sylva.capture.screen import ScreenCaptureResult
from sylva.capture.uia import WindowContextSnapshot
from sylva.system.safety import SafetyGuard

logger = logging.getLogger("sylva.executor")

pyautogui.FAILSAFE = False


@dataclass(slots=True)
class ExecutionReport:
    """Outcome summary after running proposed UI actions."""

    executed_count: int
    total_planned: int
    aborted: bool = False
    error: str = ""
    descriptions: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.descriptions is None:
            self.descriptions = []


class ActionExecutor:
    """Executes validated ActionStep lists against Windows UI with abort checks."""

    def __init__(self, safety: SafetyGuard, step_delay_seconds: float = 0.15) -> None:
        self.safety = safety
        self.step_delay_seconds = max(0.0, step_delay_seconds)

    def resolve_coordinates(
        self,
        step: ActionStep,
        capture: ScreenCaptureResult,
        uia: WindowContextSnapshot,
    ) -> tuple[int, int] | None:
        """Resolve screen coordinates preferring UIA element center over image coordinates."""
        if step.element_id:
            el = uia.element_map().get(step.element_id)
            if el is not None:
                return el.center
        if step.x is not None and step.y is not None:
            return capture.to_screen_coords(step.x, step.y)
        return None

    def execute_steps(
        self,
        steps: list[ActionStep],
        capture: ScreenCaptureResult,
        uia: WindowContextSnapshot,
    ) -> ExecutionReport:
        """Execute steps sequentially while honoring Emergency Stop abort signals."""
        self.safety.reset_abort()
        executed = 0
        descriptions: list[str] = []

        # Enable temporary Esc emergency listener during multi-step execution
        esc_listener = self._start_esc_abort_listener()
        try:
            for idx, step in enumerate(steps, start=1):
                if self.safety.is_aborted():
                    logger.warning("Execution aborted before step %d/%d", idx, len(steps))
                    return ExecutionReport(
                        executed_count=executed,
                        total_planned=len(steps),
                        aborted=True,
                        descriptions=descriptions,
                    )

                self._run_single_step(step, capture, uia)
                executed += 1
                descriptions.append(step.reason or step.kind)

                if self.step_delay_seconds > 0 and idx < len(steps):
                    time.sleep(self.step_delay_seconds)
        except Exception as exc:
            logger.exception("Action execution failed at step %d", executed + 1)
            return ExecutionReport(
                executed_count=executed,
                total_planned=len(steps),
                aborted=self.safety.is_aborted(),
                error=str(exc),
                descriptions=descriptions,
            )
        finally:
            if esc_listener is not None:
                try:
                    esc_listener.stop()
                except Exception:
                    pass

        return ExecutionReport(
            executed_count=executed,
            total_planned=len(steps),
            aborted=self.safety.is_aborted(),
            descriptions=descriptions,
        )

    def _run_single_step(
        self,
        step: ActionStep,
        capture: ScreenCaptureResult,
        uia: WindowContextSnapshot,
    ) -> None:
        coords = self.resolve_coordinates(step, capture, uia)

        if step.kind == "click":
            if coords is None:
                raise ValueError("Click step lacks element_id or coordinates")
            pyautogui.click(coords[0], coords[1])
        elif step.kind == "double_click":
            if coords is None:
                raise ValueError("Double-click step lacks element_id or coordinates")
            pyautogui.doubleClick(coords[0], coords[1])
        elif step.kind == "type_text":
            if coords is not None:
                pyautogui.click(coords[0], coords[1])
                time.sleep(0.05)
            text = step.text or ""
            if text.isascii():
                pyautogui.write(text, interval=0.01)
            else:
                prev_clip = pyperclip.paste()
                pyperclip.copy(text)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.05)
                pyperclip.copy(prev_clip)
        elif step.kind == "press_keys":
            keys = [k.lower() for k in (step.keys or []) if k]
            if not keys:
                raise ValueError("press_keys step has empty keys")
            if len(keys) == 1:
                pyautogui.press(keys[0])
            else:
                pyautogui.hotkey(*keys)
        elif step.kind == "scroll":
            if coords is not None:
                pyautogui.moveTo(coords[0], coords[1])
            pyautogui.scroll(int(step.scroll_clicks or -3))
        elif step.kind == "copy_text":
            pyperclip.copy(step.text or "")

    def _start_esc_abort_listener(self):
        try:
            from pynput import keyboard

            def on_press(key):
                if key == keyboard.Key.esc:
                    self.safety.trigger_abort()
                    return False
                return True

            listener = keyboard.Listener(on_press=on_press)
            listener.start()
            return listener
        except Exception:
            return None
