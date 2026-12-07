"""Borderless Quick Prompt Bar with soft drop shadow and inner-shadow input well."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from sylva.config import OperatingMode
from sylva.ui.app_icon import load_app_icon
from sylva.ui.theme import (
    SHADOW_MARGIN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    BorderlessCard,
    InnerShadowWell,
    ModeDot,
    attach_soft_drop_shadow,
    make_keycap,
)

_ACTIVE_PROMPTS: set[QWidget] = set()


class QuickPromptWindow(QWidget):
    """Floating frameless spotlight prompt bar with zero borders and light depth shadows."""

    def __init__(
        self,
        mode: OperatingMode,
        on_submit: Callable[[str], None],
    ) -> None:
        super().__init__(None)
        self._on_submit = on_submit

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("SYLVA: Quick Prompt")
        self.setWindowIcon(load_app_icon())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)

        card = BorderlessCard(radius=16, parent=self)
        attach_soft_drop_shadow(card)
        outer.addWidget(card)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 16)
        card_layout.setSpacing(10)

        # Header row: calm mode dot + mode label + keycap hints
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        header.setSpacing(8)

        header.addWidget(ModeDot(mode))
        mode_lbl = QLabel(mode.display_label)
        mode_lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
        )
        header.addWidget(mode_lbl)
        header.addStretch(1)

        header.addWidget(make_keycap("Enter"))
        kirim_lbl = QLabel("Kirim")
        kirim_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        header.addWidget(kirim_lbl)
        header.addSpacing(4)
        header.addWidget(make_keycap("Esc"))
        batal_lbl = QLabel("Batal")
        batal_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        header.addWidget(batal_lbl)
        card_layout.addLayout(header)

        # Recessed inner-shadow input well (no border)
        well = InnerShadowWell(radius=10, parent=card)
        well_layout = QHBoxLayout(well)
        well_layout.setContentsMargins(14, 10, 14, 10)

        self.entry = QLineEdit(well)
        self.entry.setPlaceholderText("Tulis instruksi untuk layar saat ini")
        self.entry.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {TEXT_PRIMARY}; border: none; "
            "selection-background-color: #365785; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 14px; }}"
        )
        self.entry.returnPressed.connect(self._submit)
        well_layout.addWidget(self.entry)
        card_layout.addWidget(well)

        card_width = 560
        self.setFixedWidth(card_width + SHADOW_MARGIN * 2)
        self.adjustSize()

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            x = geom.x() + max(16, (geom.width() - self.width()) // 2)
            y = geom.y() + 64
            self.move(x, y)

    def _submit(self) -> None:
        text = self.entry.text().strip()
        self.close()
        self._on_submit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.entry.setFocus()


def show_quick_prompt_bar(
    mode: OperatingMode,
    on_submit: Callable[[str], None],
) -> QuickPromptWindow:
    """Open a borderless Quick Prompt Bar on the Qt UI thread."""
    win = QuickPromptWindow(mode=mode, on_submit=on_submit)
    _ACTIVE_PROMPTS.add(win)
    win.destroyed.connect(lambda *_: _ACTIVE_PROMPTS.discard(win))
    win.show()
    return win
