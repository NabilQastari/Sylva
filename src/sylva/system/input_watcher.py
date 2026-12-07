"""Global keyboard/mouse input watcher to stop Auto-Whip on any user input."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

logger = logging.getLogger("sylva.input_watcher")

ACTIVATION_GRACE_SEC = 0.45
MOUSE_GRACE_SEC = 0.15
MODIFIER_KEY_NAMES = frozenset(
    {
        "ctrl",
        "ctrl_l",
        "ctrl_r",
        "shift",
        "shift_l",
        "shift_r",
        "alt",
        "alt_l",
        "alt_r",
        "alt_gr",
        "cmd",
        "cmd_l",
        "cmd_r",
    }
)


def _normalize_key_name(key: object) -> str:
    char = getattr(key, "char", None)
    if isinstance(char, str) and char:
        return char.lower()
    name = getattr(key, "name", None)
    if isinstance(name, str) and name:
        return name.lower()
    return str(key).lower()


class GlobalInputStopWatcher:
    """Fires `on_stop` once when any keyboard press or mouse click occurs after activation."""

    def __init__(
        self,
        on_stop: Callable[[], None],
        grace_seconds: float = ACTIVATION_GRACE_SEC,
        mouse_grace_seconds: float = MOUSE_GRACE_SEC,
    ) -> None:
        self._on_stop = on_stop
        self._grace_seconds = max(0.0, float(grace_seconds))
        self._mouse_grace_seconds = max(0.0, float(mouse_grace_seconds))
        self._lock = threading.Lock()
        self._active = False
        self._triggered = False
        self._started_at = 0.0
        self._kb_listener = None
        self._mouse_listener = None

    @property
    def is_watching(self) -> bool:
        with self._lock:
            return self._active and not self._triggered

    def start(self, now: float | None = None, install_hooks: bool = True) -> None:
        with self._lock:
            self._active = True
            self._triggered = False
            self._started_at = time.monotonic() if now is None else float(now)
        if not install_hooks:
            return
        self._start_pynput_listeners()

    def stop(self) -> None:
        with self._lock:
            self._active = False
        kb = self._kb_listener
        mouse = self._mouse_listener
        self._kb_listener = None
        self._mouse_listener = None
        for listener in (kb, mouse):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass

    def handle_key_press(self, key: object, now: float | None = None) -> bool:
        """Process a key-down event; return True if this event triggered stop."""
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            if not self._active or self._triggered:
                return False
            elapsed = ts - self._started_at
            key_name = _normalize_key_name(key)
            # Ignore activation chord keys (Ctrl/Shift/Alt/W) during the initial release grace window
            if elapsed < self._grace_seconds and (key_name in MODIFIER_KEY_NAMES or key_name == "w"):
                return False
            self._triggered = True
            self._active = False
        self._fire_stop()
        return True

    def handle_mouse_click(self, pressed: bool = True, now: float | None = None) -> bool:
        """Process a mouse click event; return True if this event triggered stop."""
        if not pressed:
            return False
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            if not self._active or self._triggered:
                return False
            if (ts - self._started_at) < self._mouse_grace_seconds:
                return False
            self._triggered = True
            self._active = False
        self._fire_stop()
        return True

    def _fire_stop(self) -> None:
        self.stop()
        try:
            self._on_stop()
        except Exception:
            logger.exception("Error in GlobalInputStopWatcher on_stop callback")

    def _start_pynput_listeners(self) -> None:
        try:
            from pynput import keyboard, mouse

            kb = keyboard.Listener(on_press=lambda k: self.handle_key_press(k))
            ms = mouse.Listener(on_click=lambda _x, _y, _btn, pressed: self.handle_mouse_click(pressed))
            kb.daemon = True
            ms.daemon = True
            kb.start()
            ms.start()
            self._kb_listener = kb
            self._mouse_listener = ms
        except Exception:
            logger.exception("Failed to start pynput global input listeners")
