"""Generate S.Y.L.V.A.'s multi-resolution Windows .ico and PNG icon (Opsi C: Visor Close-Up)."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)

ICON_SIZES = [256, 128, 64, 48, 32, 24, 16]


def render_visor_emblem_image(size: int = 512) -> QImage:
    """Render Opsi C (Visor Close-Up, Normal eyes) Capsule Bot icon onto an ARGB32 QImage."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)

    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / 96.0, size / 96.0)
    painter.translate(48.0, 48.0)

    # Full-bleed rounded capsule body (82x82, radius 24 inside 96x96 logical box)
    body_rect = QRectF(-41.0, -41.0, 82.0, 82.0)
    body_grad = QLinearGradient(0.0, -41.0, 0.0, 41.0)
    body_grad.setColorAt(0.0, QColor("#C4B3D9"))
    body_grad.setColorAt(0.40, QColor("#B9A7D0"))
    body_grad.setColorAt(1.0, QColor("#7663A6"))

    # Subtle bottom-edge shadow ring
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(20, 22, 40, 68))
    painter.drawRoundedRect(QRectF(-41.0, -39.0, 82.0, 82.0), 24.0, 24.0)

    painter.setBrush(body_grad)
    painter.drawRoundedRect(body_rect, 24.0, 24.0)

    # Top specular rim highlight
    rim_path = QPainterPath()
    rim_path.addRoundedRect(body_rect.adjusted(0.6, 0.6, -0.6, -0.6), 23.5, 23.5)
    rim_grad = QLinearGradient(0.0, -41.0, 0.0, -12.0)
    rim_grad.setColorAt(0.0, QColor(255, 255, 255, 98))
    rim_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setPen(QPen(rim_grad, 1.3))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(rim_path)

    # Oversized Midnight Navy Visor
    visor_rect = QRectF(-32.0, -18.0, 64.0, 36.0)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#20243D"))
    painter.drawRoundedRect(visor_rect, 15.0, 15.0)

    painter.save()
    clip = QPainterPath()
    clip.addRoundedRect(visor_rect, 15.0, 15.0)
    painter.setClipPath(clip)
    v_shade = QLinearGradient(0.0, -18.0, 0.0, -2.0)
    v_shade.setColorAt(0.0, QColor(10, 12, 24, 115))
    v_shade.setColorAt(1.0, QColor(10, 12, 24, 0))
    painter.setBrush(v_shade)
    painter.drawRect(QRectF(-33.0, -18.0, 66.0, 18.0))
    painter.restore()

    # Normal capsule eyes (#EAE7F2)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#EAE7F2"))
    for ex in (-13.5, 13.5):
        painter.drawRoundedRect(QRectF(ex - 4.6, -7.5, 9.2, 15.0), 4.6, 4.6)

    painter.end()
    return img


def qimage_to_pil(qimg: QImage) -> Image.Image:
    converted = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    ptr = converted.constBits()
    return Image.frombuffer(
        "RGBA",
        (converted.width(), converted.height()),
        bytes(ptr),
        "raw",
        "RGBA",
        0,
        1,
    ).copy()


def generate_icons(root_dir: Path | None = None) -> tuple[Path, Path]:
    repo_root = root_dir or Path(__file__).resolve().parents[1]
    out_dir = repo_root / "assets" / "icon"
    out_dir.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QGuiApplication.instance() or QGuiApplication([])

    master_qimg = render_visor_emblem_image(512)
    master_pil = qimage_to_pil(master_qimg)

    png_path = out_dir / "sylva_256.png"
    master_pil.resize((256, 256), Image.Resampling.LANCZOS).save(png_path, format="PNG")

    ico_path = out_dir / "sylva.ico"
    master_pil.save(ico_path, format="ICO", sizes=[(s, s) for s in ICON_SIZES])
    return ico_path, png_path


if __name__ == "__main__":
    ico, png = generate_icons()
    print(f"Generated ICO: {ico} ({ico.stat().st_size} bytes)")
    print(f"Generated PNG: {png} ({png.stat().st_size} bytes)")
