"""Borderless Detail Popup with airy drop shadow and inner-shadow answer viewport."""

from __future__ import annotations

from typing import Callable

import pyperclip
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from sylva.config import OperatingMode
from sylva.ui.app_icon import load_app_icon
from sylva.ui.companion_renderer import get_active_companion_palette
from sylva.ui.companion_bubbles import (
    BUBBLE_BG_BOTTOM,
    BUBBLE_BG_TOP,
    BUBBLE_RAISED_HOVER,
    BUBBLE_TEXT_PRIMARY,
    BUBBLE_TEXT_SECONDARY,
    BUBBLE_WELL_BG,
    compute_anchored_pos,
    make_lavender_keycap,
    style_lavender_button,
)
from sylva.ui.theme import (
    BG_RAISED_HOVER,
    SHADOW_MARGIN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    BorderlessCard,
    InnerShadowWell,
    ModeDot,
    attach_soft_drop_shadow,
    make_keycap,
    style_button,
)

_ACTIVE_DETAILS: set[QWidget] = set()


class DetailPopupWindow(QWidget):
    """Draggable borderless detail viewer opened only when user clicks 'Lihat Detail'."""

    def __init__(
        self,
        title: str,
        mode: OperatingMode,
        full_answer: str,
        proposed_descriptions: list[str] | None = None,
        on_run_actions: Callable[[], None] | None = None,
        companion_theme: bool = False,
        anchor_rect: QRect | None = None,
    ) -> None:
        super().__init__(None)
        self._full_answer = full_answer
        self._on_run_actions = on_run_actions
        self._companion_theme = bool(companion_theme)
        self._drag_offset: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(title)
        self.setWindowIcon(load_app_icon())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)

        pal = get_active_companion_palette()
        self.card = BorderlessCard(radius=16, parent=self)
        if self._companion_theme:
            self.card.set_surface_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
        attach_soft_drop_shadow(self.card)
        outer.addWidget(self.card)
        card = self.card

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 16, 20, 16)
        card_layout.setSpacing(12)

        # Header row (draggable)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(ModeDot(mode))

        title_fg = pal.text_primary if self._companion_theme else TEXT_PRIMARY
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            f"color: {title_fg}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; "
            "font-size: 14px; font-weight: 600;"
        )
        header.addWidget(title_lbl)
        header.addStretch(1)
        header.addWidget(make_lavender_keycap("Esc") if self._companion_theme else make_keycap("Esc"))
        card_layout.addLayout(header)

        # Recessed answer viewport with subtle top inner shadow (no border)
        self.well = InnerShadowWell(radius=10, parent=card)
        if self._companion_theme:
            self.well.set_well_colors(pal.bubble_well, top_alpha=28, left_alpha=14)
        well = self.well
        well_layout = QVBoxLayout(well)
        well_layout.setContentsMargins(12, 12, 12, 12)

        body = full_answer.strip()
        if proposed_descriptions:
            actions_block = "\n".join(f"{i}. {desc}" for i, desc in enumerate(proposed_descriptions, start=1))
            body = f"{body}\n\nRencana Aksi:\n{actions_block}"

        self.viewer = QPlainTextEdit(well)
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(body)
        if self._companion_theme:
            self.viewer.setStyleSheet(
                f"QPlainTextEdit {{ background: transparent; color: {pal.text_primary}; border: none; "
                f"selection-background-color: {pal.primary}; "
                "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 12px; } "
                "QScrollBar:vertical { background: transparent; width: 6px; border: none; } "
                f"QScrollBar::handle:vertical {{ background: {pal.bubble_raised_hover}; border-radius: 3px; min-height: 24px; }} "
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            )
        else:
            self.viewer.setStyleSheet(
                "QPlainTextEdit { background: transparent; color: #e4e4e7; border: none; "
                "selection-background-color: #365785; "
                "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 12px; } "
                "QScrollBar:vertical { background: transparent; width: 6px; border: none; } "
                f"QScrollBar::handle:vertical {{ background: {BG_RAISED_HOVER}; border-radius: 3px; min-height: 24px; }} "
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            )
        well_layout.addWidget(self.viewer)
        card_layout.addWidget(well, stretch=1)

        # Action footer
        footer = QHBoxLayout()
        footer.setSpacing(8)

        if self._companion_theme:
            self.copy_btn = style_lavender_button(QPushButton("Salin Jawaban", card), primary=False, height=32)
        else:
            self.copy_btn = style_button(QPushButton("Salin Jawaban", card), primary=False)
        self.copy_btn.clicked.connect(self._copy_answer)
        footer.addWidget(self.copy_btn)

        if on_run_actions and proposed_descriptions:
            run_label = f"Jalankan ({len(proposed_descriptions)} aksi)"
            if self._companion_theme:
                run_btn = style_lavender_button(QPushButton(run_label, card), primary=True, height=32)
            else:
                run_btn = style_button(QPushButton(run_label, card), primary=True)
            run_btn.clicked.connect(self._run_and_close)
            footer.addWidget(run_btn)

        footer.addStretch(1)

        if self._companion_theme:
            close_btn = style_lavender_button(QPushButton("Tutup", card), primary=False, height=32)
            close_btn.setStyleSheet(
                close_btn.styleSheet().replace(BUBBLE_TEXT_PRIMARY, BUBBLE_TEXT_SECONDARY)
            )
        else:
            close_btn = style_button(QPushButton("Tutup", card), primary=False)
            close_btn.setStyleSheet(
                close_btn.styleSheet().replace(TEXT_PRIMARY, TEXT_SECONDARY)
            )
        close_btn.clicked.connect(self.close)
        footer.addWidget(close_btn)

        card_layout.addLayout(footer)

        card_w, card_h = (480, 380) if self._companion_theme else (560, 440)
        self.resize(card_w + SHADOW_MARGIN * 2, card_h + SHADOW_MARGIN * 2)

        screen = (
            QGuiApplication.screenAt(anchor_rect.center()) if anchor_rect is not None else None
        ) or QGuiApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            if anchor_rect is not None:
                self.move(compute_anchored_pos(anchor_rect, self.size(), geom, gap=8))
            else:
                x = geom.x() + max(16, geom.width() - self.width() - 8)
                y = geom.y() + 24
                self.move(x, y)

    def _copy_answer(self) -> None:
        pyperclip.copy(self._full_answer)
        self.copy_btn.setText("Tersalin")

    def _run_and_close(self) -> None:
        self.close()
        if self._on_run_actions:
            self._on_run_actions()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()


def show_detail_popup(
    title: str,
    mode: OperatingMode,
    full_answer: str,
    proposed_descriptions: list[str] | None = None,
    on_run_actions: Callable[[], None] | None = None,
    companion_theme: bool = False,
    anchor_rect: QRect | None = None,
) -> DetailPopupWindow:
    """Open a borderless Detail Popup on the Qt UI thread."""
    win = DetailPopupWindow(
        title=title,
        mode=mode,
        full_answer=full_answer,
        proposed_descriptions=proposed_descriptions,
        on_run_actions=on_run_actions,
        companion_theme=companion_theme,
        anchor_rect=anchor_rect,
    )
    _ACTIVE_DETAILS.add(win)
    win.destroyed.connect(lambda *_: _ACTIVE_DETAILS.discard(win))
    win.show()
    return win
