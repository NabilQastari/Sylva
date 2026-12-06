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
    OperatingMode.HYBRID: (230, 126, 34, 255),        # Amber confirmation
    OperatingMode.FULL_ACTION: (39, 174, 96, 255),    # Active emerald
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
        on_settings: Callable[[], None] = lambda: None,
        on_set_mode: Callable[[OperatingMode], None] = lambda _m: None,
        on_reset_memory: Callable[[], None] = lambda: None,
        is_autostart: Callable[[], bool] = lambda: False,
        on_toggle_autostart: Callable[[], None] = lambda: None,
        on_quit: Callable[[], None] = lambda: None,
    ) -> None:
        self.app_name = app_name
        self.root_dir = root_dir
        self._get_mode = get_mode
        self._on_analyze = on_analyze
        self._on_quick_prompt = on_quick_prompt
        self._on_quick_chat = on_quick_chat
        self._on_settings = on_settings
        self._on_set_mode = on_set_mode
        self._on_reset_memory = on_reset_memory
        self._is_autostart = is_autostart
        self._on_toggle_autostart = on_toggle_autostart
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
                pystray.MenuItem("Settings...", lambda icon, item: self._on_settings()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Mode",
                    pystray.Menu(
                        pystray.MenuItem(
                            "Read-Only",
                            lambda icon, item: self._on_set_mode(OperatingMode.READ_ONLY),
                            checked=lambda item: self._get_mode() == OperatingMode.READ_ONLY,
                            enabled=lambda item: OperatingMode.READ_ONLY in config_mod.AVAILABLE_MODES,
                            radio=True,
                        ),
                        pystray.MenuItem(
                            "Hybrid (Dalam Pengembangan)",
                            lambda icon, item: self._on_set_mode(OperatingMode.HYBRID),
                            checked=lambda item: self._get_mode() == OperatingMode.HYBRID,
                            enabled=lambda item: OperatingMode.HYBRID in config_mod.AVAILABLE_MODES,
                            radio=True,
                        ),
                        pystray.MenuItem(
                            "Full Action (Dalam Pengembangan)",
                            lambda icon, item: self._on_set_mode(OperatingMode.FULL_ACTION),
                            checked=lambda item: self._get_mode() == OperatingMode.FULL_ACTION,
                            enabled=lambda item: OperatingMode.FULL_ACTION in config_mod.AVAILABLE_MODES,
                            radio=True,
                        ),
                    ),
                ),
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
