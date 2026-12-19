"""Anchored borderless Lavender/Navy speech bubbles for Desktop Companion mode."""

from __future__ import annotations

from typing import Callable

import pyperclip
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QKeyEvent, QLinearGradient, QPainter, QPainterPath, QPen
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
from sylva.ui.companion_renderer import get_active_companion_palette
from sylva.ui.theme import (
    SHADOW_MARGIN,
    BorderlessToggle,
    ModeDot,
    attach_soft_drop_shadow,
)

# Companion Bubble Palette (Lavender & Midnight Navy)
BUBBLE_BG_TOP = "#F8F6FC"
BUBBLE_BG_BOTTOM = "#EFEBF7"
BUBBLE_WELL_BG = "#E4DFF0"
BUBBLE_RAISED = "#E4DFF0"
BUBBLE_RAISED_HOVER = "#D7CEE8"
BUBBLE_RAISED_PRESSED = "#C6B6E0"
BUBBLE_KEYCAP = "#E4DFF0"
BUBBLE_TEXT_PRIMARY = "#20243D"
BUBBLE_TEXT_SECONDARY = "#534A75"
BUBBLE_TEXT_MUTED = "#7E6FA8"
BUBBLE_CTA_BG = "#20243D"
BUBBLE_CTA_HOVER = "#2C3152"
BUBBLE_CTA_PRESSED = "#181B2E"
BUBBLE_CTA_TEXT = "#F5F3FA"

TAIL_HEIGHT = 10


def compute_output_duration_ms(text: str) -> int:
    """Compute auto-hide duration (4000-8000ms) scaled by summary length."""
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

    # Center narrow bubbles over companion; align wide bubbles inward from nearest screen side
    if card_w <= 280:
        card_x = anchor_rect.center().x() - card_w // 2
    elif anchor_rect.center().x() < screen_geom.center().x():
        card_x = anchor_rect.left()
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


def style_lavender_button(
    btn: QPushButton,
    primary: bool = False,
    height: int = 28,
    radius: int | None = None,
    white_bg: bool = False,
) -> QPushButton:
    """Borderless themed pill button style for Companion bubbles."""
    pal = get_active_companion_palette()
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFixedHeight(height)
    r = height // 2 if radius is None else radius
    if primary:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.cta_bg}; color: {pal.cta_text}; "
            f"border: none; border-radius: {r}px; padding: 0 14px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {pal.cta_hover}; }}"
            f"QPushButton:pressed {{ background-color: {pal.cta_pressed}; }}"
        )
    elif white_bg:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: #FFFFFF; color: {pal.text_primary}; "
            f"border: none; border-radius: {r}px; padding: 0 12px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {pal.bubble_raised}; }}"
            f"QPushButton:pressed {{ background-color: {pal.bubble_raised_hover}; }}"
        )
    else:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.bubble_raised}; color: {pal.text_primary}; "
            f"border: none; border-radius: {r}px; padding: 0 12px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {pal.bubble_raised_hover}; }}"
            f"QPushButton:pressed {{ background-color: {pal.bubble_raised_pressed}; }}"
        )
    return btn


class HoverIconButton(QPushButton):
    """Compact borderless vector icon button shown inside a hover-reveal pill."""

    def __init__(
        self,
        kind: str,
        tooltip: str = "",
        size: int = 20,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._kind = kind
        self._confirmed = False
        self._hovered = False
        self._dark_theme = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        if tooltip:
            self.setToolTip(tooltip)
        self.setStyleSheet("QPushButton { border: none; background: transparent; padding: 0px; }")

    def set_confirmed(self, confirmed: bool) -> None:
        self._confirmed = bool(confirmed)
        self.update()

    def set_dark_theme(self, dark: bool) -> None:
        self._dark_theme = bool(dark)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def set_bg_color(self, bg_hex: str) -> None:
        self._bg = QColor(bg_hex)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = get_active_companion_palette()
        if self._hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2E2E34") if self._dark_theme else QColor(pal.bubble_raised_hover))
            painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 6.0, 6.0)

        if self._confirmed:
            color = QColor("#4CC38A") if self._dark_theme else QColor("#2D7D5F")
        elif self._dark_theme:
            color = QColor("#EDEDED" if self._hovered else "#A1A1A6")
        else:
            color = QColor(pal.text_primary if self._hovered else pal.text_secondary)
        painter.setPen(QPen(color, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        if self._kind == "copy" and self._confirmed:
            painter.drawLine(QPointF(cx - 3.5, cy + 0.5), QPointF(cx - 1.0, cy + 3.0))
            painter.drawLine(QPointF(cx - 1.0, cy + 3.0), QPointF(cx + 4.0, cy - 3.0))
        elif self._kind == "copy":
            painter.drawRoundedRect(QRectF(cx - 3.8, cy - 1.8, 5.2, 6.0), 1.2, 1.2)
            path = QPainterPath()
            path.moveTo(cx - 1.4, cy - 1.8)
            path.lineTo(cx - 1.4, cy - 4.0)
            path.lineTo(cx + 4.0, cy - 4.0)
            path.lineTo(cx + 4.0, cy + 2.0)
            path.lineTo(cx + 1.4, cy + 2.0)
            painter.drawPath(path)
        elif self._kind == "detail":
            painter.drawLine(QPointF(cx - 3.5, cy + 3.5), QPointF(cx + 3.5, cy - 3.5))
            painter.drawLine(QPointF(cx + 0.5, cy - 3.5), QPointF(cx + 3.5, cy - 3.5))
            painter.drawLine(QPointF(cx + 3.5, cy - 3.5), QPointF(cx + 3.5, cy - 0.5))
            painter.drawLine(QPointF(cx - 3.5, cy + 0.5), QPointF(cx - 3.5, cy + 3.5))
            painter.drawLine(QPointF(cx - 3.5, cy + 3.5), QPointF(cx - 0.5, cy + 3.5))
        elif self._kind == "close":
            painter.drawLine(QPointF(cx - 3.0, cy - 3.0), QPointF(cx + 3.0, cy + 3.0))
            painter.drawLine(QPointF(cx + 3.0, cy - 3.0), QPointF(cx - 3.0, cy + 3.0))


class MiniVisorBadge(QWidget):
    """Compact Midnight Navy visor emblem reflecting Capsule Bot's live expression."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(20, 13)
        self._expression = "normal"

    def expression(self) -> str:
        return self._expression

    def set_expression(self, expression: str) -> None:
        normalized = (expression or "normal").strip().lower()
        if self._expression != normalized:
            self._expression = normalized
            self.update()

    def set_bg_color(self, bg_hex: str) -> None:
        self._bg = QColor(bg_hex)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        expr = self._expression
        soothed = expr.endswith("_soothed")
        base_expr = expr[:-8] if soothed else expr

        # Visor body tint subtly reflects intense emotions; neutral visor follows active palette
        pal = get_active_companion_palette()
        if base_expr == "rage":
            bg = QColor("#3E1822")
        elif base_expr == "angry_t2":
            bg = QColor("#2E1C30")
        elif base_expr in ("cry_loud", "cry_medium", "sad_t2"):
            bg = QColor("#182140")
        else:
            bg = QColor(pal.visor)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(0, 0, 20, 13, 6.5, 6.5)

        if base_expr == "rage":
            painter.setPen(QPen(QColor("#FF784E"), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(0.5, 0.5, 19.0, 12.0, 6.0, 6.0)
            painter.setPen(Qt.PenStyle.NoPen)

        if soothed:
            painter.setBrush(QColor(255, 154, 178, 175))
            painter.drawEllipse(QPointF(3.3, 8.8), 1.4, 1.0)
            painter.drawEllipse(QPointF(16.7, 8.8), 1.4, 1.0)

        if base_expr in ("head_pat", "tap_react", "happy"):
            pen = QPen(QColor("#FFF6FA"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for cx in (6.5, 13.5):
                arc = QPainterPath()
                arc.moveTo(cx - 2.0, 7.2)
                arc.quadTo(cx, 4.4, cx + 2.0, 7.2)
                painter.drawPath(arc)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 160, 185, 170))
            painter.drawEllipse(QPointF(3.3, 8.8), 1.3, 0.9)
            painter.drawEllipse(QPointF(16.7, 8.8), 1.3, 0.9)
        elif base_expr == "sleeping":
            painter.setPen(QPen(QColor("#C8C2DC"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(4.6, 7.0), QPointF(8.2, 7.0))
            painter.drawLine(QPointF(11.8, 7.0), QPointF(15.4, 7.0))
        elif base_expr in ("eye_poke", "dizzy"):
            painter.setPen(QPen(QColor("#EAE7F2"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            # > < squeezed eyes
            painter.drawLine(QPointF(4.8, 4.6), QPointF(7.8, 6.5))
            painter.drawLine(QPointF(7.8, 6.5), QPointF(4.8, 8.4))
            painter.drawLine(QPointF(15.2, 4.6), QPointF(12.2, 6.5))
            painter.drawLine(QPointF(12.2, 6.5), QPointF(15.2, 8.4))
        elif base_expr == "cheek_pinch":
            painter.setBrush(QColor("#EAE7F2"))
            painter.drawEllipse(QPointF(6.5, 6.5), 1.8, 2.2)
            painter.setPen(QPen(QColor("#EAE7F2"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(15.0, 4.8), QPointF(12.2, 6.5))
            painter.drawLine(QPointF(12.2, 6.5), QPointF(15.0, 8.2))
        elif base_expr == "surprised":
            painter.setBrush(QColor("#F5F3FA"))
            painter.drawEllipse(QPointF(6.5, 6.5), 2.1, 2.5)
            painter.drawEllipse(QPointF(13.5, 6.5), 2.1, 2.5)
        elif base_expr == "thinking":
            painter.setBrush(QColor("#8EC8FF"))
            painter.drawRoundedRect(5, 4, 3, 4, 1.5, 1.5)
            painter.drawRoundedRect(12, 5, 3, 3, 1.5, 1.5)
        elif base_expr == "speaking":
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawRoundedRect(5, 3.5, 3, 6, 1.5, 1.5)
            painter.drawRoundedRect(12, 3.5, 3, 6, 1.5, 1.5)
        elif base_expr == "annoyed_t1":
            painter.setBrush(QColor("#F5DFD6"))
            painter.drawRoundedRect(5, 5, 3, 3.5, 1.2, 1.2)
            painter.drawRoundedRect(12, 5, 3, 3.5, 1.2, 1.2)
            painter.setPen(QPen(QColor("#FFB69E"), 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(4.4, 3.8), QPointF(8.4, 5.2))
            painter.drawLine(QPointF(15.6, 3.8), QPointF(11.6, 5.2))
        elif base_expr in ("angry_t2", "rage"):
            eye_col = QColor("#FF6E4A") if base_expr == "rage" else QColor("#FF9E84")
            painter.setBrush(eye_col)
            l_tri = QPainterPath()
            l_tri.moveTo(4.6, 4.3)
            l_tri.lineTo(8.4, 6.0)
            l_tri.lineTo(8.1, 8.6)
            l_tri.lineTo(4.9, 8.6)
            l_tri.closeSubpath()
            r_tri = QPainterPath()
            r_tri.moveTo(15.4, 4.3)
            r_tri.lineTo(11.6, 6.0)
            r_tri.lineTo(11.9, 8.6)
            r_tri.lineTo(15.1, 8.6)
            r_tri.closeSubpath()
            painter.drawPath(l_tri)
            painter.drawPath(r_tri)
        elif base_expr in ("sad_t1", "sad_t2"):
            painter.setBrush(QColor("#8FC2FF"))
            painter.drawRoundedRect(5, 5, 3, 4, 1.4, 1.4)
            painter.drawRoundedRect(12, 5, 3, 4, 1.4, 1.4)
            painter.setPen(QPen(QColor("#BBD9FF"), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(4.4, 5.2), QPointF(8.3, 3.8))
            painter.drawLine(QPointF(15.6, 5.2), QPointF(11.7, 3.8))
            if base_expr == "sad_t2":
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#62B5FF"))
                painter.drawEllipse(QPointF(6.5, 10.2), 1.1, 1.3)
                painter.drawEllipse(QPointF(13.5, 10.2), 1.1, 1.3)
        elif base_expr in ("cry_medium", "cry_loud"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#64B8FF"))
            painter.drawRoundedRect(5.2, 6.5, 2.4, 4.5, 1.0, 1.0)
            painter.drawRoundedRect(12.4, 6.5, 2.4, 4.5, 1.0, 1.0)
            if base_expr == "cry_loud":
                painter.setPen(QPen(QColor("#EAF6FF"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(4.6, 4.4), QPointF(8.0, 6.2))
                painter.drawLine(QPointF(8.0, 6.2), QPointF(4.6, 7.6))
                painter.drawLine(QPointF(15.4, 4.4), QPointF(12.0, 6.2))
                painter.drawLine(QPointF(12.0, 6.2), QPointF(15.4, 7.6))
            else:
                painter.setPen(QPen(QColor("#DCEEFF"), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(4.5, 6.2), QPointF(8.2, 5.2))
                painter.drawLine(QPointF(15.5, 6.2), QPointF(11.8, 5.2))
        else:
            painter.setBrush(QColor("#EAE7F2"))
            painter.drawRoundedRect(5, 4, 3, 5, 1.5, 1.5)
            painter.drawRoundedRect(12, 4, 3, 5, 1.5, 1.5)


class _PillContainer(QFrame):
    """Anti-aliased borderless pill container with guaranteed rounded ends."""

    def __init__(self, bg_hex: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bg = QColor(bg_hex)
        self.setStyleSheet("border: none; background: transparent;")

    def set_bg_color(self, bg_hex: str) -> None:
        self._bg = QColor(bg_hex)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._bg)
        r = min(self.width(), self.height()) / 2.0
        painter.drawRoundedRect(QRectF(self.rect()), r, r)


def make_lavender_keycap(text: str) -> QLabel:
    pal = get_active_companion_palette()
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"background-color: {pal.bubble_keycap}; color: {pal.text_secondary}; "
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

    def set_bg_color(self, bg_hex: str) -> None:
        self._bg = QColor(bg_hex)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRect(0, 0, self.width(), self.height())
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)

        pal = get_active_companion_palette()
        painter.fillPath(path, QColor(pal.bubble_well))

        visor_c = QColor(pal.visor)
        top_shadow = QLinearGradient(0, 0, 0, 7)
        top_shadow.setColorAt(0.0, QColor(visor_c.red(), visor_c.green(), visor_c.blue(), 30))
        top_shadow.setColorAt(1.0, QColor(visor_c.red(), visor_c.green(), visor_c.blue(), 0))
        painter.fillRect(0, 0, self.width(), 7, top_shadow)


class SpeechBubbleCard(QFrame):
    """Borderless Lavender speech-bubble card with a seamless directional tail."""

    def __init__(self, radius: int = 16, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self._tail_side = "bottom"
        self._tail_offset = 48.0
        pal = get_active_companion_palette()
        self._top_color = QColor(pal.bubble_bg_top)
        self._bottom_color = QColor(pal.bubble_bg_bottom)
        self.setObjectName("SpeechBubbleCard")
        self.setStyleSheet("QFrame#SpeechBubbleCard { border: none; background: transparent; }")

    def set_colors(self, top_hex: str, bottom_hex: str) -> None:
        self._top_color = QColor(top_hex)
        self._bottom_color = QColor(bottom_hex)
        self.update()

    def set_tail(self, side: str, offset: float) -> None:
        self._tail_side = side
        self._tail_offset = offset
        self.update()

    def set_bg_color(self, bg_hex: str) -> None:
        self._bg = QColor(bg_hex)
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
        grad.setColorAt(0.0, self._top_color)
        grad.setColorAt(1.0, self._bottom_color)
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
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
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
        self.apply_palette()

    def apply_palette(self) -> None:
        pal = get_active_companion_palette()
        self.card.set_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
        self.label.setStyleSheet(
            f"color: {pal.text_primary}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 500;"
        )

    def show_message(self, text: str, anchor_rect: QRect, duration_ms: int = 1600) -> None:
        self.apply_palette()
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
        self.apply_palette()

    def apply_palette(self) -> None:
        pal = get_active_companion_palette()
        self.card.set_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
        self.label.setStyleSheet(
            f"color: {pal.text_muted}; border: none; background: transparent; "
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 13px; font-weight: 600;"
        )

    def show_thinking(self, anchor_rect: QRect, label: str = "...") -> None:
        self.apply_palette()
        self.label.setText(label)
        self.anchor_to(anchor_rect)
        self.show()
        self.raise_()
        self.start_auto_hide(0)


class CompanionOutputBubble(_AnchoredBubbleBase):
    """Companion-native speech bubble for screen analysis output."""

    def __init__(self) -> None:
        super().__init__(radius=18)
        self._full_text = ""
        self._on_detail: Callable[[], None] | None = None
        self._on_run: Callable[[], None] | None = None
        self._on_cancel: Callable[[], None] | None = None
        self._hover_controls_enabled = False
        self._has_copy_action = False
        self._has_detail_action = False

        content = QWidget(self.card)
        self._root = QVBoxLayout(content)
        self._root.setContentsMargins(16, 12, 16, 14)
        self._root.setSpacing(10)

        # Header strip (MiniVisorBadge + context label + close button)
        self._header_widget = QWidget(content)
        header = QHBoxLayout(self._header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        self._visor_badge = MiniVisorBadge(self._header_widget)
        header.addWidget(self._visor_badge)

        self.title_lbl = QLabel("Analisis layar", self._header_widget)
        self.title_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        self._header_widget.setFixedHeight(22)
        header.addWidget(self.title_lbl, stretch=1)

        # Hover-only compact top-right control pill (hidden when bubble is at rest)
        self._hover_bar = QFrame(self._header_widget)
        self._hover_bar.setFixedHeight(22)
        self._hover_bar.setStyleSheet(
            f"QFrame {{ background-color: {BUBBLE_RAISED}; border: none; border-radius: 10px; }}"
        )
        hb_layout = QHBoxLayout(self._hover_bar)
        hb_layout.setContentsMargins(4, 1, 4, 1)
        hb_layout.setSpacing(2)

        self.copy_btn = HoverIconButton("copy", tooltip="Salin jawaban", size=20, parent=self._hover_bar)
        self.copy_btn.clicked.connect(self._copy_clicked)
        hb_layout.addWidget(self.copy_btn)

        self.detail_btn = HoverIconButton("detail", tooltip="Lihat detail", size=20, parent=self._hover_bar)
        self.detail_btn.clicked.connect(self._detail_clicked)
        hb_layout.addWidget(self.detail_btn)

        self.close_btn = HoverIconButton("close", tooltip="Tutup", size=20, parent=self._hover_bar)
        self.close_btn.clicked.connect(self.dismiss)
        hb_layout.addWidget(self.close_btn)

        self._hover_bar.setVisible(False)
        header.addWidget(self._hover_bar)
        self._root.addWidget(self._header_widget)

        self.summary_lbl = QLabel("", content)
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setMaximumWidth(308)
        self.summary_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
        )
        self._root.addWidget(self.summary_lbl)

        self._footer_widget = QWidget(content)
        footer = QHBoxLayout(self._footer_widget)
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(8)

        self.run_btn = style_lavender_button(QPushButton("Jalankan", self._footer_widget), primary=True, height=26)
        self.run_btn.clicked.connect(self._run_clicked)
        footer.addWidget(self.run_btn)

        self.cancel_btn = style_lavender_button(QPushButton("Batal", self._footer_widget), primary=False, height=26)
        self.cancel_btn.clicked.connect(self._cancel_clicked)
        footer.addWidget(self.cancel_btn)

        footer.addStretch(1)
        self._root.addWidget(self._footer_widget)
        self._body_layout.addWidget(content)
        self.apply_palette()

    def apply_palette(self) -> None:
        pal = get_active_companion_palette()
        self.card.set_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
        self.title_lbl.setStyleSheet(
            f"color: {pal.text_muted}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 11px; font-weight: 600;"
        )
        self._hover_bar.setStyleSheet(
            f"QFrame {{ background-color: {pal.bubble_raised}; border: none; border-radius: 10px; }}"
        )
        self.summary_lbl.setStyleSheet(
            f"color: {pal.text_primary}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
        )
        style_lavender_button(self.run_btn, primary=True, height=26)
        style_lavender_button(self.cancel_btn, primary=False, height=26)
        self._visor_badge.update()
        self.copy_btn.update()
        self.detail_btn.update()
        self.close_btn.update()

    @staticmethod
    def _format_context_title(title: str) -> str:
        clean = (title or "").strip()
        if clean in ("SYLVA: Jawaban Siap", "SYLVA"):
            return "Analisis layar"
        if clean.startswith("SYLVA: "):
            return clean[len("SYLVA: "):]
        return clean or "Analisis layar"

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

        clean_title = (title or "").strip()
        self.title_lbl.setText(self._format_context_title(clean_title))
        self.summary_lbl.setText(summary)
        self.copy_btn.set_confirmed(False)
        self.copy_btn.setToolTip("Salin jawaban")

        pal = get_active_companion_palette()
        self.card.set_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
        self._header_widget.setVisible(True)
        self._visor_badge.setVisible(True)
        self.summary_lbl.setVisible(True)
        self._root.setContentsMargins(16, 12, 16, 14)

        has_copy = show_actions_row and bool(self._full_text.strip())
        has_detail = show_actions_row and on_detail is not None
        has_run = on_run is not None and action_count > 0
        has_cancel = on_cancel is not None
        self._has_copy_action = has_copy
        self._has_detail_action = has_detail
        self._hover_controls_enabled = has_copy or has_detail or True
        self.copy_btn.setVisible(has_copy)
        self.detail_btn.setVisible(has_detail)
        self._hover_bar.setVisible(self._hovered and self._hover_controls_enabled)
        if has_run:
            self.run_btn.setText(f"Jalankan ({action_count} aksi)")
        self.run_btn.setVisible(has_run)
        self.cancel_btn.setVisible(has_cancel)
        self._footer_widget.setVisible(has_run or has_cancel)

        self.anchor_to(anchor_rect)
        self.show()
        self.raise_()

        resolved_ms = duration_ms if duration_ms is not None else compute_output_duration_ms(summary)
        self.start_auto_hide(resolved_ms)

    def _sync_hover_bar_visibility(self) -> None:
        self._hover_bar.setVisible(bool(self._hovered and self._hover_controls_enabled))

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self._sync_hover_bar_visibility()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._sync_hover_bar_visibility()

    def _copy_clicked(self) -> None:
        if not self._full_text.strip():
            return
        pyperclip.copy(self._full_text)
        self.copy_btn.set_confirmed(True)
        self.copy_btn.setToolTip("Tersalin")
        QTimer.singleShot(1100, self._reset_copy_state)

    def _reset_copy_state(self) -> None:
        self.copy_btn.set_confirmed(False)
        self.copy_btn.setToolTip("Salin jawaban")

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
    """Anchored single-piece Quick Prompt speech bubble with inline Kirim pill."""

    submitted = Signal(str)

    def __init__(self, mode: OperatingMode, on_submit: Callable[[str], None]) -> None:
        super().__init__(radius=18)
        self._on_submit = on_submit

        content = QWidget(self.card)
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._visor_badge = MiniVisorBadge(content)
        header.addWidget(self._visor_badge)

        self._mode_pill = _PillContainer(BUBBLE_RAISED, content)
        self._mode_pill.setFixedHeight(22)
        pill_layout = QHBoxLayout(self._mode_pill)
        pill_layout.setContentsMargins(9, 0, 10, 0)
        pill_layout.setSpacing(6)
        self._mode_dot = ModeDot(mode, self._mode_pill)
        pill_layout.addWidget(self._mode_dot)
        self._mode_lbl = QLabel(self._short_mode_label(mode), self._mode_pill)
        self._mode_lbl.setStyleSheet(
            f"color: {BUBBLE_TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; font-weight: 500;"
        )
        pill_layout.addWidget(self._mode_lbl)
        header.addWidget(self._mode_pill)
        header.addStretch(1)

        self._esc_pill = make_lavender_keycap("Esc")
        header.addWidget(self._esc_pill)
        root.addLayout(header)

        # Single-piece white pill input with inline Midnight Navy Kirim button
        input_capsule = QFrame(content)
        input_capsule.setFixedWidth(320)
        input_capsule.setFixedHeight(44)
        input_capsule.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: none; border-radius: 14px; }"
        )
        cap_layout = QHBoxLayout(input_capsule)
        cap_layout.setContentsMargins(14, 6, 8, 6)
        cap_layout.setSpacing(8)

        self.entry = QLineEdit(input_capsule)
        self.entry.setPlaceholderText("Tanya tentang layar ini...")
        self.entry.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {BUBBLE_TEXT_PRIMARY}; border: none; "
            "selection-background-color: #B9A7D0; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px; }}"
        )
        self.entry.returnPressed.connect(self._submit)
        cap_layout.addWidget(self.entry, stretch=1)

        self.send_btn = style_lavender_button(
            QPushButton("Kirim", input_capsule),
            primary=True,
            height=28,
            radius=10,
        )
        self.send_btn.clicked.connect(self._submit)
        cap_layout.addWidget(self.send_btn)

        root.addWidget(input_capsule)
        self._body_layout.addWidget(content)
        self.apply_palette()

    def apply_palette(self) -> None:
        pal = get_active_companion_palette()
        self.card.set_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
        self._mode_pill.set_bg_color(pal.bubble_raised)
        self._mode_lbl.setStyleSheet(
            f"color: {pal.text_secondary}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; font-weight: 500;"
        )
        self._esc_pill.setStyleSheet(
            f"background-color: {pal.bubble_keycap}; color: {pal.text_secondary}; "
            "border: none; border-radius: 5px; padding: 2px 7px; "
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
        )
        self.entry.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {pal.text_primary}; border: none; "
            f"selection-background-color: {pal.primary}; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px; }}"
        )
        style_lavender_button(self.send_btn, primary=True, height=28, radius=10)
        self._visor_badge.update()

    @staticmethod
    def _short_mode_label(mode: OperatingMode) -> str:
        return "Read-Only"

    def open_for_anchor(self, mode: OperatingMode, anchor_rect: QRect) -> None:
        self._mode_pill.layout().removeWidget(self._mode_dot)
        self._mode_dot.hide()
        self._mode_dot.setParent(None)
        self._mode_dot.deleteLater()
        self._mode_dot = ModeDot(mode, self._mode_pill)
        self._mode_pill.layout().insertWidget(0, self._mode_dot)
        self._mode_lbl.setText(self._short_mode_label(mode))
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
