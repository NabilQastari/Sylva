"""Tests for Fase 1: Move Default Position (bottom_left <-> bottom_right)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtWidgets import QApplication

from sylva.config import AppConfig, OperatingMode, VisualMode, load_config, save_config
from sylva.system.hotkeys import parse_hotkey
from sylva.ui.companion_bubbles import compute_anchored_layout
from sylva.ui.companion_renderer import CompanionState
from sylva.ui.companion_widget import (
    ANCHOR_WALK_SPEED,
    COMPANION_SIZE,
    DEFAULT_MARGIN_PX,
    DesktopCompanionWidget,
    compute_default_companion_pos,
)
from sylva.ui.settings_window import SettingsWindow


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_compute_default_companion_pos_left_and_right() -> None:
    screen = QRect(0, 0, 1920, 1080)
    right_pos = compute_default_companion_pos(screen, size=COMPANION_SIZE, margin=DEFAULT_MARGIN_PX, anchor="bottom_right")
    left_pos = compute_default_companion_pos(screen, size=COMPANION_SIZE, margin=DEFAULT_MARGIN_PX, anchor="bottom_left")

    assert right_pos == QPoint(1920 - COMPANION_SIZE - DEFAULT_MARGIN_PX, 1080 - COMPANION_SIZE - DEFAULT_MARGIN_PX)
    assert left_pos == QPoint(DEFAULT_MARGIN_PX, 1080 - COMPANION_SIZE - DEFAULT_MARGIN_PX)
    assert left_pos.y() == right_pos.y()
    assert left_pos.x() < right_pos.x()


def test_anchor_config_defaults_and_roundtrip(tmp_path: Path) -> None:
    cfg = AppConfig(root_dir=tmp_path)
    assert cfg.companion.default_anchor == "bottom_right"
    assert cfg.hotkeys.move_anchor_left == "Ctrl+Alt+Left"
    assert cfg.hotkeys.move_anchor_right == "Ctrl+Alt+Right"

    # Both default hotkeys parse cleanly for Win32 RegisterHotKey
    parse_hotkey(cfg.hotkeys.move_anchor_left)
    parse_hotkey(cfg.hotkeys.move_anchor_right)

    cfg.companion.default_anchor = "bottom_left"
    cfg.hotkeys.move_anchor_left = "Ctrl+Shift+Left"
    save_config(cfg)

    reloaded = load_config(tmp_path)
    assert reloaded.companion.default_anchor == "bottom_left"
    assert reloaded.hotkeys.move_anchor_left == "Ctrl+Shift+Left"


def test_request_default_anchor_walks_across_and_locks_while_moving(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    fake_now = [1000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)
    right_dpos = widget.default_pos()
    assert widget.default_anchor == "bottom_right"

    # Same anchor -> no-op
    assert widget.request_default_anchor("bottom_right") is False

    # Move right -> left starts relaxed anchor_walk
    assert widget.request_default_anchor("bottom_left") is True
    assert widget.default_anchor == "bottom_left"
    assert widget._motion_mode == "anchor_walk"
    assert widget._state == CompanionState.WALK_CALM
    assert ANCHOR_WALK_SPEED == pytest.approx(220.0)

    left_dpos = widget.default_pos()
    assert left_dpos.x() < right_dpos.x()

    # Cannot interrupt mid-walk to go back right
    fake_now[0] += 0.2
    widget._on_tick()
    assert widget.x() < right_dpos.x()
    assert widget.request_default_anchor("bottom_right") is False
    assert widget.default_anchor == "bottom_left"
    assert widget._motion_mode == "anchor_walk"

    # Finish walking to bottom_left
    for _ in range(400):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._motion_mode == "idle":
            break

    assert widget._motion_mode == "idle"
    assert (widget.pos() - left_dpos).manhattanLength() <= 2

    # Once arrived at default, switching back right is allowed again
    assert widget.request_default_anchor("bottom_right") is True
    assert widget._motion_mode == "anchor_walk"
    widget.shutdown()


def test_request_default_anchor_locks_during_return_and_peak_and_displaced(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    fake_now = [2000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)
    dpos = widget.default_pos()

    # Displaced idle waiting to return
    widget.move(dpos.x() - 120, dpos.y())
    assert widget.can_change_default_anchor() is False
    assert widget.request_default_anchor("bottom_left") is False

    # Walking home
    widget._set_motion("walk_home")
    assert widget.can_change_default_anchor() is False
    assert widget.request_default_anchor("bottom_left") is False

    # Dragging / throw / gravity drop
    for mode in ("dragging", "throw_fly", "offscreen_pause", "edge_peek", "edge_climb", "gravity_drop", "meteor_fall"):
        widget._set_motion(mode)
        assert widget.request_default_anchor("bottom_left") is False

    # Peak emotion
    widget.move(dpos)
    widget._set_motion("idle")
    widget._emotion_tier = 3
    assert widget.request_default_anchor("bottom_left") is False
    widget._emotion_tier = 0

    widget.shutdown()


def test_request_default_anchor_wakes_sleep_and_cancels_idle_play(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    fake_now = [3000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    widget = DesktopCompanionWidget()
    widget.spawn_at_default(show_now=True)

    # Sleeping -> wakes and walks to bottom_left
    widget._enter_sleep()
    assert widget._motion_mode == "sleeping"
    assert widget.request_default_anchor("bottom_left") is True
    assert widget._motion_mode == "anchor_walk"
    assert widget.default_anchor == "bottom_left"

    # Arrive at left
    for _ in range(400):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._motion_mode == "idle":
            break
    assert widget._motion_mode == "idle"

    # Trigger chatter idle play on bottom_left, then cancel & walk back right
    geom = widget._screen_geom()
    dpos = widget.default_pos()
    widget._trigger_random_idle_play(geom, dpos, act_name="curious_chatter")
    assert widget._motion_mode == "idle_chatter"
    assert widget._idle_chatter_bubble_active is True

    assert widget.request_default_anchor("bottom_right") is True
    assert widget._idle_chatter_bubble_active is False
    assert widget._motion_mode == "anchor_walk"
    assert widget.default_anchor == "bottom_right"

    widget._micro_bubble.dismiss()
    widget.shutdown()


def test_bottom_left_idle_play_directions_and_bubble_alignment(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sylva.ui import companion_widget as cw

    fake_now = [5000.0]
    monkeypatch.setattr(cw.time, "monotonic", lambda: fake_now[0])

    widget = DesktopCompanionWidget()
    widget.set_default_anchor_immediate("bottom_left")
    widget.spawn_at_default(show_now=True)
    geom = widget._screen_geom()
    dpos = widget.default_pos()

    # Wander stroll goes RIGHT when anchored bottom_left
    widget._trigger_random_idle_play(geom, dpos, act_name="wander_stroll")
    assert widget._idle_play_target.x() > dpos.x()

    # Edge peekaboo targets & peeks from LEFT edge when anchored bottom_left
    widget._trigger_random_idle_play(geom, dpos, act_name="edge_peekaboo")
    assert widget._idle_play_target.x() <= dpos.x()
    for _ in range(100):
        fake_now[0] += 0.05
        widget._on_tick()
        if widget._motion_mode == "idle_peek_in":
            break
    assert widget._peek_edge == "left"
    assert widget._facing == 1

    # Wide bubble alignment opens inward (left-aligned on left half, right-aligned on right half)
    screen = QRect(0, 0, 1920, 1080)
    bubble_size = QSize(380, 160)
    left_anchor = QRect(24, 960, 96, 96)
    right_anchor = QRect(1800, 960, 96, 96)

    left_pos, left_side, _ = compute_anchored_layout(left_anchor, bubble_size, screen, shadow_margin=26)
    right_pos, right_side, _ = compute_anchored_layout(right_anchor, bubble_size, screen, shadow_margin=26)
    assert left_side == "bottom"
    assert right_side == "bottom"
    assert left_pos.x() + 26 == left_anchor.left()
    assert (right_pos.x() + 26) + (bubble_size.width() - 52) - 1 == right_anchor.right()

    widget.shutdown()


def test_settings_window_saves_anchor_and_hotkeys(qt_app: QApplication) -> None:
    saved: list[AppConfig] = []
    cfg = AppConfig(visual_mode=VisualMode.DESKTOP_COMPANION)
    win = SettingsWindow(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda updated, _auto: saved.append(updated),
        auto_load_quota=False,
    )
    idx = win.combo_companion_anchor.findData("bottom_left")
    assert idx >= 0
    win.combo_companion_anchor.setCurrentIndex(idx)
    win.hk_move_anchor_left.setText("Ctrl+Alt+J")
    win.hk_move_anchor_right.setText("Ctrl+Alt+L")
    win._save()

    assert len(saved) == 1
    assert saved[0].companion.default_anchor == "bottom_left"
    assert saved[0].hotkeys.move_anchor_left == "Ctrl+Alt+J"
    assert saved[0].hotkeys.move_anchor_right == "Ctrl+Alt+L"


def test_app_move_default_anchor_persists_only_when_accepted(
    qt_app: QApplication, tmp_path: Path
) -> None:
    from sylva.app import SylvaApp

    cfg = AppConfig(root_dir=tmp_path, visual_mode=VisualMode.DESKTOP_COMPANION)
    app = SylvaApp(config=cfg)
    app.sync_visual_mode_ui()
    assert app._companion is not None

    # Hotkey bindings contain left/right move commands
    bound_keys = [k for k, _ in app._build_hotkey_bindings()]
    assert "Ctrl+Alt+Left" in bound_keys
    assert "Ctrl+Alt+Right" in bound_keys

    # Accepted move persists to config.json
    app.move_default_anchor("bottom_left")
    app._drain_ui_queue()
    assert app.config.companion.default_anchor == "bottom_left"
    assert load_config(tmp_path).companion.default_anchor == "bottom_left"

    # Locked move back right is ignored and does NOT overwrite config
    app.move_default_anchor("bottom_right")
    app._drain_ui_queue()
    assert app.config.companion.default_anchor == "bottom_left"
    assert load_config(tmp_path).companion.default_anchor == "bottom_left"

    app._companion.shutdown()
