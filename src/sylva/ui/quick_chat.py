"""Borderless floating Quick Chat window for lightweight multi-turn discussion."""

from __future__ import annotations

from typing import Callable

import pyperclip
from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication, QImage, QKeyEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sylva.brain.chat_store import ChatMessage
from sylva.config import OperatingMode
from sylva.ui.app_icon import load_app_icon
from sylva.ui.companion_bubbles import (
    BUBBLE_BG_BOTTOM,
    BUBBLE_BG_TOP,
    BUBBLE_CTA_BG,
    BUBBLE_CTA_HOVER,
    BUBBLE_CTA_PRESSED,
    BUBBLE_CTA_TEXT,
    BUBBLE_KEYCAP,
    BUBBLE_RAISED,
    BUBBLE_RAISED_HOVER,
    BUBBLE_TEXT_MUTED,
    BUBBLE_TEXT_PRIMARY,
    BUBBLE_TEXT_SECONDARY,
    BUBBLE_WELL_BG,
    TAIL_HEIGHT,
    HoverIconButton,
    MiniVisorBadge,
    compute_anchored_layout,
    style_lavender_button,
)
from sylva.ui.companion_renderer import get_active_companion_palette
from sylva.ui.theme import (
    BG_KEYCAP,
    BG_PANEL,
    BG_RAISED,
    BG_RAISED_HOVER,
    BG_WELL,
    SHADOW_MARGIN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    BorderlessCard,
    BorderlessToggle,
    InnerShadowWell,
    ModeDot,
    attach_soft_drop_shadow,
    make_keycap,
    style_button,
)


class _ChatInputBox(QPlainTextEdit):
    """Auto-resizing multi-line chat input where Enter sends and Shift+Enter inserts newline."""

    send_requested = Signal()
    escape_requested = Signal()
    image_pasted = Signal(bytes)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText("Ketik pesan untuk diskusi (Enter kirim, Shift+Enter baris baru)")
        self.setFixedHeight(40)
        self.setStyleSheet(
            f"QPlainTextEdit {{ background: transparent; color: {TEXT_PRIMARY}; border: none; "
            "selection-background-color: #365785; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px; }}"
            "QScrollBar:vertical { background: transparent; width: 4px; border: none; }"
            f"QScrollBar::handle:vertical {{ background: {BG_RAISED_HOVER}; border-radius: 2px; }}"
        )
        self.textChanged.connect(self._adjust_height)

    def _adjust_height(self) -> None:
        doc_height = int(self.document().size().height()) + 12
        self.setFixedHeight(max(40, min(96, doc_height)))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.escape_requested.emit()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            self.send_requested.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source: QMimeData) -> None:  # noqa: N802
        if source.hasImage():
            raw_img = source.imageData()
            qimage = raw_img if isinstance(raw_img, QImage) else QGuiApplication.clipboard().image()
            if not qimage.isNull():
                if qimage.width() > 1280:
                    qimage = qimage.scaledToWidth(1280, Qt.TransformationMode.SmoothTransformation)
                buf = QBuffer()
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                if qimage.save(buf, "PNG"):
                    self.image_pasted.emit(bytes(buf.data()))
                    return
        super().insertFromMimeData(source)


class _ChatBubble(QFrame):
    """Individual borderless conversation bubble for user or assistant messages."""

    def __init__(
        self,
        role: str,
        text: str,
        had_screenshot: bool = False,
        companion_theme: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._role = role
        self._had_screenshot = had_screenshot
        self._companion_theme = companion_theme
        self._hovered = False

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            outer.addStretch(1)

        self._card = QFrame(self)
        self._card.setMaximumWidth(340)
        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(12, 9, 14, 9)
        card_layout.setSpacing(6)

        self._badge: QLabel | None = None
        if role == "user" and had_screenshot:
            self._badge = QLabel("Dengan tangkapan layar", self._card)
            card_layout.addWidget(self._badge)

        self.body_label = QLabel(text, self._card)
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(self.body_label)

        self._copy_pill: QFrame | None = None
        self._copy_btn: HoverIconButton | None = None
        if role != "user":
            self._copy_pill = QFrame(self._card)
            self._copy_pill.setFixedSize(22, 22)
            pill_layout = QHBoxLayout(self._copy_pill)
            pill_layout.setContentsMargins(1, 1, 1, 1)
            self._copy_btn = HoverIconButton("copy", tooltip="Salin", size=20, parent=self._copy_pill)
            self._copy_btn.clicked.connect(self._copy_text)
            pill_layout.addWidget(self._copy_btn)
            self._copy_pill.setVisible(False)
            self._copy_pill.raise_()

        outer.addWidget(self._card)
        if role != "user":
            outer.addStretch(1)

        self.apply_theme(companion_theme)

    def _position_copy_pill(self) -> None:
        if self._copy_pill is not None:
            self._copy_pill.move(max(4, self._card.width() - self._copy_pill.width() - 6), 5)
            self._copy_pill.raise_()

    def _sync_copy_visibility(self) -> None:
        if self._copy_pill is not None:
            has_text = bool(self.body_label.text().strip())
            self._copy_pill.setVisible(bool(self._hovered and has_text))
            if self._copy_pill.isVisible():
                self._position_copy_pill()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_copy_pill()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._sync_copy_visibility()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._sync_copy_visibility()
        super().leaveEvent(event)

    def apply_theme(self, companion_theme: bool) -> None:
        self._companion_theme = companion_theme
        is_user = self._role == "user"
        if companion_theme:
            pal = get_active_companion_palette()
            bg = pal.cta_bg if is_user else "#FFFFFF"
            fg = pal.cta_text if is_user else pal.text_primary
            muted = pal.text_secondary
            hover_bg = pal.bubble_raised_hover
            badge_fg = pal.primary
            sharp_corner = "border-bottom-right-radius: 5px;" if is_user else "border-bottom-left-radius: 5px;"
            self._card.setMaximumWidth(272)
            self._card.setStyleSheet(
                f"QFrame {{ background-color: {bg}; border: none; border-radius: 15px; {sharp_corner} }}"
            )
        else:
            bg = BG_RAISED if is_user else "#1c1c22"
            fg = TEXT_PRIMARY
            muted = TEXT_MUTED
            hover_bg = BG_RAISED
            badge_fg = "#5ca8e6"
            self._card.setMaximumWidth(340)
            self._card.setStyleSheet(f"QFrame {{ background-color: {bg}; border: none; border-radius: 12px; }}")

        if self._badge is not None:
            self._badge.setStyleSheet(
                f"color: {badge_fg}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 10px; font-weight: 600;"
            )
        self.body_label.setStyleSheet(
            f"color: {fg}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
        )
        if self._copy_btn is not None and self._copy_pill is not None:
            self._copy_btn.set_dark_theme(not companion_theme)
            pill_bg = "rgba(228, 223, 240, 220)" if companion_theme else "rgba(37, 37, 41, 220)"
            self._copy_pill.setStyleSheet(
                f"QFrame {{ background-color: {pill_bg}; border: none; border-radius: 7px; }}"
            )

    def set_text(self, text: str) -> None:
        self.body_label.setText(text)
        self._sync_copy_visibility()

    def append_text(self, delta: str) -> None:
        current = self.body_label.text()
        self.set_text(f"{current}{delta}")

    def _copy_text(self) -> None:
        content = self.body_label.text().strip()
        if not content:
            return
        pyperclip.copy(content)
        if self._copy_btn is not None:
            self._copy_btn.set_confirmed(True)
            self._copy_btn.setToolTip("Tersalin")
            QTimer.singleShot(1100, self._reset_copy_icon)

    def _reset_copy_icon(self) -> None:
        if self._copy_btn is not None:
            self._copy_btn.set_confirmed(False)
            self._copy_btn.setToolTip("Salin")


class QuickChatWindow(QWidget):
    """Persistent frameless floating chat window for casual multi-turn AI discussion."""

    chunk_received = Signal(str)
    reply_finished = Signal(str)
    reply_failed = Signal(str)
    busy_changed = Signal(bool)
    visibility_changed = Signal(bool)

    def __init__(
        self,
        mode: OperatingMode,
        model_name: str,
        include_screen_default: bool,
        initial_messages: list[ChatMessage],
        on_send: Callable[[str, bool, bytes], None],
        on_reset: Callable[[], None],
    ) -> None:
        super().__init__(None)
        self._on_send = on_send
        self._on_reset = on_reset
        self._drag_offset: QPoint | None = None
        self._busy = False
        self._collapsed = False
        self._pasted_png_bytes: bytes = b""
        self._active_assistant_bubble: _ChatBubble | None = None
        self._expanded_width = 440 + SHADOW_MARGIN * 2
        self._expanded_height = 560 + SHADOW_MARGIN * 2
        self._anchor_rect: QRect | None = None
        self._companion_theme = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("SYLVA: Quick Chat")
        self.setWindowIcon(load_app_icon())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)

        self._card = BorderlessCard(radius=16, parent=self)
        attach_soft_drop_shadow(self._card)
        outer.addWidget(self._card)
        card = self._card

        self._card_layout = QVBoxLayout(card)
        self._card_layout.setContentsMargins(16, 14, 16, 14)
        self._card_layout.setSpacing(10)
        card_layout = self._card_layout

        # Draggable header bar
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        header.setSpacing(8)
        self._mode_dot = ModeDot(mode)
        header.addWidget(self._mode_dot)

        self._visor_badge = MiniVisorBadge(card)
        self._visor_badge.setVisible(False)
        header.addWidget(self._visor_badge)

        self.title_lbl = QLabel("Quick Chat", card)
        self.title_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; font-size: 14px; font-weight: 600;"
        )
        header.addWidget(self.title_lbl)

        self.model_lbl = QLabel(model_name, card)
        self.model_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
        )
        header.addWidget(self.model_lbl)
        header.addStretch(1)

        self.reset_btn = style_button(QPushButton("Reset", card), primary=False)
        self.reset_btn.setFixedHeight(26)
        self.reset_btn.clicked.connect(self._handle_reset)
        header.addWidget(self.reset_btn)

        self.collapse_btn = style_button(QPushButton("-", card), primary=False)
        self.collapse_btn.setFixedSize(28, 26)
        self.collapse_btn.setStyleSheet(
            self.collapse_btn.styleSheet().replace("padding: 0 14px;", "padding: 0px; font-size: 14px; font-weight: 700;")
        )
        self.collapse_btn.setToolTip("Ciutkan")
        self.collapse_btn.clicked.connect(self.toggle_collapsed)
        header.addWidget(self.collapse_btn)

        self.esc_cap = make_keycap("Esc")
        self.esc_cap.setFixedHeight(22)
        header.addWidget(self.esc_cap)

        self._close_pill_btn = style_lavender_button(QPushButton("x", card), primary=False, height=22, radius=8)
        self._close_pill_btn.setFixedSize(24, 22)
        self._close_pill_btn.setStyleSheet(
            self._close_pill_btn.styleSheet()
            .replace(BUBBLE_TEXT_PRIMARY, BUBBLE_TEXT_SECONDARY)
            .replace("padding: 0 12px;", "padding: 0px;")
        )
        self._close_pill_btn.clicked.connect(self.hide)
        self._close_pill_btn.setVisible(False)
        header.addWidget(self._close_pill_btn)
        card_layout.addLayout(header)

        # Scrollable conversation viewport inside recessed InnerShadowWell
        self.well = InnerShadowWell(radius=12, parent=card)
        well_layout = QVBoxLayout(self.well)
        well_layout.setContentsMargins(10, 10, 10, 10)

        self.scroll_area = QScrollArea(self.well)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 6px; border: none; }"
            f"QScrollBar::handle:vertical {{ background: {BG_RAISED_HOVER}; border-radius: 3px; min-height: 24px; }}"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        )

        self._messages_host = QWidget(self.scroll_area)
        self._messages_host.setStyleSheet("background: transparent; border: none;")
        self._messages_layout = QVBoxLayout(self._messages_host)
        self._messages_layout.setContentsMargins(2, 2, 2, 2)
        self._messages_layout.setSpacing(8)
        self._messages_layout.addStretch(1)

        self.empty_hint = QLabel(
            "Ruang diskusi cepat.\nKetik pertanyaan atau ide apa saja untuk mulai ngobrol.",
            self._messages_host,
        )
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; padding: 28px 16px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
        )
        self._messages_layout.insertWidget(0, self.empty_hint)

        self.scroll_area.setWidget(self._messages_host)
        well_layout.addWidget(self.scroll_area)
        card_layout.addWidget(self.well, stretch=1)

        # Composer area inside bottom InnerShadowWell
        self.composer_well = InnerShadowWell(radius=10, parent=card)
        composer_layout = QVBoxLayout(self.composer_well)
        composer_layout.setContentsMargins(12, 8, 12, 8)
        composer_layout.setSpacing(6)

        # Clipboard image attachment preview pill (hidden until an image is pasted)
        self.attachment_bar = QFrame(self.composer_well)
        self.attachment_bar.setStyleSheet(
            f"QFrame {{ background-color: {BG_RAISED}; border: none; border-radius: 8px; }}"
        )
        attach_layout = QHBoxLayout(self.attachment_bar)
        attach_layout.setContentsMargins(8, 5, 8, 5)
        attach_layout.setSpacing(8)

        self.attachment_thumb = QLabel(self.attachment_bar)
        self.attachment_thumb.setFixedSize(28, 28)
        self.attachment_thumb.setStyleSheet("border: none; background: transparent;")
        attach_layout.addWidget(self.attachment_thumb)

        self.attachment_lbl = QLabel("Gambar dari clipboard", self.attachment_bar)
        self.attachment_lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        attach_layout.addWidget(self.attachment_lbl, stretch=1)

        self.clear_attachment_btn = style_button(QPushButton("Hapus", self.attachment_bar), primary=False)
        self.clear_attachment_btn.setFixedHeight(22)
        self.clear_attachment_btn.clicked.connect(self.clear_pasted_image)
        attach_layout.addWidget(self.clear_attachment_btn)

        self.attachment_bar.setVisible(False)
        composer_layout.addWidget(self.attachment_bar)

        self.input_box = _ChatInputBox(self.composer_well)
        self.input_box.send_requested.connect(self._submit_current_input)
        self.input_box.escape_requested.connect(self.hide)
        self.input_box.image_pasted.connect(self.set_pasted_image)
        composer_layout.addWidget(self.input_box)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)

        self.screen_toggle = BorderlessToggle(checked=include_screen_default, parent=self.composer_well)
        controls.addWidget(self.screen_toggle)

        self.screen_lbl = QLabel("Sertakan Layar", self.composer_well)
        self.screen_lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        controls.addWidget(self.screen_lbl)

        self._layar_chip = QPushButton("Layar", self.composer_well)
        self._layar_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self._layar_chip.setFixedHeight(24)
        self._layar_chip.setVisible(False)
        self._layar_chip.clicked.connect(lambda: self.screen_toggle.setChecked(not self.screen_toggle.isChecked()))
        self.screen_toggle.toggled.connect(lambda _v: self._refresh_layar_chip())
        controls.addWidget(self._layar_chip)

        self.paste_img_btn = style_button(QPushButton("Tempel Gambar", self.composer_well), primary=False)
        self.paste_img_btn.setFixedHeight(24)
        self.paste_img_btn.setToolTip("Tempel gambar yang sudah di-copy (atau Ctrl+V)")
        self.paste_img_btn.clicked.connect(self.paste_image_from_clipboard)
        controls.addWidget(self.paste_img_btn)

        self.status_lbl = QLabel("", self.composer_well)
        self.status_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        controls.addWidget(self.status_lbl, stretch=1)

        self.send_btn = style_button(QPushButton("Kirim", self.composer_well), primary=True)
        self.send_btn.setFixedHeight(28)
        self.send_btn.clicked.connect(self._submit_current_input)
        controls.addWidget(self.send_btn)
        composer_layout.addLayout(controls)
        card_layout.addWidget(self.composer_well)

        self.chunk_received.connect(self._on_chunk_received)
        self.reply_finished.connect(self._on_reply_finished)
        self.reply_failed.connect(self._on_reply_failed)

        for msg in initial_messages:
            self._append_bubble(msg.role, msg.text, had_screenshot=msg.had_screenshot)

        self.setFixedSize(self._expanded_width, self._expanded_height)
        self._position_near_corner()

    def _position_near_corner(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geom = screen.availableGeometry()
        x = geom.x() + max(12, geom.width() - self.width() - 18)
        y = geom.y() + max(12, geom.height() - self.height() - 18)
        self.move(x, y)

    def toggle_visibility(self) -> None:
        """Show and focus the Quick Chat drawer, or hide it while keeping active messages."""
        if self.isVisible():
            self.hide()
            return
        self.show_and_focus()

    def is_collapsed(self) -> bool:
        """Return whether Quick Chat is currently collapsed to its compact header bar."""
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        """Collapse downward to header-only bar on screen, or expand upward from bottom edge."""
        if self._collapsed == bool(collapsed):
            return
        bottom_y = self.y() + self.height()
        self._collapsed = bool(collapsed)
        self.well.setVisible(not self._collapsed)
        self.composer_well.setVisible(not self._collapsed)

        screen = QGuiApplication.primaryScreen()
        geom = screen.availableGeometry() if screen is not None else None

        if self._collapsed:
            self.collapse_btn.setText("+")
            self.collapse_btn.setToolTip("Bentangkan")
            if self._companion_theme:
                self.model_lbl.setVisible(False)
                self.reset_btn.setVisible(False)
                collapsed_w = 232 + SHADOW_MARGIN * 2
                collapsed_h = 46 + TAIL_HEIGHT + SHADOW_MARGIN * 2
                self.setFixedSize(collapsed_w, collapsed_h)
            else:
                collapsed_h = 54 + SHADOW_MARGIN * 2
                self.setFixedSize(self._expanded_width, collapsed_h)
            new_y = bottom_y - self.height()
            if geom is not None:
                new_y = max(geom.top(), min(new_y, geom.bottom() - self.height() + 1))
            self.move(self.x(), new_y)
        else:
            self.collapse_btn.setText("-")
            self.collapse_btn.setToolTip("Ciutkan")
            self.model_lbl.setVisible(True)
            self.reset_btn.setVisible(True)
            self.setFixedSize(self._expanded_width, self._expanded_height)
            new_y = bottom_y - self._expanded_height
            if geom is not None:
                new_y = max(geom.top(), min(new_y, geom.bottom() - self._expanded_height + 1))
            self.move(self.x(), new_y)
            self.input_box.setFocus()
            self._scroll_to_bottom()
        if self._anchor_rect is not None:
            self.anchor_to_rect(self._anchor_rect)

    def _apply_tail_margins(self, side: str) -> None:
        if not self._companion_theme:
            self._card_layout.setContentsMargins(16, 14, 16, 14)
            return
        th = TAIL_HEIGHT
        left = 16 + (th if side == "left" else 0)
        top = 14 + (th if side == "top" else 0)
        right = 16 + (th if side == "right" else 0)
        bottom = 14 + (th if side == "bottom" else 0)
        self._card_layout.setContentsMargins(left, top, right, bottom)

    def _refresh_layar_chip(self) -> None:
        pal = get_active_companion_palette()
        active = self.screen_toggle.isChecked()
        if active:
            self._layar_chip.setText("● Layar")
            self._layar_chip.setStyleSheet(
                f"QPushButton {{ background-color: {pal.cta_bg}; color: {pal.cta_text}; "
                "border: none; border-radius: 12px; padding: 0 11px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; font-weight: 600; }}"
                f"QPushButton:hover {{ background-color: {pal.cta_hover}; }}"
                f"QPushButton:pressed {{ background-color: {pal.cta_pressed}; }}"
            )
        else:
            self._layar_chip.setText("Layar")
            self._layar_chip.setStyleSheet(
                f"QPushButton {{ background-color: {pal.bubble_raised}; color: {pal.text_secondary}; "
                "border: none; border-radius: 12px; padding: 0 11px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; font-weight: 500; }}"
                f"QPushButton:hover {{ background-color: {pal.bubble_raised_hover}; color: {pal.text_primary}; }}"
            )

    def anchor_to_rect(self, anchor_rect: QRect) -> None:
        """Position Quick Chat relative to a Desktop Companion rect while staying inside screen."""
        self._anchor_rect = QRect(anchor_rect)
        screen = QGuiApplication.screenAt(self._anchor_rect.center()) or QGuiApplication.primaryScreen()
        geom = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        pos, side, offset = compute_anchored_layout(self._anchor_rect, self.size(), geom)
        if self._companion_theme:
            self._apply_tail_margins(side)
            self._card.set_speech_tail(True, side, offset)
        else:
            self._card.set_speech_tail(False)
        self.move(pos)

    def clear_anchor(self) -> None:
        self._anchor_rect = None
        if not self._companion_theme:
            self._card.set_speech_tail(False)

    def refresh_palette(self) -> None:
        """Re-apply the currently active Desktop Companion palette if Companion theme is enabled."""
        if self._companion_theme:
            self.set_companion_theme(True, force=True)

    def set_companion_theme(self, enabled: bool, force: bool = False) -> None:
        """Switch Quick Chat between Quiet Graphite (Quiet Tray) and themed Speech Bubble."""
        enabled = bool(enabled)
        if self._companion_theme == enabled and not force:
            return
        self._companion_theme = enabled
        if enabled:
            pal = get_active_companion_palette()
            self._expanded_width = 356 + SHADOW_MARGIN * 2
            self._expanded_height = 440 + TAIL_HEIGHT + SHADOW_MARGIN * 2
            self._card._radius = 20
            self._card.set_surface_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
            self._apply_tail_margins("bottom")
            self._card.set_speech_tail(True, "bottom", 260.0)
            self.well.set_well_colors("#00000000", top_alpha=0, left_alpha=0)
            self.well.layout().setContentsMargins(0, 2, 0, 2)
            self.composer_well._radius = 14
            self.composer_well.set_well_colors("#FFFFFF", top_alpha=0, left_alpha=0)

            self._mode_dot.setVisible(False)
            self._visor_badge.setVisible(True)
            self._visor_badge.update()
            self.title_lbl.setText("SYLVA")
            self.title_lbl.setStyleSheet(
                f"color: {pal.text_primary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; font-size: 14px; font-weight: 600;"
            )
            self.model_lbl.setStyleSheet(
                f"color: {pal.text_muted}; border: none; background: transparent; "
                "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 10px;"
            )
            self.empty_hint.setText("Ruang diskusi SYLVA.\nKetik pertanyaan atau tempel gambar di bawah.")
            self.empty_hint.setStyleSheet(
                f"color: {pal.text_muted}; border: none; background: transparent; padding: 28px 16px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
            )
            self.screen_toggle.setVisible(False)
            self.screen_lbl.setVisible(False)
            self._layar_chip.setVisible(True)
            self._refresh_layar_chip()
            self.paste_img_btn.setText("Gambar")
            self.esc_cap.setVisible(False)
            self._close_pill_btn.setVisible(True)
            self.status_lbl.setStyleSheet(
                f"color: {pal.text_muted}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            self.input_box.setPlaceholderText("Tanya atau lanjutkan diskusi...")
            self.input_box.setStyleSheet(
                f"QPlainTextEdit {{ background: transparent; color: {pal.text_primary}; border: none; "
                f"selection-background-color: {pal.primary}; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px; }}"
                "QScrollBar:vertical { background: transparent; width: 4px; border: none; }"
                f"QScrollBar::handle:vertical {{ background: {pal.bubble_raised_hover}; border-radius: 2px; }}"
            )
            self.scroll_area.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
                "QScrollArea > QWidget > QWidget { background: transparent; border: none; }"
                "QScrollBar:vertical { background: transparent; width: 6px; border: none; }"
                f"QScrollBar::handle:vertical {{ background: {pal.bubble_raised_hover}; border-radius: 3px; min-height: 24px; }}"
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            )
            self.attachment_bar.setStyleSheet(
                f"QFrame {{ background-color: {pal.bubble_raised}; border: none; border-radius: 8px; }}"
            )
            self.attachment_lbl.setStyleSheet(
                f"color: {pal.text_secondary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            style_lavender_button(self.reset_btn, primary=False, height=22, radius=8)
            style_lavender_button(self.collapse_btn, primary=False, height=22, radius=8)
            self.collapse_btn.setFixedSize(24, 22)
            self.collapse_btn.setStyleSheet(
                self.collapse_btn.styleSheet().replace("padding: 0 12px;", "padding: 0px; font-size: 14px; font-weight: 700;")
            )
            style_lavender_button(self.paste_img_btn, primary=False, height=24, radius=12)
            style_lavender_button(self.clear_attachment_btn, primary=False, height=22, radius=8)
            style_lavender_button(self.send_btn, primary=True, height=26, radius=13)
            for bubble in self.findChildren(_ChatBubble):
                bubble.apply_theme(True)
        else:
            self._expanded_width = 440 + SHADOW_MARGIN * 2
            self._expanded_height = 560 + SHADOW_MARGIN * 2
            self._card._radius = 16
            self._card.set_surface_colors("#1c1c20", BG_PANEL)
            self._card.set_speech_tail(False)
            self._apply_tail_margins("bottom")
            self.well.set_well_colors(BG_WELL, top_alpha=68, left_alpha=34)
            self.well.layout().setContentsMargins(10, 10, 10, 10)
            self.composer_well._radius = 10
            self.composer_well.set_well_colors(BG_WELL, top_alpha=68, left_alpha=34)

            self._mode_dot.setVisible(True)
            self._visor_badge.setVisible(False)
            self.title_lbl.setText("Quick Chat")
            self.title_lbl.setStyleSheet(
                f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; font-size: 14px; font-weight: 600;"
            )
            self.model_lbl.setVisible(True)
            self.model_lbl.setStyleSheet(
                f"color: {TEXT_MUTED}; border: none; background: transparent; "
                "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
            )
            self.reset_btn.setVisible(True)
            self.empty_hint.setText("Ruang diskusi cepat.\nKetik pertanyaan atau ide apa saja untuk mulai ngobrol.")
            self.empty_hint.setStyleSheet(
                f"color: {TEXT_MUTED}; border: none; background: transparent; padding: 28px 16px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
            )
            self.screen_toggle.setVisible(True)
            self.screen_lbl.setVisible(True)
            self._layar_chip.setVisible(False)
            self.paste_img_btn.setText("Tempel Gambar")
            self.esc_cap.setVisible(True)
            self._close_pill_btn.setVisible(False)
            self.screen_lbl.setStyleSheet(
                f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            self.status_lbl.setStyleSheet(
                f"color: {TEXT_MUTED}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            self.esc_cap.setStyleSheet(
                f"background-color: {BG_KEYCAP}; color: {TEXT_SECONDARY}; "
                "border: none; border-radius: 5px; padding: 2px 7px; "
                "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
            )
            self.input_box.setPlaceholderText("Ketik pesan untuk diskusi (Enter kirim, Shift+Enter baris baru)")
            self.input_box.setStyleSheet(
                f"QPlainTextEdit {{ background: transparent; color: {TEXT_PRIMARY}; border: none; "
                "selection-background-color: #365785; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px; }}"
                "QScrollBar:vertical { background: transparent; width: 4px; border: none; }"
                f"QScrollBar::handle:vertical {{ background: {BG_RAISED_HOVER}; border-radius: 2px; }}"
            )
            self.scroll_area.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
                "QScrollBar:vertical { background: transparent; width: 6px; border: none; }"
                f"QScrollBar::handle:vertical {{ background: {BG_RAISED_HOVER}; border-radius: 3px; min-height: 24px; }}"
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            )
            self.attachment_bar.setStyleSheet(
                f"QFrame {{ background-color: {BG_RAISED}; border: none; border-radius: 8px; }}"
            )
            self.attachment_lbl.setStyleSheet(
                f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            style_button(self.reset_btn, primary=False)
            self.reset_btn.setFixedHeight(26)
            style_button(self.collapse_btn, primary=False)
            self.collapse_btn.setFixedSize(28, 26)
            self.collapse_btn.setStyleSheet(
                self.collapse_btn.styleSheet().replace("padding: 0 14px;", "padding: 0px; font-size: 14px; font-weight: 700;")
            )
            style_button(self.paste_img_btn, primary=False)
            self.paste_img_btn.setFixedHeight(24)
            style_button(self.clear_attachment_btn, primary=False)
            self.clear_attachment_btn.setFixedHeight(22)
            style_button(self.send_btn, primary=True)
            self.send_btn.setFixedHeight(28)

        for bubble in self.findChildren(_ChatBubble):
            bubble.apply_theme(enabled)

        if self._collapsed:
            if enabled:
                self.model_lbl.setVisible(False)
                self.reset_btn.setVisible(False)
                self.setFixedSize(232 + SHADOW_MARGIN * 2, 46 + TAIL_HEIGHT + SHADOW_MARGIN * 2)
            else:
                self.setFixedSize(self._expanded_width, 54 + SHADOW_MARGIN * 2)
        else:
            self.setFixedSize(self._expanded_width, self._expanded_height)
        if self._anchor_rect is not None:
            self.anchor_to_rect(self._anchor_rect)

    def toggle_collapsed(self) -> None:
        """Toggle collapsed/expanded state while keeping Quick Chat visible on screen."""
        self.set_collapsed(not self._collapsed)

    def set_pasted_image(self, png_bytes: bytes) -> None:
        """Attach PNG bytes from clipboard and display a compact preview pill."""
        if not png_bytes:
            return
        qimg = QImage.fromData(png_bytes, "PNG")
        if qimg.isNull():
            return
        self._pasted_png_bytes = png_bytes
        pix = QPixmap.fromImage(qimg).scaled(
            28,
            28,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.attachment_thumb.setPixmap(pix)
        self.attachment_lbl.setText(f"Gambar clipboard ({qimg.width()}x{qimg.height()})")
        self.attachment_bar.setVisible(True)

    def clear_pasted_image(self) -> None:
        """Remove any pending clipboard image attachment."""
        self._pasted_png_bytes = b""
        self.attachment_thumb.clear()
        self.attachment_bar.setVisible(False)

    def paste_image_from_clipboard(self) -> bool:
        """Read an image directly from the Windows clipboard if available."""
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return False
        qimage = clipboard.image()
        if qimage.isNull():
            self.status_lbl.setText("Clipboard tidak berisi gambar")
            QTimer.singleShot(1800, lambda: not self._busy and self.status_lbl.setText(""))
            return False
        if qimage.width() > 1280:
            qimage = qimage.scaledToWidth(1280, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not qimage.save(buf, "PNG"):
            return False
        self.set_pasted_image(bytes(buf.data()))
        self.input_box.setFocus()
        return True

    def show_and_focus(self) -> None:
        """Bring Quick Chat to front and focus the message composer."""
        self.show()
        self.raise_()
        self.activateWindow()
        if not self._collapsed:
            self.input_box.setFocus()
            self._scroll_to_bottom()

    def update_model_label(self, model_name: str) -> None:
        self.model_lbl.setText(model_name)

    def _append_bubble(self, role: str, text: str, had_screenshot: bool = False) -> _ChatBubble:
        self.empty_hint.setVisible(False)
        bubble = _ChatBubble(
            role=role,
            text=text,
            had_screenshot=had_screenshot,
            companion_theme=self._companion_theme,
            parent=self._messages_host,
        )
        stretch_index = max(0, self._messages_layout.count() - 1)
        self._messages_layout.insertWidget(stretch_index, bubble)
        self._scroll_to_bottom()
        return bubble

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(
            0,
            lambda: self.scroll_area.verticalScrollBar().setValue(
                self.scroll_area.verticalScrollBar().maximum()
            ),
        )

    def _submit_current_input(self) -> None:
        if self._busy:
            return
        text = self.input_box.toPlainText().strip()
        pasted_png = self._pasted_png_bytes
        if not text and not pasted_png:
            return
        if not text and pasted_png:
            text = "Jelaskan gambar ini."
        include_screen = self.screen_toggle.isChecked()
        self.input_box.clear()
        self.clear_pasted_image()
        self._append_bubble("user", text, had_screenshot=bool(include_screen or pasted_png))
        self._active_assistant_bubble = self._append_bubble("assistant", "", had_screenshot=False)
        self._set_busy(True, "Mengetik...")
        self._on_send(text, include_screen, pasted_png)

    def _set_busy(self, busy: bool, status: str = "") -> None:
        self._busy = busy
        self.send_btn.setEnabled(not busy)
        self.reset_btn.setEnabled(not busy)
        self.paste_img_btn.setEnabled(not busy)
        self.status_lbl.setText(status)
        self.busy_changed.emit(busy)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def _on_chunk_received(self, delta: str) -> None:
        if self._active_assistant_bubble is not None:
            self._active_assistant_bubble.append_text(delta)
            self._scroll_to_bottom()

    def _on_reply_finished(self, final_text: str) -> None:
        if self._active_assistant_bubble is not None:
            self._active_assistant_bubble.set_text(final_text or "Tidak ada respons.")
            self._scroll_to_bottom()
        self._active_assistant_bubble = None
        self._set_busy(False, "")
        self.input_box.setFocus()

    def _on_reply_failed(self, error_text: str) -> None:
        if self._active_assistant_bubble is not None:
            self._active_assistant_bubble.set_text(f"Gagal membalas: {error_text}")
            self._scroll_to_bottom()
        self._active_assistant_bubble = None
        self._set_busy(False, "")
        self.input_box.setFocus()

    def _handle_reset(self) -> None:
        if self._busy:
            return
        for i in range(self._messages_layout.count() - 1, -1, -1):
            item = self._messages_layout.itemAt(i)
            widget = item.widget() if item is not None else None
            if isinstance(widget, _ChatBubble):
                self._messages_layout.takeAt(i)
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.empty_hint.setVisible(True)
        self._on_reset()
        self.input_box.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 74:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)
