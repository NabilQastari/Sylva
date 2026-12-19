"""Tests for Fase 2: Full-Theme Color Palette & Anti-Clash Emotion Contrast."""

from __future__ import annotations

import math
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from sylva.config import AppConfig, OperatingMode, VisualMode, load_config, save_config
from sylva.ui.companion_renderer import (
    COMPANION_PALETTES,
    CompanionRenderer,
    CompanionState,
    blend_color,
    build_pose_for_state,
    get_active_companion_palette,
    set_active_companion_palette,
)
from sylva.ui.companion_widget import DesktopCompanionWidget
from sylva.ui.detail_popup import DetailPopupWindow
from sylva.ui.quick_chat import QuickChatWindow
from sylva.ui.settings_window import SettingsWindow


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def _reset_active_palette():
    set_active_companion_palette("lavender")
    yield
    set_active_companion_palette("lavender")


def _rgb_dist(c1: QColor, c2: QColor) -> float:
    return math.sqrt(
        (c1.red() - c2.red()) ** 2
        + (c1.green() - c2.green()) ** 2
        + (c1.blue() - c2.blue()) ** 2
    )


def test_palette_config_defaults_and_roundtrip(tmp_path: Path) -> None:
    assert set(COMPANION_PALETTES.keys()) == {"lavender", "blue", "red", "green", "yellow"}
    cfg = AppConfig(root_dir=tmp_path)
    assert cfg.companion.palette == "lavender"

    cfg.companion.palette = "green"
    save_config(cfg)
    reloaded = load_config(tmp_path)
    assert reloaded.companion.palette == "green"


@pytest.mark.parametrize("palette_key", list(COMPANION_PALETTES.keys()))
def test_emotion_crown_contrast_against_idle_body(palette_key: str) -> None:
    pal = COMPANION_PALETTES[palette_key]
    body = QColor(pal.primary)
    idle_top = blend_color(body, QColor(pal.accent_soft), 0.35)

    for mood, tint_hex in pal.mood_tints.items():
        strength = pal.mood_strength_strong if mood in ("rage", "angry", "sad_deep") else pal.mood_strength_soft
        mood_top = blend_color(body, QColor(tint_hex), strength)
        dist = _rgb_dist(idle_top, mood_top)
        assert dist >= 40.0, (
            f"Palette {palette_key!r} mood {mood!r} crown too close to idle body (RGB dist={dist:.1f})"
        )


@pytest.mark.parametrize("palette_key", list(COMPANION_PALETTES.keys()))
def test_renderer_draws_all_emotions_cleanly(palette_key: str) -> None:
    renderer = CompanionRenderer(palette_key)
    for st in (
        CompanionState.IDLE,
        CompanionState.HEAD_PAT,
        CompanionState.ANNOYED_T1,
        CompanionState.ANGRY_T2,
        CompanionState.RAGE,
        CompanionState.SAD_T1,
        CompanionState.SAD_T2,
        CompanionState.DIZZY,
    ):
        img = QImage(96, 96, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        renderer.render(painter, build_pose_for_state(st, elapsed_sec=0.3), size=96.0)
        painter.end()
        assert img.pixelColor(48, 48).alpha() > 0


def test_companion_set_palette_updates_renderer_whiplash_bubbles_and_chat(qt_app: QApplication) -> None:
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
    chat.set_companion_theme(True)
    widget.attach_quick_chat(chat)

    widget.set_palette("red")
    pal = COMPANION_PALETTES["red"]
    assert get_active_companion_palette().key == "red"
    assert widget._renderer.PRIMARY_LAVENDER.name().upper() == pal.primary.upper()
    assert widget._whiplash_renderer._companion_renderer.PRIMARY_LAVENDER.name().upper() == pal.primary.upper()
    assert widget._output_bubble.card._top_color.name().upper() == pal.bubble_bg_top.upper()
    assert chat._card._top_color.name().upper() == pal.bubble_bg_top.upper()

    widget.set_palette("blue")
    blue = COMPANION_PALETTES["blue"]
    assert chat._card._top_color.name().upper() == blue.bubble_bg_top.upper()

    chat.close()
    widget.shutdown()


def test_detail_popup_respects_active_palette_and_quiet_graphite(qt_app: QApplication) -> None:
    set_active_companion_palette("yellow")
    yellow = COMPANION_PALETTES["yellow"]
    themed = DetailPopupWindow(
        title="Test",
        mode=OperatingMode.READ_ONLY,
        full_answer="Isi jawaban",
        companion_theme=True,
    )
    assert themed.card._top_color.name().upper() == yellow.bubble_bg_top.upper()
    assert themed.well._bg_color.name().upper() == yellow.bubble_well.upper()
    themed.close()

    graphite = DetailPopupWindow(
        title="Test",
        mode=OperatingMode.READ_ONLY,
        full_answer="Isi jawaban",
        companion_theme=False,
    )
    assert graphite.card._top_color.name().lower() == "#1c1c20"
    graphite.close()


def test_settings_palette_swatch_preview_revert_and_save(qt_app: QApplication) -> None:
    saved: list[AppConfig] = []
    cfg = AppConfig(visual_mode=VisualMode.DESKTOP_COMPANION)

    # Cancel restores initial active palette
    win_cancel = SettingsWindow(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda updated, _auto: saved.append(updated),
        auto_load_quota=False,
    )
    win_cancel._palette_buttons["green"].click()
    assert get_active_companion_palette().key == "green"
    assert win_cancel._card._top_color.name().upper() == COMPANION_PALETTES["green"].bubble_bg_top.upper()
    win_cancel.close()
    qt_app.processEvents()
    assert get_active_companion_palette().key == "lavender"

    # Save persists chosen palette
    win_save = SettingsWindow(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda updated, _auto: saved.append(updated),
        auto_load_quota=False,
    )
    win_save._palette_buttons["yellow"].click()
    win_save._save()
    assert len(saved) == 1
    assert saved[0].companion.palette == "yellow"


def test_app_sync_visual_mode_applies_configured_palette(qt_app: QApplication, tmp_path: Path) -> None:
    from sylva.app import SylvaApp

    cfg = AppConfig(root_dir=tmp_path, visual_mode=VisualMode.DESKTOP_COMPANION)
    cfg.companion.palette = "green"
    app = SylvaApp(config=cfg)
    app.sync_visual_mode_ui()

    assert app._companion is not None
    assert get_active_companion_palette().key == "green"
    assert app._companion._renderer.PRIMARY_LAVENDER.name().upper() == COMPANION_PALETTES["green"].primary.upper()

    app._companion.shutdown()
