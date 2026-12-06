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
    assert notifier.calls[-1] == ("answer", "SYLVA: Jawaban Siap", "Jawaban singkat di toast")

    # Quiet Tray notification policy: ONLY Aktif, Pengaturan Disimpan, Jawaban Output, and Masih Berjalan
    notifier.calls.clear()
    app.notifier.notify_info(title="SYLVA Aktif", message="Ready")
    app.notifier.notify_info(title="SYLVA: Pengaturan Disimpan", message="Saved")
    app.notifier.notify_info(title="SYLVA", message="Analisis sebelumnya masih berjalan...")
    app.notifier.notify_info(title="SYLVA: Menganalisis", message="Membaca layar aktif...")
    app.notifier.notify_info(title="SYLVA: Emergency Stop", message="Stopped")
    app.cycle_mode()
    assert app.get_mode() == OperatingMode.READ_ONLY
    assert [c[1] for c in notifier.calls] == ["SYLVA Aktif", "SYLVA: Pengaturan Disimpan", "SYLVA"]


@pytest.mark.asyncio
async def test_study_helper_passive_detection_routes_study_helper_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sylva.app.pyperclip.copy", lambda _txt: None)
    cfg = load_config(root_dir=tmp_path)
    cfg.study_helper.enabled = True

    brain = FakeBrain(
        AnalysisResult(
            summary="B. O(log n) - Ruang pencarian dibagi dua setiap iterasi.",
            full_answer="B. O(log n)\n1. Setiap langkah membuang setengah kandidat.",
            detected_intent="study_quiz",
        )
    )
    notifier = FakeNotifier()
    app = SylvaApp(config=cfg, brain=brain, notifier=notifier)

    res = await app.process_trigger(capture_fn=_fake_capture, uia_fn=_fake_uia)
    assert res is not None
    assert brain.last_request is not None
    assert brain.last_request.study_helper_enabled is True
    assert notifier.calls == [
        ("answer", "SYLVA: Study Helper", "B. O(log n) - Ruang pencarian dibagi dua setiap iterasi.")
    ]
