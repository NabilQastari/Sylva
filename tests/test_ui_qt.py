"""Tests for borderless PySide6 popups, shadows, copywriting hygiene, and interactions."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect

from sylva.config import OperatingMode, load_config
from sylva.ui.detail_popup import show_detail_popup
from sylva.ui.quick_prompt import show_quick_prompt_bar
from sylva.ui.settings_window import show_settings_window
from sylva.ui.theme import BorderlessCard, InnerShadowWell


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    return app


def test_quick_prompt_borderless_shadow_and_submit(qt_app: QApplication) -> None:
    submitted: list[str] = []
    win = show_quick_prompt_bar(mode=OperatingMode.HYBRID, on_submit=submitted.append)

    assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    cards = win.findChildren(BorderlessCard)
    wells = win.findChildren(InnerShadowWell)
    assert len(cards) == 1
    assert len(wells) == 1

    effect = cards[0].graphicsEffect()
    assert isinstance(effect, QGraphicsDropShadowEffect)
    assert effect.blurRadius() == 28
    assert effect.color().alpha() == 64

    win.entry.setText("ringkas error ini")
    win.entry.returnPressed.emit()
    qt_app.processEvents()
    assert submitted == ["ringkas error ini"]


def test_detail_popup_copy_run_and_no_slop_strings(
    qt_app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[str] = []
    ran: list[bool] = []
    monkeypatch.setattr("sylva.ui.detail_popup.pyperclip.copy", lambda txt: copied.append(txt))

    win = show_detail_popup(
        title="SYLVA: Detail",
        mode=OperatingMode.FULL_ACTION,
        full_answer="Solusi bersih tanpa slop",
        proposed_descriptions=["Klik tombol Simpan"],
        on_run_actions=lambda: ran.append(True),
    )

    assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert len(win.findChildren(InnerShadowWell)) == 1
    assert "Rencana Aksi:" in win.viewer.toPlainText()

    win.copy_btn.click()
    assert copied == ["Solusi bersih tanpa slop"]
    assert win.copy_btn.text() == "Tersalin"
    assert "!" not in win.copy_btn.text()

    esc = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    win.keyPressEvent(esc)
    qt_app.processEvents()


def test_no_em_dash_in_ui_or_app_copy() -> None:
    src_root = Path(__file__).resolve().parents[1] / "src" / "sylva"
    for path in [src_root / "app.py", *sorted((src_root / "ui").glob("*.py"))]:
        text = path.read_text(encoding="utf-8")
        assert "\u2014" not in text, f"Em dash found in {path.name}"


def test_settings_window_toggle_validation_and_save(qt_app: QApplication, tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    saved: list[tuple] = []

    win = show_settings_window(
        config=cfg,
        current_mode=OperatingMode.READ_ONLY,
        autostart_enabled=False,
        on_save=lambda new_cfg, auto: saved.append((new_cfg, auto)),
    )
    assert bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    # Only Read-Only mode is exposed in Settings dropdown while Hybrid/Full are disabled
    assert win.combo_mode.count() == 1
    assert win.combo_mode.currentData() == OperatingMode.READ_ONLY.value

    # Toggle off analyzing toast & concise mode, test invalid shortcut
    assert win.toggle_analyzing_toast.isChecked() is True
    assert win.toggle_concise_answer.isChecked() is True
    win.toggle_analyzing_toast.setChecked(False)
    win.toggle_concise_answer.setChecked(False)
    win.hk_open_settings.setText("Ctrl+Alt+InvalidKey")
    win.save_btn.click()
    assert win.error_lbl.isVisible() is True
    assert saved == []

    # Fix shortcut and save cleanly
    win.hk_open_settings.setText("Ctrl+Alt+K")
    win.toggle_autostart.setChecked(True)
    win.save_btn.click()
    qt_app.processEvents()

    assert len(saved) == 1
    new_cfg, auto = saved[0]
    assert new_cfg.notifications.show_analyzing_toast is False
    assert new_cfg.concise_direct_answer is False
    assert new_cfg.hotkeys.open_settings == "Ctrl+Alt+K"
    assert auto is True
