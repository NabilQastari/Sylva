"""Borderless Settings window with toggles, model picker, and shortcut editor."""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sylva import config as config_mod
from sylva.brain.agy_adapter import (
    QuotaSnapshot,
    fetch_agy_usage_quota,
    model_matches_quota_group,
)
from sylva.config import AppConfig, OperatingMode, VisualMode
from sylva.system.hotkeys import parse_hotkey
from sylva.ui.app_icon import load_app_icon
from sylva.ui.companion_renderer import (
    COMPANION_PALETTES,
    get_active_companion_palette,
    get_companion_palette,
    set_active_companion_palette,
)
from sylva.ui.companion_bubbles import (
    BUBBLE_BG_BOTTOM,
    BUBBLE_BG_TOP,
    BUBBLE_CTA_BG,
    BUBBLE_KEYCAP,
    BUBBLE_RAISED,
    BUBBLE_RAISED_HOVER,
    BUBBLE_RAISED_PRESSED,
    BUBBLE_TEXT_MUTED,
    BUBBLE_TEXT_PRIMARY,
    BUBBLE_TEXT_SECONDARY,
    BUBBLE_WELL_BG,
    style_lavender_button,
)
from sylva.ui.theme import (
    BG_KEYCAP,
    BG_PANEL,
    BG_RAISED,
    BG_RAISED_HOVER,
    BG_RAISED_PRESSED,
    BG_WELL,
    SHADOW_MARGIN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    BorderlessAccordion,
    BorderlessCard,
    BorderlessIntInput,
    BorderlessToggle,
    InnerShadowWell,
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
]

VISUAL_MODE_CHOICES: list[tuple[str, str]] = [
    ("Quiet Tray (Default)", VisualMode.QUIET_TRAY.value),
    ("Desktop Companion", VisualMode.DESKTOP_COMPANION.value),
]

COMPANION_ANCHOR_CHOICES: list[tuple[str, str]] = [
    ("Kanan Bawah (Default)", "bottom_right"),
    ("Kiri Bawah", "bottom_left"),
]


class _PaletteSwatchButton(QPushButton):
    """Crisp circular color swatch button with active outer ring for palette selection."""

    def __init__(self, palette_key: str, primary_hex: str, visor_hex: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.palette_key = palette_key
        self._primary = QColor(primary_hex)
        self._visor = QColor(visor_hex)
        self._selected = False
        self._dark_ring = False
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(label)
        self.setFlat(True)
        self.setStyleSheet("QPushButton { border: none; background: transparent; padding: 0px; }")

    def set_selected(self, selected: bool, dark_ring: bool = False) -> None:
        self._selected = bool(selected)
        self._dark_ring = bool(dark_ring)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._selected:
            ring_col = self._visor if self._dark_ring else QColor("#EDEDED")
            painter.setPen(QColor(0, 0, 0, 0))
            painter.setBrush(ring_col)
            painter.drawEllipse(QRectF(1.0, 1.0, 24.0, 24.0))
            painter.setBrush(QColor(255, 255, 255, 235) if self._dark_ring else QColor("#18181b"))
            painter.drawEllipse(QRectF(3.0, 3.0, 20.0, 20.0))
            painter.setBrush(self._primary)
            painter.drawEllipse(QRectF(4.5, 4.5, 17.0, 17.0))
        else:
            painter.setPen(QColor(0, 0, 0, 38) if self._dark_ring else QColor(255, 255, 255, 42))
            painter.setBrush(self._primary)
            painter.drawEllipse(QRectF(4.0, 4.0, 18.0, 18.0))


def available_mode_choices() -> list[tuple[str, str]]:
    """Return dropdown choices restricted to currently enabled modes."""
    allowed = {m.value for m in config_mod.AVAILABLE_MODES}
    return [(label, val) for label, val in ALL_MODE_CHOICES if val in allowed]

IMAGE_WIDTH_CHOICES: list[tuple[str, str]] = [
    ("1280 px (Cepat)", "1280"),
    ("1600 px (Seimbang)", "1600"),
    ("1920 px (Tajam)", "1920"),
]


def _quota_fill_hex(remaining_pct: int) -> str:
    if remaining_pct >= 50:
        return "#4cc38a"
    if remaining_pct >= 20:
        return "#e6a23c"
    return "#e5484d"


class _QuotaBar(QWidget):
    """Calm borderless horizontal pill meter showing remaining quota percentage."""

    def __init__(self, remaining_fraction: float, remaining_pct: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fraction = max(0.0, min(1.0, float(remaining_fraction)))
        self._fill = QColor(_quota_fill_hex(remaining_pct))
        self._track = QColor(BG_KEYCAP)
        self.setFixedHeight(7)
        self.setMinimumWidth(80)

    def set_track_color(self, hex_color: str) -> None:
        self._track = QColor(hex_color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        painter.setBrush(self._track)
        painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        if self._fraction > 0.0 and w > 0.0:
            fill_w = max(h, w * self._fraction)
            painter.setBrush(self._fill)
            painter.drawRoundedRect(QRectF(0.0, 0.0, min(w, fill_w), h), r, r)


class SettingsWindow(QWidget):
    """Draggable borderless Settings panel matching the quiet graphite shadow aesthetic."""

    def __init__(
        self,
        config: AppConfig,
        current_mode: OperatingMode,
        autostart_enabled: bool,
        on_save: Callable[[AppConfig, bool], None],
        quota_fetcher: Callable[[], QuotaSnapshot] | None = None,
        auto_load_quota: bool = True,
    ) -> None:
        super().__init__(None)
        self._base_config = config.model_copy(deep=True)
        self._on_save = on_save
        self._quota_fetcher = quota_fetcher
        self._auto_load_quota = auto_load_quota
        self._drag_offset: QPoint | None = None
        self._closing = False
        self._quota_request_seq = 0
        self._quota_pending: dict[str, Any] | None = None
        self._last_quota_snapshot: QuotaSnapshot | None = None
        self._quota_active_pills: list[tuple[str, QLabel]] = []
        self._companion_theme = False
        self._initial_palette_key = config.companion.palette
        self._selected_palette = config.companion.palette
        self._saved_changes = False
        self._palette_buttons: dict[str, _PaletteSwatchButton] = {}
        self._section_labels: list[QLabel] = []
        self._row_title_labels: list[QLabel] = []
        self._row_sub_labels: list[QLabel] = []
        self._input_wells: list[InnerShadowWell] = []
        self._quota_group_labels: list[QLabel] = []
        self._quota_bucket_labels: list[QLabel] = []
        self._quota_pct_labels: list[tuple[int, QLabel]] = []
        self._quota_reset_labels: list[QLabel] = []

        self._quota_timer = QTimer(self)
        self._quota_timer.setInterval(80)
        self._quota_timer.timeout.connect(self._poll_quota_result)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(f"{config.app_display_name}: Settings")
        self.setWindowIcon(load_app_icon(config.root_dir))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)

        card = BorderlessCard(radius=16, parent=self)
        self._card = card
        attach_soft_drop_shadow(card)
        outer.addWidget(card)

        root_layout = QVBoxLayout(card)
        root_layout.setContentsMargins(20, 16, 20, 16)
        root_layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(ModeDot(current_mode))

        self._title_lbl = QLabel(f"{config.app_display_name}: Settings")
        self._title_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; "
            "font-size: 14px; font-weight: 600;"
        )
        header.addWidget(self._title_lbl)
        header.addStretch(1)
        self._esc_cap = make_keycap("Esc")
        header.addWidget(self._esc_cap)
        root_layout.addLayout(header)

        # Scrollable body (borderless)
        self._scroll = QScrollArea(card)
        scroll = self._scroll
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

        # --- Group A: Kuota Token Akun ---
        g_quota = QVBoxLayout()
        g_quota.setSpacing(8)
        quota_hdr = QHBoxLayout()
        quota_hdr.setSpacing(8)
        quota_title_lbl = QLabel("Kuota Token Akun")
        self._section_labels.append(quota_title_lbl)
        quota_title_lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 12px; font-weight: 600;"
        )
        quota_hdr.addWidget(quota_title_lbl)
        quota_hdr.addStretch(1)

        self.quota_status_lbl = QLabel("Memuat...")
        self.quota_status_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        quota_hdr.addWidget(self.quota_status_lbl)

        self.quota_refresh_btn = QPushButton("Muat ulang")
        self.quota_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quota_refresh_btn.setFixedHeight(22)
        self.quota_refresh_btn.setStyleSheet(
            f"QPushButton {{ background-color: {BG_RAISED}; color: {TEXT_SECONDARY}; "
            "border: none; border-radius: 6px; padding: 0 9px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {BG_RAISED_HOVER}; color: {TEXT_PRIMARY}; }}"
            f"QPushButton:pressed {{ background-color: {BG_RAISED_PRESSED}; }}"
            f"QPushButton:disabled {{ color: {TEXT_MUTED}; }}"
        )
        self.quota_refresh_btn.clicked.connect(self.refresh_quota)
        quota_hdr.addWidget(self.quota_refresh_btn)

        self.toggle_show_quota = BorderlessToggle(config.show_account_quota)
        self.toggle_show_quota.setToolTip("Tampilkan atau sembunyikan indikator kuota akun")
        self.toggle_show_quota.toggled.connect(self._on_quota_visibility_toggled)
        quota_hdr.addWidget(self.toggle_show_quota)
        g_quota.addLayout(quota_hdr)

        self.quota_well = InnerShadowWell(radius=10, parent=body)
        quota_well_layout = QVBoxLayout(self.quota_well)
        quota_well_layout.setContentsMargins(14, 12, 14, 12)
        quota_well_layout.setSpacing(10)

        self.quota_message_lbl = QLabel("Memuat sisa kuota akun agy...", self.quota_well)
        self.quota_message_lbl.setWordWrap(True)
        self.quota_message_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
        )
        quota_well_layout.addWidget(self.quota_message_lbl)

        self.quota_groups_host = QWidget(self.quota_well)
        self.quota_groups_host.setStyleSheet("background: transparent; border: none;")
        self._quota_groups_layout = QVBoxLayout(self.quota_groups_host)
        self._quota_groups_layout.setContentsMargins(0, 0, 0, 0)
        self._quota_groups_layout.setSpacing(12)
        self.quota_groups_host.setVisible(False)
        quota_well_layout.addWidget(self.quota_groups_host)

        g_quota.addWidget(self.quota_well)
        body_layout.addLayout(g_quota)

        # --- Group 0: Visual Mode ---
        g0 = self._section("Visual Mode")
        self.combo_visual_mode = make_borderless_combo(VISUAL_MODE_CHOICES, config.visual_mode.value)
        self.combo_visual_mode.currentIndexChanged.connect(self._on_visual_mode_changed)
        self.combo_companion_anchor = make_borderless_combo(
            COMPANION_ANCHOR_CHOICES,
            config.companion.default_anchor,
        )
        self.toggle_companion_idle_play = BorderlessToggle(config.companion.idle_play_enabled)
        self.toggle_companion_sleep = BorderlessToggle(config.companion.sleep_enabled)
        g0.addLayout(self._row(
            "Tampilan antarmuka",
            "Quiet Tray berjalan di System Tray, Desktop Companion menampilkan karakter interaktif",
            self._wrap_well(self.combo_visual_mode, 220),
        ))
        g0.addLayout(self._row(
            "Posisi default companion",
            "Sudut rumah karakter di bawah layar (bisa dipindah lewat shortcut)",
            self._wrap_well(self.combo_companion_anchor, 220),
        ))
        palette_row_widget = QWidget()
        palette_row_widget.setStyleSheet("background: transparent; border: none;")
        pal_lay = QHBoxLayout(palette_row_widget)
        pal_lay.setContentsMargins(0, 0, 0, 0)
        pal_lay.setSpacing(6)
        for pkey, pal in COMPANION_PALETTES.items():
            swatch = _PaletteSwatchButton(pkey, pal.primary, pal.visor, pal.label, palette_row_widget)
            swatch.clicked.connect(lambda _checked=False, k=pkey: self._select_palette(k))
            self._palette_buttons[pkey] = swatch
            pal_lay.addWidget(swatch)
        self._palette_name_lbl = QLabel(get_companion_palette(self._selected_palette).label, palette_row_widget)
        self._palette_name_lbl.setStyleSheet(
            f"color: {TEXT_MUTED}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; min-width: 78px;"
        )
        pal_lay.addWidget(self._palette_name_lbl)
        g0.addLayout(self._row(
            "Tema warna companion",
            "Ubah warna karakter & seluruh UI Companion tanpa menutupi warna emosi",
            palette_row_widget,
        ))
        g0.addLayout(self._row(
            "Inisiatif bermain saat idle",
            "Karakter melakukan aksi acak ringan jika tidak ada aktivitas beberapa menit",
            self.toggle_companion_idle_play,
        ))
        g0.addLayout(self._row(
            "Tidur otomatis saat lama idle",
            "Karakter tertidur setelah 10 menit tanpa aktivitas hingga dibangunkan",
            self.toggle_companion_sleep,
        ))
        body_layout.addLayout(g0)

        # --- Group 1: Notifikasi & Jawaban ---
        g1 = self._section("Notifikasi & Jawaban")
        self.toggle_concise_answer = BorderlessToggle(config.concise_direct_answer)
        self.toggle_auto_copy = BorderlessToggle(config.notifications.auto_copy_full_answer)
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
        self.combo_model.currentIndexChanged.connect(lambda *_: self._refresh_active_quota_pills())
        self.combo_mode = make_borderless_combo(available_mode_choices(), config.default_mode.value)
        self.combo_width = make_borderless_combo(IMAGE_WIDTH_CHOICES, str(config.capture.max_image_width))
        self.toggle_skip_uia = BorderlessToggle(config.capture.skip_uia_in_read_only)
        self.toggle_reuse_session = BorderlessToggle(config.agy_reuse_session)

        g2.addLayout(self._row("Model default", "Model aktif yang dipakai oleh agy", self._wrap_well(self.combo_model, 220)))
        g2.addLayout(self._row("Mode saat mulai", "Mode awal saat aplikasi dijalankan", self._wrap_well(self.combo_mode, 220)))
        g2.addLayout(self._row("Lebar maksimal screenshot", "Resolusi kecil mempercepat analisis", self._wrap_well(self.combo_width, 220)))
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
            self._wrap_well(self.spin_max_actions, 72),
        ))
        g3.addLayout(self._row(
            "Batas file capture tersimpan",
            "File screenshot lama di data/captures otomatis dihapus",
            self._wrap_well(self.spin_max_captures, 72),
        ))
        body_layout.addLayout(g3)

        # --- Group 4: Skills Mode ---
        g_skills = self._section("Skills Mode")

        # Sub-section accordion: Study / Quiz Helper (passive skill)
        self.study_accordion = BorderlessAccordion(
            title="Study / Quiz Helper",
            status_text="Aktif" if config.study_helper.enabled else "Nonaktif",
            expanded=False,
            parent=body,
        )
        study_sub = self.study_accordion.content_layout
        self.toggle_study_helper = BorderlessToggle(config.study_helper.enabled)
        self.toggle_study_helper.toggled.connect(
            lambda checked: self.study_accordion.setStatusText("Aktif" if checked else "Nonaktif")
        )
        study_sub.addLayout(self._row(
            "Aktifkan Study / Quiz Helper",
            "Pasif mendeteksi soal/kuis saat analisis layar & Quick Chat (jawaban inti + pembahasan)",
            self.toggle_study_helper,
        ))
        g_skills.addWidget(self.study_accordion)

        # Sub-section accordion: Whiplash Mode (Desktop Companion interactive skill, publishable)
        self.whiplash_accordion = BorderlessAccordion(
            title="Whiplash Mode",
            status_text="Aktif" if config.whiplash_skill.enabled else "Nonaktif",
            expanded=False,
            parent=body,
        )
        whip_sub = self.whiplash_accordion.content_layout
        self.toggle_whiplash_enabled = BorderlessToggle(config.whiplash_skill.enabled)
        self.hk_toggle_whiplash = make_borderless_line_edit(config.hotkeys.toggle_whiplash, mono=True)
        self.hk_toggle_whiplash_auto = make_borderless_line_edit(config.hotkeys.toggle_whiplash_auto, mono=True)
        self.toggle_whiplash_sfx = BorderlessToggle(config.whiplash_skill.sfx_enabled)
        self.spin_whiplash_length = make_borderless_spin(config.whiplash_skill.whip_length_px, 160, 380)
        self.spin_whiplash_gravity = make_borderless_spin(round(config.whiplash_skill.gravity_scale * 100), 40, 250)
        self.spin_whiplash_interval = make_borderless_spin(round(config.whiplash_skill.auto_interval_sec), 1, 15)

        self.toggle_whiplash_enabled.toggled.connect(
            lambda checked: self.whiplash_accordion.setStatusText("Aktif" if checked else "Nonaktif")
        )

        whip_sub.addLayout(self._row(
            "Aktifkan Whiplash Mode",
            "Ubah Desktop Companion menjadi cambuk fisik interaktif lewat shortcut/tray",
            self.toggle_whiplash_enabled,
        ))
        whip_sub.addLayout(self._row(
            "Shortcut Whiplash Mode",
            "Tekan untuk mengaktifkan atau keluar dari Whiplash Mode",
            self._wrap_well(self.hk_toggle_whiplash, 180),
        ))
        whip_sub.addLayout(self._row(
            "Shortcut Auto-Whip (Lompat Acak)",
            "Karakter memegang whip, lompat & mencambuk area acak tiap beberapa detik hingga ada input",
            self._wrap_well(self.hk_toggle_whiplash_auto, 180),
        ))
        whip_sub.addLayout(self._row(
            "Interval Auto-Whip (detik)",
            "Jeda antar lompatan cambuk otomatis (1 - 15 detik)",
            self._wrap_well(self.spin_whiplash_interval, 84),
        ))
        whip_sub.addLayout(self._row(
            "Efek Suara Cambuk (SFX)",
            "Putar suara pecutan saat ayunan kuat mengenai ujung paling kiri",
            self.toggle_whiplash_sfx,
        ))
        whip_sub.addLayout(self._row(
            "Panjang Tali Cambuk (px)",
            "Rentang panjang tali cambuk di layar (160 - 380 px)",
            self._wrap_well(self.spin_whiplash_length, 84),
        ))
        whip_sub.addLayout(self._row(
            "Gravitasi Fisika (%)",
            "Kekuatan tarikan gravitasi cambuk (40 - 250%)",
            self._wrap_well(self.spin_whiplash_gravity, 84),
        ))
        g_skills.addWidget(self.whiplash_accordion)
        body_layout.addLayout(g_skills)

        # --- Group 5: Sistem & Shortcut ---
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
        self.hk_move_anchor_left = make_borderless_line_edit(config.hotkeys.move_anchor_left, mono=True)
        self.hk_move_anchor_right = make_borderless_line_edit(config.hotkeys.move_anchor_right, mono=True)

        g4.addLayout(self._row("Shortcut analisis layar", "", self._wrap_well(self.hk_analyze, 180)))
        g4.addLayout(self._row("Shortcut ganti mode", "", self._wrap_well(self.hk_cycle_mode, 180)))
        g4.addLayout(self._row("Shortcut quick prompt", "", self._wrap_well(self.hk_quick_prompt, 180)))
        g4.addLayout(self._row("Shortcut quick chat (diskusi)", "", self._wrap_well(self.hk_quick_chat, 180)))
        g4.addLayout(self._row("Shortcut emergency stop", "", self._wrap_well(self.hk_emergency_stop, 180)))
        g4.addLayout(self._row("Shortcut buka settings", "", self._wrap_well(self.hk_open_settings, 180)))
        g4.addLayout(self._row("Pindah posisi ke kiri bawah", "", self._wrap_well(self.hk_move_anchor_left, 180)))
        g4.addLayout(self._row("Pindah posisi ke kanan bawah", "", self._wrap_well(self.hk_move_anchor_right, 180)))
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

        self._cancel_btn = style_button(QPushButton("Batal", card), primary=False)
        self._cancel_btn.setStyleSheet(self._cancel_btn.styleSheet().replace(TEXT_PRIMARY, TEXT_SECONDARY))
        self._cancel_btn.clicked.connect(self.close)
        footer.addWidget(self._cancel_btn)

        self.save_btn = style_button(QPushButton("Simpan", card), primary=True)
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.save_btn)

        root_layout.addLayout(footer)

        card_w, card_h = 540, 620
        self.resize(card_w + SHADOW_MARGIN * 2, card_h + SHADOW_MARGIN * 2)

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            x = geom.x() + max(16, (geom.width() - self.width()) // 2)
            y = geom.y() + max(16, (geom.height() - self.height()) // 2)
            self.move(x, y)

        self.apply_visual_mode_theme(config.visual_mode == VisualMode.DESKTOP_COMPANION)

        if config.show_account_quota:
            if auto_load_quota:
                self.refresh_quota()
        else:
            self._on_quota_visibility_toggled(False)

    def _wrap_well(self, widget: QWidget, width: int | None = None) -> InnerShadowWell:
        well = wrap_in_inner_well(widget, width)
        self._input_wells.append(well)
        return well

    def _select_palette(self, palette_key: str) -> None:
        self._selected_palette = get_companion_palette(palette_key).key
        set_active_companion_palette(self._selected_palette)
        self.apply_visual_mode_theme(
            str(self.combo_visual_mode.currentData() or "") == VisualMode.DESKTOP_COMPANION.value
        )

    def _refresh_palette_swatches(self) -> None:
        c = self._companion_theme
        pal = get_companion_palette(self._selected_palette)
        for key, btn in self._palette_buttons.items():
            btn.set_selected(key == self._selected_palette, dark_ring=c)
        if hasattr(self, "_palette_name_lbl"):
            fg_muted = pal.text_muted if c else TEXT_MUTED
            self._palette_name_lbl.setText(pal.label)
            self._palette_name_lbl.setStyleSheet(
                f"color: {fg_muted}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; min-width: 78px;"
            )

    def _on_visual_mode_changed(self) -> None:
        self.apply_visual_mode_theme(
            str(self.combo_visual_mode.currentData() or "") == VisualMode.DESKTOP_COMPANION.value
        )

    def apply_visual_mode_theme(self, companion_theme: bool) -> None:
        """Apply Quiet Tray Graphite or active Desktop Companion palette to Settings."""
        self._companion_theme = bool(companion_theme)
        c = self._companion_theme
        pal = get_companion_palette(self._selected_palette)
        if c:
            set_active_companion_palette(pal.key)

        if c:
            self._card.set_surface_colors(pal.bubble_bg_top, pal.bubble_bg_bottom)
            fg_primary, fg_secondary, fg_muted = pal.text_primary, pal.text_secondary, pal.text_muted
            handle_bg = pal.bubble_raised_hover
            keycap_bg = pal.bubble_keycap
            quota_well_bg, q_top, q_left = pal.bubble_well, 28, 14
            input_well_bg, i_top, i_left = "#FFFFFF", 16, 8
            btn_bg, btn_hover, btn_pressed = pal.bubble_raised, pal.bubble_raised_hover, pal.bubble_raised_pressed
            sel_bg = pal.primary
            combo_view_bg, combo_sel_bg = "#FFFFFF", pal.bubble_raised
            track_hex = pal.bubble_raised_hover
            pill_bg, pill_fg = pal.pill_bg, pal.cta_bg
        else:
            self._card.set_surface_colors("#1c1c20", BG_PANEL)
            fg_primary, fg_secondary, fg_muted = TEXT_PRIMARY, TEXT_SECONDARY, TEXT_MUTED
            handle_bg = BG_RAISED_HOVER
            keycap_bg = BG_KEYCAP
            quota_well_bg, q_top, q_left = BG_WELL, 68, 34
            input_well_bg, i_top, i_left = BG_WELL, 68, 34
            btn_bg, btn_hover, btn_pressed = BG_RAISED, BG_RAISED_HOVER, BG_RAISED_PRESSED
            sel_bg = "#365785"
            combo_view_bg, combo_sel_bg = BG_RAISED, BG_RAISED_HOVER
            track_hex = BG_KEYCAP
            pill_bg, pill_fg = "#1e2a36", "#5ca8e6"

        self._title_lbl.setStyleSheet(
            f"color: {fg_primary}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif; "
            "font-size: 14px; font-weight: 600;"
        )
        self._esc_cap.setStyleSheet(
            f"background-color: {keycap_bg}; color: {fg_secondary}; "
            "border: none; border-radius: 5px; padding: 2px 7px; "
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;"
        )
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QScrollArea > QWidget > QWidget { background: transparent; border: none; } "
            "QScrollBar:vertical { background: transparent; width: 6px; border: none; } "
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; border: none; } "
            f"QScrollBar::handle:vertical {{ background: {handle_bg}; border-radius: 3px; min-height: 24px; }} "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        )

        self.quota_well.set_well_colors(quota_well_bg, top_alpha=q_top, left_alpha=q_left)
        self.quota_status_lbl.setStyleSheet(
            f"color: {fg_muted}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
        )
        self.quota_message_lbl.setStyleSheet(
            f"color: {fg_muted}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px;"
        )
        self.quota_refresh_btn.setStyleSheet(
            f"QPushButton {{ background-color: {btn_bg}; color: {fg_secondary}; "
            "border: none; border-radius: 6px; padding: 0 9px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {btn_hover}; color: {fg_primary}; }}"
            f"QPushButton:pressed {{ background-color: {btn_pressed}; }}"
            f"QPushButton:disabled {{ color: {fg_muted}; }}"
        )

        for lbl in self._section_labels:
            lbl.setStyleSheet(
                f"color: {fg_secondary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
                "font-size: 12px; font-weight: 600;"
            )
        for lbl in self._row_title_labels:
            lbl.setStyleSheet(
                f"color: {fg_primary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
            )
        for lbl in self._row_sub_labels:
            lbl.setStyleSheet(
                f"color: {fg_muted}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
        for well in self._input_wells:
            well.set_well_colors(input_well_bg, top_alpha=i_top, left_alpha=i_left)

        for combo in self.findChildren(QComboBox):
            combo.setStyleSheet(
                f"QComboBox {{ background: transparent; color: {fg_primary}; border: none; padding: 1px 4px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 12px; }}"
                "QComboBox::drop-down { border: none; width: 18px; }"
                f"QComboBox QAbstractItemView {{ background-color: {combo_view_bg}; color: {fg_primary}; "
                f"border: none; selection-background-color: {combo_sel_bg}; padding: 4px; outline: 0; }}"
            )
        for edit in self.findChildren(QLineEdit):
            if isinstance(edit, BorderlessIntInput):
                edit.setStyleSheet(
                    f"QLineEdit {{ background: transparent; color: {fg_primary}; border: none; padding: 0; "
                    f"selection-background-color: {sel_bg}; "
                    "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 12px; }}"
                )
            else:
                edit.setStyleSheet(
                    f"QLineEdit {{ background: transparent; color: {fg_primary}; border: none; "
                    f"selection-background-color: {sel_bg}; "
                    "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 12px; }}"
                )
        for toggle in self.findChildren(BorderlessToggle):
            toggle.set_companion_theme(c)
        for acc in self.findChildren(BorderlessAccordion):
            acc.set_companion_theme(c)

        for bar in self.quota_groups_host.findChildren(_QuotaBar):
            bar.set_track_color(track_hex)
        for lbl in self._quota_group_labels:
            lbl.setStyleSheet(
                f"color: {fg_primary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
                "font-size: 12px; font-weight: 600;"
            )
        for _gname, pill in self._quota_active_pills:
            pill.setStyleSheet(
                f"background-color: {pill_bg}; color: {pill_fg}; "
                "border: none; border-radius: 5px; padding: 1px 7px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
                "font-size: 10px; font-weight: 600;"
            )
        for lbl in self._quota_bucket_labels:
            lbl.setStyleSheet(
                f"color: {fg_secondary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
        for pct, lbl in self._quota_pct_labels:
            pct_color = "#e5484d" if pct < 20 else fg_primary
            lbl.setStyleSheet(
                f"color: {pct_color}; border: none; background: transparent; "
                "font-family: 'Cascadia Mono', 'Consolas', monospace; "
                "font-size: 11px; font-weight: 600;"
            )
        for lbl in self._quota_reset_labels:
            lbl.setStyleSheet(
                f"color: {fg_muted}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 10px;"
            )

        self._refresh_palette_swatches()
        if c:
            style_lavender_button(self._cancel_btn, primary=False, height=32, radius=8)
            self._cancel_btn.setStyleSheet(
                self._cancel_btn.styleSheet().replace(pal.text_primary, pal.text_secondary)
            )
            style_lavender_button(self.save_btn, primary=True, height=32, radius=8)
        else:
            style_button(self._cancel_btn, primary=False)
            self._cancel_btn.setStyleSheet(self._cancel_btn.styleSheet().replace(TEXT_PRIMARY, TEXT_SECONDARY))
            style_button(self.save_btn, primary=True)

    def _section(self, title: str) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(10)
        lbl = QLabel(title)
        fg = BUBBLE_TEXT_SECONDARY if self._companion_theme else TEXT_SECONDARY
        lbl.setStyleSheet(
            f"color: {fg}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
            "font-size: 12px; font-weight: 600;"
        )
        self._section_labels.append(lbl)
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

    def _row(self, title: str, subtitle: str, control: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)

        fg_title = BUBBLE_TEXT_PRIMARY if self._companion_theme else TEXT_PRIMARY
        fg_sub = BUBBLE_TEXT_MUTED if self._companion_theme else TEXT_MUTED

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            f"color: {fg_title}; border: none; background: transparent; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 13px;"
        )
        self._row_title_labels.append(title_lbl)
        text_col.addWidget(title_lbl)

        if subtitle:
            sub_lbl = QLabel(subtitle)
            sub_lbl.setWordWrap(True)
            sub_lbl.setStyleSheet(
                f"color: {fg_sub}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
            )
            self._row_sub_labels.append(sub_lbl)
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
            "Whiplash Mode": self.hk_toggle_whiplash.text().strip(),
            "Whiplash Auto-Jump": self.hk_toggle_whiplash_auto.text().strip(),
            "Posisi Kiri Bawah": self.hk_move_anchor_left.text().strip(),
            "Posisi Kanan Bawah": self.hk_move_anchor_right.text().strip(),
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
        updated.companion.default_anchor = str(self.combo_companion_anchor.currentData() or "bottom_right")
        updated.companion.palette = self._selected_palette
        updated.companion.idle_play_enabled = self.toggle_companion_idle_play.isChecked()
        updated.companion.sleep_enabled = self.toggle_companion_sleep.isChecked()
        updated.notifications.auto_copy_full_answer = self.toggle_auto_copy.isChecked()
        updated.concise_direct_answer = self.toggle_concise_answer.isChecked()
        updated.show_account_quota = self.toggle_show_quota.isChecked()
        updated.study_helper.enabled = self.toggle_study_helper.isChecked()
        updated.whiplash_skill.enabled = self.toggle_whiplash_enabled.isChecked()
        updated.whiplash_skill.sfx_enabled = self.toggle_whiplash_sfx.isChecked()
        updated.whiplash_skill.whip_length_px = int(self.spin_whiplash_length.value())
        updated.whiplash_skill.gravity_scale = round(float(self.spin_whiplash_gravity.value()) / 100.0, 2)
        updated.whiplash_skill.auto_interval_sec = float(self.spin_whiplash_interval.value())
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
        updated.hotkeys.toggle_whiplash = bindings["Whiplash Mode"]
        updated.hotkeys.toggle_whiplash_auto = bindings["Whiplash Auto-Jump"]
        updated.hotkeys.move_anchor_left = bindings["Posisi Kiri Bawah"]
        updated.hotkeys.move_anchor_right = bindings["Posisi Kanan Bawah"]

        autostart_val = self.toggle_autostart.isChecked()
        self._saved_changes = True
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

    def _on_quota_visibility_toggled(self, visible: bool) -> None:
        """Show or hide the Account Quota card and skip background polling when disabled."""
        if not visible:
            self._quota_request_seq += 1
            self._quota_pending = None
            self._quota_timer.stop()
            self.quota_well.setVisible(False)
            self.quota_refresh_btn.setVisible(False)
            self.quota_status_lbl.setText("Nonaktif")
            return

        self.quota_well.setVisible(True)
        self.quota_refresh_btn.setVisible(True)
        snap = self._last_quota_snapshot
        if snap is not None and snap.ok and snap.groups:
            self.quota_status_lbl.setText(
                f"Diperbarui {snap.fetched_at}" if snap.fetched_at else "Aktif"
            )
            return
        if self._auto_load_quota or self._quota_fetcher is not None:
            self.refresh_quota()
        else:
            self.quota_status_lbl.setText("Siap")
            self.quota_message_lbl.setText("Klik Muat ulang untuk memeriksa sisa kuota akun agy.")
            self.quota_message_lbl.setVisible(True)

    def refresh_quota(self) -> None:
        """Query account token quota asynchronously without blocking the Qt UI thread."""
        if self._closing or not self.toggle_show_quota.isChecked():
            return

        if self._quota_fetcher is None and self._base_config.ai_provider != "agy_cli":
            self.quota_status_lbl.setText("Non-agy")
            self.quota_groups_host.setVisible(False)
            self.quota_message_lbl.setText("Indikator kuota tersedia saat provider agy CLI aktif.")
            self.quota_message_lbl.setVisible(True)
            self.quota_refresh_btn.setEnabled(False)
            return

        self._quota_request_seq += 1
        seq = self._quota_request_seq
        fetcher = self._quota_fetcher or (lambda: fetch_agy_usage_quota(self._base_config.agy_path))
        slot: dict[str, Any] = {"seq": seq, "done": False, "snapshot": None}
        self._quota_pending = slot

        self.quota_status_lbl.setText("Memuat...")
        self.quota_refresh_btn.setEnabled(False)
        if self._last_quota_snapshot is None:
            self.quota_groups_host.setVisible(False)
            self.quota_message_lbl.setText("Memuat sisa kuota akun agy...")
            self.quota_message_lbl.setVisible(True)

        def _worker() -> None:
            try:
                snap = fetcher()
            except Exception as exc:
                snap = QuotaSnapshot(ok=False, error=f"Gagal memuat kuota ({exc}).")
            slot["snapshot"] = snap
            slot["done"] = True

        threading.Thread(target=_worker, daemon=True, name="SylvaQuotaFetch").start()
        self._quota_timer.start()

    def _poll_quota_result(self) -> None:
        slot = self._quota_pending
        if self._closing or slot is None:
            self._quota_timer.stop()
            return
        if not slot.get("done"):
            return

        self._quota_timer.stop()
        if slot.get("seq") != self._quota_request_seq:
            return

        self._quota_pending = None
        self.quota_refresh_btn.setEnabled(True)
        snap = slot.get("snapshot")
        if isinstance(snap, QuotaSnapshot):
            self.apply_quota_snapshot(snap)

    def apply_quota_snapshot(self, snapshot: QuotaSnapshot) -> None:
        """Render parsed quota pools inside the Account Quota card."""
        if self._closing:
            return

        if not snapshot.ok or not snapshot.groups:
            self._last_quota_snapshot = None
            self.quota_status_lbl.setText("Tidak tersedia")
            self.quota_groups_host.setVisible(False)
            self.quota_message_lbl.setText(snapshot.error or "Data kuota akun belum tersedia.")
            self.quota_message_lbl.setVisible(True)
            return

        self._last_quota_snapshot = snapshot
        self.quota_status_lbl.setText(
            f"Diperbarui {snapshot.fetched_at}" if snapshot.fetched_at else "Aktif"
        )
        self.quota_message_lbl.setVisible(False)
        self._clear_quota_groups()

        fg_primary = BUBBLE_TEXT_PRIMARY if self._companion_theme else TEXT_PRIMARY
        fg_secondary = BUBBLE_TEXT_SECONDARY if self._companion_theme else TEXT_SECONDARY
        fg_muted = BUBBLE_TEXT_MUTED if self._companion_theme else TEXT_MUTED
        pill_bg = "#DCD3EE" if self._companion_theme else "#1e2a36"
        pill_fg = BUBBLE_CTA_BG if self._companion_theme else "#5ca8e6"
        track_hex = BUBBLE_RAISED_HOVER if self._companion_theme else BG_KEYCAP

        for group in snapshot.groups:
            grp_widget = QWidget(self.quota_groups_host)
            grp_widget.setStyleSheet("background: transparent; border: none;")
            grp_layout = QVBoxLayout(grp_widget)
            grp_layout.setContentsMargins(0, 0, 0, 0)
            grp_layout.setSpacing(6)

            hdr_row = QHBoxLayout()
            hdr_row.setSpacing(8)
            grp_lbl = QLabel(group.name, grp_widget)
            grp_lbl.setStyleSheet(
                f"color: {fg_primary}; border: none; background: transparent; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
                "font-size: 12px; font-weight: 600;"
            )
            self._quota_group_labels.append(grp_lbl)
            hdr_row.addWidget(grp_lbl)

            active_pill = QLabel("Model aktif", grp_widget)
            active_pill.setStyleSheet(
                f"background-color: {pill_bg}; color: {pill_fg}; "
                "border: none; border-radius: 5px; padding: 1px 7px; "
                "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; "
                "font-size: 10px; font-weight: 600;"
            )
            hdr_row.addWidget(active_pill)
            hdr_row.addStretch(1)
            self._quota_active_pills.append((group.raw_name or group.name, active_pill))
            grp_layout.addLayout(hdr_row)

            for bucket in group.buckets:
                b_row = QHBoxLayout()
                b_row.setSpacing(8)

                b_lbl = QLabel(bucket.label, grp_widget)
                b_lbl.setFixedWidth(64)
                b_lbl.setStyleSheet(
                    f"color: {fg_secondary}; border: none; background: transparent; "
                    "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 11px;"
                )
                self._quota_bucket_labels.append(b_lbl)
                b_row.addWidget(b_lbl)

                bar = _QuotaBar(bucket.remaining_fraction, bucket.remaining_pct, grp_widget)
                bar.set_track_color(track_hex)
                b_row.addWidget(bar, stretch=1)

                pct_color = "#e5484d" if bucket.remaining_pct < 20 else fg_primary
                pct_lbl = QLabel(f"{bucket.remaining_pct}%", grp_widget)
                pct_lbl.setFixedWidth(36)
                pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                pct_lbl.setStyleSheet(
                    f"color: {pct_color}; border: none; background: transparent; "
                    "font-family: 'Cascadia Mono', 'Consolas', monospace; "
                    "font-size: 11px; font-weight: 600;"
                )
                self._quota_pct_labels.append((bucket.remaining_pct, pct_lbl))
                b_row.addWidget(pct_lbl)

                reset_lbl = QLabel(bucket.reset_summary, grp_widget)
                reset_lbl.setFixedWidth(114)
                reset_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                reset_lbl.setStyleSheet(
                    f"color: {fg_muted}; border: none; background: transparent; "
                    "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif; font-size: 10px;"
                )
                self._quota_reset_labels.append(reset_lbl)
                b_row.addWidget(reset_lbl)

                grp_layout.addLayout(b_row)

            self._quota_groups_layout.addWidget(grp_widget)

        self._refresh_active_quota_pills()
        self.quota_groups_host.setVisible(True)

    def _clear_quota_groups(self) -> None:
        self._quota_active_pills.clear()
        self._quota_group_labels.clear()
        self._quota_bucket_labels.clear()
        self._quota_pct_labels.clear()
        self._quota_reset_labels.clear()
        while self._quota_groups_layout.count():
            item = self._quota_groups_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _refresh_active_quota_pills(self) -> None:
        selected_model = str(self.combo_model.currentData() or self.combo_model.currentText() or "")
        for group_name, pill in self._quota_active_pills:
            pill.setVisible(model_matches_quota_group(selected_model, group_name))

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        self._quota_timer.stop()
        if not self._saved_changes:
            set_active_companion_palette(self._initial_palette_key)
        self._quota_pending = None
        if self in _ACTIVE_SETTINGS:
            _ACTIVE_SETTINGS.remove(self)
        super().closeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()


def show_settings_window(
    config: AppConfig,
    current_mode: OperatingMode,
    autostart_enabled: bool,
    on_save: Callable[[AppConfig, bool], None],
    quota_fetcher: Callable[[], QuotaSnapshot] | None = None,
    auto_load_quota: bool = True,
) -> SettingsWindow:
    """Open or focus the borderless Settings window on the Qt UI thread."""
    if _ACTIVE_SETTINGS:
        existing = _ACTIVE_SETTINGS[-1]
        existing.apply_visual_mode_theme(config.visual_mode == VisualMode.DESKTOP_COMPANION)
        if quota_fetcher is not None:
            existing._quota_fetcher = quota_fetcher
        if auto_load_quota:
            existing.refresh_quota()
        existing.show()
        existing.raise_()
        existing.activateWindow()
        return existing

    win = SettingsWindow(
        config=config,
        current_mode=current_mode,
        autostart_enabled=autostart_enabled,
        on_save=on_save,
        quota_fetcher=quota_fetcher,
        auto_load_quota=auto_load_quota,
    )
    _ACTIVE_SETTINGS.append(win)
    win.destroyed.connect(lambda *_: _ACTIVE_SETTINGS.remove(win) if win in _ACTIVE_SETTINGS else None)
    win.show()
    return win
