"""System Tray controller with live mode indicator badge."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable

import pystray
from PIL import Image, ImageDraw

from sylva import config as config_mod
from sylva.config import OperatingMode

logger = logging.getLogger("sylva.tray")

MODE_COLORS: dict[OperatingMode, tuple[int, int, int, int]] = {
    OperatingMode.READ_ONLY: (41, 128, 185, 255),     # Calm blue
}


def build_tray_image(mode: OperatingMode, size: int = 64) -> Image.Image:
    """Generate a borderless circular badge icon colored by current OperatingMode."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = MODE_COLORS[mode]
    draw.ellipse((4, 4, size - 4, size - 4), fill=bg)
    # Inner geometric 'S' mark
    draw.arc((20, 14, size - 20, size // 2 + 2), start=120, end=350, fill=(255, 255, 255, 255), width=5)
    draw.arc((20, size // 2 - 2, size - 20, size - 14), start=300, end=170, fill=(255, 255, 255, 255), width=5)
    return img


class TrayController:
    """Manages the Windows system tray icon and context menu."""

    def __init__(
        self,
        app_name: str,
        root_dir: Path,
        get_mode: Callable[[], OperatingMode],
        on_analyze: Callable[[], None],
        on_quick_prompt: Callable[[], None],
        on_quick_chat: Callable[[], None] | None = None,
        on_toggle_whiplash: Callable[[], None] = lambda: None,
        is_whiplash_active: Callable[[], bool] = lambda: False,
        on_toggle_whiplash_auto: Callable[[], None] = lambda: None,
        is_whiplash_auto_active: Callable[[], bool] = lambda: False,
        on_settings: Callable[[], None] = lambda: None,
        on_set_mode: Callable[[OperatingMode], None] = lambda _m: None,
        on_reset_memory: Callable[[], None] = lambda: None,
        is_autostart: Callable[[], bool] = lambda: False,
        on_toggle_autostart: Callable[[], None] = lambda: None,
        on_set_anchor: Callable[[str], None] | None = None,
        get_anchor: Callable[[], str] = lambda: "bottom_right",
        on_quit: Callable[[], None] = lambda: None,
    ) -> None:
        self.app_name = app_name
        self.root_dir = root_dir
        self._get_mode = get_mode
        self._on_analyze = on_analyze
        self._on_quick_prompt = on_quick_prompt
        self._on_quick_chat = on_quick_chat
        self._on_toggle_whiplash = on_toggle_whiplash
        self._is_whiplash_active = is_whiplash_active
        self._on_toggle_whiplash_auto = on_toggle_whiplash_auto
        self._is_whiplash_auto_active = is_whiplash_auto_active
        self._on_settings = on_settings
        self._on_set_mode = on_set_mode
        self._on_reset_memory = on_reset_memory
        self._is_autostart = is_autostart
        self._on_toggle_autostart = on_toggle_autostart
        self._on_set_anchor = on_set_anchor
        self._get_anchor = get_anchor
        self._on_quit = on_quit
        self._icon: pystray.Icon | None = None

    def start(self) -> None:
        """Start the system tray icon in detached mode."""
        mode = self._get_mode()
        self._icon = pystray.Icon(
            name="SYLVA",
            icon=build_tray_image(mode),
            title=f"{self.app_name}: {mode.display_label}",
            menu=self._build_menu(),
        )
        self._icon.run_detached()

    def refresh_mode(self, mode: OperatingMode) -> None:
        """Update tray icon badge and tooltip when mode changes."""
        if self._icon is None:
            return
        self._icon.icon = build_tray_image(mode)
        self._icon.title = f"{self.app_name}: {mode.display_label}"
        self._icon.update_menu()

    def stop(self) -> None:
        """Remove tray icon cleanly."""
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass

    def _build_menu(self) -> pystray.Menu:
        items = [
            pystray.MenuItem("Analyze Screen Now", lambda icon, item: self._on_analyze()),
            pystray.MenuItem("Quick Prompt...", lambda icon, item: self._on_quick_prompt()),
        ]
        if self._on_quick_chat is not None:
            items.append(
                pystray.MenuItem("Quick Chat (Diskusi)...", lambda icon, item: self._on_quick_chat())
            )
        items.extend(
            [
                pystray.MenuItem(
                    "Whiplash Mode",
                    lambda icon, item: self._on_toggle_whiplash(),
                    checked=lambda item: self._is_whiplash_active(),
                ),
                pystray.MenuItem(
                    "Whiplash Auto-Jump",
                    lambda icon, item: self._on_toggle_whiplash_auto(),
                    checked=lambda item: self._is_whiplash_auto_active(),
                ),
            ]
        )
        if self._on_set_anchor is not None:
            items.append(
                pystray.MenuItem(
                    "Posisi Default",
                    pystray.Menu(
                        pystray.MenuItem(
                            "Kiri Bawah",
                            lambda icon, item: self._on_set_anchor("bottom_left"),
                            checked=lambda item: self._get_anchor() == "bottom_left",
                        ),
                        pystray.MenuItem(
                            "Kanan Bawah",
                            lambda icon, item: self._on_set_anchor("bottom_right"),
                            checked=lambda item: self._get_anchor() == "bottom_right",
                        ),
                    ),
                )
            )
        items.extend(
            [
                pystray.MenuItem("Settings...", lambda icon, item: self._on_settings()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Mode: Read-Only", lambda icon, item: None, enabled=False),
                pystray.MenuItem("Reset Short-Term Memory", lambda icon, item: self._on_reset_memory()),
                pystray.MenuItem(
                    "Autostart on Windows Login",
                    lambda icon, item: self._on_toggle_autostart(),
                    checked=lambda item: self._is_autostart(),
                ),
                pystray.MenuItem(
                    "Open Project Folder",
                    lambda icon, item: os.startfile(str(self.root_dir)),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", lambda icon, item: self._on_quit()),
            ]
        )
        return pystray.Menu(*items)
