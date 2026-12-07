"""Application window and taskbar icon helpers for SYLVA."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPixmap

from sylva.config import DEFAULT_ROOT_DIR


def _build_fallback_pixmap(size: int = 64) -> QPixmap:
    """Render a crisp Opsi C Visor Close-Up emblem directly if icon files are absent."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / 96.0, size / 96.0)
    painter.translate(48.0, 48.0)

    grad = QLinearGradient(0.0, -41.0, 0.0, 41.0)
    grad.setColorAt(0.0, QColor("#C4B3D9"))
    grad.setColorAt(0.40, QColor("#B9A7D0"))
    grad.setColorAt(1.0, QColor("#7663A6"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(grad)
    painter.drawRoundedRect(QRectF(-41.0, -41.0, 82.0, 82.0), 24.0, 24.0)

    painter.setBrush(QColor("#20243D"))
    painter.drawRoundedRect(QRectF(-32.0, -18.0, 64.0, 36.0), 15.0, 15.0)

    painter.setBrush(QColor("#EAE7F2"))
    for ex in (-13.5, 13.5):
        painter.drawRoundedRect(QRectF(ex - 4.6, -7.5, 9.2, 15.0), 4.6, 4.6)
    painter.end()
    return pm


def load_app_icon(root_dir: Path | None = None) -> QIcon:
    """Load the official multi-resolution SYLVA icon from assets/icon, with vector fallback."""
    base = Path(root_dir) if root_dir is not None else DEFAULT_ROOT_DIR
    ico_path = base / "assets" / "icon" / "sylva.ico"
    if ico_path.exists():
        icon = QIcon(str(ico_path))
        if not icon.isNull():
            return icon
    png_path = base / "assets" / "icon" / "sylva_256.png"
    if png_path.exists():
        icon = QIcon(str(png_path))
        if not icon.isNull():
            return icon
    return QIcon(_build_fallback_pixmap(64))


def apply_windows_app_id(aumid: str) -> None:
    """Bind process AppUserModelID so Windows Taskbar uses SYLVA's icon and grouping."""
    if sys.platform != "win32" or not aumid:
        return
    try:
        shell32 = getattr(ctypes, "windll", None)
        if shell32 is not None:
            shell32.shell32.SetCurrentProcessExplicitAppUserModelID(str(aumid))
    except Exception:
        pass
