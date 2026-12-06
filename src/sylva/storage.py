"""Storage management: rotating captures, audit log, and structured logging."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any


def configure_logging(logs_dir: Path, level: int = logging.INFO) -> logging.Logger:
    """Configure rotating file + console logging for the daemon."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("sylva")
    logger.setLevel(level)
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        logs_dir / "sylva.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)
    return logger


class StorageManager:
    """Manages ephemeral capture rotation and JSONL activity history."""

    def __init__(self, captures_dir: Path, logs_dir: Path, max_saved_captures: int = 5) -> None:
        self.captures_dir = captures_dir
        self.logs_dir = logs_dir
        self.max_saved_captures = max(1, max_saved_captures)
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.history_path = self.logs_dir / "history.jsonl"

    def make_capture_stem(self, now: datetime | None = None) -> str:
        """Generate a sortable timestamp stem for a capture pair."""
        ts = now or datetime.now(timezone.utc)
        return ts.strftime("%Y%m%d_%H%M%S_%f")

    def save_capture(self, png_bytes: bytes, uia_payload: dict[str, Any], stem: str | None = None) -> tuple[Path, Path]:
        """Save screenshot PNG and UIA metadata JSON, then prune old captures."""
        capture_stem = stem or self.make_capture_stem()
        png_path = self.captures_dir / f"capture_{capture_stem}.png"
        json_path = self.captures_dir / f"capture_{capture_stem}.json"

        png_path.write_bytes(png_bytes)
        json_path.write_text(json.dumps(uia_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        self.rotate_captures()
        return png_path, json_path

    def rotate_captures(self) -> int:
        """Keep only the newest `max_saved_captures` PNG files and matching JSON files."""
        png_files = sorted(
            self.captures_dir.glob("capture_*.png"),
            key=lambda p: p.name,
            reverse=True,
        )
        removed = 0
        for stale_png in png_files[self.max_saved_captures :]:
            stale_json = stale_png.with_suffix(".json")
            if stale_png.exists():
                stale_png.unlink()
                removed += 1
            if stale_json.exists():
                stale_json.unlink()
        return removed

    def append_history(self, record: dict[str, Any]) -> None:
        """Append one structured interaction record to history.jsonl."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **record,
        }
        with self.history_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
