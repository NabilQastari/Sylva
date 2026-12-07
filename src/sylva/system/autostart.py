"""Windows Registry autostart management (HKCU Run, no admin required)."""

from __future__ import annotations

import sys
import winreg
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "SYLVA"


def get_autostart_command(root_dir: Path) -> str:
    """Build silent launch command, preferring SYLVA.exe when present."""
    launcher_exe = root_dir / "SYLVA.exe"
    if launcher_exe.exists():
        return f'"{launcher_exe}"'
    pythonw = root_dir / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    return f'"{pythonw}" -m sylva'


def is_autostart_enabled() -> bool:
    """Check whether SYLVA is registered in HKCU Run."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart_enabled(enabled: bool, root_dir: Path) -> bool:
    """Enable or disable Windows login autostart in HKCU Run."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, get_autostart_command(root_dir))
            return True
        try:
            winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass
        return False
