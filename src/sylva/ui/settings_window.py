"""Borderless Settings window with toggles, model picker, and shortcut editor."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sylva import config as config_mod
from sylva.config import AppConfig, OperatingMode, VisualMode
from sylva.system.hotkeys import parse_hotkey
from sylva.ui.theme import (
    BG_RAISED_HOVER,
    SHADOW_MARGIN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    BorderlessCard,
    BorderlessToggle,
    ModeDot,
    attach_soft_drop_shadow,
    make_borderless_combo,
    make_borderless_line_edit,
    make_borderless_spin,
    make_keycap,
    style_button,
    wrap_in_inner_well,
)

_ACTIVE_SETTINGS: list["SettingsWindow"] = []

MODEL_CHOICES: list[tuple[str, str]] = [
    ("Gemini 4 Hydrogen (High)", "gemini-4-hydrogen-high"),
    ("Gemini 4 Hydrogen (Medium)", "gemini-4-hydrogen-medium"),
    ("Gemini 4 Hydrogen (Low)", "gemini-4-hydrogen-low"),
    ("Gemini 4 Carbon (Low)", "gemini-4-carbon-low"),
    ("Gemini 4 Carbon (Medium)", "gemini-4-carbon-medium"),
    ("Gemini 4 Carbon (High)", "gemini-4-carbon-high"),
    ("Gemini 4 Neon (Low)", "gemini-4-neon-low"),
    ("Gemini 4 Neon (High)", "gemini-4-neon-high"),
    ("Claude Sonnet 5.5 (Medium)", "claude-sonnet-5-5-medium"),
    ("Claude Opus 5.5 (Medium)", "claude-opus-5-5-medium"),
]

ALL_MODE_CHOICES: list[tuple[str, str]] = [
    ("Read-Only (Analisis & Salin)", OperatingMode.READ_ONLY.value),
    ("Hybrid (Konfirmasi Aksi)", OperatingMode.HYBRID.value),
    ("Full Action (Otomatis + Guardrail)", OperatingMode.FULL_ACTION.value),
]

VISUAL_MODE_CHOICES: list[tuple[str, str]] = [
    ("Quiet Tray (Default)", VisualMode.QUIET_TRAY.value),
    ("Desktop Companion", VisualMode.DESKTOP_COMPANION.value),
]


def available_mode_choices() -> list[tuple[str, str]]:
    """Return dropdown choices restricted to currently enabled modes."""
    allowed = {m.value for m in config_mod.AVAILABLE_MODES}
    return [(label, val) for label, val in ALL_MODE_CHOICES if val in allowed]

IMAGE_WIDTH_CHOICES: list[tuple[str, str]] = [
    ("1280 px (Cepat)", "1280"),
    ("1600 px (Seimbang)", "1600"),
    ("1920 px (Tajam)", "1920"),
]


class SettingsWindow(QWidget):
    """Draggable borderless Settings panel matching the quiet graphite shadow aesthetic."""

    def __init__(
        self,
        config: AppConfig,
        current_mode: OperatingMode,
        autostart_enabled: bool,
        on_save: Callable[[AppConfig, bool], None],
    ) -> None:
        super().__init__(None)
        self._base_config = config.model_copy(deep=True)
        self._on_save = on_save
        self._drag_offset: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)

        card = BorderlessCard(radius=16, parent=self)
        attach_soft_drop_shadow(card)
        outer.addWidget(card)

        root_layout = QVBoxLayout(card)
        root_layout.setContentsMargins(20, 16, 20, 16)
        root_layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(ModeDot(current_mode))

        title_lbl = QLabel(f"{config.app_display_name}: Settings")
        title_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; "
            "font-size: 14px; font-weight: 600;"
        )
        header.addWidget(title_lbl)
        header.addStretch(1)
        header.addWidget(make_keycap("Esc"))
        root_layout.addLayout(header)

        # Scrollable body (borderless)
        scroll = QScrollArea(card)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QScrollArea > QWidget > QWidget { background: transparent; border: none; } "
            "QScrollBar:vertical { background: transparent; width: 6px; border: none; } "
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; border: none; } "
            f"QScrollBar::handle:vertical {{ background: {BG_RAISED_HOVER}; border-radius: 3px; min-height: 24px; }} "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        )

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 4, 8, 4)
        body_layout.setSpacing(16)

        # --- Group 0: Visual Mode ---
        g0 = self._section("Visual Mode")
        self.combo_visual_mode = make_borderless_combo(VISUAL_MODE_CHOICES, config.visual_mode.value)
        g0.addLayout(self._row(
            "Tampilan antarmuka",
            "Quiet Tray berjalan di System Tray, Desktop Companion menampilkan karakter interaktif",
            wrap_in_inner_well(self.combo_visual_mode, 220),
        ))
        body_layout.addLayout(g0)

        # --- Group 1: Notifikasi & Jawaban ---
        g1 = self._section("Notifikasi & Jawaban")
        self.toggle_analyzing_toast = BorderlessToggle(config.notifications.show_analyzing_toast)
        self.toggle_concise_answer = BorderlessToggle(config.concise_direct_answer)
        self.toggle_auto_copy = BorderlessToggle(config.notifications.auto_copy_full_answer)
        g1.addLayout(self._row(
            "Notifikasi menganalisis layar",
            "Tampilkan toast singkat segera setelah shortcut analisis ditekan",
            self.toggle_analyzing_toast,
        ))
        g1.addLayout(self._row(
            "Jawaban to the point",
            "Langsung ke jawaban inti untuk semua jenis pertanyaan, error, atau soal pilgan",
            self.toggle_concise_answer,
        ))
        g1.addLayout(self._row(
            "Salin jawaban lengkap otomatis",
            "Masukkan jawaban penuh ke clipboard setiap analisis selesai",
            self.toggle_auto_copy,
        ))
        body_layout.addLayout(g1)

        # --- Group 2: Model & Kecepatan ---
        g2 = self._section("Model & Kecepatan")
        self.combo_model = make_borderless_combo(MODEL_CHOICES, config.model)
        self.combo_mode = make_borderless_combo(available_mode_choices(), config.default_mode.value)
        self.combo_width = make_borderless_combo(IMAGE_WIDTH_CHOICES, str(config.capture.max_image_width))
        self.toggle_skip_uia = BorderlessToggle(config.capture.skip_uia_in_read_only)
        self.toggle_reuse_session = BorderlessToggle(config.agy_reuse_session)

        g2.addLayout(self._row("Model default", "Model aktif yang dipakai oleh agy", wrap_in_inner_well(self.combo_model, 220)))
        g2.addLayout(self._row("Mode saat mulai", "Mode awal saat aplikasi dijalankan", wrap_in_inner_well(self.combo_mode, 220)))
        g2.addLayout(self._row("Lebar maksimal screenshot", "Resolusi kecil mempercepat analisis", wrap_in_inner_well(self.combo_width, 220)))
        g2.addLayout(self._row(
            "Lewati UIA di mode Read-Only",
            "Lebih cepat saat hanya membaca isi layar tanpa klik otomatis",
            self.toggle_skip_uia,
        ))
        g2.addLayout(self._row(
            "Pertahankan sesi agy berlanjut",
            "Aktifkan jika ingin riwayat gambar terus tersimpan di sesi agy",
            self.toggle_reuse_session,
        ))
        body_layout.addLayout(g2)

        # --- Group 3: Keamanan & Penyimpanan ---
        g3 = self._section("Keamanan & Penyimpanan")
        self.toggle_confirm_high_risk = BorderlessToggle(config.safety.require_confirm_high_risk)
        self.spin_max_actions = make_borderless_spin(config.safety.max_actions_per_trigger, 1, 30)
        self.spin_max_captures = make_borderless_spin(config.capture.max_saved_captures, 1, 50)

        g3.addLayout(self._row(
            "Konfirmasi aksi berisiko tinggi",
            "Wajib konfirmasi ulang sebelum menghapus file, mengirim pesan, atau bayar",
            self.toggle_confirm_high_risk,
        ))
        g3.addLayout(self._row(
            "Batas aksi per trigger",
            "Jumlah langkah maksimal dalam satu kali eksekusi otomatis",
            wrap_in_inner_well(self.spin_max_actions, 72),
        ))
        g3.addLayout(self._row(
            "Batas file capture tersimpan",
            "File screenshot lama di data/captures otomatis dihapus",
            wrap_in_inner_well(self.spin_max_captures, 72),
        ))
        body_layout.addLayout(g3)

        # --- Group 4: Sistem & Shortcut ---
        g4 = self._section("Sistem & Shortcut")
        self.toggle_autostart = BorderlessToggle(autostart_enabled)
        g4.addLayout(self._row(
            "Jalankan saat login Windows",
            "Otomatis aktif di System Tray ketika komputer menyala",
            self.toggle_autostart,
        ))

        self.hk_analyze = make_borderless_line_edit(config.hotkeys.analyze, mono=True)
        self.hk_cycle_mode = make_borderless_line_edit(config.hotkeys.cycle_mode, mono=True)
        self.hk_quick_prompt = make_borderless_line_edit(config.hotkeys.quick_prompt, mono=True)
        self.hk_quick_chat = make_borderless_line_edit(config.hotkeys.quick_chat, mono=True)
        self.hk_emergency_stop = make_borderless_line_edit(config.hotkeys.emergency_stop, mono=True)
        self.hk_open_settings = make_borderless_line_edit(config.hotkeys.open_settings, mono=True)

        g4.addLayout(self._row("Shortcut analisis layar", "", wrap_in_inner_well(self.hk_analyze, 180)))
        g4.addLayout(self._row("Shortcut ganti mode", "", wrap_in_inner_well(self.hk_cycle_mode, 180)))
        g4.addLayout(self._row("Shortcut quick prompt", "", wrap_in_inner_well(self.hk_quick_prompt, 180)))
        g4.addLayout(self._row("Shortcut quick chat (diskusi)", "", wrap_in_inner_well(self.hk_quick_chat, 180)))
        g4.addLayout(self._row("Shortcut emergency stop", "", wrap_in_inner_well(self.hk_emergency_stop, 180)))
        g4.addLayout(self._row("Shortcut buka settings", "", wrap_in_inner_well(self.hk_open_settings, 180)))
        body_layout.addLayout(g4)

        body_layout.addStretch(1)
        scroll.setWidget(body)
        root_layout.addWidget(scroll, stretch=1)

        # Validation error note (hidden unless invalid input)
        self.error_lbl = QLabel("")
        self.error_lbl.setVisible(False)
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setStyleSheet(
            "color: #e5484d; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
        )
        root_layout.addWidget(self.error_lbl)

        # Footer
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)

        cancel_btn = style_button(QPushButton("Batal", card), primary=False)
        cancel_btn.setStyleSheet(cancel_btn.styleSheet().replace(TEXT_PRIMARY, TEXT_SECONDARY))
        cancel_btn.clicked.connect(self.close)
        footer.addWidget(cancel_btn)

        self.save_btn = style_button(QPushButton("Simpan", card), primary=True)
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.save_btn)

        root_layout.addLayout(footer)

        card_w, card_h = 540, 580
        self.resize(card_w + SHADOW_MARGIN * 2, card_h + SHADOW_MARGIN * 2)

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            x = geom.x() + max(16, (geom.width() - self.width()) // 2)
            y = geom.y() + max(16, (geom.height() - self.height()) // 2)
            self.move(x, y)

    @staticmethod
    def _section(title: str) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(10)
        lbl = QLabel(title)
        lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 12px; font-weight: 600;"
        )
        layout.addWidget(lbl)
        return layout

    @staticmethod
    def _subsection(title: str) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setContentsMargins(12, 2, 0, 4)
        layout.setSpacing(10)
        lbl = QLabel(title)
        lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 12px; font-weight: 600;"
        )
        layout.addWidget(lbl)
        return layout

    @staticmethod
    def _row(title: str, subtitle: str, control: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
        )
        text_col.addWidget(title_lbl)

        if subtitle:
            sub_lbl = QLabel(subtitle)
            sub_lbl.setWordWrap(True)
            sub_lbl.setStyleSheet(
                f"color: {TEXT_MUTED}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            text_col.addWidget(sub_lbl)

        row.addLayout(text_col, stretch=1)
        row.addWidget(control, alignment=Qt.AlignmentFlag.AlignVCenter)
        return row

    def _save(self) -> None:
        bindings = {
            "Analisis layar": self.hk_analyze.text().strip(),
            "Ganti mode": self.hk_cycle_mode.text().strip(),
            "Quick prompt": self.hk_quick_prompt.text().strip(),
            "Quick chat": self.hk_quick_chat.text().strip(),
            "Emergency stop": self.hk_emergency_stop.text().strip(),
            "Buka settings": self.hk_open_settings.text().strip(),
        }
        for label, value in bindings.items():
            try:
                parse_hotkey(value)
            except ValueError:
                self.error_lbl.setText(f"Format shortcut tidak valid untuk {label}: {value or '(kosong)'}")
                self.error_lbl.setVisible(True)
                return

        if len(set(v.upper() for v in bindings.values())) != len(bindings):
            self.error_lbl.setText("Shortcut tidak boleh duplikat.")
            self.error_lbl.setVisible(True)
            return

        updated = self._base_config.model_copy(deep=True)
        updated.visual_mode = VisualMode(str(self.combo_visual_mode.currentData()))
        updated.notifications.show_analyzing_toast = self.toggle_analyzing_toast.isChecked()
        updated.notifications.auto_copy_full_answer = self.toggle_auto_copy.isChecked()
        updated.concise_direct_answer = self.toggle_concise_answer.isChecked()
        updated.model = str(self.combo_model.currentData() or self.combo_model.currentText())
        updated.default_mode = OperatingMode(str(self.combo_mode.currentData()))
        updated.capture.max_image_width = int(self.combo_width.currentData())
        updated.capture.skip_uia_in_read_only = self.toggle_skip_uia.isChecked()
        updated.capture.max_saved_captures = int(self.spin_max_captures.value())
        updated.agy_reuse_session = self.toggle_reuse_session.isChecked()
        updated.safety.require_confirm_high_risk = self.toggle_confirm_high_risk.isChecked()
        updated.safety.max_actions_per_trigger = int(self.spin_max_actions.value())

        updated.hotkeys.analyze = bindings["Analisis layar"]
        updated.hotkeys.cycle_mode = bindings["Ganti mode"]
        updated.hotkeys.quick_prompt = bindings["Quick prompt"]
        updated.hotkeys.quick_chat = bindings["Quick chat"]
        updated.hotkeys.emergency_stop = bindings["Emergency stop"]
        updated.hotkeys.open_settings = bindings["Buka settings"]

        autostart_val = self.toggle_autostart.isChecked()
        self.close()
        self._on_save(updated, autostart_val)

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


def show_settings_window(
    config: AppConfig,
    current_mode: OperatingMode,
    autostart_enabled: bool,
    on_save: Callable[[AppConfig, bool], None],
) -> SettingsWindow:
    """Open or focus the borderless Settings window on the Qt UI thread."""
    if _ACTIVE_SETTINGS:
        existing = _ACTIVE_SETTINGS[-1]
        existing.show()
        existing.raise_()
        existing.activateWindow()
        return existing

    win = SettingsWindow(
        config=config,
        current_mode=current_mode,
        autostart_enabled=autostart_enabled,
        on_save=on_save,
    )
    _ACTIVE_SETTINGS.append(win)
    win.destroyed.connect(lambda *_: _ACTIVE_SETTINGS.remove(win) if win in _ACTIVE_SETTINGS else None)
    win.show()
    return win
