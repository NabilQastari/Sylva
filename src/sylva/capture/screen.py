"""Active-monitor screenshot capture with DPI-aware coordinate metadata."""

from __future__ import annotations

import ctypes
import io
from dataclasses import dataclass

import mss
from PIL import Image, ImageGrab


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness on Windows so coordinates match pixels."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


def get_cursor_position() -> tuple[int, int]:
    """Return current Windows cursor (x, y) in physical virtual-screen pixels."""
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    pt = POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def pick_active_monitor(monitors: list[dict], cursor_xy: tuple[int, int]) -> dict:
    """Choose the monitor containing cursor_xy; fall back to primary monitor."""
    cx, cy = cursor_xy
    # monitors[0] in mss is the combined virtual screen; monitors[1:] are physical displays
    displays = monitors[1:] if len(monitors) > 1 else monitors
    for mon in displays:
        left = mon["left"]
        top = mon["top"]
        right = left + mon["width"]
        bottom = top + mon["height"]
        if left <= cx < right and top <= cy < bottom:
            return mon
    return displays[0]


@dataclass(slots=True)
class ScreenCaptureResult:
    """Captured monitor image and coordinate mapping metadata."""

    png_bytes: bytes
    monitor_left: int
    monitor_top: int
    monitor_width: int
    monitor_height: int
    image_width: int
    image_height: int
    scale_x: float
    scale_y: float

    def to_screen_coords(self, image_x: int, image_y: int) -> tuple[int, int]:
        """Map coordinates from captured/resized image space back to Windows screen space."""
        sx = self.monitor_left + round(image_x * self.scale_x)
        sy = self.monitor_top + round(image_y * self.scale_y)
        return sx, sy


def capture_active_monitor(max_image_width: int = 1920) -> ScreenCaptureResult:
    """Capture the monitor currently containing the cursor and optionally downscale."""
    cursor_xy = get_cursor_position()
    with mss.mss() as sct:
        mon = pick_active_monitor(sct.monitors, cursor_xy)
        try:
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        except Exception:
            bbox = (
                int(mon["left"]),
                int(mon["top"]),
                int(mon["left"]) + int(mon["width"]),
                int(mon["top"]) + int(mon["height"]),
            )
            img = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")

    orig_w, orig_h = img.size
    if orig_w > max_image_width:
        ratio = max_image_width / float(orig_w)
        new_w = max_image_width
        new_h = max(1, round(orig_h * ratio))
        img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    else:
        new_w, new_h = orig_w, orig_h

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)

    return ScreenCaptureResult(
        png_bytes=buf.getvalue(),
        monitor_left=int(mon["left"]),
        monitor_top=int(mon["top"]),
        monitor_width=int(mon["width"]),
        monitor_height=int(mon["height"]),
        image_width=new_w,
        image_height=new_h,
        scale_x=orig_w / float(new_w),
        scale_y=orig_h / float(new_h),
    )
