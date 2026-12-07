"""Tests for Whiplash Mode physics, bullwhip renderer, interaction lock, Settings UI, and app wiring."""

from __future__ import annotations

import math
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

from sylva.app import SylvaApp
from sylva.config import OperatingMode, VisualMode, load_config
from sylva.ui.companion_renderer import CompanionState
from sylva.ui.companion_widget import COMPANION_SIZE, DesktopCompanionWidget
from sylva.ui.settings_window import show_settings_window
from sylva.ui.whiplash import (
    BASE_HANDLE_ANGLE,
    WhiplashPhysics,
    WhiplashRenderer,
    WhipSfxPlayer,
)


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def _send_mouse(
    widget: DesktopCompanionWidget,
    etype: QMouseEvent.Type,
    pos: QPoint,
    button: Qt.MouseButton,
) -> None:
    gpos = widget.mapToGlobal(pos)
    btns = button if etype != QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    ev = QMouseEvent(etype, pos, gpos, button, btns, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)


def test_whip_sfx_asset_exists_and_player_closes_cleanly(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    sfx_file = repo_root / "assets" / "sfx" / "whip_crack.mp3"
    assert sfx_file.exists()
    assert sfx_file.stat().st_size > 1000

    player = WhipSfxPlayer(tmp_path / "missing.mp3", enabled=True)
    player.play()
    player.close()


def test_whiplash_physics_gravity_diagonal_and_single_far_left_crack() -> None:
    phys = WhiplashPhysics(handle_x=520.0, handle_y=220.0, whip_length_px=240.0, gravity_scale=1.15)
    assert math.isclose(phys.handle_angle, BASE_HANDLE_ANGLE, abs_tol=1e-6)

    # Settling under gravity places tip below handle and never cracks
    cracks_idle = 0
    now = 1.0
    for _ in range(45):
        now += 0.016
        if phys.step(0.016, 1200.0, 800.0, now=now):
            cracks_idle += 1
    assert cracks_idle == 0
    assert phys.nodes[-1].y > phys.handle_y + 150.0

    # Gentle lift / slow drag must never crack
    phys.begin_drag(520.0, 220.0)
    cracks_slow = 0
    for step_idx in range(30):
        now += 0.016
        phys.move_handle(520.0 - step_idx * 3.0, 180.0)
        if phys.step(0.016, 1200.0, 800.0, now=now):
            cracks_slow += 1
    assert cracks_slow == 0

    # Rightward wind-up must never crack
    cracks_right = 0
    for step_idx in range(18):
        now += 0.016
        phys.move_handle(430.0 + step_idx * 22.0, 180.0)
        if phys.step(0.016, 1200.0, 800.0, now=now):
            cracks_right += 1
    assert cracks_right == 0

    # Strong leftward flick -> holds steady while wave unrolls to far-left tip -> cracks STRICTLY ONCE
    cracks_left: list[tuple[float, float]] = []
    start_x = phys.handle_x
    for i in range(12):
        now += 0.016
        ease = 1.0 - (1.0 - (i + 1) / 12.0) ** 3
        phys.move_handle(start_x - 310.0 * ease, 180.0 + 40.0 * math.sin(ease * math.pi))
        if phys.step(0.016, 1200.0, 800.0, now=now):
            cracks_left.append((phys.nodes[-1].x, phys.handle_x))
    for _ in range(35):
        now += 0.016
        if phys.step(0.016, 1200.0, 800.0, now=now):
            cracks_left.append((phys.nodes[-1].x, phys.handle_x))

    assert len(cracks_left) == 1
    tip_x, h_x = cracks_left[0]
    assert tip_x <= h_x - phys.whip_length_px * 0.64


def test_whiplash_renderer_draws_handle_and_cord(qt_app: QApplication) -> None:
    phys = WhiplashPhysics(handle_x=220.0, handle_y=120.0, whip_length_px=220.0)
    for idx in range(20):
        phys.step(0.016, 600.0, 500.0, now=1.0 + idx * 0.016)

    img = QImage(600, 500, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    WhiplashRenderer().render(painter, phys)
    painter.end()

    # Handle center pixel should be opaque leather brown
    assert img.pixelColor(220, 120).alpha() > 200
    # Lower whip cord area should contain non-transparent pixels
    cord_alpha_sum = sum(
        img.pixelColor(x, y).alpha()
        for x in range(170, 240, 2)
        for y in range(180, 320, 4)
    )
    assert cord_alpha_sum > 0


def test_companion_whiplash_locks_other_interactions_and_restores(qt_app: QApplication) -> None:
    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)
    widget.set_thinking(True, "...")
    assert widget._thinking_bubble.isVisible() is True

    # Activate Whiplash Mode -> dismisses bubbles, expands canvas, locks other interactions
    assert widget.set_whiplash_active(True) is True
    assert widget.is_whiplash_active is True
    assert widget._thinking_bubble.isVisible() is False
    assert widget.width() > COMPANION_SIZE

    # Clicking away from handle does nothing and never triggers emotion/tap
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(12, 12), Qt.MouseButton.LeftButton)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(12, 12), Qt.MouseButton.LeftButton)
    assert widget._emotion_tier == 0
    assert widget._whiplash_physics.dragging is False

    # Dragging handle works smoothly
    hx = round(widget._whiplash_physics.handle_x)
    hy = round(widget._whiplash_physics.handle_y)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonPress, QPoint(hx, hy), Qt.MouseButton.LeftButton)
    assert widget._whiplash_physics.dragging is True
    _send_mouse(widget, QMouseEvent.Type.MouseMove, QPoint(hx - 40, hy - 30), Qt.MouseButton.LeftButton)
    assert math.isclose(widget._whiplash_physics.handle_x, float(hx - 40), abs_tol=2.0)
    _send_mouse(widget, QMouseEvent.Type.MouseButtonRelease, QPoint(hx - 40, hy - 30), Qt.MouseButton.LeftButton)
    assert widget._whiplash_physics.dragging is False

    # Other companion methods are suppressed while active
    widget.set_thinking(True, "...")
    assert widget._thinking_bubble.isVisible() is False
    widget._on_tick()
    assert widget._state == CompanionState.IDLE

    # Deactivate restores 96x96 Capsule Bot cleanly
    assert widget.set_whiplash_active(False) is False
    assert widget.is_whiplash_active is False
    assert widget.width() == COMPANION_SIZE
    assert widget.height() == COMPANION_SIZE
    widget.shutdown()


def test_settings_and_app_whiplash_toggle_and_lock(qt_app: QApplication, tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    assert cfg.hotkeys.toggle_whiplash == "Ctrl+Alt+W"
    assert cfg.hotkeys.toggle_whiplash_auto == "Ctrl+Shift+Alt+W"
    assert cfg.whiplash_skill.enabled is True
    assert cfg.whiplash_skill.auto_interval_sec == 3.0

    saved: list = []
    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda new_cfg, _auto: saved.append(new_cfg),
        auto_load_quota=False,
    )
    assert win.whiplash_accordion.isExpanded() is False
    assert win.whiplash_accordion.status_lbl.text() == "Aktif"
    win.toggle_whiplash_enabled.setChecked(False)
    win.toggle_whiplash_sfx.setChecked(False)
    win.spin_whiplash_length.setValue(300)
    win.spin_whiplash_gravity.setValue(140)
    win.spin_whiplash_interval.setValue(4)
    win.hk_toggle_whiplash.setText("Ctrl+Alt+Q")
    win.hk_toggle_whiplash_auto.setText("Ctrl+Shift+Alt+Q")
    qt_app.processEvents()
    assert win.whiplash_accordion.status_lbl.text() == "Nonaktif"

    win.save_btn.click()
    qt_app.processEvents()
    assert len(saved) == 1
    assert saved[0].whiplash_skill.enabled is False
    assert saved[0].whiplash_skill.sfx_enabled is False
    assert saved[0].whiplash_skill.whip_length_px == 300
    assert saved[0].whiplash_skill.gravity_scale == 1.4
    assert saved[0].whiplash_skill.auto_interval_sec == 4.0
    assert saved[0].hotkeys.toggle_whiplash == "Ctrl+Alt+Q"
    assert saved[0].hotkeys.toggle_whiplash_auto == "Ctrl+Shift+Alt+Q"

    # App wiring test
    cfg.visual_mode = VisualMode.DESKTOP_COMPANION
    notifier = MagicMock()
    app = SylvaApp(config=cfg, brain=MagicMock(), notifier=notifier)
    app.sync_visual_mode_ui()
    assert app._companion is not None

    app.toggle_whiplash_mode()
    assert app._whiplash_active is True
    app._drain_ui_queue()
    assert app._companion.is_whiplash_active is True

    # Other companion triggers do nothing while Whiplash is active
    app.open_quick_prompt()
    app.toggle_quick_chat()
    assert app._chat_window is None

    # Emergency stop cleanly exits Whiplash Mode
    app.trigger_emergency_stop()
    assert app._whiplash_active is False
    app._drain_ui_queue()
    assert app._companion.is_whiplash_active is False

    app._companion.shutdown()


def test_auto_whip_target_interior_and_3s_jump_crack_cycle(qt_app: QApplication) -> None:
    from sylva.ui.whiplash import AutoWhipController, pick_auto_whip_target

    w, h, whip_len = 1920.0, 1080.0, 255.0
    for _ in range(40):
        tx, ty = pick_auto_whip_target(w, h, whip_len)
        assert tx >= 280.0
        assert tx <= w - 240.0
        assert ty >= 135.0
        assert ty <= h - 175.0

    phys = WhiplashPhysics(handle_x=900.0, handle_y=500.0, whip_length_px=whip_len)
    ctrl = AutoWhipController(interval_sec=3.0)
    ctrl.start(900.0, 500.0, w, h, phys)

    cracks_cycle1 = 0
    now = 10.0
    pose = None
    for _ in range(180):  # ~2.88s
        dt = 0.016
        now += dt
        pose = ctrl.step(dt, w, h, phys)
        if phys.step(dt, w, h, now=now):
            ctrl.notify_cracked()
            cracks_cycle1 += 1
    assert cracks_cycle1 == 1
    assert pose is not None

    # Render character holding whip cleanly
    img = QImage(int(w), int(h), QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    WhiplashRenderer().render(
        painter,
        phys,
        companion_pos=(ctrl.char_x, ctrl.char_y),
        companion_pose=pose,
        companion_ground_y=ctrl.ground_y,
    )
    painter.end()
    assert img.pixelColor(round(ctrl.char_x), round(ctrl.char_y)).alpha() > 200

    # Advancing past 3.0s runs second jump and second single crack
    cracks_cycle2 = 0
    for _ in range(185):
        dt = 0.016
        now += dt
        ctrl.step(dt, w, h, phys)
        if phys.step(dt, w, h, now=now):
            ctrl.notify_cracked()
            cracks_cycle2 += 1
    assert cracks_cycle2 == 1


def test_global_input_stop_watcher_and_app_auto_whip(qt_app: QApplication, tmp_path: Path) -> None:
    from sylva.system.hotkeys import parse_hotkey
    from sylva.system.input_watcher import GlobalInputStopWatcher

    mods, vk = parse_hotkey("Ctrl+Shift+Alt+W")
    assert vk == ord("W")
    assert mods != 0

    stopped: list[bool] = []
    watcher = GlobalInputStopWatcher(on_stop=lambda: stopped.append(True))
    watcher.start(now=100.0, install_hooks=False)

    # Releasing/repeating activation chord keys within grace window does NOT stop
    assert watcher.handle_key_press("w", now=100.10) is False
    assert watcher.handle_key_press("ctrl_l", now=100.20) is False
    assert stopped == []

    # Pressing any key stops immediately (even within grace for non-chord keys, or after grace)
    assert watcher.handle_key_press("a", now=100.25) is True
    assert stopped == [True]
    assert watcher.is_watching is False

    # Mouse click after short mouse grace also stops
    watcher.start(now=200.0, install_hooks=False)
    assert watcher.handle_mouse_click(pressed=False, now=200.5) is False
    assert watcher.handle_mouse_click(pressed=True, now=200.3) is True
    assert len(stopped) == 2

    # App wiring for Ctrl+Shift+Alt+W variant + click stop
    cfg = load_config(root_dir=tmp_path)
    cfg.visual_mode = VisualMode.DESKTOP_COMPANION
    app = SylvaApp(config=cfg, brain=MagicMock(), notifier=MagicMock())
    app.sync_visual_mode_ui()
    assert app._companion is not None

    app.toggle_whiplash_auto_mode()
    assert app._whiplash_active is True
    assert app._whiplash_variant == "auto_jump"
    app._drain_ui_queue()
    assert app._companion.is_whiplash_active is True
    assert app._companion.whiplash_variant == "auto_jump"

    # Mouse click on companion stops auto_jump cleanly
    _send_mouse(app._companion, QMouseEvent.Type.MouseButtonPress, QPoint(50, 50), Qt.MouseButton.LeftButton)
    app._drain_ui_queue()
    assert app._whiplash_active is False
    assert app._companion.is_whiplash_active is False
    assert app._companion.width() == COMPANION_SIZE

    app._companion.shutdown()


def test_whiplash_disabled_during_peak_rage_and_sad(qt_app: QApplication, tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    cfg.visual_mode = VisualMode.DESKTOP_COMPANION
    app = SylvaApp(config=cfg, brain=MagicMock(), notifier=MagicMock())
    app.sync_visual_mode_ui()
    companion = app._companion
    assert companion is not None

    # Peak Rage (tier 3) blocks both manual and auto-jump Whiplash
    companion._apply_disturbance(33, preferred_track="anger")
    assert companion.is_peak_emotion is True
    assert companion.set_whiplash_active(True, variant="manual") is False
    assert companion.set_whiplash_active(True, variant="auto_jump") is False
    app.toggle_whiplash_mode()
    assert app._whiplash_active is False
    app.toggle_whiplash_auto_mode()
    assert app._whiplash_active is False
    assert companion.is_whiplash_active is False

    # Peak Sad (tier 3) also blocks both variants
    companion._reset_emotion()
    companion._apply_disturbance(33, preferred_track="sad")
    assert companion.is_peak_emotion is True
    assert companion.set_whiplash_active(True, variant="manual") is False
    app.toggle_whiplash_mode()
    app.toggle_whiplash_auto_mode()
    assert app._whiplash_active is False
    assert companion.is_whiplash_active is False

    # Once emotion cools below tier 3, Whiplash works normally again
    companion._reset_emotion()
    assert companion.is_peak_emotion is False
    app.toggle_whiplash_mode()
    assert app._whiplash_active is True
    app._drain_ui_queue()
    assert companion.is_whiplash_active is True

    companion.shutdown()
