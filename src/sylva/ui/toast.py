"""Native Windows 10/11 Toast notifications with AUMID registration and Action Buttons."""

from __future__ import annotations

import logging
import winreg
from typing import Callable

from windows_toasts import (
    InteractableWindowsToaster,
    Toast,
    ToastActivatedEventArgs,
    ToastButton,
    ToastDuration,
)

logger = logging.getLogger("sylva.toast")


def ensure_aumid_registered(aumid: str, display_name: str) -> None:
    """Register an HKCU AppUserModelId so toast action buttons reliably route callbacks."""
    key_path = rf"Software\Classes\AppUserModelId\{aumid}"
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
    except OSError:
        logger.warning("Could not register AUMID %s in HKCU", aumid)


class ToastNotifier:
    """Wrapper over windows-toasts supporting Read-Only, Mode, and Confirmation toasts."""

    def __init__(self, aumid: str, display_name: str) -> None:
        self.aumid = aumid
        self.display_name = display_name
        ensure_aumid_registered(aumid, display_name)
        self._toaster = InteractableWindowsToaster(display_name, notifierAUMID=aumid)

    def notify_info(self, title: str, message: str, short_duration: bool = True) -> None:
        """Show a simple informational toast."""
        toast = Toast([title, message[:200]])
        toast.duration = ToastDuration.Short if short_duration else ToastDuration.Default
        self._toaster.show_toast(toast)

    def notify_answer(
        self,
        title: str,
        summary: str,
        request_id: str,
        on_action: Callable[[str, str], None],
    ) -> None:
        """Show Read-Only result toast with Copy and View Detail action buttons."""
        toast = Toast([title, summary[:200]])
        toast.duration = ToastDuration.Default
        toast.AddAction(ToastButton("Salin Ulang", f"copy:{request_id}"))
        toast.AddAction(ToastButton("Lihat Detail", f"detail:{request_id}"))
        toast.on_activated = lambda args: self._dispatch(args, on_action)
        self._toaster.show_toast(toast)

    def notify_confirm_actions(
        self,
        title: str,
        summary: str,
        action_count: int,
        request_id: str,
        on_action: Callable[[str, str], None],
    ) -> None:
        """Show Hybrid / High-Risk confirmation toast with Execute / Detail / Cancel buttons."""
        toast = Toast([title, summary[:200]])
        toast.duration = ToastDuration.Long
        toast.AddAction(ToastButton(f"Jalankan ({action_count} aksi)", f"run:{request_id}"))
        toast.AddAction(ToastButton("Lihat Detail", f"detail:{request_id}"))
        toast.AddAction(ToastButton("Batal", f"cancel:{request_id}"))
        toast.on_activated = lambda args: self._dispatch(args, on_action)
        self._toaster.show_toast(toast)

    @staticmethod
    def _dispatch(args: ToastActivatedEventArgs, on_action: Callable[[str, str], None]) -> None:
        raw = str(getattr(args, "arguments", "") or "")
        if ":" in raw:
            action, req_id = raw.split(":", 1)
        elif raw:
            action, req_id = raw, ""
        else:
            action, req_id = "detail", ""
        try:
            on_action(action, req_id)
        except Exception:
            logger.exception("Error dispatching toast action %s", raw)
