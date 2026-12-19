"""Typed configuration loader for SYLVA."""

from __future__ import annotations

import json
import os
from enum import Enum
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

DEFAULT_ROOT_DIR = Path(__file__).resolve().parents[2]


class OperatingMode(str, Enum):
    """Supported agent execution modes for SYLVA (visual analysis & read-only assistance)."""

    READ_ONLY = "read_only"

    def next_mode(self, available_modes: tuple["OperatingMode", ...] | None = None) -> "OperatingMode":
        """Return the next mode in the cycle among currently enabled modes."""
        order = available_modes if available_modes is not None else AVAILABLE_MODES
        if not order:
            return OperatingMode.READ_ONLY
        if self not in order:
            return order[0]
        idx = order.index(self)
        return order[(idx + 1) % len(order)]

    @property
    def display_label(self) -> str:
        """Human-readable label for notifications and tray."""
        return "Read-Only (Analisis & Salin)"


# SYLVA is strictly a Read-Only visual analyst; device control belongs to F.A.U.Z.I.H.
AVAILABLE_MODES: tuple[OperatingMode, ...] = (OperatingMode.READ_ONLY,)


class VisualMode(str, Enum):
    """Supported presentation modes for SYLVA."""

    QUIET_TRAY = "quiet_tray"
    DESKTOP_COMPANION = "desktop_companion"

    @property
    def display_label(self) -> str:
        """Human-readable label for Settings UI."""
        labels = {
            VisualMode.QUIET_TRAY: "Quiet Tray (Default)",
            VisualMode.DESKTOP_COMPANION: "Desktop Companion",
        }
        return labels[self]


class HotkeyConfig(BaseModel):
    """Global shortcut bindings."""

    analyze: str = "Ctrl+Shift+Space"
    cycle_mode: str = "Ctrl+Alt+M"
    quick_prompt: str = "Ctrl+Alt+P"
    quick_chat: str = "Ctrl+Alt+D"
    emergency_stop: str = "Ctrl+Alt+X"
    open_settings: str = "Ctrl+Alt+S"
    toggle_whiplash: str = "Ctrl+Alt+W"
    toggle_whiplash_auto: str = "Ctrl+Shift+Alt+W"
    move_anchor_left: str = "Ctrl+Alt+Left"
    move_anchor_right: str = "Ctrl+Alt+Right"


class CaptureConfig(BaseModel):
    """Screen capture and Windows UIA limits."""

    max_image_width: int = Field(default=1280, ge=640, le=3840)
    max_saved_captures: int = Field(default=5, ge=1, le=50)
    uia_max_depth: int = Field(default=5, ge=1, le=15)
    uia_max_elements: int = Field(default=60, ge=10, le=500)
    uia_timeout_ms: int = Field(default=300, ge=50, le=3000)
    skip_uia_in_read_only: bool = True


class MemoryConfig(BaseModel):
    """Short-term sliding memory settings."""

    max_turns: int = Field(default=5, ge=0, le=20)
    ttl_seconds: int = Field(default=600, ge=30, le=86400)
    reset_on_app_switch: bool = False


class SafetyConfig(BaseModel):
    """Guardrails for Hybrid and Full Action execution."""

    max_actions_per_trigger: int = Field(default=8, ge=1, le=30)
    step_delay_seconds: float = Field(default=0.15, ge=0.0, le=5.0)
    require_confirm_high_risk: bool = True


class QuickChatConfig(BaseModel):
    """Configuration for floating multi-turn Quick Chat Bot."""

    enabled: bool = True
    include_screen_by_default: bool = False
    stream_responses: bool = True
    max_history_turns: int = Field(default=30, ge=4, le=100)


CompanionAnchor = Literal["bottom_right", "bottom_left"]
CompanionPaletteName = Literal["lavender", "blue", "red", "green", "yellow"]


class CompanionConfig(BaseModel):
    """Behavior settings for Desktop Companion idle initiative, anchor, and palette."""

    default_anchor: CompanionAnchor = "bottom_right"
    palette: CompanionPaletteName = "lavender"
    idle_play_enabled: bool = True
    idle_play_min_seconds: int = Field(default=120, ge=15, le=3600)
    idle_play_max_seconds: int = Field(default=210, ge=15, le=3600)
    sleep_enabled: bool = True
    sleep_after_seconds: int = Field(default=600, ge=30, le=7200)


class StudyHelperConfig(BaseModel):
    """Passive Study / Quiz Helper settings (auto-adapts when screen shows a quiz or study problem)."""

    enabled: bool = False


class WhiplashSkillConfig(BaseModel):
    """Configuration for interactive Desktop Companion Whiplash skill."""

    enabled: bool = True
    whip_length_px: int = Field(default=255, ge=160, le=380)
    gravity_scale: float = Field(default=1.15, ge=0.4, le=2.5)
    sfx_enabled: bool = True
    auto_interval_sec: float = Field(default=3.0, ge=1.0, le=15.0)


class NotificationConfig(BaseModel):
    """Windows Toast and clipboard configuration."""

    aumid: str = "SYLVA.Agent"
    auto_copy_full_answer: bool = True
    toast_summary_max_chars: int = Field(default=180, ge=60, le=400)
    show_analyzing_toast: bool = False


class AppConfig(BaseModel):
    """Root application configuration."""

    app_display_name: str = "SYLVA"
    default_mode: OperatingMode = OperatingMode.READ_ONLY

    @field_validator("default_mode", mode="before")
    @classmethod
    def _coerce_legacy_mode(cls, _value: object) -> OperatingMode:
        # Coerce removed legacy modes (hybrid/full_action) cleanly to READ_ONLY.
        return OperatingMode.READ_ONLY
    visual_mode: VisualMode = VisualMode.QUIET_TRAY
    ai_provider: Literal["agy_cli", "antigravity", "gemini"] = "agy_cli"
    model: str = "gemini-4-hydrogen-high"
    fallback_model: str = "gemini-2.5-flash"
    enable_fallback: bool = False
    agy_path: str = ""
    agy_effort: str = ""
    agy_reuse_session: bool = False
    agy_timeout_seconds: int = Field(default=120, ge=15, le=600)
    concise_direct_answer: bool = True
    show_account_quota: bool = True
    hotkeys: HotkeyConfig = Field(default_factory=HotkeyConfig)
    capture: CaptureConfig = Field(default_factory=CaptureConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    notifications: NotificationConfig = Field(default_factory=NotificationConfig)
    study_helper: StudyHelperConfig = Field(default_factory=StudyHelperConfig)
    whiplash_skill: WhiplashSkillConfig = Field(default_factory=WhiplashSkillConfig)
    quick_chat: QuickChatConfig = Field(default_factory=QuickChatConfig)
    companion: CompanionConfig = Field(default_factory=CompanionConfig)

    # Runtime credentials loaded from environment / .env
    gemini_api_key: str = ""
    gcp_project: str = ""
    gcp_location: str = "us-central1"
    root_dir: Path = DEFAULT_ROOT_DIR

    @property
    def data_dir(self) -> Path:
        return self.root_dir / "data"

    @property
    def captures_dir(self) -> Path:
        return self.data_dir / "captures"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def memory_dir(self) -> Path:
        return self.data_dir / "memory"


def load_config(root_dir: Path | str | None = None) -> AppConfig:
    """Load configuration from config.json and .env inside root_dir."""
    resolved_root = Path(root_dir) if root_dir is not None else DEFAULT_ROOT_DIR
    env_path = resolved_root / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)

    config_path = resolved_root / "config.json"
    raw_data: dict = {}
    if config_path.exists():
        raw_data = json.loads(config_path.read_text(encoding="utf-8"))

    env_provider = (os.getenv("SYLVA_AI_PROVIDER") or "").strip().lower()
    if env_provider in ("agy_cli", "antigravity", "gemini"):
        raw_data["ai_provider"] = env_provider

    raw_data["root_dir"] = resolved_root
    raw_data["gemini_api_key"] = os.getenv("GEMINI_API_KEY", "").strip()
    raw_data["gcp_project"] = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
    raw_data["gcp_location"] = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1").strip() or "us-central1"

    cfg = AppConfig.model_validate(raw_data)
    if cfg.default_mode not in AVAILABLE_MODES:
        cfg.default_mode = AVAILABLE_MODES[0] if AVAILABLE_MODES else OperatingMode.READ_ONLY
    cfg.captures_dir.mkdir(parents=True, exist_ok=True)
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    cfg.memory_dir.mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: AppConfig) -> Path:
    """Persist user-configurable settings to config.json inside cfg.root_dir."""
    config_path = cfg.root_dir / "config.json"
    payload = cfg.model_dump(
        mode="json",
        exclude={"gemini_api_key", "gcp_project", "gcp_location", "root_dir"},
    )
    config_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return config_path
