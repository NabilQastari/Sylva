"""Anchored borderless Lavender/Navy speech bubbles for Desktop Companion mode."""

from __future__ import annotations

from typing import Callable

import pyperclip
from PySide6.QtCore import QPoint, QPointF, QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QKeyEvent, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sylva.config import OperatingMode
from sylva.ui.theme import (
    SHADOW_MARGIN,
    BorderlessToggle,
    ModeDot,
    attach_soft_drop_shadow,
)

# Companion Bubble Palette (Lavender & Midnight Navy)
BUBBLE_BG_TOP = "#F7F5FC"
BUBBLE_BG_BOTTOM = "#ECE7F5"
BUBBLE_WELL_BG = "#E2DCF0"
BUBBLE_RAISED = "#DFD6EE"
BUBBLE_RAISED_HOVER = "#D2C5E8"
BUBBLE_RAISED_PRESSED = "#C6B6E0"
BUBBLE_KEYCAP = "#DFD7EE"
BUBBLE_TEXT_PRIMARY = "#20243D"
BUBBLE_TEXT_SECONDARY = "#4E4570"
BUBBLE_TEXT_MUTED = "#7663A6"
BUBBLE_CTA_BG = "#20243D"
BUBBLE_CTA_HOVER = "#2C3152"
BUBBLE_CTA_PRESSED = "#181B2E"
BUBBLE_CTA_TEXT = "#EAE7F2"

TAIL_HEIGHT = 10


def compute_output_duration_ms(text: str) -> int:
    """Compute auto-hide duration: 4000-8000ms based on text length."""
    clean_len = len((text or "").strip())
    return max(4000, min(8000, 4000 + clean_len * 22))


def compute_anchored_layout(
    anchor_rect: QRect,
    bubble_size: QSize,
    screen_geom: QRect,
    gap: int = 4,
    shadow_margin: int = SHADOW_MARGIN,
) -> tuple[QPoint, str, float]:
    """Compute window pos, tail side ('bottom'|'top'|'left'|'right'), and tail center offset."""
    card_w = max(40, bubble_size.width() - shadow_margin * 2)
    card_h = max(32, bubble_size.height() - shadow_margin * 2)
    margin = 8

    # Center narrow bubbles (like tap_react / thinking) over companion; right-align wider bubbles
    if card_w <= 280:
        card_x = anchor_rect.center().x() - card_w // 2
    else:
        card_x = anchor_rect.right() - card_w + 1
    card_y = anchor_rect.top() - gap - card_h
    tail_side = "bottom"

    if card_y < screen_geom.top() + margin:
        below_y = anchor_rect.bottom() + 1 + gap
        if below_y + card_h <= screen_geom.bottom() - margin + 1:
            card_y = below_y
            tail_side = "top"
        else:
            card_y = max(
                screen_geom.top() + margin,
                min(anchor_rect.center().y() - card_h // 2, screen_geom.bottom() - margin - card_h + 1),
            )
            if anchor_rect.left() - gap - card_w >= screen_geom.left() + margin:
                card_x = anchor_rect.left() - gap - card_w
                tail_side = "right"
            else:
                card_x = anchor_rect.right() + 1 + gap
                tail_side = "left"

    min_x = screen_geom.left() + margin
    max_x = max(min_x, screen_geom.right() - margin - card_w + 1)
    card_x = max(min_x, min(card_x, max_x))

    min_y = screen_geom.top() + margin
    max_y = max(min_y, screen_geom.bottom() - margin - card_h + 1)
    card_y = max(min_y, min(card_y, max_y))

    if tail_side in ("bottom", "top"):
        rel = anchor_rect.center().x() - card_x
        edge_pad = min(22.0, card_w * 0.35)
        tail_offset = max(edge_pad, min(float(card_w) - edge_pad, float(rel)))
    else:
        rel = anchor_rect.center().y() - card_y
        edge_pad = min(20.0, card_h * 0.35)
        tail_offset = max(edge_pad, min(float(card_h) - edge_pad, float(rel)))

    return QPoint(card_x - shadow_margin, card_y - shadow_margin), tail_side, tail_offset


def compute_anchored_pos(
    anchor_rect: QRect,
    bubble_size: QSize,
    screen_geom: QRect,
    gap: int = 4,
    shadow_margin: int = SHADOW_MARGIN,
) -> QPoint:
    """Place a shadowed bubble relative to anchor_rect, flipping to stay inside screen_geom."""
    pos, _, _ = compute_anchored_layout(
        anchor_rect=anchor_rect,
        bubble_size=bubble_size,
        screen_geom=screen_geom,
        gap=gap,
        shadow_margin=shadow_margin,
    )
    return pos


def _screen_geometry_for_rect(rect: QRect) -> QRect:
    screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
    if screen is not None:
        return screen.availableGeometry()
    return QRect(0, 0, 1920, 1080)


def style_lavender_button(btn: QPushButton, primary: bool = False, height: int = 28) -> QPushButton:
    """Borderless Lavender/Midnight Navy button style for Companion bubbles."""
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFixedHeight(height)
    if primary:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {BUBBLE_CTA_BG}; color: {BUBBLE_CTA_TEXT}; "
            "border: none; border-radius: 8px; padding: 0 14px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {BUBBLE_CTA_HOVER}; }}"
            f"QPushButton:pressed {{ background-color: {BUBBLE_CTA_PRESSED}; }}"
        )
    else:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {BUBBLE_RAISED}; color: {BUBBLE_TEXT_PRIMARY}; "
            "border: none; border-radius: 8px; padding: 0 12px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {BUBBLE_RAISED_HOVER}; }}"
            f"QPushButton:pressed {{ background-color: {BUBBLE_RAISED_PRESSED}; }}"
        )
    return btn


def make_lavender_keycap(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"background-color: {BUBBLE_KEYCAP}; color: {BUBBLE_TEXT_SECONDARY}; "
        "border: none; border-radius: 5px; padding: 2px 7px; "
        "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
    )
    return lbl


class LavenderWell(QFrame):
    """Recessed soft-lavender inner-shadow well with zero border."""

    def __init__(self, radius: int = 10, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self.setStyleSheet("border: none; background: transparent;")

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRect(0, 0, self.width(), self.height())
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)

        painter.fillPath(path, QColor(BUBBLE_WELL_BG))

        top_shadow = QLinearGradient(0, 0, 0, 7)
        top_shadow.setColorAt(0.0, QColor(32, 36, 61, 30))
        top_shadow.setColorAt(1.0, QColor(32, 36, 61, 0))
        painter.fillRect(0, 0, self.width(), 7, top_shadow)


class SpeechBubbleCard(QFrame):
    """Borderless Lavender speech-bubble card with a seamless directional tail."""

    def __init__(self, radius: int = 16, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self._tail_side = "bottom"
        self._tail_offset = 48.0
        self.setObjectName("SpeechBubbleCard")
        self.setStyleSheet("QFrame#SpeechBubbleCard { border: none; background: transparent; }")

    def set_tail(self, side: str, offset: float) -> None:
        self._tail_side = side
        self._tail_offset = offset
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        th = float(TAIL_HEIGHT)
        pad = th

        # Keep body inset by TAIL_HEIGHT so tail never clips inside card bounds
        bx = pad if self._tail_side == "left" else 0.0
        by = pad if self._tail_side == "top" else 0.0
        bw = w - (pad if self._tail_side in ("left", "right") else 0.0)
        bh = h - (pad if self._tail_side in ("top", "bottom") else 0.0)

        body_path = QPainterPath()
        body_path.addRoundedRect(bx, by, bw, bh, float(self._radius), float(self._radius))

        tail_path = QPainterPath()
        if self._tail_side == "bottom":
            pad_x = min(16.0, bw * 0.32)
            tx = max(bx + pad_x, min(bx + bw - pad_x, self._tail_offset))
            base_y = by + bh - 2.0
            tail_path.moveTo(tx - 8.0, base_y)
            tail_path.quadTo(tx - 2.0, base_y + th, tx, base_y + th)
            tail_path.quadTo(tx + 2.0, base_y + th, tx + 8.0, base_y)
            tail_path.closeSubpath()
        elif self._tail_side == "top":
            pad_x = min(16.0, bw * 0.32)
            tx = max(bx + pad_x, min(bx + bw - pad_x, self._tail_offset))
            base_y = by + 2.0
            tail_path.moveTo(tx - 8.0, base_y)
            tail_path.quadTo(tx - 2.0, base_y - th, tx, base_y - th)
            tail_path.quadTo(tx + 2.0, base_y - th, tx + 8.0, base_y)
            tail_path.closeSubpath()
        elif self._tail_side == "right":
            pad_y = min(14.0, bh * 0.32)
            ty = max(by + pad_y, min(by + bh - pad_y, self._tail_offset))
            base_x = bx + bw - 2.0
            tail_path.moveTo(base_x, ty - 7.0)
            tail_path.quadTo(base_x + th, ty - 2.0, base_x + th, ty)
            tail_path.quadTo(base_x + th, ty + 2.0, base_x, ty + 7.0)
            tail_path.closeSubpath()
        elif self._tail_side == "left":
            pad_y = min(14.0, bh * 0.32)
            ty = max(by + pad_y, min(by + bh - pad_y, self._tail_offset))
            base_x = bx + 2.0
            tail_path.moveTo(base_x, ty - 7.0)
            tail_path.quadTo(base_x - th, ty - 2.0, base_x - th, ty)
            tail_path.quadTo(base_x - th, ty + 2.0, base_x, ty + 7.0)
            tail_path.closeSubpath()

        unified = body_path.united(tail_path)
        grad = QLinearGradient(QPointF(0, by), QPointF(0, by + bh))
        grad.setColorAt(0.0, QColor(BUBBLE_BG_TOP))
        grad.setColorAt(1.0, QColor(BUBBLE_BG_BOTTOM))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillPath(unified, grad)


class _AnchoredBubbleBase(QWidget):
    """Base frameless translucent Lavender speech card anchored to Desktop Companion."""

    closed = Signal()

    def __init__(self, radius: int = 16) -> None:
        super().__init__(None)
        self._hovered = False
        self._anchor_rect = QRect(0, 0, 96, 96)
        self._remaining_ms = 0
        self._timer_active = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)

        self.card = SpeechBubbleCard(radius=radius, parent=self)
        attach_soft_drop_shadow(self.card)
        outer.addWidget(self.card)

        self._body_layout = QVBoxLayout(self.card)
        self._body_layout.setContentsMargins(0, 0, 0, TAIL_HEIGHT)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.dismiss)

    def _apply_tail_margins(self, side: str) -> None:
        if side == "bottom":
            self._body_layout.setContentsMargins(0, 0, 0, TAIL_HEIGHT)
        elif side == "top":
            self._body_layout.setContentsMargins(0, TAIL_HEIGHT, 0, 0)
        elif side == "left":
            self._body_layout.setContentsMargins(TAIL_HEIGHT, 0, 0, 0)
        else:
            self._body_layout.setContentsMargins(0, 0, TAIL_HEIGHT, 0)

    def is_hovered(self) -> bool:
        return self._hovered

    def _refresh_size(self) -> None:
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self.card.setMinimumSize(0, 0)
        self.card.setMaximumSize(16777215, 16777215)
        for widget in self.findChildren(QWidget):
            widget.updateGeometry()
        for lay in self.findChildren(QLayout):
            lay.invalidate()
        for lay in reversed(self.findChildren(QLayout)):
            lay.activate()
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        hint = self.sizeHint()
        if hint.isValid():
            self.resize(hint)

    def anchor_to(self, anchor_rect: QRect) -> None:
        self._anchor_rect = QRect(anchor_rect)
        self._refresh_size()
        geom = _screen_geometry_for_rect(self._anchor_rect)
        pos, side, offset = compute_anchored_layout(self._anchor_rect, self.size(), geom)
        self._apply_tail_margins(side)
        self._refresh_size()
        pos, side, offset = compute_anchored_layout(self._anchor_rect, self.size(), geom)
        self.card.set_tail(side, offset)
        self.move(pos)

    def start_auto_hide(self, duration_ms: int) -> None:
        self._hide_timer.stop()
        if duration_ms <= 0:
            self._remaining_ms = 0
            self._timer_active = False
            return
        self._remaining_ms = int(duration_ms)
        self._timer_active = True
        if not self._hovered:
            self._hide_timer.start(self._remaining_ms)

    def dismiss(self) -> None:
        self._hide_timer.stop()
        self._timer_active = False
        self._hovered = False
        if self.isVisible():
            self.hide()
            self.closed.emit()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if self._timer_active and self._hide_timer.isActive():
            rem = self._hide_timer.remainingTime()
            if rem > 0:
                self._remaining_ms = rem
            self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        if self._timer_active and self._remaining_ms > 0:
            self._hide_timer.start(max(1200, self._remaining_ms))
        super().leaveEvent(event)


class CompanionMicroBubble(_AnchoredBubbleBase):
    """Short 1.5s micro-bubble shown on tap reaction or brief local state note."""

    def __init__(self) -> None:
        super().__init__(radius=12)
        self._content = QWidget(self.card)
        layout = QVBoxLayout(self._content)
        layout.setContentsMargins(14, 8, 14, 8)

        self.label = QLabel("", self._content)
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setStyleSheet(
            f"color: {BUBBLE_TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 500;"
        )
        layout.addWidget(self.label)
        self._body_layout.addWidget(self._content)

    def show_message(self, text: str, anchor_rect: QRect, duration_ms: int = 1600) -> None:
        self.label.setText(text)
        fm = QFontMetrics(self.label.font())
        bounds = fm.boundingRect(
            QRect(0, 0, 220, 200),
            int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter),
            text,
        )
        lbl_w = max(52, bounds.width() + 10)
        lbl_h = max(18, bounds.height() + 4)
        self.label.setFixedSize(lbl_w, lbl_h)
        self._content.setFixedSize(lbl_w + 28, lbl_h + 16)
        self.anchor_to(anchor_rect)
        self.show()
        self.raise_()
        self.start_auto_hide(duration_ms)


class CompanionThinkingBubble(_AnchoredBubbleBase):
    """Compact thinking indicator bubble shown while AI is analyzing."""

    def __init__(self) -> None:
        super().__init__(radius=12)
        content = QWidget(self.card)
        layout = QHBoxLayout(content)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(6)

        self.label = QLabel("...", content)
        self.label.setStyleSheet(
            f"color: {BUBBLE_TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 13px; font-weight: 600;"
        )
        layout.addWidget(self.label)
        self._body_layout.addWidget(content)

    def show_thinking(self, anchor_rect: QRect, label: str = "...") -> None:
        self.label.setText(label)
        self.anchor_to(anchor_rect)
        self.show()
        self.raise_()
        self.start_auto_hide(0)


class CompanionOutputBubble(_AnchoredBubbleBase):
    """Anchored Lavender speech bubble with summary, Copy, View Detail, and hover pause."""

    def __init__(self) -> None:
        super().__init__(radius=16)
        self._full_text = ""
        self._on_detail: Callable[[], None] | None = None
        self._on_run: Callable[[], None] | None = None
        self._on_cancel: Callable[[], None] | None = None

        content = QWidget(self.card)
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.dot_host = QHBoxLayout()
        self.dot_host.setContentsMargins(0, 0, 0, 0)
        self._mode_dot = ModeDot(OperatingMode.READ_ONLY, content)
        self.dot_host.addWidget(self._mode_dot)
        header.addLayout(self.dot_host)

        self.title_lbl = QLabel("SYLVA", content)
        self.title_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 12px; font-weight: 600;"
        )
        header.addWidget(self.title_lbl, stretch=1)

        self.close_btn = style_lavender_button(QPushButton("Tutup", content), primary=False, height=24)
        self.close_btn.setStyleSheet(
            self.close_btn.styleSheet()
            .replace(BUBBLE_TEXT_PRIMARY, BUBBLE_TEXT_SECONDARY)
            .replace("padding: 0 12px;", "padding: 0 8px;")
        )
        self.close_btn.clicked.connect(self.dismiss)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self.summary_lbl = QLabel("", content)
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setMaximumWidth(320)
        self.summary_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
        )
        root.addWidget(self.summary_lbl)

        footer = QHBoxLayout()
        footer.setSpacing(8)

        self.copy_btn = style_lavender_button(QPushButton("Salin", content), primary=False, height=28)
        self.copy_btn.clicked.connect(self._copy_clicked)
        footer.addWidget(self.copy_btn)

        self.detail_btn = style_lavender_button(QPushButton("Lihat Detail", content), primary=False, height=28)
        self.detail_btn.clicked.connect(self._detail_clicked)
        footer.addWidget(self.detail_btn)

        self.run_btn = style_lavender_button(QPushButton("Jalankan", content), primary=True, height=28)
        self.run_btn.clicked.connect(self._run_clicked)
        footer.addWidget(self.run_btn)

        self.cancel_btn = style_lavender_button(QPushButton("Batal", content), primary=False, height=28)
        self.cancel_btn.clicked.connect(self._cancel_clicked)
        footer.addWidget(self.cancel_btn)

        footer.addStretch(1)
        root.addLayout(footer)
        self._body_layout.addWidget(content)

    def show_output(
        self,
        title: str,
        summary: str,
        anchor_rect: QRect,
        mode: OperatingMode = OperatingMode.READ_ONLY,
        full_text: str = "",
        show_actions_row: bool = True,
        on_detail: Callable[[], None] | None = None,
        action_count: int = 0,
        on_run: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        duration_ms: int | None = None,
    ) -> None:
        self._full_text = full_text or summary
        self._on_detail = on_detail
        self._on_run = on_run
        self._on_cancel = on_cancel

        self._mode_dot.deleteLater()
        self._mode_dot = ModeDot(mode, self.card)
        self.dot_host.addWidget(self._mode_dot)

        self.title_lbl.setText(title)
        self.summary_lbl.setText(summary)
        self.copy_btn.setText("Salin")

        self.copy_btn.setVisible(show_actions_row and bool(self._full_text.strip()))
        self.detail_btn.setVisible(show_actions_row and on_detail is not None)
        if on_run is not None and action_count > 0:
            self.run_btn.setText(f"Jalankan ({action_count} aksi)")
            self.run_btn.setVisible(True)
        else:
            self.run_btn.setVisible(False)
        self.cancel_btn.setVisible(on_cancel is not None)

        self.anchor_to(anchor_rect)
        self.show()
        self.raise_()

        resolved_ms = duration_ms if duration_ms is not None else compute_output_duration_ms(summary)
        self.start_auto_hide(resolved_ms)

    def _copy_clicked(self) -> None:
        if not self._full_text.strip():
            return
        pyperclip.copy(self._full_text)
        self.copy_btn.setText("Tersalin")

    def _detail_clicked(self) -> None:
        cb = self._on_detail
        self.dismiss()
        if cb is not None:
            cb()

    def _run_clicked(self) -> None:
        cb = self._on_run
        self.dismiss()
        if cb is not None:
            cb()

    def _cancel_clicked(self) -> None:
        cb = self._on_cancel
        self.dismiss()
        if cb is not None:
            cb()


class CompanionPromptBubble(_AnchoredBubbleBase):
    """Anchored Quick Prompt input speech bubble for Desktop Companion."""

    submitted = Signal(str)

    def __init__(self, mode: OperatingMode, on_submit: Callable[[str], None]) -> None:
        super().__init__(radius=16)
        self._on_submit = on_submit

        content = QWidget(self.card)
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._dot_host = QHBoxLayout()
        self._dot_host.setContentsMargins(0, 0, 0, 0)
        self._mode_dot = ModeDot(mode, content)
        self._dot_host.addWidget(self._mode_dot)
        header.addLayout(self._dot_host)

        self._mode_lbl = QLabel(mode.display_label, content)
        self._mode_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
        )
        header.addWidget(self._mode_lbl)
        header.addStretch(1)

        header.addWidget(make_lavender_keycap("Enter"))
        kirim_lbl = QLabel("Kirim", content)
        kirim_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        header.addWidget(kirim_lbl)
        header.addSpacing(4)
        header.addWidget(make_lavender_keycap("Esc"))
        batal_lbl = QLabel("Batal", content)
        batal_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        header.addWidget(batal_lbl)
        root.addLayout(header)

        well = LavenderWell(radius=10, parent=content)
        well.setFixedWidth(340)
        well_layout = QHBoxLayout(well)
        well_layout.setContentsMargins(12, 8, 12, 8)

        self.entry = QLineEdit(well)
        self.entry.setPlaceholderText("Tulis instruksi untuk layar saat ini")
        self.entry.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {BUBBLE_TEXT_PRIMARY}; border: none; "
            "selection-background-color: #B9A7D0; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px; }}"
        )
        self.entry.returnPressed.connect(self._submit)
        well_layout.addWidget(self.entry)
        root.addWidget(well)
        self._body_layout.addWidget(content)

    def open_for_anchor(self, mode: OperatingMode, anchor_rect: QRect) -> None:
        self._mode_dot.deleteLater()
        self._mode_dot = ModeDot(mode, self.card)
        self._dot_host.addWidget(self._mode_dot)
        self._mode_lbl.setText(mode.display_label)
        self.entry.clear()
        self.anchor_to(anchor_rect)
        self.show()
        self.raise_()
        self.activateWindow()
        self.entry.setFocus()

    def _submit(self) -> None:
        text = self.entry.text().strip()
        self.dismiss()
        self.submitted.emit(text)
        self._on_submit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return
        super().keyPressEvent(event)
