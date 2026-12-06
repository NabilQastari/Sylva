"""Tests for configuration loading, mode cycling, and capture storage rotation."""

from __future__ import annotations

import json
from pathlib import Path

from sylva.config import OperatingMode, load_config, save_config
from sylva.storage import StorageManager


def test_operating_mode_cycle() -> None:
    # Only Read-Only is currently enabled
    mode = OperatingMode.READ_ONLY
    assert mode.next_mode() == OperatingMode.READ_ONLY

    # Explicit multi-mode cycle still works when enabled
    all_modes = (OperatingMode.READ_ONLY, OperatingMode.HYBRID, OperatingMode.FULL_ACTION)
    assert mode.next_mode(all_modes) == OperatingMode.HYBRID
    assert OperatingMode.HYBRID.next_mode(all_modes) == OperatingMode.FULL_ACTION
    assert OperatingMode.FULL_ACTION.next_mode(all_modes) == OperatingMode.READ_ONLY


def test_load_config_creates_data_dirs_and_reads_json(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text(
        json.dumps({"app_display_name": "CustomName", "default_mode": "hybrid"}),
        encoding="utf-8",
    )
    cfg = load_config(root_dir=tmp_path)
    assert cfg.app_display_name == "CustomName"
    # Disabled Hybrid/Full modes coerce safely to Read-Only
    assert cfg.default_mode == OperatingMode.READ_ONLY
    assert cfg.captures_dir.is_dir()
    assert cfg.logs_dir.is_dir()
    assert cfg.memory_dir.is_dir()


def test_storage_rotates_captures_to_limit(tmp_path: Path) -> None:
    storage = StorageManager(
        captures_dir=tmp_path / "captures",
        logs_dir=tmp_path / "logs",
        max_saved_captures=3,
    )
    for i in range(6):
        storage.save_capture(b"pngdata", {"idx": i}, stem=f"20260101_00000{i}_000000")

    remaining_pngs = sorted((tmp_path / "captures").glob("capture_*.png"))
    remaining_jsons = sorted((tmp_path / "captures").glob("capture_*.json"))
    assert len(remaining_pngs) == 3
    assert len(remaining_jsons) == 3
    assert remaining_pngs[0].stem.endswith("03_000000")
    assert remaining_pngs[-1].stem.endswith("05_000000")

    storage.append_history({"mode": "read_only", "summary": "ok"})
    lines = (tmp_path / "logs" / "history.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1


def test_save_config_roundtrip_excludes_secrets(tmp_path: Path) -> None:
    cfg = load_config(root_dir=tmp_path)
    cfg.gemini_api_key = "secret-should-not-write"
    cfg.notifications.show_analyzing_toast = False
    cfg.hotkeys.open_settings = "Ctrl+Alt+O"
    saved_path = save_config(cfg)

    raw = saved_path.read_text(encoding="utf-8")
    assert "secret-should-not-write" not in raw

    reloaded = load_config(root_dir=tmp_path)
    assert reloaded.notifications.show_analyzing_toast is False
    assert reloaded.hotkeys.open_settings == "Ctrl+Alt+O"
