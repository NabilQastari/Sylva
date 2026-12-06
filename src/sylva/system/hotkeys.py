"""Windows global hotkey manager using Win32 RegisterHotKey."""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

logger = logging.getLogger("sylva.hotkeys")

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

SPECIAL_VK: dict[str, int] = {
    "SPACE": 0x20,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "TAB": 0x09,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
}


def parse_hotkey(binding: str) -> tuple[int, int]:
    """Parse a shortcut string like 'Ctrl+Shift+Space' into (modifiers, vk_code)."""
    parts = [p.strip().upper() for p in binding.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"Empty hotkey binding: {binding!r}")

    modifiers = MOD_NOREPEAT
    vk: int | None = None

    for part in parts:
        if part in ("CTRL", "CONTROL"):
            modifiers |= MOD_CONTROL
        elif part == "ALT":
            modifiers |= MOD_ALT
        elif part == "SHIFT":
            modifiers |= MOD_SHIFT
        elif part in ("WIN", "SUPER", "META"):
            modifiers |= MOD_WIN
        elif part in SPECIAL_VK:
            vk = SPECIAL_VK[part]
        elif len(part) == 1 and ("A" <= part <= "Z" or "0" <= part <= "9"):
            vk = ord(part)
        else:
            raise ValueError(f"Unsupported key token {part!r} in hotkey {binding!r}")

    if vk is None:
        raise ValueError(f"No primary key found in hotkey {binding!r}")
    return modifiers, vk


class GlobalHotkeyManager:
    """Registers Win32 global hotkeys on a dedicated message-loop thread."""

    def __init__(self) -> None:
        self._bindings: dict[int, tuple[str, Callable[[], None]]] = {}
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._next_id = 1

    def register(self, binding: str, callback: Callable[[], None]) -> int:
        """Queue a hotkey binding before start()."""
        parse_hotkey(binding)  # validate eagerly
        hotkey_id = self._next_id
        self._next_id += 1
        self._bindings[hotkey_id] = (binding, callback)
        return hotkey_id

    def start(self) -> None:
        """Start the Win32 message-pump thread and register all hotkeys."""
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="sylva-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        """Post WM_QUIT to the hotkey thread and wait briefly."""
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._thread_id = None

    def rebind(self, bindings: list[tuple[str, Callable[[], None]]]) -> None:
        """Validate all bindings first, then restart the message loop with new hotkeys."""
        for binding, _ in bindings:
            parse_hotkey(binding)
        self.stop()
        self._bindings.clear()
        self._next_id = 1
        for binding, cb in bindings:
            self.register(binding, cb)
        self.start()

    def _run_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        # Ensure thread message queue exists before PostThreadMessageW is ever called
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        registered_ids: list[int] = []
        for hotkey_id, (binding, _) in self._bindings.items():
            mods, vk = parse_hotkey(binding)
            if user32.RegisterHotKey(None, hotkey_id, mods, vk):
                registered_ids.append(hotkey_id)
                logger.info("Registered hotkey [%d]: %s", hotkey_id, binding)
            else:
                logger.error("Failed to register hotkey: %s (conflict or OS error)", binding)

        self._ready.set()

        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                hotkey_id = int(msg.wParam)
                entry = self._bindings.get(hotkey_id)
                if entry:
                    binding, callback = entry
                    try:
                        callback()
                    except Exception:
                        logger.exception("Error in hotkey callback for %s", binding)
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        for hotkey_id in registered_ids:
            user32.UnregisterHotKey(None, hotkey_id)
        logger.info("Hotkey loop stopped cleanly.")
