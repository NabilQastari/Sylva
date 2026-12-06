"""Tests for Visual Mode: config, Capsule Bot renderer, bubbles, physics, and app routing."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

from sylva.app import SylvaApp
from sylva.brain.base import AnalysisRequest, AnalysisResult
from sylva.capture.screen import ScreenCaptureResult
from sylva.capture.uia import WindowContextSnapshot
from sylva.config import OperatingMode, VisualMode, load_config
from sylva.ui.companion_bubbles import (
    BUBBLE_BG_TOP,
    BUBBLE_CTA_BG,
    BUBBLE_WELL_BG,
    CompanionMicroBubble,
    CompanionOutputBubble,
    CompanionPromptBubble,
    compute_anchored_pos,
    compute_output_duration_ms,
)
from sylva.ui.detail_popup import show_detail_popup
from sylva.ui.quick_chat import QuickChatWindow
from sylva.ui.companion_renderer import CompanionRenderer, CompanionState, build_pose_for_state
from sylva.ui.companion_widget import (
    DesktopCompanionWidget,
    ShakeDetector,
    classify_companion_zone,
    classify_throw,
)
from sylva.ui.settings_window import show_settings_window
from sylva.ui.theme import SHADOW_MARGIN


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_visual_mode_config_default_and_settings_switch(qt_app: QApplication, tmp_path: Path) -> None:
    from PySide6.QtGui import QColor
    from sylva.ui.companion_bubbles import BUBBLE_BG_TOP
    from sylva.ui.theme import BG_PANEL

    cfg = load_config(root_dir=tmp_path)
    assert cfg.visual_mode == VisualMode.QUIET_TRAY

    saved: list = []
    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda new_cfg, _auto: saved.append(new_cfg),
    )
    assert win._companion_theme is False
    assert win._card._bottom_color == QColor(BG_PANEL)

    idx = win.combo_visual_mode.findData(VisualMode.DESKTOP_COMPANION.value)
    assert idx >= 0
    win.combo_visual_mode.setCurrentIndex(idx)
    qt_app.processEvents()
    assert win._companion_theme is True
    assert win._card._top_color == QColor(BUBBLE_BG_TOP)

    win.save_btn.click()
    qt_app.processEvents()

    assert len(saved) == 1
    assert saved[0].visual_mode == VisualMode.DESKTOP_COMPANION


def test_companion_renderer_all_12_states_and_dynamic_crown_tint(qt_app: QApplication) -> None:
    renderer = CompanionRenderer()
    rendered_images: dict[CompanionState, QImage] = {}

    for state in CompanionState:
        img = QImage(96, 96, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        pose = build_pose_for_state(state, elapsed_sec=0.35, gaze_x=1.5, facing=1)
        renderer.render(painter, pose, size=96.0)
        painter.end()
        rendered_images[state] = img
        # Center pixel inside visor should be opaque Midnight Navy (#20243D) or limb/body
        assert img.pixelColor(48, 44).alpha() > 0

    # Crown pixel (top of capsule at x=48, y=22) shifts subtly per mood without harsh saturation
    idle_crown = rendered_images[CompanionState.IDLE].pixelColor(48, 23)
    crying_crown = rendered_images[CompanionState.CRYING].pixelColor(48, 25)
    dizzy_crown = rendered_images[CompanionState.DIZZY].pixelColor(48, 23)
    assert idle_crown != crying_crown
    assert idle_crown != dizzy_crown

    climb_pose = build_pose_for_state(CompanionState.CLIMB_SAD, elapsed_sec=0.35)
    assert climb_pose.eye_mode == "exhausted"
    assert climb_pose.mouth_mode == "pant"
    assert climb_pose.accent_mode == "sweat"


def test_bubble_smart_anchoring_and_hover_protection(qt_app: QApplication) -> None:
    screen = QRect(0, 0, 1280, 720)
    bubble_size = QSize(260 + SHADOW_MARGIN * 2, 120 + SHADOW_MARGIN * 2)

    # Normal bottom-right companion -> bubble above companion, clamped inside right edge
    pos_normal = compute_anchored_pos(QRect(1160, 600, 96, 96), bubble_size, screen)
    card_rect_normal = QRect(
        pos_normal.x() + SHADOW_MARGIN,
        pos_normal.y() + SHADOW_MARGIN,
        260,
        120,
    )
    assert screen.contains(card_rect_normal)
    assert card_rect_normal.bottom() < 600

    # Top edge companion -> bubble flips below companion
    pos_top = compute_anchored_pos(QRect(500, 12, 96, 96), bubble_size, screen)
    card_top_y = pos_top.y() + SHADOW_MARGIN
    assert card_top_y >= 12 + 96

    # Duration bounds
    assert compute_output_duration_ms("") == 4000
    assert 4000 <= compute_output_duration_ms("OK") <= 4500
    assert compute_output_duration_ms("x" * 500) == 8000

    # Hover pauses timer and leave resumes it
    bubble = CompanionOutputBubble()
    bubble.show_output(title="SYLVA", summary="Ringkas", anchor_rect=QRect(1000, 560, 96, 96), duration_ms=5000)
    assert bubble._hide_timer.isActive() is True
    bubble.enterEvent(None)
    assert bubble.is_hovered() is True
    assert bubble._hide_timer.isActive() is False
    bubble.leaveEvent(None)
    assert bubble.is_hovered() is False
    assert bubble._hide_timer.isActive() is True
    bubble.dismiss()
    bubble.close()

    # Micro-bubble shrinks both width and height cleanly when switching from long text to short text
    micro = CompanionMicroBubble()
    anchor = QRect(1000, 560, 56, 62)
    micro.show_message("Tekan shortcut untuk analisis", anchor)
    wide_w = micro.width()
    wide_h = micro.height()
    assert micro.label.height() >= 18
    micro.show_message("Siap", anchor)
    short_w = micro.width()
    short_h = micro.height()
    assert short_w < wide_w
    assert short_h <= wide_h
    micro.dismiss()
    micro.close()

    # DetailPopupWindow in Companion mode uses Lavender surface and anchors near companion
    detail = show_detail_popup(
        title="SYLVA: Detail",
        mode=OperatingMode.READ_ONLY,
        full_answer="Detail jawaban dalam mode companion",
        companion_theme=True,
        anchor_rect=anchor,
    )
    assert detail._companion_theme is True
    assert detail.card._top_color.name().lower() == BUBBLE_BG_TOP.lower()
    assert detail.well._bg_color.name().lower() == BUBBLE_WELL_BG.lower()
    detail.close()


def test_redesigned_output_prompt_and_opsi1_chat_bubbles(qt_app: QApplication) -> None:
    anchor = QRect(900, 520, 56, 62)

    # 1. Output Analisis Layar strips boilerplate title and hides buttons at rest (Opsi A hover-reveal)
    out = CompanionOutputBubble()
    out.show_output(
        title="SYLVA: Jawaban Siap",
        summary="Tombol Simpan nonaktif karena format email salah.",
        anchor_rect=anchor,
        on_detail=lambda: None,
    )
    assert out.title_lbl.text() == "Analisis layar"
    assert out._visor_badge.isVisibleTo(out) is True
    assert out._footer_widget.isVisibleTo(out) is False
    assert out._hover_bar.isVisibleTo(out) is False

    # Hover reveals top-right icon pill (Salin, Detail, Tutup); leaving hides it again
    out._hovered = True
    out._sync_hover_bar_visibility()
    assert out._hover_bar.isVisibleTo(out) is True
    assert out.copy_btn.isVisibleTo(out) is True
    assert out.detail_btn.isVisibleTo(out) is True
    assert out.close_btn.isVisibleTo(out) is True
    out._hovered = False
    out._sync_hover_bar_visibility()
    assert out._hover_bar.isVisibleTo(out) is False
    out.dismiss()

    out.show_output(title="SYLVA: Study Helper", summary="B. O(log n) — Pembahasan singkat.", anchor_rect=anchor)
    assert out.title_lbl.text() == "Study Helper"
    out.dismiss()
    out.close()

    # 3. Quick Prompt inline Kirim pill submits input
    prompt_submitted: list[str] = []
    prompt = CompanionPromptBubble(mode=OperatingMode.READ_ONLY, on_submit=prompt_submitted.append)
    prompt.open_for_anchor(mode=OperatingMode.READ_ONLY, anchor_rect=anchor)
    prompt.entry.setText("Jelaskan error ini")
    prompt.send_btn.click()
    qt_app.processEvents()
    assert prompt_submitted == ["Jelaskan error ini"]
    prompt.close()

    # 4. Quick Chat Opsi 1 (Unified Speech Bubble with tail, mini visor, Layar chip, compact collapse)
    chat = QuickChatWindow(
        mode=OperatingMode.READ_ONLY,
        model_name="gemini-4-hydrogen-high",
        include_screen_default=False,
        initial_messages=[],
        on_send=lambda *_args: None,
        on_reset=lambda: None,
    )
    chat.set_companion_theme(True)
    chat.anchor_to_rect(anchor)
    assert chat._card._tail_enabled is True
    assert chat._visor_badge.isVisibleTo(chat) is True
    assert chat._mode_dot.isVisibleTo(chat) is False
    assert chat._layar_chip.isVisibleTo(chat) is True
    assert chat.screen_toggle.isChecked() is False
    chat._layar_chip.click()
    assert chat.screen_toggle.isChecked() is True
    assert "Layar" in chat._layar_chip.text()

    expanded_w = chat.width()
    chat.set_collapsed(True)
    assert chat.width() < expanded_w
    assert chat.model_lbl.isVisibleTo(chat) is False
    chat.set_collapsed(False)
    assert chat.width() == expanded_w
    chat.close()


def test_physics_throw_shake_tap_and_shortcut_override(qt_app: QApplication) -> None:
    screen = QRect(0, 0, 1920, 1080)
    size = QSize(96, 96)

    assert classify_throw(-1200.0, 40.0, QPoint(500, 500), size, screen) == "left"
    assert classify_throw(1200.0, -50.0, QPoint(500, 500), size, screen) == "right"
    assert classify_throw(20.0, -1300.0, QPoint(500, 500), size, screen) == "up"
    assert classify_throw(20.0, 1300.0, QPoint(500, 500), size, screen) == "down"
    assert classify_throw(180.0, -120.0, QPoint(500, 500), size, screen) is None

    # Shake detector escalates SURPRISED -> DIZZY -> CRYING
    detector = ShakeDetector()
    t = 10.0
    state = CompanionState.SURPRISED
    for i in range(18):
        vx = 1100.0 if i % 2 == 0 else -1100.0
        state = detector.feed(t + i * 0.14, vx, 120.0)
    assert state == CompanionState.CRYING

    # Tap without drag triggers TAP_REACT + micro bubble
    widget = DesktopCompanionWidget()
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPoint(48, 48),
        QPoint(48, 48),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPoint(49, 48),
        QPoint(49, 48),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.mousePressEvent(press)
    widget.mouseReleaseEvent(release)
    assert widget._state == CompanionState.TAP_REACT
    assert widget._micro_bubble.isVisible() is True

    # Shortcut override cancels off-screen / return animation and snaps to default_pos
    widget._motion_mode = "edge_peek"
    widget._state = CompanionState.PEEK_ANNOYED
    widget.move(0, 200)
    widget.interrupt_for_shortcut()
    assert widget._motion_mode == "idle"
    assert widget._state == CompanionState.IDLE
    assert widget.pos() == widget.default_pos()

    # Lifting above ground and releasing gently triggers gravity_drop before walking home
    dpos = widget.default_pos()
    widget._pos_x = float(dpos.x() - 250)
    widget._pos_y = float(max(20, dpos.y() - 320))
    widget.move(round(widget._pos_x), round(widget._pos_y))
    widget._begin_ground_or_drop(dpos)
    assert widget._motion_mode == "gravity_drop"
    for _ in range(220):
        widget._on_tick()
        if widget._motion_mode == "drop_land":
            break
    assert widget._motion_mode in ("drop_land", "idle")
    assert abs(widget.y() - dpos.y()) <= 2

    widget.shutdown()


@pytest.mark.asyncio
async def test_app_visual_mode_routes_output_and_live_switches(
    qt_app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sylva.app.pyperclip.copy", lambda _txt: None)
    monkeypatch.setattr("sylva.app.set_autostart_enabled", lambda enabled, _root: enabled)

    class FakeBrain:
        async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
            return AnalysisResult(summary="Ringkas companion", full_answer="Detail penuh companion")

    class FakeNotifier:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def notify_info(self, title: str, message: str, short_duration: bool = True) -> None:
            self.calls.append(("info", title))

        def notify_answer(self, title: str, summary: str, request_id: str, on_action) -> None:
            self.calls.append(("answer", summary))

        def notify_confirm_actions(self, title: str, summary: str, action_count: int, request_id: str, on_action) -> None:
            self.calls.append(("confirm", summary))

    cfg = load_config(root_dir=tmp_path)
    cfg.visual_mode = VisualMode.DESKTOP_COMPANION
    notifier = FakeNotifier()
    app = SylvaApp(config=cfg, brain=FakeBrain(), notifier=notifier)
    companion = app.sync_visual_mode_ui()
    assert companion is not None

    cap = ScreenCaptureResult(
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
    uia = WindowContextSnapshot(hwnd=1, window_title="Editor", process_name="code.exe")

    await app.process_trigger(user_prompt="cek layar", capture_fn=lambda: cap, uia_fn=lambda: uia)
    app._drain_ui_queue()
    qt_app.processEvents()

    # Routed to Companion output bubble, NOT Windows Toast FakeNotifier
    assert notifier.calls == []
    assert companion._output_bubble.isVisible() is True
    assert companion._output_bubble.summary_lbl.text() == "Ringkas companion"
    assert companion.has_blocking_ui() is True

    # Attach QuickChatWindow and verify Lavender companion theme + drag anchoring
    chat = app._get_or_create_chat_window()
    assert chat._companion_theme is True
    companion.attach_quick_chat(chat)
    chat.show()
    companion.move(300, 400)
    companion.reposition_anchored_windows()
    assert chat._anchor_rect == companion.visual_anchor_rect()

    # Live switch back to Quiet Tray tears down companion, restores dark QuickChat theme, and uses Toast notifier
    quiet_cfg = cfg.model_copy(deep=True)
    quiet_cfg.visual_mode = VisualMode.QUIET_TRAY
    app.apply_settings(quiet_cfg, autostart_enabled=False)
    app._drain_ui_queue()
    qt_app.processEvents()

    assert app._companion is None
    assert chat._companion_theme is False
    assert notifier.calls[-1][0] == "info"
    chat.close()


def test_desktop_companion_cross_thread_quit_exits_qt_cleanly(
    qt_app: QApplication, tmp_path: Path
) -> None:
    import threading
    from PySide6.QtCore import QObject, QTimer, Qt, Signal

    class FakeBrain:
        async def analyze(self, request: AnalysisRequest) -> AnalysisResult:
            return AnalysisResult(summary="ok", full_answer="ok")

    cfg = load_config(root_dir=tmp_path)
    cfg.visual_mode = VisualMode.DESKTOP_COMPANION
    app = SylvaApp(config=cfg, brain=FakeBrain())
    app._qt_app = qt_app
    app._running = True

    class _Bridge(QObject):
        requested = Signal()

    bridge = _Bridge()
    bridge.requested.connect(app._shutdown_qt_ui, Qt.ConnectionType.QueuedConnection)
    app._qt_shutdown_bridge = bridge

    ui_timer = QTimer()
    ui_timer.timeout.connect(app._drain_ui_queue)
    ui_timer.start(40)
    app._ui_timer = ui_timer

    companion = app.sync_visual_mode_ui()
    assert companion is not None
    companion._micro_bubble.show_message("Siap", companion.visual_anchor_rect(), duration_ms=5000)

    destroyed_flag = False

    def _on_destroyed() -> None:
        nonlocal destroyed_flag
        destroyed_flag = True

    companion.destroyed.connect(_on_destroyed)

    fallback_hit = False

    def _fallback_quit() -> None:
        nonlocal fallback_hit
        fallback_hit = True
        qt_app.quit()

    # Simulate clicking Quit from pystray's non-Qt background thread
    bg = threading.Thread(target=app.shutdown, daemon=True)
    QTimer.singleShot(80, bg.start)
    # Safety fallback in case quit fails so pytest never hangs forever
    fallback_timer = QTimer()
    fallback_timer.setSingleShot(True)
    fallback_timer.timeout.connect(_fallback_quit)
    fallback_timer.start(2500)

    qt_app.exec()
    fallback_timer.stop()
    bg.join(timeout=1.5)

    assert fallback_hit is False
    assert app._running is False
    assert app._companion is None
    assert destroyed_flag is True


def test_companion_idle_play_initiative_and_all_random_acts(
    qt_app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    # 1. Config defaults & Settings UI toggle roundtrip
    cfg = load_config(root_dir=tmp_path)
    assert cfg.companion.idle_play_enabled is True
    assert cfg.companion.idle_play_min_seconds == 120
    assert cfg.companion.idle_play_max_seconds == 210
    assert cfg.companion.sleep_enabled is True
    assert cfg.companion.sleep_after_seconds == 600

    saved: list = []
    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda new_cfg, _auto: saved.append(new_cfg),
        auto_load_quota=False,
    )
    assert win.toggle_companion_idle_play.isChecked() is True
    assert win.toggle_companion_sleep.isChecked() is True
    win.toggle_companion_idle_play.setChecked(False)
    win.toggle_companion_sleep.setChecked(False)
    win.save_btn.click()
    qt_app.processEvents()
    assert len(saved) == 1
    assert saved[0].companion.idle_play_enabled is False
    assert saved[0].companion.sleep_enabled is False

    # 2. Controlled monotonic clock to verify inactivity trigger, suppression, and all 6 acts
    fake_now = [1000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    suppressed = [False]
    widget = DesktopCompanionWidget()
    widget.configure_idle_play(
        enabled=True,
        min_seconds=10.0,
        max_seconds=10.0,
        suppressed_fn=lambda: suppressed[0],
    )
    widget.spawn_at_default(show_now=True)
    qt_app.processEvents()

    # Suppressed (e.g. external busy callback) resets inactivity and does NOT start idle play
    suppressed[0] = True
    for _ in range(300):
        fake_now[0] += 0.05
        widget._on_tick()
    assert widget._motion_mode == "idle"
    assert widget._inactivity_elapsed == 0.0

    # Unsuppressed inactivity triggers a random idle play act after delay
    suppressed[0] = False
    for _ in range(250):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._motion_mode.startswith("idle_"):
            break
    assert widget._motion_mode.startswith("idle_")
    first_act = widget._last_idle_act
    assert first_act in cw.IDLE_PLAY_ACTS

    # Shortcut immediately interrupts active idle play and snaps home
    widget.interrupt_for_shortcut()
    assert widget._motion_mode == "idle"
    assert widget._state == CompanionState.IDLE
    assert widget.pos() == widget.default_pos()

    # Every one of the 6 idle play acts completes cleanly back to idle at default_pos
    geom = widget._screen_geom()
    dpos = widget.default_pos()
    for act in cw.IDLE_PLAY_ACTS:
        widget.spawn_at_default(show_now=True)
        started = widget._trigger_random_idle_play(geom, dpos, act_name=act)
        assert started == act
        for _ in range(600):
            fake_now[0] += 0.05
            widget._on_tick()
            if widget._motion_mode == "idle" and widget._state == CompanionState.IDLE:
                break
        assert widget._motion_mode == "idle", f"{act} did not return to idle"
        assert widget._state == CompanionState.IDLE
        assert (widget.pos() - dpos).manhattanLength() <= 2
        widget._micro_bubble.dismiss()

    widget.shutdown()


def test_companion_sleeps_after_10_min_inactivity_and_wakes_on_activity(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    sleep_pose = build_pose_for_state(CompanionState.SLEEPING, elapsed_sec=0.5)
    assert sleep_pose.eye_mode == "sleeping"
    assert sleep_pose.mouth_mode == "sleep"
    assert sleep_pose.accent_mode == "sleeping"

    fake_now = [2000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    suppressed = [False]
    widget = DesktopCompanionWidget()
    widget.configure_idle_play(
        enabled=True,
        min_seconds=6.0,
        max_seconds=6.0,
        sleep_enabled=True,
        sleep_after_seconds=20.0,
        suppressed_fn=lambda: suppressed[0],
    )
    widget.spawn_at_default(show_now=True)
    qt_app.processEvents()

    # Idle play triggers first around 6s, then user inactivity continues up to 20s -> SLEEPING
    saw_idle_play = False
    for _ in range(700):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._motion_mode.startswith("idle_"):
            saw_idle_play = True
        if widget._motion_mode == "sleeping":
            break

    assert saw_idle_play is True
    assert widget._motion_mode == "sleeping"
    assert widget._state == CompanionState.SLEEPING
    assert (widget.pos() - widget.default_pos()).manhattanLength() <= 2

    # Tapping sleeping companion wakes her up with TAP_REACT and wake-up micro bubble
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPoint(48, 48),
        QPoint(48, 48),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPoint(48, 48),
        QPoint(48, 48),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.mousePressEvent(press)
    widget.mouseReleaseEvent(release)
    assert widget._state == CompanionState.TAP_REACT
    assert widget._motion_mode == "tap_pause"
    assert "bangun" in widget._micro_bubble.label.text().lower()
    widget._micro_bubble.dismiss()

    # Shortcut wakes sleeping companion immediately
    widget._enter_sleep()
    assert widget._state == CompanionState.SLEEPING
    widget.interrupt_for_shortcut()
    assert widget._motion_mode == "idle"
    assert widget._state == CompanionState.IDLE

    # Suppression wakes sleeping companion on tick
    widget._enter_sleep()
    suppressed[0] = True
    fake_now[0] += 0.05
    widget._on_tick()
    assert widget._motion_mode == "idle"
    assert widget._state == CompanionState.IDLE

    widget.shutdown()


def _send_mouse(widget: DesktopCompanionWidget, ev_type: QMouseEvent.Type, local_pos: QPoint, buttons: Qt.MouseButton) -> None:
    global_pos = widget.mapToGlobal(local_pos)
    ev = QMouseEvent(
        ev_type,
        local_pos,
        global_pos,
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    if ev_type == QMouseEvent.Type.MouseButtonPress:
        widget.mousePressEvent(ev)
    elif ev_type == QMouseEvent.Type.MouseMove:
        widget.mouseMoveEvent(ev)
    else:
        widget.mouseReleaseEvent(ev)


def test_companion_hitbox_zones_and_bottom_only_drag(qt_app: QApplication) -> None:
    assert classify_companion_zone(QPoint(48, 25)) == "head"
    assert classify_companion_zone(QPoint(48, 42)) == "eyes"
    assert classify_companion_zone(QPoint(28, 44)) == "cheek_left"
    assert classify_companion_zone(QPoint(68, 44)) == "cheek_right"
    assert classify_companion_zone(QPoint(48, 48)) == "torso"
    assert classify_companion_zone(QPoint(48, 60)) == "torso"
    assert classify_companion_zone(QPoint(48, 72)) == "bottom"

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)
    start_pos = widget.pos()

    # Holding & moving on non-bottom zones (head, eyes, cheeks, torso) MUST NOT move widget
    for pt in (QPoint(48, 26), QPoint(48, 42), QPoint(28, 44), QPoint(68, 44), QPoint(48, 58)):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, pt, Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseMove, pt + QPoint(40, -30), Qt.MouseButton.LeftButton)
        assert widget._dragging is False
        assert widget.pos() == start_pos
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, pt + QPoint(40, -30), Qt.MouseButton.NoButton)
        widget._micro_bubble.dismiss()

    # Reset emotion accumulated during eye/cheek probes, then verify bottom drag DOES move widget
    widget._reset_emotion()
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 72), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseMove, QPoint(18, 42), Qt.MouseButton.LeftButton)
    assert widget._dragging is True
    assert widget.pos() != start_pos
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(18, 42), Qt.MouseButton.NoButton)

    widget.shutdown()


def test_companion_anger_two_tier_rage_cooldown_and_shortcut_rules(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    fake_now = [3000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)
    dpos = widget.default_pos()

    # 5 pokes stay below Tier 1 (now 3x higher: T1=9, T2=21, Peak=33); 9 pokes reach Tier 1 (Kesal)
    for _ in range(5):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 42), Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 42), Qt.MouseButton.NoButton)
    assert widget._emotion_tier == 0
    for _ in range(4):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 42), Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 42), Qt.MouseButton.NoButton)
    assert widget._emotion_track == "anger"
    assert widget._emotion_tier == 1
    assert widget._state == CompanionState.ANNOYED_T1
    tap_t1_pose = build_pose_for_state(CompanionState.TAP_REACT, elapsed_sec=0.2, emotion_overlay="angry_t1")
    assert tap_t1_pose.eye_mode == "annoyed"
    assert tap_t1_pose.head_mood == "annoyed"
    widget.interrupt_for_shortcut()
    assert widget._emotion_tier == 0
    assert widget._state == CompanionState.IDLE

    # Combination rule: poking/pinching during active walk_home does NOT abort walk_home
    widget._pos_x = float(dpos.x() - 120)
    widget.move(round(widget._pos_x), round(widget._pos_y))
    widget._walk_mood = CompanionState.WALK_CALM
    widget._set_motion("walk_home")
    for _ in range(21):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(68, 44), Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(68, 44), Qt.MouseButton.NoButton)
    assert widget._motion_mode == "walk_home"
    assert widget._emotion_tier == 2
    assert widget._walk_mood == CompanionState.WALK_ANNOYED

    # Tier 2 persists through shortcuts (THINKING/SPEAKING keep angry_t2 overlay) & angry tap text + eye colab
    widget.interrupt_for_shortcut()
    assert widget._emotion_tier == 2
    assert widget._state == CompanionState.ANGRY_T2
    thinking_pose = build_pose_for_state(CompanionState.THINKING, elapsed_sec=0.2, emotion_overlay="angry_t2")
    assert thinking_pose.head_mood == "angry"
    assert thinking_pose.eye_mode == "angry_glare"
    assert thinking_pose.anger_mark is True
    tap_angry_pose = build_pose_for_state(CompanionState.TAP_REACT, elapsed_sec=0.2, emotion_overlay="angry_t2")
    assert tap_angry_pose.eye_mode == "angry_glare"
    assert tap_angry_pose.anger_mark is True
    poke_angry_pose = build_pose_for_state(CompanionState.EYE_POKE, elapsed_sec=0.2, emotion_overlay="angry_t2")
    assert poke_angry_pose.brow_overlay == "angry"

    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 58), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 58), Qt.MouseButton.NoButton)
    assert widget._micro_bubble.label.text() in ("APASIH?!", "STOP!", "Lagi gak mood!", "😡")
    widget._micro_bubble.dismiss()

    # Wait out tap_pause, then +12 cheek pinches (21 + 12 = 33) while displaced -> RAGE walking home!
    widget._pos_x = float(dpos.x() - 140)
    widget.move(round(widget._pos_x), round(widget._pos_y))
    widget._set_motion("idle")
    widget._set_state(CompanionState.ANGRY_T2)
    for _ in range(12):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(28, 44), Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(28, 44), Qt.MouseButton.NoButton)

    assert widget._emotion_tier == 3
    assert widget._motion_mode == "peak_rage"
    assert widget._peak_phase == "rage_walk"
    assert widget._state == CompanionState.RAGE

    rage_walk_pose = build_pose_for_state(CompanionState.RAGE, elapsed_sec=0.3, walking=True)
    assert rage_walk_pose.flame_aura is True
    assert rage_walk_pose.show_feet is True

    # Cannot be disturbed or petted during RAGE walk, and 10s countdown hasn't started yet
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 25), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 25), Qt.MouseButton.NoButton)
    widget.interrupt_for_shortcut()
    assert widget._emotion_tier == 3
    assert widget._peak_phase == "rage_walk"
    assert widget._peak_timer == pytest.approx(10.0)

    # Advance ticks until arriving at default -> rage_default starts 10s countdown -> drops to T2
    for _ in range(120):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._peak_phase == "rage_default":
            break
    assert widget._peak_phase == "rage_default"
    assert (widget.pos() - dpos).manhattanLength() <= 2

    for _ in range(250):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._emotion_tier == 2:
            break
    assert widget._emotion_tier == 2
    assert widget._state == CompanionState.ANGRY_T2

    # Head-pat in Tier 2 has NO chat bubble, softens expression (colab soothed), and calms gradually (~1.5s/pat)
    widget._micro_bubble.dismiss()
    rem_before = widget._emotion_timer
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 25), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 25), Qt.MouseButton.NoButton)
    assert not widget._micro_bubble.isVisible()
    assert widget._zone_react_state is None
    assert widget._soothed_until > fake_now[0]
    assert widget._emotion_timer == pytest.approx(rem_before - 1.5, abs=0.05)
    assert widget.current_badge_expression() == "angry_t2_soothed"
    soothed_pose = build_pose_for_state(
        CompanionState.ANGRY_T2, elapsed_sec=0.2, emotion_overlay="angry_t2", soothed=True
    )
    assert soothed_pose.eye_mode == "angry_glare"
    assert soothed_pose.anger_mark is True
    assert soothed_pose.blush_mode == "soft"
    assert soothed_pose.mouth_mode == "frown"

    for _ in range(600):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._emotion_tier == 0:
            break
    assert widget._emotion_tier == 0
    assert widget._state == CompanionState.IDLE

    widget._micro_bubble.dismiss()
    widget.shutdown()


def test_dynamic_mini_visor_badge_syncs_across_bubbles(qt_app: QApplication) -> None:
    from sylva.config import OperatingMode
    from sylva.ui.quick_chat import QuickChatWindow

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)

    chat = QuickChatWindow(
        mode=OperatingMode.READ_ONLY,
        model_name="gemini-2.5-flash",
        include_screen_default=False,
        initial_messages=[],
        on_send=lambda *_a: None,
        on_reset=lambda: None,
    )
    widget.attach_quick_chat(chat)
    prompt = widget.open_prompt_bubble(OperatingMode.READ_ONLY, on_submit=lambda _text: None)

    assert widget.current_badge_expression() == "normal"
    assert prompt._visor_badge.expression() == "normal"
    assert chat._visor_badge.expression() == "normal"
    assert widget._output_bubble._visor_badge.expression() == "normal"

    widget._apply_disturbance(21, preferred_track="anger")
    assert widget.current_badge_expression() == "angry_t2"
    assert prompt._visor_badge.expression() == "angry_t2"
    assert chat._visor_badge.expression() == "angry_t2"
    assert widget._output_bubble._visor_badge.expression() == "angry_t2"

    # Petting while Tier 2 switches badge to *_soothed
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 25), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 25), Qt.MouseButton.NoButton)
    assert prompt._visor_badge.expression() == "angry_t2_soothed"
    assert chat._visor_badge.expression() == "angry_t2_soothed"

    # Peak sadness syncs cry_loud to badges and renders cleanly across expressions
    widget._reset_emotion()
    widget._apply_disturbance(33, preferred_track="sad")
    assert chat._visor_badge.expression() == "cry_loud"
    for expr in ("normal", "head_pat", "thinking", "angry_t2", "rage", "sad_t2_soothed", "cry_loud"):
        prompt._visor_badge.set_expression(expr)
        img = QImage(20, 13, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        prompt._visor_badge.render(img)
        assert img.pixelColor(10, 6).alpha() > 0

    prompt.close()
    chat.close()
    widget._micro_bubble.dismiss()
    widget.shutdown()


def test_companion_sad_two_tier_nearest_edge_hide_and_medium_cry(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    fake_now = [4000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    widget = DesktopCompanionWidget()
    geom = widget._screen_geom()
    dpos = widget.default_pos()

    # Place near left half of screen -> nearest hide edge should be 'left'
    widget._pos_x = float(geom.left() + 180)
    widget._pos_y = float(dpos.y())
    widget.move(round(widget._pos_x), round(widget._pos_y))
    widget.show()

    # Trigger Sad Tier 1 (9 pts), then escalate +12 -> Tier 2 (21 pts) -> +12 -> Peak (33 pts)
    widget._apply_disturbance(9, preferred_track="sad")
    assert widget._emotion_track == "sad"
    assert widget._emotion_tier == 1
    assert widget._state == CompanionState.SAD_T1

    # Disturbing while sad keeps her on sad track and reaches Tier 2
    for _ in range(12):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(68, 44), Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(68, 44), Qt.MouseButton.NoButton)
    assert widget._emotion_track == "sad"
    assert widget._emotion_tier == 2
    assert widget._state == CompanionState.SAD_T2

    # Tier 2 sad persists through shortcut (and snaps to default_pos near right edge)
    widget.interrupt_for_shortcut()
    assert widget._emotion_tier == 2
    assert widget._state == CompanionState.SAD_T2
    speak_pose = build_pose_for_state(CompanionState.SPEAKING, elapsed_sec=0.2, emotion_overlay="sad_t2")
    assert speak_pose.head_mood == "sad_deep"
    assert speak_pose.eye_mode == "sad_deep"
    assert speak_pose.tear_level == "medium"
    tap_sad_pose = build_pose_for_state(CompanionState.TAP_REACT, elapsed_sec=0.2, emotion_overlay="sad_t2")
    assert tap_sad_pose.eye_mode == "sad_deep"
    assert tap_sad_pose.tear_level == "medium"
    poke_sad_pose = build_pose_for_state(CompanionState.EYE_POKE, elapsed_sec=0.2, emotion_overlay="sad_t2")
    assert poke_sad_pose.brow_overlay == "sad"

    # Place back near left half before pushing to Sad Peak -> runs to nearest 'left' edge
    widget._pos_x = float(geom.left() + 180)
    widget._pos_y = float(dpos.y())
    widget.move(round(widget._pos_x), round(widget._pos_y))
    for _ in range(12):
        _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 42), Qt.MouseButton.LeftButton)
        _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 42), Qt.MouseButton.NoButton)
    assert widget._emotion_tier == 3
    assert widget._motion_mode == "peak_sad"
    assert widget._peak_phase == "sad_run_hide"
    assert widget._sad_hide_edge == "left"
    assert widget._state == CompanionState.CRY_LOUD

    cry_run_pose = build_pose_for_state(CompanionState.CRY_LOUD, elapsed_sec=0.3, walking=True)
    assert cry_run_pose.tear_level == "heavy_trail"
    assert cry_run_pose.show_feet is True

    # Run to edge -> hide 5s (sad_hide) -> walk medium home (sad_walk_medium) -> 10s at default -> Sad T2
    seen_phases: list[str] = [widget._peak_phase]
    for _ in range(1200):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._peak_phase and widget._peak_phase != seen_phases[-1]:
            seen_phases.append(widget._peak_phase)
        if widget._emotion_tier == 2:
            break

    assert seen_phases == ["sad_run_hide", "sad_hide", "sad_walk_medium", "sad_medium_default"]
    assert widget._emotion_tier == 2
    assert widget._state == CompanionState.SAD_T2
    assert (widget.pos() - dpos).manhattanLength() <= 2

    widget._micro_bubble.dismiss()
    widget.shutdown()


def test_dynamic_mini_visor_badge_syncs_across_bubbles(qt_app: QApplication) -> None:
    from sylva.config import OperatingMode
    from sylva.ui.quick_chat import QuickChatWindow

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)

    chat = QuickChatWindow(
        mode=OperatingMode.READ_ONLY,
        model_name="gemini-2.5-flash",
        include_screen_default=False,
        initial_messages=[],
        on_send=lambda *_a: None,
        on_reset=lambda: None,
    )
    widget.attach_quick_chat(chat)
    prompt = widget.open_prompt_bubble(OperatingMode.READ_ONLY, on_submit=lambda _text: None)

    assert widget.current_badge_expression() == "normal"
    assert prompt._visor_badge.expression() == "normal"
    assert chat._visor_badge.expression() == "normal"
    assert widget._output_bubble._visor_badge.expression() == "normal"

    widget._apply_disturbance(21, preferred_track="anger")
    assert widget.current_badge_expression() == "angry_t2"
    assert prompt._visor_badge.expression() == "angry_t2"
    assert chat._visor_badge.expression() == "angry_t2"
    assert widget._output_bubble._visor_badge.expression() == "angry_t2"

    # Petting while Tier 2 switches badge to *_soothed
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(48, 25), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(48, 25), Qt.MouseButton.NoButton)
    assert prompt._visor_badge.expression() == "angry_t2_soothed"
    assert chat._visor_badge.expression() == "angry_t2_soothed"

    # Peak sadness syncs cry_loud to badges and renders cleanly across expressions
    widget._reset_emotion()
    widget._apply_disturbance(33, preferred_track="sad")
    assert chat._visor_badge.expression() == "cry_loud"
    for expr in ("normal", "head_pat", "thinking", "angry_t2", "rage", "sad_t2_soothed", "cry_loud"):
        prompt._visor_badge.set_expression(expr)
        img = QImage(20, 13, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        prompt._visor_badge.render(img)
        assert img.pixelColor(10, 6).alpha() > 0

    prompt.close()
    chat.close()
    widget._micro_bubble.dismiss()
    widget.shutdown()
