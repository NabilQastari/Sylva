"""End-to-end orchestrator tests with mocked Capture, AI Brain, and Toast Notifier."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from sylva.app import SylvaApp
from sylva.brain.base import ActionStep, AnalysisRequest, AnalysisResult
from sylva.capture.screen import ScreenCaptureResult
from sylva.capture.uia import UIElementInfo, WindowContextSnapshot
from sylva.config import OperatingMode, load_config


class FakeBrain:
    def __init__(self, result: AnalysisResult) -> None:
        self.result = result
        self.last_request: AnalysisRequest | None = None

    async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        self.last_request = request
        return self.result


class FakeNotifier:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.last_action_cb = None
        self.last_request_id = ""

    def notify_info(self, title: str, message: str, short_duration: bool = True) -> None:
        self.calls.append(("info", title, message))

    def notify_answer(self, title: str, summary: str, request_id: str, on_action) -> None:
        self.calls.append(("answer", title, summary))
        self.last_request_id = request_id
        self.last_action_cb = on_action

    def notify_confirm_actions(self, title: str, summary: str, action_count: int, request_id: str, on_action) -> None:
        self.calls.append(("confirm", title, f"{summary} ({action_count})"))
        self.last_request_id = request_id
        self.last_action_cb = on_action


def _fake_capture() -> ScreenCaptureResult:
    return ScreenCaptureResult(
        png_bytes=b"\x89PNG\r\n\x1a\n",
        monitor_left=0,
        monitor_top=0,
        monitor_width=1920,
        monitor_height=1080,
        image_width=1920,
        image_height=1080,
        scale_x=1.0,
        scale_y=1.0,
    )


def _fake_uia() -> WindowContextSnapshot:
    return WindowContextSnapshot(
        hwnd=1234,
        window_title="Untitled - Notepad",
        process_name="notepad.exe",
        elements=[UIElementInfo(id="E1", control_type="Edit", name="Text Editor", bbox=(100, 100, 500, 400))],
    )


@pytest.mark.asyncio
async def test_orchestrator_read_only_and_mode_cycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    copied: list[str] = []
    monkeypatch.setattr("sylva.app.pyperclip.copy", lambda txt: copied.append(txt))

    cfg = load_config(root_dir=tmp_path)
    brain = FakeBrain(
        AnalysisResult(
            summary="Jawaban singkat di toast",
            full_answer="Jawaban lengkap untuk clipboard",
            proposed_actions=[ActionStep(kind="type_text", element_id="E1", text="hi", reason="Type")],
        )
    )
    notifier = FakeNotifier()
    app = SylvaApp(config=cfg, brain=brain, notifier=notifier)

    res = await app.process_trigger(user_prompt="jelaskan ini", capture_fn=_fake_capture, uia_fn=_fake_uia)
    assert res is not None
    assert copied == ["Jawaban lengkap untuk clipboard"]
    assert notifier.calls[-1][0] == "answer"

    app.cycle_mode()
    assert app.get_mode() == OperatingMode.READ_ONLY
    assert notifier.calls[-1][0] == "info"
    assert "dinonaktifkan" in notifier.calls[-1][2]

    app.set_mode(OperatingMode.FULL_ACTION, notify=False)
    assert app.get_mode() == OperatingMode.READ_ONLY


@pytest.mark.asyncio
async def test_orchestrator_hybrid_and_full_action_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sylva.app.pyperclip.copy", lambda txt: None)
    monkeypatch.setattr(
        "sylva.config.AVAILABLE_MODES",
        (OperatingMode.READ_ONLY, OperatingMode.HYBRID, OperatingMode.FULL_ACTION),
    )
    cfg = load_config(root_dir=tmp_path)
    brain = FakeBrain(
        AnalysisResult(
            summary="Siap ketik teks",
            full_answer="Mengetik teks ke Notepad",
            proposed_actions=[ActionStep(kind="type_text", element_id="E1", text="Halo", reason="Ketik Halo")],
            risk_level="safe",
        )
    )
    notifier = FakeNotifier()
    app = SylvaApp(config=cfg, brain=brain, notifier=notifier)
    app.executor.execute_steps = MagicMock(
        return_value=MagicMock(executed_count=1, total_planned=1, aborted=False, error="", descriptions=["Ketik Halo"])
    )

    # Hybrid waits for confirmation
    app.set_mode(OperatingMode.HYBRID, notify=False)
    await app.process_trigger(capture_fn=_fake_capture, uia_fn=_fake_uia)
    assert notifier.calls[-1][0] == "confirm"
    app.executor.execute_steps.assert_not_called()

    # Full Action executes safe steps automatically
    app.set_mode(OperatingMode.FULL_ACTION, notify=False)
    await app.process_trigger(capture_fn=_fake_capture, uia_fn=_fake_uia)
    assert app.executor.execute_steps.call_count == 1
    assert notifier.calls[-1][0] == "answer"
    assert "Selesai (1 aksi)" in notifier.calls[-1][1]
