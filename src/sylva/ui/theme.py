"""Shared borderless design tokens, airy drop-shadow container, and inner-shadow wells."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIntValidator, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sylva.config import OperatingMode
from sylva.ui.companion_renderer import get_active_companion_palette

# Graphite neutral palette (no borders, depth via surface steps + light shadows)
BG_PANEL = "#18181b"
BG_WELL = "#101012"
BG_RAISED = "#252529"
BG_RAISED_HOVER = "#2e2e34"
BG_RAISED_PRESSED = "#1f1f23"
BG_KEYCAP = "#222226"

TEXT_PRIMARY = "#ededed"
TEXT_SECONDARY = "#a1a1a6"
TEXT_MUTED = "#85858b"

BTN_PRIMARY_BG = "#ededed"
BTN_PRIMARY_HOVER = "#ffffff"
BTN_PRIMARY_PRESSED = "#d4d4d8"
BTN_PRIMARY_TEXT = "#141415"

MODE_DOT_HEX: dict[OperatingMode, str] = {
    OperatingMode.READ_ONLY: "#5ca8e6",
}

SHADOW_MARGIN = 26


def attach_soft_drop_shadow(target: QWidget) -> QGraphicsDropShadowEffect:
    """Attach a light, non-dense ambient drop shadow to a borderless floating card."""
    shadow = QGraphicsDropShadowEffect(target)
    shadow.setBlurRadius(28)
    shadow.setOffset(0, 8)
    shadow.setColor(QColor(0, 0, 0, 64))
    target.setGraphicsEffect(shadow)
    return shadow


class BorderlessCard(QFrame):
    """Rounded dark graphite card with zero border and soft surface depth."""

    def __init__(self, radius: int = 16, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self._top_color = QColor("#1c1c20")
        self._bottom_color = QColor(BG_PANEL)
        self._tail_enabled = False
        self._tail_side = "bottom"
        self._tail_offset = 48.0
        self._tail_height = 10.0
        self.setObjectName("BorderlessCard")
        self.setStyleSheet("QFrame#BorderlessCard { border: none; background: transparent; }")

    def set_surface_colors(self, top_hex: str, bottom_hex: str) -> None:
        self._top_color = QColor(top_hex)
        self._bottom_color = QColor(bottom_hex)
        self.update()

    def set_speech_tail(self, enabled: bool, side: str = "bottom", offset: float = 48.0) -> None:
        self._tail_enabled = bool(enabled)
        self._tail_side = side
        self._tail_offset = float(offset)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())

        if not self._tail_enabled:
            path = QPainterPath()
            path.addRoundedRect(rect, self._radius, self._radius)
            painter.setClipPath(path)

            # Subtle vertical tonal shift within surface ramp (no border)
            grad = QLinearGradient(0, 0, 0, rect.height())
            grad.setColorAt(0.0, self._top_color)
            grad.setColorAt(1.0, self._bottom_color)
            painter.fillPath(path, grad)
            return

        w = rect.width()
        h = rect.height()
        th = self._tail_height
        bx = th if self._tail_side == "left" else 0.0
        by = th if self._tail_side == "top" else 0.0
        bw = w - (th if self._tail_side in ("left", "right") else 0.0)
        bh = h - (th if self._tail_side in ("top", "bottom") else 0.0)

        body_path = QPainterPath()
        body_path.addRoundedRect(bx, by, bw, bh, float(self._radius), float(self._radius))

        tail_path = QPainterPath()
        if self._tail_side == "bottom":
            pad_x = min(20.0, bw * 0.32)
            tx = max(bx + pad_x, min(bx + bw - pad_x, self._tail_offset))
            base_y = by + bh - 2.0
            tail_path.moveTo(tx - 9.0, base_y)
            tail_path.quadTo(tx - 2.2, base_y + th, tx, base_y + th)
            tail_path.quadTo(tx + 2.2, base_y + th, tx + 9.0, base_y)
            tail_path.closeSubpath()
        elif self._tail_side == "top":
            pad_x = min(20.0, bw * 0.32)
            tx = max(bx + pad_x, min(bx + bw - pad_x, self._tail_offset))
            base_y = by + 2.0
            tail_path.moveTo(tx - 9.0, base_y)
            tail_path.quadTo(tx - 2.2, base_y - th, tx, base_y - th)
            tail_path.quadTo(tx + 2.2, base_y - th, tx + 9.0, base_y)
            tail_path.closeSubpath()
        elif self._tail_side == "right":
            pad_y = min(18.0, bh * 0.32)
            ty = max(by + pad_y, min(by + bh - pad_y, self._tail_offset))
            base_x = bx + bw - 2.0
            tail_path.moveTo(base_x, ty - 8.0)
            tail_path.quadTo(base_x + th, ty - 2.0, base_x + th, ty)
            tail_path.quadTo(base_x + th, ty + 2.0, base_x, ty + 8.0)
            tail_path.closeSubpath()
        elif self._tail_side == "left":
            pad_y = min(18.0, bh * 0.32)
            ty = max(by + pad_y, min(by + bh - pad_y, self._tail_offset))
            base_x = bx + 2.0
            tail_path.moveTo(base_x, ty - 8.0)
            tail_path.quadTo(base_x - th, ty - 2.0, base_x - th, ty)
            tail_path.quadTo(base_x - th, ty + 2.0, base_x, ty + 8.0)
            tail_path.closeSubpath()

        unified = body_path.united(tail_path)
        grad = QLinearGradient(QPointF(0, by), QPointF(0, by + bh))
        grad.setColorAt(0.0, self._top_color)
        grad.setColorAt(1.0, self._bottom_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillPath(unified, grad)


class InnerShadowWell(QFrame):
    """Recessed surface with zero border and a subtle top-edge inner shadow."""

    def __init__(self, radius: int = 10, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = radius
        self._bg_color = QColor(BG_WELL)
        self._shadow_top_alpha = 68
        self._shadow_left_alpha = 34
        self.setObjectName("InnerShadowWell")
        self.setStyleSheet("QFrame#InnerShadowWell { border: none; background: transparent; }")

    def set_well_colors(self, bg_hex: str, top_alpha: int = 68, left_alpha: int = 34) -> None:
        self._bg_color = QColor(bg_hex)
        self._shadow_top_alpha = top_alpha
        self._shadow_left_alpha = left_alpha
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)

        # Base recessed surface
        painter.fillPath(path, self._bg_color)

        # Subtle top inner shadow (light depth, not dense)
        top_shadow = QLinearGradient(0, 0, 0, 8)
        top_shadow.setColorAt(0.0, QColor(0, 0, 0, self._shadow_top_alpha))
        top_shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(QRectF(0, 0, rect.width(), 8), top_shadow)

        # Gentle left inner shadow edge
        left_shadow = QLinearGradient(0, 0, 5, 0)
        left_shadow.setColorAt(0.0, QColor(0, 0, 0, self._shadow_left_alpha))
        left_shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(QRectF(0, 0, 5, rect.height()), left_shadow)


class ModeDot(QWidget):
    """Calm 8px solid dot marking real active operating mode (no glow, no pulse)."""

    def __init__(self, mode: OperatingMode, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(MODE_DOT_HEX[mode])
        self.setFixedSize(8, 8)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(0, 0, 8, 8)


def make_keycap(text: str) -> QLabel:
    """Create a borderless mono keycap hint."""
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"background-color: {BG_KEYCAP}; color: {TEXT_SECONDARY}; "
        "border: none; border-radius: 5px; padding: 2px 7px; "
        "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
    )
    return lbl


def style_button(btn: QPushButton, primary: bool = False) -> QPushButton:
    """Apply borderless button styling with surface-step hover and press feedback."""
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFixedHeight(32)
    if primary:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {BTN_PRIMARY_BG}; color: {BTN_PRIMARY_TEXT}; "
            "border: none; border-radius: 8px; padding: 0 16px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {BTN_PRIMARY_HOVER}; }}"
            f"QPushButton:pressed {{ background-color: {BTN_PRIMARY_PRESSED}; }}"
            f"QPushButton:focus {{ background-color: {BTN_PRIMARY_HOVER}; }}"
        )
    else:
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {BG_RAISED}; color: {TEXT_PRIMARY}; "
            "border: none; border-radius: 8px; padding: 0 14px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {BG_RAISED_HOVER}; }}"
            f"QPushButton:pressed {{ background-color: {BG_RAISED_PRESSED}; }}"
            f"QPushButton:focus {{ background-color: {BG_RAISED_HOVER}; }}"
        )
    return btn


class BorderlessToggle(QWidget):
    """Tactile pill switch with zero borders and subtle inner shadow when off."""

    toggled = Signal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self._companion_theme = False
        self.setFixedSize(42, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_companion_theme(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._companion_theme != enabled:
            self._companion_theme = enabled
            self.update()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, value: bool) -> None:
        new_val = bool(value)
        if new_val != self._checked:
            self._checked = new_val
            self.update()
            self.toggled.emit(self._checked)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.setChecked(not self._checked)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.setChecked(not self._checked)
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        track_rect = QRectF(0, 0, self.width(), self.height())
        track_path = QPainterPath()
        track_path.addRoundedRect(track_rect, 11, 11)
        painter.setClipPath(track_path)

        if self._checked:
            if self._companion_theme:
                pal = get_active_companion_palette()
                active_track = QColor(pal.cta_bg)
                thumb_color = QColor(pal.cta_text)
            else:
                active_track = QColor("#5ca8e6")
                thumb_color = QColor("#0f1115")
            painter.fillPath(track_path, active_track)
            thumb_x = float(self.width() - 19)
        else:
            if self._companion_theme:
                pal = get_active_companion_palette()
                off_bg = QColor(pal.bubble_well)
                shadow_alpha = 28
                thumb_color = QColor(pal.toggle_off_thumb)
            else:
                off_bg = QColor(BG_WELL)
                shadow_alpha = 72
                thumb_color = QColor("#8e8e96")
            painter.fillPath(track_path, off_bg)
            # Subtle top inner shadow inside inactive track
            grad = QLinearGradient(0, 0, 0, 6)
            grad.setColorAt(0.0, QColor(0, 0, 0, shadow_alpha))
            grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(QRectF(0, 0, self.width(), 6), grad)
            thumb_x = 3.0

        painter.setClipping(False)
        painter.setBrush(thumb_color)
        painter.drawEllipse(QRectF(thumb_x, 3.0, 16.0, 16.0))


def wrap_in_inner_well(widget: QWidget, width: int | None = None, parent: QWidget | None = None) -> InnerShadowWell:
    """Wrap an input control inside a borderless recessed InnerShadowWell."""
    well = InnerShadowWell(radius=8, parent=parent)
    if width is not None:
        well.setFixedWidth(width)
    well.setMinimumHeight(34)
    layout = QHBoxLayout(well)
    layout.setContentsMargins(10, 4, 10, 4)
    layout.addWidget(widget)
    return well


def make_borderless_line_edit(text: str = "", mono: bool = False) -> QLineEdit:
    """Create a borderless QLineEdit styled for InnerShadowWell."""
    edit = QLineEdit(text)
    font_family = "'Cascadia Mono', 'Consolas', monospace" if mono else "'Segoe UI Variable Text', 'Segoe UI', sans-serif"
    edit.setStyleSheet(
        f"QLineEdit {{ background: transparent; color: {TEXT_PRIMARY}; border: none; "
        f"selection-background-color: #365785; font-family: {font_family}; font-size: 12px; }}"
    )
    return edit


def make_borderless_combo(items: list[tuple[str, str]], current_value: str) -> QComboBox:
    """Create a borderless QComboBox styled for InnerShadowWell."""
    combo = QComboBox()
    for label, value in items:
        combo.addItem(label, value)
    idx = combo.findData(current_value)
    if idx < 0 and current_value:
        combo.addItem(current_value, current_value)
        idx = combo.count() - 1
    if idx >= 0:
        combo.setCurrentIndex(idx)
    combo.setStyleSheet(
        f"QComboBox {{ background: transparent; color: {TEXT_PRIMARY}; border: none; padding: 1px 4px; "
        "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; }}"
        "QComboBox::drop-down { border: none; width: 18px; }"
        f"QComboBox QAbstractItemView {{ background-color: {BG_RAISED}; color: {TEXT_PRIMARY}; "
        f"border: none; selection-background-color: {BG_RAISED_HOVER}; padding: 4px; outline: 0; }}"
    )
    return combo


class BorderlessIntInput(QLineEdit):
    """Crisp borderless integer input free of Windows QSpinBox subcontrol clipping."""

    def __init__(self, value: int, minimum: int, maximum: int, parent: QWidget | None = None) -> None:
        super().__init__(str(value), parent)
        self._min = minimum
        self._max = maximum
        self._default = value
        self.setValidator(QIntValidator(minimum, maximum, self))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(24)
        self.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {TEXT_PRIMARY}; border: none; padding: 0; "
            "selection-background-color: #365785; "
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 12px; }}"
        )

    def value(self) -> int:
        try:
            parsed = int(self.text().strip())
        except ValueError:
            parsed = self._default
        return max(self._min, min(self._max, parsed))

    def setValue(self, val: int) -> None:
        clamped = max(self._min, min(self._max, int(val)))
        self.setText(str(clamped))


def make_borderless_spin(value: int, minimum: int, maximum: int) -> BorderlessIntInput:
    """Create a compact borderless numeric field styled for InnerShadowWell."""
    return BorderlessIntInput(value=value, minimum=minimum, maximum=maximum)


class _AccordionChevron(QWidget):
    """Crisp geometric 1.5px stroke chevron for BorderlessAccordion."""

    def __init__(self, expanded: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._expanded = expanded
        self._color = QColor(TEXT_SECONDARY)
        self.setFixedSize(14, 14)

    def set_color(self, hex_color: str) -> None:
        self._color = QColor(hex_color)
        self.update()

    def setExpanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self._color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if self._expanded:
            painter.drawPolyline([QPointF(3.0, 5.0), QPointF(7.0, 9.0), QPointF(11.0, 5.0)])
        else:
            painter.drawPolyline([QPointF(5.0, 3.0), QPointF(9.0, 7.0), QPointF(5.0, 11.0)])


class BorderlessAccordion(QWidget):
    """Collapsible borderless sub-section card with calm surface step and clean chevron."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        status_text: str = "",
        expanded: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._expanded = expanded
        self._hovered = False
        self._companion_theme = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.header = QFrame(self)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.header.setFixedHeight(40)
        self.header.setObjectName("AccordionHeader")
        self._apply_header_style()

        h_layout = QHBoxLayout(self.header)
        h_layout.setContentsMargins(12, 0, 12, 0)
        h_layout.setSpacing(8)

        self._chevron = _AccordionChevron(expanded=expanded, parent=self.header)
        h_layout.addWidget(self._chevron)

        self.title_lbl = QLabel(title, self.header)
        self.title_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 13px; font-weight: 600;"
        )
        h_layout.addWidget(self.title_lbl)
        h_layout.addStretch(1)

        self.status_lbl = QLabel(status_text, self.header)
        self.status_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        h_layout.addWidget(self.status_lbl)

        self.header.installEventFilter(self)
        root.addWidget(self.header)

        self.body = QWidget(self)
        self.body.setStyleSheet("background: transparent; border: none;")
        self.content_layout = QVBoxLayout(self.body)
        self.content_layout.setContentsMargins(12, 6, 0, 4)
        self.content_layout.setSpacing(10)
        self.body.setVisible(expanded)
        root.addWidget(self.body)

    def _apply_header_style(self) -> None:
        if self._companion_theme:
            pal = get_active_companion_palette()
            bg = pal.bubble_raised_hover if self._hovered else pal.bubble_raised
        else:
            bg = BG_RAISED_HOVER if self._hovered else "#202025"
        self.header.setStyleSheet(
            f"QFrame#AccordionHeader {{ background-color: {bg}; border: none; border-radius: 10px; }}"
        )

    def set_companion_theme(self, enabled: bool) -> None:
        self._companion_theme = bool(enabled)
        self._apply_header_style()
        if self._companion_theme:
            pal = get_active_companion_palette()
            title_fg, status_fg, chev_fg = pal.text_primary, pal.text_muted, pal.text_secondary
        else:
            title_fg, status_fg, chev_fg = TEXT_PRIMARY, TEXT_MUTED, TEXT_SECONDARY
        self._chevron.set_color(chev_fg)
        self.title_lbl.setStyleSheet(
            f"color: {title_fg}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 13px; font-weight: 600;"
        )
        self.status_lbl.setStyleSheet(
            f"color: {status_fg}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent

        if watched is self.header:
            if event.type() == QEvent.Type.Enter:
                self._hovered = True
                self._apply_header_style()
            elif event.type() == QEvent.Type.Leave:
                self._hovered = False
                self._apply_header_style()
            elif event.type() == QEvent.Type.MouseButtonRelease:
                if event.button() == Qt.MouseButton.LeftButton:
                    self.setExpanded(not self._expanded)
                    return True
            elif event.type() == QEvent.Type.KeyPress:
                if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self.setExpanded(not self._expanded)
                    return True
        return super().eventFilter(watched, event)

    def isExpanded(self) -> bool:
        return self._expanded

    def setExpanded(self, expanded: bool) -> None:
        new_val = bool(expanded)
        if new_val != self._expanded:
            self._expanded = new_val
            self.body.setVisible(new_val)
            self._chevron.setExpanded(new_val)
            self.toggled.emit(new_val)

    def setStatusText(self, text: str) -> None:
        self.status_lbl.setText(text)
