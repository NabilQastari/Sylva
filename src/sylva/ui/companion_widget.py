"""Interactive Desktop Companion widget with 4-edge throw physics and anchored bubbles."""

from __future__ import annotations

import math
import random
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QMouseEvent, QPainter
from PySide6.QtWidgets import QWidget

from sylva.config import DEFAULT_ROOT_DIR, CompanionAnchor, OperatingMode
from sylva.ui.whiplash import AutoWhipController, WhiplashPhysics, WhiplashRenderer, WhipSfxPlayer
from sylva.ui.companion_bubbles import (
    CompanionMicroBubble,
    CompanionOutputBubble,
    CompanionPromptBubble,
    CompanionThinkingBubble,
)
from sylva.ui.companion_renderer import (
    CompanionPose,
    CompanionRenderer,
    CompanionState,
    build_pose_for_state,
    get_active_companion_palette,
    set_active_companion_palette,
)

if TYPE_CHECKING:
    from sylva.ui.quick_chat import QuickChatWindow

COMPANION_SIZE = 96
DEFAULT_MARGIN_PX = 24
ANCHOR_WALK_SPEED = 220.0
TAP_DISTANCE_PX = 6
THROW_SPEED_THRESHOLD = 850.0
EDGE_THROW_SPEED_THRESHOLD = 480.0
LINGER_BEFORE_WALK_SEC = 3.5
COOLDOWN_AFTER_DIZZY_SEC = 2.4
OFFSCREEN_PAUSE_SEC = 1.45
IDLE_PLAY_MIN_SEC = 120.0
IDLE_PLAY_MAX_SEC = 210.0
SLEEP_AFTER_SEC = 600.0
EMOTION_T1_POINTS = 9
EMOTION_T2_POINTS = 21
EMOTION_PEAK_POINTS = 33
EMOTION_T1_DECAY_SEC = 10.0
EMOTION_T2_DECAY_SEC = 15.0
EMOTION_PAT_REDUCE_T2_SEC = 1.5
EMOTION_PAT_REDUCE_T1_SEC = 1.2
RAGE_DEFAULT_COOLDOWN_SEC = 10.0
SAD_HIDE_SEC = 5.0
SAD_MEDIUM_DEFAULT_SEC = 10.0
ZONE_REACT_DURATION_SEC = 0.48
PAT_RUB_STEP_PX = 36.0
IDLE_PLAY_ACTS = (
    "wander_stroll",
    "happy_bounce",
    "daydream_aha",
    "edge_peekaboo",
    "spin_and_dizzy",
    "curious_chatter",
)
IDLE_CHATTER_LINES = (
    "Sepi juga ya...",
    "Lagi santai dulu~",
    "Butuh cek layar? Panggil saja.",
    "Peregangan sebentar...",
    "Hitung-hitung piksel dulu...",
    "Mode siaga tetap aktif.",
)


def classify_companion_zone(pos: QPoint) -> str:
    """Classify local 96x96 point into 'head' | 'eyes' | 'cheek_left' | 'cheek_right' | 'torso' | 'bottom'."""
    x, y = pos.x(), pos.y()
    if y < 35:
        return "head"
    if y <= 47:
        if x < 35:
            return "cheek_left"
        if x > 61:
            return "cheek_right"
        return "eyes"
    if y <= 55:
        if x < 36:
            return "cheek_left"
        if x > 60:
            return "cheek_right"
        return "torso"
    if y < 66:
        return "torso"
    return "bottom"


def normalize_companion_anchor(anchor: str | None) -> CompanionAnchor:
    """Normalize arbitrary anchor string to 'bottom_left' or 'bottom_right'."""
    val = (anchor or "").strip().lower()
    if val in ("bottom_left", "left"):
        return "bottom_left"
    return "bottom_right"


def compute_default_companion_pos(
    screen_geom: QRect,
    size: int = COMPANION_SIZE,
    margin: int = DEFAULT_MARGIN_PX,
    anchor: CompanionAnchor = "bottom_right",
) -> QPoint:
    """Return the bottom-right or bottom-left default anchor coordinate inside screen_geom."""
    norm = normalize_companion_anchor(anchor)
    if norm == "bottom_left":
        x = screen_geom.left() + margin
    else:
        x = screen_geom.right() - size - margin + 1
    y = screen_geom.bottom() - size - margin + 1
    return QPoint(max(screen_geom.left() + 8, x), max(screen_geom.top() + 8, y))


def classify_throw(
    vx: float,
    vy: float,
    pos: QPoint,
    size: QSize,
    screen_geom: QRect,
) -> str | None:
    """Classify a fast drag release into 'left' | 'right' | 'up' | 'down' or None."""
    speed = math.hypot(vx, vy)
    near_left = pos.x() <= screen_geom.left() + 28
    near_right = (pos.x() + size.width()) >= screen_geom.right() - 28
    near_top = pos.y() <= screen_geom.top() + 28
    near_bottom = (pos.y() + size.height()) >= screen_geom.bottom() - 28

    if abs(vx) >= abs(vy):
        if vx < 0 and (speed >= THROW_SPEED_THRESHOLD or (near_left and abs(vx) >= EDGE_THROW_SPEED_THRESHOLD)):
            return "left"
        if vx > 0 and (speed >= THROW_SPEED_THRESHOLD or (near_right and abs(vx) >= EDGE_THROW_SPEED_THRESHOLD)):
            return "right"
    else:
        if vy < 0 and (speed >= THROW_SPEED_THRESHOLD or (near_top and abs(vy) >= EDGE_THROW_SPEED_THRESHOLD)):
            return "up"
        if vy > 0 and (speed >= THROW_SPEED_THRESHOLD or (near_bottom and abs(vy) >= EDGE_THROW_SPEED_THRESHOLD)):
            return "down"
    return None


class ShakeDetector:
    """Detects sustained rapid spinning or shaking during drag -> dizzy -> crying."""

    def __init__(self) -> None:
        self._samples: deque[tuple[float, float, float]] = deque()
        self._high_energy_since: float | None = None
        self._crying_triggered = False

    def reset(self) -> None:
        self._samples.clear()
        self._high_energy_since = None
        self._crying_triggered = False

    def feed(self, now: float, vx: float, vy: float) -> CompanionState:
        """Feed instantaneous velocity and return SURPRISED, DIZZY, or CRYING."""
        self._samples.append((now, vx, vy))
        cutoff = now - 0.9
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        speed = math.hypot(vx, vy)
        reversals = 0
        prev_vx = 0.0
        prev_vy = 0.0
        has_prev = False
        active_samples = 0

        for _, svx, svy in self._samples:
            sp = math.hypot(svx, svy)
            if sp < 380.0:
                continue
            active_samples += 1
            if has_prev and (svx * prev_vx + svy * prev_vy) < -80000.0:
                reversals += 1
            prev_vx, prev_vy = svx, svy
            has_prev = True

        shaking_now = (reversals >= 2 and active_samples >= 4) or (speed > 1300.0 and active_samples >= 6)
        if shaking_now:
            if self._high_energy_since is None:
                self._high_energy_since = now
            duration = now - self._high_energy_since
            if duration >= 1.9 or self._crying_triggered:
                self._crying_triggered = True
                return CompanionState.CRYING
            if duration >= 0.45 or reversals >= 3:
                return CompanionState.DIZZY
        elif self._high_energy_since is not None and speed < 240.0 and active_samples <= 1:
            self._high_energy_since = None

        if self._crying_triggered:
            return CompanionState.CRYING
        return CompanionState.SURPRISED


class DesktopCompanionWidget(QWidget):
    """Always-on-top transparent Capsule Bot with 60fps physics and anchored UI bubbles."""

    expression_changed = Signal(str)

    def __init__(self) -> None:
        super().__init__(None)
        self.setFixedSize(COMPANION_SIZE, COMPANION_SIZE)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        self._renderer = CompanionRenderer(get_active_companion_palette())
        self._state = CompanionState.IDLE
        self._motion_mode = "idle"
        self._state_started_at = time.monotonic()
        self._phase_started_at = self._state_started_at
        self._last_tick_at = self._state_started_at

        self._facing = 1
        self._default_anchor: CompanionAnchor = "bottom_right"
        self._peek_edge = "left"
        self._landing_squash = 0.0
        self._linger_elapsed = 0.0
        self._walk_mood = CompanionState.WALK_CALM

        # Idle-play & auto-sleep initiative state
        self._idle_play_enabled = True
        self._idle_play_min_sec = IDLE_PLAY_MIN_SEC
        self._idle_play_max_sec = IDLE_PLAY_MAX_SEC
        self._sleep_enabled = True
        self._sleep_after_seconds = SLEEP_AFTER_SEC
        self._idle_play_suppressed_fn: Callable[[], bool] | None = None
        self._user_inactivity_elapsed = 0.0
        self._inactivity_elapsed = 0.0
        self._next_idle_play_delay = self._pick_idle_delay()
        self._last_idle_act = ""
        self._last_chatter_line = ""
        self._idle_play_act = ""
        self._idle_play_target = QPoint()
        self._idle_play_step = 0
        self._idle_play_hops_left = 0
        self._idle_play_wiggles_left = 0
        self._idle_play_pause_sec = 0.0
        self._idle_play_ground_y = 0.0
        self._idle_play_pause_state = CompanionState.IDLE
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        self._woke_from_sleep_on_press = False
        self._idle_chatter_bubble_active = False

        # Drag / velocity & zone interaction tracking
        self._pressing = False
        self._dragging = False
        self._press_zone = "bottom"
        self._press_global = QPoint()
        self._drag_offset = QPoint()
        self._drag_history: deque[tuple[float, QPoint]] = deque(maxlen=16)
        self._shake_detector = ShakeDetector()
        self._pat_last_pos = QPoint()
        self._pat_accum_dist = 0.0
        self._pat_did_rub = False

        # Two-tier + peak emotion state
        self._emotion_track = "none"  # none, anger, sad
        self._emotion_tier = 0  # 0=normal, 1=kesal/sedih, 2=marah/sangat sedih, 3=peak
        self._emotion_points = 0
        self._emotion_timer = 0.0
        self._peak_phase = ""
        self._peak_timer = 0.0
        self._sad_hide_edge = "right"
        self._zone_react_state: CompanionState | None = None
        self._zone_react_until = 0.0
        self._soothed_until = 0.0
        self._last_badge_expression = ""

        # Throw / gravity physics state
        self._throw_dir = "left"
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._pos_x = 0.0
        self._pos_y = 0.0
        self._peek_start_x = 0.0
        self._peek_target_x = 0.0
        self._climb_start_y = 0.0
        self._climb_target_y = 0.0

        # Whiplash skill mode state (transforms character into real bullwhip & locks other interactions)
        self._whiplash_active = False
        self._whiplash_variant = "manual"
        self._whiplash_root_dir = DEFAULT_ROOT_DIR
        self._whiplash_physics = WhiplashPhysics()
        self._whiplash_renderer = WhiplashRenderer()
        self._auto_whip = AutoWhipController(interval_sec=3.0)
        self._auto_whip_pose: CompanionPose | None = None
        self._on_auto_whip_input_stop: Callable[[], None] | None = None
        self._whiplash_sfx = WhipSfxPlayer(
            self._whiplash_root_dir / "assets" / "sfx" / "whip_crack.mp3",
            enabled=True,
        )

        # Anchored UI children
        self._micro_bubble = CompanionMicroBubble()
        self._thinking_bubble = CompanionThinkingBubble()
        self._output_bubble = CompanionOutputBubble()
        self._prompt_bubble: CompanionPromptBubble | None = None
        self._chat_window: QuickChatWindow | None = None
        self._tap_counter = 0

        for bubble in (self._micro_bubble, self._thinking_bubble, self._output_bubble):
            bubble.closed.connect(self._on_bubble_closed)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

        self.spawn_at_default(show_now=False)

    def _screen_geom(self) -> QRect:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            return screen.availableGeometry()
        return QRect(0, 0, 1920, 1080)

    @property
    def default_anchor(self) -> CompanionAnchor:
        return self._default_anchor

    def default_pos(self) -> QPoint:
        return compute_default_companion_pos(
            self._screen_geom(),
            size=COMPANION_SIZE,
            anchor=self._default_anchor,
        )

    def can_change_default_anchor(self) -> bool:
        """Return True when companion may change default anchor (sleeping/idle_play allowed; walking/busy locked)."""
        if self._whiplash_active or self._emotion_tier == 3:
            return False
        if self._motion_mode == "sleeping":
            return True
        if self._motion_mode.startswith("idle_"):
            return True
        if self._motion_mode in ("idle", "tap_pause"):
            return (self.pos() - self.default_pos()).manhattanLength() <= 8
        return False

    def set_palette(self, palette_name: str) -> None:
        """Apply a full-theme color palette across companion, Whiplash, bubbles, and Quick Chat."""
        pal = set_active_companion_palette(palette_name)
        self._renderer.set_palette(pal)
        self._whiplash_renderer.set_palette(pal)
        self._micro_bubble.apply_palette()
        self._thinking_bubble.apply_palette()
        self._output_bubble.apply_palette()
        if self._prompt_bubble is not None:
            self._prompt_bubble.apply_palette()
        if self._chat_window is not None and hasattr(self._chat_window, "refresh_palette"):
            self._chat_window.refresh_palette()
        self.update()

    def set_default_anchor_immediate(self, anchor: str) -> None:
        """Set default anchor without animating (used on initial startup)."""
        self._default_anchor = normalize_companion_anchor(anchor)

    def _cancel_idle_play_for_anchor_move(self, geom: QRect, old_dpos: QPoint) -> None:
        if self._idle_chatter_bubble_active:
            self._idle_chatter_bubble_active = False
            self._micro_bubble.dismiss()
        if self._motion_mode in ("idle_peek_in", "idle_peek_hold"):
            if self._peek_edge == "left":
                self._pos_x = float(geom.left() + 8)
            else:
                self._pos_x = float(geom.right() - self.width() - 8 + 1)
            self._pos_y = float(old_dpos.y())
            self.move(round(self._pos_x), round(self._pos_y))
        elif self._motion_mode == "idle_hop_air":
            self._pos_y = float(self._idle_play_ground_y or old_dpos.y())
            self._vel_y = 0.0
            self.move(round(self._pos_x), round(self._pos_y))
        self._idle_play_act = ""
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        self._landing_squash = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0

    def request_default_anchor(self, anchor: str) -> bool:
        """Walk across the screen to a new default anchor; refuses to interrupt active return/motion."""
        target_anchor = normalize_companion_anchor(anchor)
        if target_anchor == self._default_anchor:
            return False
        if not self.can_change_default_anchor():
            return False

        geom = self._screen_geom()
        old_dpos = self.default_pos()
        if self._motion_mode == "sleeping":
            self._wake_from_sleep()
        elif self._motion_mode.startswith("idle_"):
            self._cancel_idle_play_for_anchor_move(geom, old_dpos)

        self._pos_x = float(self.x())
        self._pos_y = float(self.y())
        self._default_anchor = target_anchor
        self._linger_elapsed = 0.0
        self.reset_idle_play_timer(reset_user_inactivity=True)
        self._walk_mood = (
            CompanionState.WALK_ANNOYED
            if (self._emotion_track == "anger" and self._emotion_tier >= 1)
            else CompanionState.WALK_CALM
        )
        self._set_state(self._walk_mood)
        self._set_motion("anchor_walk")
        return True

    @property
    def is_whiplash_active(self) -> bool:
        return self._whiplash_active

    @property
    def whiplash_variant(self) -> str:
        return self._whiplash_variant

    @property
    def is_peak_emotion(self) -> bool:
        return self._emotion_tier == 3

    def configure_whiplash(
        self,
        root_dir: Path | None = None,
        whip_length_px: int = 255,
        gravity_scale: float = 1.15,
        sfx_enabled: bool = True,
        auto_interval_sec: float = 3.0,
    ) -> None:
        """Apply Whiplash physics, auto-jump interval, and SFX settings."""
        self._whiplash_physics.whip_length_px = max(160.0, min(380.0, float(whip_length_px)))
        self._whiplash_physics.gravity_scale = max(0.4, min(2.5, float(gravity_scale)))
        self._auto_whip.interval_sec = max(1.0, min(15.0, float(auto_interval_sec)))
        if root_dir is not None and Path(root_dir) != self._whiplash_root_dir:
            self._whiplash_root_dir = Path(root_dir)
            self._whiplash_sfx.close()
            self._whiplash_sfx = WhipSfxPlayer(
                self._whiplash_root_dir / "assets" / "sfx" / "whip_crack.mp3",
                enabled=bool(sfx_enabled),
            )
            if self._whiplash_active:
                self._whiplash_sfx.start()
        else:
            self._whiplash_sfx.enabled = bool(sfx_enabled)

    def set_whiplash_active(
        self,
        active: bool,
        variant: str = "manual",
        on_auto_stop: Callable[[], None] | None = None,
    ) -> bool:
        """Toggle Whiplash Mode ('manual' or 'auto_jump') ON/OFF; locks other interactions while active."""
        target = bool(active)
        norm_variant = "auto_jump" if variant == "auto_jump" else "manual"
        if target == self._whiplash_active and (not target or norm_variant == self._whiplash_variant):
            if target and norm_variant == "auto_jump" and on_auto_stop is not None:
                self._on_auto_whip_input_stop = on_auto_stop
            return self._whiplash_active

        geom = self._screen_geom()
        if target:
            if self.is_peak_emotion:
                return False
            self._pressing = False
            self._dragging = False
            self._vel_x = 0.0
            self._vel_y = 0.0
            self._idle_play_act = ""
            self._returning_from_idle_play = False
            self._sleep_on_home = False
            self._idle_chatter_bubble_active = False
            self._zone_react_state = None
            for b in (self._micro_bubble, self._thinking_bubble, self._output_bubble):
                b.dismiss()
            if self._prompt_bubble is not None:
                self._prompt_bubble.dismiss()
            if self._chat_window is not None and self._chat_window.isVisible():
                self._chat_window.hide()

            if self._whiplash_active:
                local_x = self._auto_whip.char_x if self._whiplash_variant == "auto_jump" else self._whiplash_physics.handle_x
                local_y = self._auto_whip.char_y if self._whiplash_variant == "auto_jump" else self._whiplash_physics.handle_y
            else:
                center_x = self._pos_x + COMPANION_SIZE / 2.0
                center_y = self._pos_y + COMPANION_SIZE / 2.0
                local_x = max(120.0, min(float(geom.width() - 120), center_x - float(geom.left())))
                local_y = max(120.0, min(float(geom.height() - 150), center_y - float(geom.top())))

            self._whiplash_active = True
            self._whiplash_variant = norm_variant
            self._on_auto_whip_input_stop = on_auto_stop if norm_variant == "auto_jump" else None
            self._set_motion("idle")
            self._set_state(self._resting_state())
            self.setFixedSize(geom.size())
            self.move(geom.topLeft())

            if norm_variant == "auto_jump":
                self._whiplash_physics.end_drag()
                self._auto_whip.start(
                    local_x,
                    local_y,
                    float(geom.width()),
                    float(geom.height()),
                    self._whiplash_physics,
                )
                self._auto_whip_pose = build_pose_for_state(CompanionState.IDLE, facing=-1)
            else:
                self._auto_whip.stop(self._whiplash_physics)
                self._auto_whip_pose = None
                self._whiplash_physics.reset_at(local_x, local_y)

            self._whiplash_sfx.start()
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.show()
            self.raise_()
            self.update()
            return True

        was_auto = self._whiplash_variant == "auto_jump"
        last_x = self._auto_whip.char_x if was_auto else self._whiplash_physics.handle_x
        last_y = self._auto_whip.char_y if was_auto else self._whiplash_physics.handle_y
        global_hx = geom.left() + last_x - COMPANION_SIZE / 2.0
        global_hy = geom.top() + last_y - COMPANION_SIZE / 2.0
        restored = self._clamp_to_screen(QPoint(round(global_hx), round(global_hy)), geom)

        self._whiplash_active = False
        self._whiplash_variant = "manual"
        self._on_auto_whip_input_stop = None
        self._auto_whip.stop(self._whiplash_physics)
        self._auto_whip_pose = None
        self._whiplash_physics.end_drag()
        self.setFixedSize(COMPANION_SIZE, COMPANION_SIZE)
        self._pos_x = float(restored.x())
        self._pos_y = float(restored.y())
        self.move(restored)
        self._set_motion("idle")
        self._set_state(self._resting_state())
        self.reset_idle_play_timer()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.reposition_anchored_windows()
        self.show()
        self.raise_()
        self.update()
        return False

    def spawn_at_default(self, show_now: bool = True) -> None:
        pos = self.default_pos()
        self._pos_x = float(pos.x())
        self._pos_y = float(pos.y())
        self.move(pos)
        self._set_state(CompanionState.IDLE)
        self._motion_mode = "idle"
        self.reset_idle_play_timer()
        if show_now:
            self.show()
            self.raise_()

    def _pick_idle_delay(self) -> float:
        lo = max(1.0, float(min(self._idle_play_min_sec, self._idle_play_max_sec)))
        hi = max(lo, float(max(self._idle_play_min_sec, self._idle_play_max_sec)))
        return random.uniform(lo, hi)

    def reset_idle_play_timer(self, reset_user_inactivity: bool = True) -> None:
        """Reset inactivity countdowns and pick a fresh randomized idle-play interval."""
        self._inactivity_elapsed = 0.0
        self._next_idle_play_delay = self._pick_idle_delay()
        if reset_user_inactivity:
            self._user_inactivity_elapsed = 0.0

    def configure_idle_play(
        self,
        enabled: bool = True,
        min_seconds: float = IDLE_PLAY_MIN_SEC,
        max_seconds: float = IDLE_PLAY_MAX_SEC,
        sleep_enabled: bool = True,
        sleep_after_seconds: float = SLEEP_AFTER_SEC,
        suppressed_fn: Callable[[], bool] | None = None,
    ) -> None:
        """Configure Desktop Companion idle-play and auto-sleep settings."""
        self._idle_play_enabled = bool(enabled)
        self._idle_play_min_sec = max(1.0, float(min_seconds))
        self._idle_play_max_sec = max(self._idle_play_min_sec, float(max_seconds))
        self._sleep_enabled = bool(sleep_enabled)
        self._sleep_after_seconds = max(1.0, float(sleep_after_seconds))
        if suppressed_fn is not None:
            self._idle_play_suppressed_fn = suppressed_fn
        self.reset_idle_play_timer()

    def _enter_sleep(self) -> None:
        self._idle_chatter_bubble_active = False
        self._micro_bubble.dismiss()
        self._idle_play_act = ""
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        self._landing_squash = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._facing = 1
        self._walk_mood = CompanionState.WALK_CALM
        self._set_state(CompanionState.SLEEPING)
        self._set_motion("sleeping")

    def _wake_from_sleep(self) -> None:
        self.reset_idle_play_timer(reset_user_inactivity=True)
        self._set_state(CompanionState.IDLE)
        self._set_motion("idle")

    def _is_idle_play_suppressed(self) -> bool:
        if self._idle_play_suppressed_fn is None:
            return False
        try:
            return bool(self._idle_play_suppressed_fn())
        except Exception:
            return False

    def _resting_state(self) -> CompanionState:
        """Return the base resting state corresponding to current emotion track & tier."""
        if self._emotion_tier == 1:
            return CompanionState.SAD_T1 if self._emotion_track == "sad" else CompanionState.ANNOYED_T1
        if self._emotion_tier == 2:
            return CompanionState.SAD_T2 if self._emotion_track == "sad" else CompanionState.ANGRY_T2
        return CompanionState.IDLE

    def _reset_emotion(self) -> None:
        self._emotion_track = "none"
        self._emotion_tier = 0
        self._emotion_points = 0
        self._emotion_timer = 0.0
        self._peak_phase = ""
        self._peak_timer = 0.0
        self._zone_react_state = None
        self._soothed_until = 0.0
        self._emit_expression()

    def _trigger_zone_react(self, state: CompanionState, duration_sec: float = ZONE_REACT_DURATION_SEC) -> None:
        self._zone_react_state = state
        self._zone_react_until = time.monotonic() + duration_sec
        self._emit_expression()
        self.update()

    def current_badge_expression(self) -> str:
        """Return the compact expression key shown on anchored header visor badges."""
        now = time.monotonic()
        if self._emotion_tier == 3:
            if self._emotion_track == "anger":
                return "rage"
            if self._state == CompanionState.CRY_MEDIUM:
                return "cry_medium"
            return "cry_loud"

        soothed = self._emotion_tier in (1, 2) and now < self._soothed_until
        suffix = "_soothed" if soothed else ""

        if self._emotion_tier == 2 and self._emotion_track in ("anger", "sad"):
            base = "angry_t2" if self._emotion_track == "anger" else "sad_t2"
            return base + suffix
        if self._emotion_tier == 1 and self._emotion_track in ("anger", "sad"):
            if self._state == CompanionState.THINKING:
                return "thinking"
            if self._state == CompanionState.SPEAKING:
                return "speaking"
            base = "annoyed_t1" if self._emotion_track == "anger" else "sad_t1"
            return base + suffix

        display = (
            self._zone_react_state
            if (self._zone_react_state is not None and now < self._zone_react_until)
            else self._state
        )
        mapping = {
            CompanionState.SLEEPING: "sleeping",
            CompanionState.THINKING: "thinking",
            CompanionState.SPEAKING: "speaking",
            CompanionState.HEAD_PAT: "head_pat",
            CompanionState.TAP_REACT: "tap_react",
            CompanionState.EYE_POKE: "eye_poke",
            CompanionState.DIZZY: "dizzy",
            CompanionState.FALL_FLAT: "dizzy",
            CompanionState.CHEEK_PINCH_L: "cheek_pinch",
            CompanionState.CHEEK_PINCH_R: "cheek_pinch",
            CompanionState.SURPRISED: "surprised",
            CompanionState.CRYING: "cry_loud",
            CompanionState.PEEK_ANNOYED: "annoyed_t1",
            CompanionState.WALK_ANNOYED: "annoyed_t1",
            CompanionState.CLIMB_SAD: "sad_t1",
            CompanionState.ANNOYED_T1: "annoyed_t1",
            CompanionState.ANGRY_T2: "angry_t2",
            CompanionState.RAGE: "rage",
            CompanionState.SAD_T1: "sad_t1",
            CompanionState.SAD_T2: "sad_t2",
            CompanionState.CRY_LOUD: "cry_loud",
            CompanionState.CRY_MEDIUM: "cry_medium",
        }
        return mapping.get(display, "normal")

    def _emit_expression(self) -> None:
        expr = self.current_badge_expression()
        if hasattr(self._output_bubble, "_visor_badge"):
            self._output_bubble._visor_badge.set_expression(expr)
        if self._prompt_bubble is not None and hasattr(self._prompt_bubble, "_visor_badge"):
            self._prompt_bubble._visor_badge.set_expression(expr)
        if self._chat_window is not None and hasattr(self._chat_window, "_visor_badge"):
            self._chat_window._visor_badge.set_expression(expr)
        if expr != self._last_badge_expression:
            self._last_badge_expression = expr
            self.expression_changed.emit(expr)

    def _pick_tap_message(self) -> str:
        if self._emotion_tier == 1 and self._emotion_track == "anger":
            pool = ("Apaan sih?", "Jangan iseng dong.", "Hmm...", "Awas ya.")
        elif self._emotion_tier >= 2 and self._emotion_track == "anger":
            pool = ("APASIH?!", "STOP!", "Lagi gak mood!", "😡")
        elif self._emotion_tier == 1 and self._emotion_track == "sad":
            pool = ("Hiks...", "Kenapa gitu sih...", "Jangan ganggu dulu...")
        elif self._emotion_tier >= 2 and self._emotion_track == "sad":
            pool = ("Jahat...", "Jangan sentuh dulu...", "Hiks... 🥺", "Pergi sana...")
        else:
            pool = ("Siap", "Ada yang perlu dicek?", "Tekan shortcut untuk analisis")
        return pool[self._tap_counter % len(pool)]

    def _apply_disturbance(self, points: int, preferred_track: str = "anger") -> None:
        """Escalate emotion points without interrupting active cycle; enter Peak at >= 33 pts."""
        if self._emotion_tier == 3:
            return

        if self._emotion_track == "sad":
            track = "sad"
        elif self._emotion_track == "anger":
            track = "anger"
        else:
            track = preferred_track

        self._emotion_track = track
        self._emotion_points = max(0, self._emotion_points + points)

        if self._emotion_points >= EMOTION_PEAK_POINTS:
            if track == "sad":
                self._start_sad_peak()
            else:
                self._start_rage_peak()
            return

        if self._emotion_points >= EMOTION_T2_POINTS:
            self._emotion_tier = 2
            self._emotion_timer = EMOTION_T2_DECAY_SEC
        elif self._emotion_points >= EMOTION_T1_POINTS:
            self._emotion_tier = 1
            self._emotion_timer = EMOTION_T1_DECAY_SEC
        else:
            self._emotion_tier = 0
            self._emotion_timer = 0.0

        if self._motion_mode == "idle":
            self._set_state(self._resting_state())
        elif self._motion_mode == "walk_home" and track == "anger" and self._emotion_tier >= 2:
            self._walk_mood = CompanionState.WALK_ANNOYED
        self._emit_expression()
        self.update()

    def _start_rage_peak(self) -> None:
        geom = self._screen_geom()
        dpos = self.default_pos()
        self._emotion_track = "anger"
        self._emotion_tier = 3
        self._emotion_points = EMOTION_PEAK_POINTS
        self._emotion_timer = 0.0
        self._pressing = False
        self._dragging = False
        self._zone_react_state = None
        self._idle_play_act = ""
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        self._idle_chatter_bubble_active = False
        clamped = self._clamp_to_screen(self.pos(), geom)
        self._pos_x = float(clamped.x())
        self._pos_y = float(clamped.y())
        self.move(clamped)
        self._set_state(CompanionState.RAGE)
        self._micro_bubble.show_message(
            random.choice(("GRRR!!", "AWAS!!", "😡🔥")),
            self.visual_anchor_rect(),
            duration_ms=1500,
        )
        if (self.pos() - dpos).manhattanLength() > 4:
            self._peak_phase = "rage_walk"
            self._peak_timer = RAGE_DEFAULT_COOLDOWN_SEC
        else:
            self._peak_phase = "rage_default"
            self._peak_timer = RAGE_DEFAULT_COOLDOWN_SEC
        self._set_motion("peak_rage")

    def _start_sad_peak(self) -> None:
        geom = self._screen_geom()
        dpos = self.default_pos()
        self._emotion_track = "sad"
        self._emotion_tier = 3
        self._emotion_points = EMOTION_PEAK_POINTS
        self._emotion_timer = 0.0
        self._pressing = False
        self._dragging = False
        self._zone_react_state = None
        self._idle_play_act = ""
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        self._idle_chatter_bubble_active = False
        clamped = self._clamp_to_screen(self.pos(), geom)
        self._pos_x = float(clamped.x())
        self._pos_y = float(clamped.y())
        self.move(clamped)

        center_x = self._pos_x + self.width() / 2.0
        dist_left = abs(center_x - geom.left())
        dist_right = abs(geom.right() - center_x)
        self._sad_hide_edge = "left" if dist_left <= dist_right else "right"
        edge_x = (
            float(geom.left() + 8)
            if self._sad_hide_edge == "left"
            else float(geom.right() - self.width() - 8 + 1)
        )
        self._idle_play_target = QPoint(round(edge_x), dpos.y())
        self._peak_phase = "sad_run_hide"
        self._peak_timer = SAD_HIDE_SEC
        self._set_state(CompanionState.CRY_LOUD)
        self._set_motion("peak_sad")
        self._micro_bubble.show_message(
            random.choice(("Huaaa... 😭", "Jahat!!", "Hiks... 🥺")),
            self.visual_anchor_rect(),
            duration_ms=1500,
        )

    def _perform_head_pat(self) -> None:
        """Handle petting on head zone: happy when calm, gentle soothing collab when upset (no bubble)."""
        if self._emotion_tier == 3:
            return
        if self._emotion_tier == 0:
            self._trigger_zone_react(CompanionState.HEAD_PAT, duration_sec=0.55)
            return

        # Keep active anger/sadness expression intact while softly soothing her
        self._soothed_until = time.monotonic() + 0.65
        if self._emotion_tier == 2:
            self._emotion_timer -= EMOTION_PAT_REDUCE_T2_SEC
            if self._emotion_timer <= 0.0:
                self._emotion_tier = 1
                self._emotion_points = 13
                self._emotion_timer = EMOTION_T1_DECAY_SEC
                if self._motion_mode == "idle":
                    self._set_state(self._resting_state())
        elif self._emotion_tier == 1:
            self._emotion_timer -= EMOTION_PAT_REDUCE_T1_SEC
            if self._emotion_timer <= 0.0:
                self._reset_emotion()
                if self._motion_mode == "idle":
                    self._set_state(CompanionState.IDLE)
        self._emit_expression()
        self.update()

    def _handle_eye_poke(self) -> None:
        if self._emotion_tier == 3:
            return
        self._trigger_zone_react(CompanionState.EYE_POKE, duration_sec=0.48)
        self._apply_disturbance(1, preferred_track="anger")
        if self._emotion_tier < 3:
            self._micro_bubble.show_message(
                "Aduh!" if self._emotion_tier == 0 else self._pick_tap_message(),
                self.visual_anchor_rect(),
                duration_ms=1200,
            )

    def _handle_cheek_pinch(self, side: str) -> None:
        if self._emotion_tier == 3:
            return
        react = CompanionState.CHEEK_PINCH_L if side == "left" else CompanionState.CHEEK_PINCH_R
        self._trigger_zone_react(react, duration_sec=0.50)
        self._apply_disturbance(1, preferred_track="anger")
        if self._emotion_tier < 3:
            msg = "Pipiku..." if self._emotion_tier == 0 else self._pick_tap_message()
            self._micro_bubble.show_message(msg, self.visual_anchor_rect(), duration_ms=1200)

    def _handle_torso_tap(self) -> None:
        if self._emotion_tier == 3:
            return
        self._output_bubble.dismiss()
        self._tap_counter += 1
        if self._woke_from_sleep_on_press:
            self._woke_from_sleep_on_press = False
            msg = "Mmm... sudah bangun! Siap bantu."
        else:
            msg = self._pick_tap_message()
        if self._motion_mode == "idle":
            self._set_state(CompanionState.TAP_REACT)
            self._set_motion("tap_pause")
        else:
            self._trigger_zone_react(CompanionState.TAP_REACT, duration_sec=0.55)
        self._micro_bubble.show_message(msg, self.visual_anchor_rect(), duration_ms=1500)

    def _step_emotion_timers(self, dt: float) -> None:
        if self._emotion_tier == 2:
            self._emotion_timer -= dt
            if self._emotion_timer <= 0.0:
                self._emotion_tier = 1
                self._emotion_points = 13
                self._emotion_timer = EMOTION_T1_DECAY_SEC
                if self._motion_mode == "idle":
                    self._set_state(self._resting_state())
                self._emit_expression()
        elif self._emotion_tier == 1:
            self._emotion_timer -= dt
            if self._emotion_timer <= 0.0:
                self._reset_emotion()
                if self._motion_mode == "idle":
                    self._set_state(CompanionState.IDLE)

    def _set_state(self, new_state: CompanionState) -> None:
        if self._state != new_state:
            self._state = new_state
            self._state_started_at = time.monotonic()
            self._emit_expression()
            self.update()

    def _set_motion(self, mode: str) -> None:
        self._motion_mode = mode
        self._phase_started_at = time.monotonic()

    def has_blocking_ui(self) -> bool:
        """Return True if any anchored bubble or Quick Chat is visible or hovered."""
        for b in (self._micro_bubble, self._thinking_bubble, self._output_bubble):
            if b is self._micro_bubble and self._idle_chatter_bubble_active and not b.is_hovered():
                continue
            if b.isVisible() or b.is_hovered():
                return True
        if self._prompt_bubble is not None and (self._prompt_bubble.isVisible() or self._prompt_bubble.is_hovered()):
            return True
        if self._chat_window is not None and self._chat_window.isVisible():
            return True
        return False

    def visual_anchor_rect(self) -> QRect:
        """Tight screen rect around the visible Capsule Bot silhouette inside the 96x96 canvas."""
        return QRect(self.x() + 20, self.y() + 18, 56, 62)

    def reposition_anchored_windows(self) -> None:
        """Move any open anchored bubbles and Quick Chat to follow the companion."""
        rect = self.visual_anchor_rect()
        for b in (self._micro_bubble, self._thinking_bubble, self._output_bubble):
            if b.isVisible():
                b.anchor_to(rect)
        if self._prompt_bubble is not None and self._prompt_bubble.isVisible():
            self._prompt_bubble.anchor_to(rect)
        if self._chat_window is not None and self._chat_window.isVisible():
            self._chat_window.anchor_to_rect(rect)

    def interrupt_for_shortcut(self) -> None:
        """Cancel any off-screen/return animation and snap cleanly to default position."""
        if self._whiplash_active:
            return
        self.reset_idle_play_timer()
        if self._emotion_tier == 1:
            self._reset_emotion()
        elif self._emotion_tier == 3:
            # Peak cycles (Rage / Crying-Hide) cannot be interrupted by shortcuts
            return

        if self._motion_mode == "idle" and self.pos() == self.default_pos():
            self._set_state(self._resting_state())
            return
        self._pressing = False
        self._dragging = False
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._landing_squash = 0.0
        self._shake_detector.reset()
        self._idle_play_act = ""
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        self._idle_chatter_bubble_active = False
        self._zone_react_state = None
        self._micro_bubble.dismiss()
        pos = self.default_pos()
        self._pos_x = float(pos.x())
        self._pos_y = float(pos.y())
        self.move(pos)
        self._motion_mode = "idle"
        self._linger_elapsed = 0.0
        self._set_state(self._resting_state())
        self.show()
        self.raise_()
        self.reposition_anchored_windows()

    def set_thinking(self, thinking: bool, label: str = "...") -> None:
        """Enter or leave thinking state with the compact '...' bubble."""
        if self._whiplash_active:
            return
        if thinking:
            self.interrupt_for_shortcut()
            self._output_bubble.dismiss()
            self._micro_bubble.dismiss()
            if self._emotion_tier < 3:
                self._set_state(CompanionState.THINKING)
            self._thinking_bubble.show_thinking(self.visual_anchor_rect(), label=label)
        else:
            self._thinking_bubble.dismiss()
            if self._state == CompanionState.THINKING:
                self._set_state(self._resting_state())

    def show_output_bubble(
        self,
        title: str,
        summary: str,
        mode: OperatingMode = OperatingMode.READ_ONLY,
        full_text: str = "",
        show_actions_row: bool = True,
        on_detail: Callable[[], None] | None = None,
        action_count: int = 0,
        on_run: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        duration_ms: int | None = None,
    ) -> None:
        """Stop thinking, enter speaking briefly, and display the anchored output bubble."""
        if self._whiplash_active:
            return
        self.interrupt_for_shortcut()
        self._thinking_bubble.dismiss()
        self._micro_bubble.dismiss()
        if self._emotion_tier < 3:
            self._set_state(CompanionState.SPEAKING)
        self._output_bubble.show_output(
            title=title,
            summary=summary,
            anchor_rect=self.visual_anchor_rect(),
            mode=mode,
            full_text=full_text,
            show_actions_row=show_actions_row,
            on_detail=on_detail,
            action_count=action_count,
            on_run=on_run,
            on_cancel=on_cancel,
            duration_ms=duration_ms,
        )
        QTimer.singleShot(1600, self._finish_speaking_pose)
        self._emit_expression()

    def _finish_speaking_pose(self) -> None:
        if self._state == CompanionState.SPEAKING and self._motion_mode == "idle":
            self._set_state(self._resting_state())

    def open_prompt_bubble(self, mode: OperatingMode, on_submit: Callable[[str], None]) -> CompanionPromptBubble:
        """Open the anchored Quick Prompt input bubble next to the companion."""
        if self._whiplash_active:
            if self._prompt_bubble is None:
                self._prompt_bubble = CompanionPromptBubble(mode=mode, on_submit=on_submit)
                self._prompt_bubble.closed.connect(self._on_bubble_closed)
            return self._prompt_bubble
        self.interrupt_for_shortcut()
        self._output_bubble.dismiss()
        self._micro_bubble.dismiss()
        if self._prompt_bubble is None:
            self._prompt_bubble = CompanionPromptBubble(mode=mode, on_submit=on_submit)
            self._prompt_bubble.closed.connect(self._on_bubble_closed)
        else:
            self._prompt_bubble._on_submit = on_submit
        self._prompt_bubble._visor_badge.set_expression(self.current_badge_expression())
        self._prompt_bubble.open_for_anchor(mode=mode, anchor_rect=self.visual_anchor_rect())
        return self._prompt_bubble

    def attach_quick_chat(self, chat_window: QuickChatWindow) -> None:
        """Attach QuickChatWindow so it anchors to the companion and follows drags."""
        if self._chat_window is chat_window:
            return
        self._chat_window = chat_window
        chat_window.busy_changed.connect(self._on_chat_busy_changed)
        chat_window.visibility_changed.connect(self._on_chat_visibility_changed)
        if hasattr(chat_window, "_visor_badge"):
            chat_window._visor_badge.set_expression(self.current_badge_expression())

    def _on_chat_busy_changed(self, busy: bool) -> None:
        if self._emotion_tier == 3:
            return
        if busy:
            self._set_state(CompanionState.THINKING)
        elif self._state == CompanionState.THINKING:
            self._set_state(self._resting_state())

    def _on_chat_visibility_changed(self, visible: bool) -> None:
        self.reset_idle_play_timer()
        if visible:
            self.interrupt_for_shortcut()
            if self._chat_window is not None:
                self._chat_window.anchor_to_rect(self.visual_anchor_rect())
        else:
            self._linger_elapsed = 0.0

    def _on_bubble_closed(self) -> None:
        self._linger_elapsed = 0.0
        self._idle_chatter_bubble_active = False
        self.reset_idle_play_timer(reset_user_inactivity=False)

    def shutdown(self) -> None:
        """Stop timers and hide companion plus all anchored bubbles on the GUI thread."""
        self._tick_timer.stop()
        self._whiplash_sfx.close()
        for b in (self._micro_bubble, self._thinking_bubble, self._output_bubble):
            b.dismiss()
            b.hide()
            b.close()
            b.deleteLater()
        if self._prompt_bubble is not None:
            self._prompt_bubble.dismiss()
            self._prompt_bubble.hide()
            self._prompt_bubble.close()
            self._prompt_bubble.deleteLater()
        if self._chat_window is not None:
            self._chat_window.clear_anchor()
        self.hide()
        self.close()
        self.deleteLater()

    def _compute_drag_velocity(self, now: float | None = None) -> tuple[float, float]:
        ref = now if now is not None else time.monotonic()
        cutoff = ref - 0.11
        recent = [(t, p) for (t, p) in self._drag_history if t >= cutoff]
        if len(recent) < 2:
            return (0.0, 0.0)
        t0, p0 = recent[0]
        t1, p1 = recent[-1]
        dt = t1 - t0
        if dt < 0.012:
            return (0.0, 0.0)
        return ((p1.x() - p0.x()) / dt, (p1.y() - p0.y()) / dt)

    def _start_throw(self, direction: str, vx: float, vy: float) -> None:
        self._throw_dir = direction
        self._pos_x = float(self.x())
        self._pos_y = float(self.y())
        if direction == "left":
            self._vel_x = max(-2200.0, min(vx, -1150.0))
            self._vel_y = max(-650.0, min(650.0, vy * 0.45))
        elif direction == "right":
            self._vel_x = min(2200.0, max(vx, 1150.0))
            self._vel_y = max(-650.0, min(650.0, vy * 0.45))
        elif direction == "up":
            self._vel_x = max(-600.0, min(600.0, vx * 0.4))
            self._vel_y = max(-2200.0, min(vy, -1150.0))
        else:
            self._vel_x = max(-600.0, min(600.0, vx * 0.4))
            self._vel_y = min(2200.0, max(vy, 1150.0))
        self._set_state(CompanionState.SURPRISED)
        self._set_motion("throw_fly")

    def _begin_ground_or_drop(self, dpos: QPoint) -> None:
        """If above ground level, fall under gravity first before lingering/walking home."""
        ground_y = dpos.y()
        if self._pos_y < float(ground_y - 6):
            self._vel_x = 0.0
            self._vel_y = 60.0
            self._landing_squash = 0.0
            drop_dist = float(ground_y) - self._pos_y
            self._set_state(CompanionState.SURPRISED if drop_dist > 85.0 else self._resting_state())
            self._set_motion("gravity_drop")
        else:
            self._pos_y = float(ground_y)
            self.move(round(self._pos_x), round(self._pos_y))
            self.reposition_anchored_windows()
            self._linger_elapsed = 0.0
            self._walk_mood = CompanionState.WALK_CALM
            self._set_state(self._resting_state())
            self._set_motion("idle")

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._whiplash_active:
            if self._whiplash_variant == "auto_jump":
                cb = self._on_auto_whip_input_stop
                if cb is not None:
                    cb()
                else:
                    self.set_whiplash_active(False)
                event.accept()
                return
            if event.button() == Qt.MouseButton.LeftButton:
                pos = event.position()
                if self._whiplash_physics.hit_test_handle(pos.x(), pos.y()):
                    self._whiplash_physics.begin_drag(pos.x(), pos.y())
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._emotion_tier == 3:
                self.setCursor(Qt.CursorShape.ArrowCursor)
                event.accept()
                return

            self._pressing = True
            self._dragging = False
            self._press_zone = classify_companion_zone(event.position().toPoint())
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self.frameGeometry().topLeft()
            self._drag_history.clear()
            self._drag_history.append((time.monotonic(), self._press_global))
            self._pat_last_pos = self._press_global
            self._pat_accum_dist = 0.0
            self._pat_did_rub = False
            self._shake_detector.reset()
            self._linger_elapsed = 0.0
            self._woke_from_sleep_on_press = self._motion_mode == "sleeping"
            self._returning_from_idle_play = False
            self._sleep_on_home = False
            self._idle_chatter_bubble_active = False
            if self._motion_mode == "sleeping":
                self._set_state(CompanionState.IDLE)
                self._set_motion("idle")
            self.reset_idle_play_timer()
            self._idle_play_act = ""
            self._landing_squash = 0.0
            self._vel_x = 0.0
            self._vel_y = 0.0
            if self._press_zone == "bottom":
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._whiplash_active:
            if self._whiplash_variant == "auto_jump":
                self.setCursor(Qt.CursorShape.ArrowCursor)
                event.accept()
                return
            pos = event.position()
            if self._whiplash_physics.dragging and (event.buttons() & Qt.MouseButton.LeftButton):
                hx = max(42.0, min(float(self.width() - 42), float(pos.x())))
                hy = max(42.0, min(float(self.height() - 42), float(pos.y())))
                self._whiplash_physics.move_handle(hx, hy)
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            else:
                over_handle = self._whiplash_physics.hit_test_handle(pos.x(), pos.y())
                self.setCursor(Qt.CursorShape.OpenHandCursor if over_handle else Qt.CursorShape.ArrowCursor)
            event.accept()
            return

        if not self._pressing or not (event.buttons() & Qt.MouseButton.LeftButton):
            if self._emotion_tier == 3:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            else:
                hover_zone = classify_companion_zone(event.position().toPoint())
                self.setCursor(
                    Qt.CursorShape.OpenHandCursor
                    if hover_zone == "bottom"
                    else Qt.CursorShape.PointingHandCursor
                )
            super().mouseMoveEvent(event)
            return

        if self._emotion_tier == 3:
            event.accept()
            return

        gpos = event.globalPosition().toPoint()
        if self._press_zone == "head":
            delta = (gpos - self._pat_last_pos).manhattanLength()
            self._pat_last_pos = gpos
            self._pat_accum_dist += float(delta)
            if self._pat_accum_dist >= PAT_RUB_STEP_PX:
                self._pat_accum_dist = 0.0
                self._pat_did_rub = True
                self._perform_head_pat()
            event.accept()
            return

        if self._press_zone != "bottom":
            # Only bottom body zone can drag/move the character
            event.accept()
            return

        if not self._dragging and (gpos - self._press_global).manhattanLength() >= TAP_DISTANCE_PX:
            self._dragging = True
            self._set_motion("dragging")
            self._set_state(CompanionState.SURPRISED)

        if self._dragging:
            now = time.monotonic()
            self._drag_history.append((now, gpos))
            new_pos = gpos - self._drag_offset
            self._pos_x = float(new_pos.x())
            self._pos_y = float(new_pos.y())
            self.move(new_pos)
            self.reposition_anchored_windows()

            vx, vy = self._compute_drag_velocity(now)
            mood_state = self._shake_detector.feed(now, vx, vy)
            self._set_state(mood_state)

        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._whiplash_active:
            if event.button() == Qt.MouseButton.LeftButton and self._whiplash_physics.dragging:
                self._whiplash_physics.end_drag()
                pos = event.position()
                over_handle = self._whiplash_physics.hit_test_handle(pos.x(), pos.y())
                self.setCursor(Qt.CursorShape.OpenHandCursor if over_handle else Qt.CursorShape.ArrowCursor)
            event.accept()
            return

        if event.button() != Qt.MouseButton.LeftButton or not self._pressing:
            super().mouseReleaseEvent(event)
            return

        self._pressing = False
        hover_zone = classify_companion_zone(event.position().toPoint())
        self.setCursor(
            Qt.CursorShape.ArrowCursor
            if self._emotion_tier == 3
            else (Qt.CursorShape.OpenHandCursor if hover_zone == "bottom" else Qt.CursorShape.PointingHandCursor)
        )

        if self._emotion_tier == 3:
            self._dragging = False
            self._woke_from_sleep_on_press = False
            event.accept()
            return

        if not self._dragging:
            zone = self._press_zone
            if zone == "head":
                if not self._pat_did_rub:
                    self._perform_head_pat()
                self._woke_from_sleep_on_press = False
            elif zone == "eyes":
                self._woke_from_sleep_on_press = False
                self._handle_eye_poke()
            elif zone == "cheek_left":
                self._woke_from_sleep_on_press = False
                self._handle_cheek_pinch("left")
            elif zone == "cheek_right":
                self._woke_from_sleep_on_press = False
                self._handle_cheek_pinch("right")
            else:
                self._handle_torso_tap()
            event.accept()
            return

        self._woke_from_sleep_on_press = False
        self._dragging = False
        now = time.monotonic()
        vx, vy = self._compute_drag_velocity(now)
        geom = self._screen_geom()
        dpos = self.default_pos()

        # If shaken dizzy or crying, rest at current/ground spot before returning
        if self._state in (CompanionState.DIZZY, CompanionState.CRYING):
            was_crying = self._state == CompanionState.CRYING
            clamped = self._clamp_to_screen(self.pos(), geom)
            self._pos_x, self._pos_y = float(clamped.x()), float(clamped.y())
            self.move(clamped)
            self.reposition_anchored_windows()
            if was_crying:
                self._apply_disturbance(
                    EMOTION_T1_POINTS if self._emotion_tier == 0 else 6,
                    preferred_track="sad",
                )
                if self._emotion_tier == 3:
                    event.accept()
                    return
            self._set_motion("cooldown_rest")
            event.accept()
            return

        # Fast throw toward any of the 4 screen edges
        throw_dir = classify_throw(vx, vy, self.pos(), self.size(), geom)
        if throw_dir is not None and not self.has_blocking_ui():
            self._start_throw(throw_dir, vx, vy)
            event.accept()
            return

        # Normal release: clamp horizontally, then fall under gravity if lifted above ground
        clamped = self._clamp_to_screen(self.pos(), geom)
        self._pos_x, self._pos_y = float(clamped.x()), float(clamped.y())
        self.move(clamped)
        self._begin_ground_or_drop(dpos)
        event.accept()

    @staticmethod
    def _clamp_to_screen(pos: QPoint, geom: QRect) -> QPoint:
        x = max(geom.left() + 8, min(pos.x(), geom.right() - COMPANION_SIZE - 8 + 1))
        y = max(geom.top() + 8, min(pos.y(), geom.bottom() - COMPANION_SIZE - 8 + 1))
        return QPoint(x, y)

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, max(0.004, now - self._last_tick_at))
        self._last_tick_at = now

        if self._whiplash_active:
            if self._whiplash_variant == "auto_jump" and self._auto_whip.active:
                self._auto_whip_pose = self._auto_whip.step(
                    dt,
                    float(self.width()),
                    float(self.height()),
                    self._whiplash_physics,
                )
            if self._whiplash_physics.step(dt, float(self.width()), float(self.height()), now=now):
                if self._whiplash_variant == "auto_jump":
                    self._auto_whip.notify_cracked()
                self._whiplash_sfx.play()
            self.update()
            return

        geom = self._screen_geom()
        dpos = self.default_pos()

        self._step_emotion_timers(dt)
        badge_dirty = False
        if self._zone_react_state is not None and now >= self._zone_react_until:
            self._zone_react_state = None
            badge_dirty = True
        if self._soothed_until > 0.0 and now >= self._soothed_until:
            self._soothed_until = 0.0
            badge_dirty = True
        if badge_dirty:
            self._emit_expression()
            self.update()

        if self._motion_mode == "tap_pause":
            if now - self._phase_started_at >= 0.70:
                self._set_state(self._resting_state())
                self._set_motion("idle")

        elif self._motion_mode == "cooldown_rest":
            if now - self._phase_started_at >= COOLDOWN_AFTER_DIZZY_SEC:
                self._begin_ground_or_drop(dpos)

        elif self._motion_mode == "gravity_drop":
            self._vel_y += 2350.0 * dt
            self._pos_y += self._vel_y * dt
            ground_y = float(dpos.y())
            if self._pos_y >= ground_y:
                self._pos_y = ground_y
                self._vel_y = 0.0
                self._landing_squash = 0.65
                self.move(round(self._pos_x), round(self._pos_y))
                self.reposition_anchored_windows()
                self._set_state(CompanionState.TAP_REACT)
                self._set_motion("drop_land")
            else:
                self.move(round(self._pos_x), round(self._pos_y))
                self.reposition_anchored_windows()

        elif self._motion_mode == "drop_land":
            elapsed = now - self._phase_started_at
            self._landing_squash = max(0.0, 0.65 * (1.0 - elapsed / 0.25))
            if elapsed >= 0.28:
                self._landing_squash = 0.0
                self._linger_elapsed = 0.0
                self._walk_mood = CompanionState.WALK_CALM
                self._set_state(self._resting_state())
                self._set_motion("idle")

        elif self._motion_mode == "idle":
            displaced = (self.pos() - dpos).manhattanLength() > 8
            if self.has_blocking_ui() or self._is_idle_play_suppressed():
                self._linger_elapsed = 0.0
                self.reset_idle_play_timer(reset_user_inactivity=True)
            elif displaced and self._state in (
                CompanionState.IDLE,
                CompanionState.ANNOYED_T1,
                CompanionState.ANGRY_T2,
                CompanionState.SAD_T1,
                CompanionState.SAD_T2,
            ):
                self._linger_elapsed += dt
                self._inactivity_elapsed = 0.0
                self._user_inactivity_elapsed = 0.0
                if self._linger_elapsed >= LINGER_BEFORE_WALK_SEC:
                    self._linger_elapsed = 0.0
                    self._walk_mood = (
                        CompanionState.WALK_ANNOYED
                        if (self._emotion_track == "anger" and self._emotion_tier >= 1)
                        else CompanionState.WALK_CALM
                    )
                    self._set_motion("walk_home")
            elif self.isVisible() and self._emotion_tier == 0 and self._state == CompanionState.IDLE:
                self._user_inactivity_elapsed += dt
                if self._sleep_enabled and self._user_inactivity_elapsed >= self._sleep_after_seconds:
                    self._enter_sleep()
                elif self._idle_play_enabled:
                    self._inactivity_elapsed += dt
                    if self._inactivity_elapsed >= self._next_idle_play_delay:
                        self._trigger_random_idle_play(geom, dpos)

        elif self._motion_mode == "sleeping":
            if (
                not self._sleep_enabled
                or not self.isVisible()
                or self.has_blocking_ui()
                or self._is_idle_play_suppressed()
                or self._emotion_tier > 0
            ):
                self._wake_from_sleep()

        elif self._motion_mode == "peak_rage":
            self._step_peak_rage(dt, dpos)

        elif self._motion_mode == "peak_sad":
            self._step_peak_sad(dt, geom, dpos)

        elif self._motion_mode.startswith("idle_"):
            self._step_idle_play(now, dt, geom, dpos)

        elif self._motion_mode == "anchor_walk":
            self._step_anchor_walk(dt, dpos)

        elif self._motion_mode == "walk_home":
            if (
                self.has_blocking_ui()
                and self._walk_mood == CompanionState.WALK_CALM
                and self._emotion_tier == 0
            ):
                self._set_state(self._resting_state())
                self._set_motion("idle")
            else:
                self._step_walk_home(dt, dpos)

        elif self._motion_mode == "throw_fly":
            self._step_throw_fly(dt, geom)

        elif self._motion_mode == "offscreen_pause":
            if now - self._phase_started_at >= OFFSCREEN_PAUSE_SEC:
                self._begin_edge_recovery(geom, dpos)

        elif self._motion_mode == "edge_peek_in":
            progress = min(1.0, (now - self._phase_started_at) / 0.42)
            eased = 1.0 - (1.0 - progress) ** 3
            self._pos_x = self._peek_start_x + (self._peek_target_x - self._peek_start_x) * eased
            self.move(round(self._pos_x), round(self._pos_y))
            if progress >= 1.0:
                self._set_motion("edge_peek")

        elif self._motion_mode == "edge_peek":
            if now - self._phase_started_at >= 1.65:
                if self._peek_edge == "left":
                    self._pos_x = float(geom.left() + 8)
                else:
                    self._pos_x = float(geom.right() - self.width() - 8 + 1)
                self.move(round(self._pos_x), round(self._pos_y))
                self._walk_mood = CompanionState.WALK_ANNOYED
                self._set_motion("walk_home")

        elif self._motion_mode == "edge_climb":
            progress = min(1.0, (now - self._phase_started_at) / 2.20)
            # Smooth ease-in-out climb
            eased = 0.5 - 0.5 * math.cos(progress * math.pi)
            self._pos_y = self._climb_start_y + (self._climb_target_y - self._climb_start_y) * eased
            self.move(round(self._pos_x), round(self._pos_y))
            if progress >= 1.0:
                self._set_motion("climb_pause")

        elif self._motion_mode == "climb_pause":
            if now - self._phase_started_at >= 0.45:
                self._walk_mood = CompanionState.WALK_ANNOYED
                self._set_motion("walk_home")

        elif self._motion_mode == "meteor_fall":
            self._vel_y += 2400.0 * dt
            self._pos_y += self._vel_y * dt
            if self._pos_y >= dpos.y():
                self._pos_y = float(dpos.y())
                self._vel_y = 0.0
                self._landing_squash = 1.0
                self.move(round(self._pos_x), round(self._pos_y))
                self._set_motion("meteor_land")
            else:
                self.move(round(self._pos_x), round(self._pos_y))

        elif self._motion_mode == "meteor_land":
            elapsed = now - self._phase_started_at
            self._landing_squash = max(0.0, 1.0 - elapsed / 0.38)
            if elapsed >= 1.10:
                self._landing_squash = 0.0
                if abs(self._pos_x - dpos.x()) > 8:
                    self._walk_mood = CompanionState.WALK_ANNOYED
                    self._set_motion("walk_home")
                else:
                    self._pos_x = float(dpos.x())
                    self._pos_y = float(dpos.y())
                    self.move(dpos)
                    self._set_state(CompanionState.IDLE)
                    self._set_motion("idle")

        self.update()

    def _finish_idle_play(self) -> None:
        self._idle_play_act = ""
        self._returning_from_idle_play = False
        self._sleep_on_home = False
        if self._idle_chatter_bubble_active:
            self._idle_chatter_bubble_active = False
            self._micro_bubble.dismiss()
        self._landing_squash = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._facing = 1
        self._walk_mood = CompanionState.WALK_CALM
        self.reset_idle_play_timer(reset_user_inactivity=False)
        if (
            self._sleep_enabled
            and self._user_inactivity_elapsed >= self._sleep_after_seconds
            and not self._is_idle_play_suppressed()
            and not self.has_blocking_ui()
        ):
            self._enter_sleep()
            return
        self._set_state(CompanionState.IDLE)
        self._set_motion("idle")

    def _trigger_random_idle_play(
        self,
        geom: QRect,
        dpos: QPoint,
        act_name: str | None = None,
    ) -> str:
        """Start one randomized playful idle behavior to relieve boredom."""
        if act_name is None:
            pool = [act for act in IDLE_PLAY_ACTS if act != self._last_idle_act] or list(IDLE_PLAY_ACTS)
            act = random.choice(pool)
        else:
            act = act_name

        self._last_idle_act = act
        self._idle_play_act = act
        self._inactivity_elapsed = 0.0
        self._pos_x = float(self.x())
        self._pos_y = float(self.y())

        if act == "wander_stroll":
            if self._default_anchor == "bottom_left":
                max_x = geom.right() - self.width() - 24
                max_offset = max(90, min(460, max_x - dpos.x()))
                min_offset = min(140, max_offset)
                offset = random.randint(min_offset, max_offset)
                target_x = min(max_x, dpos.x() + offset)
            else:
                min_x = geom.left() + 24
                max_offset = max(90, min(460, dpos.x() - min_x))
                min_offset = min(140, max_offset)
                offset = random.randint(min_offset, max_offset)
                target_x = max(min_x, dpos.x() - offset)
            self._idle_play_target = QPoint(target_x, dpos.y())
            self._idle_play_step = 0
            self._set_state(CompanionState.WALK_CALM)
            self._set_motion("idle_wander_walk")
        elif act == "happy_bounce":
            self._idle_play_hops_left = random.randint(2, 3)
            self._idle_play_ground_y = float(dpos.y())
            self._vel_y = -320.0
            self._set_state(CompanionState.TAP_REACT)
            self._set_motion("idle_hop_air")
        elif act == "daydream_aha":
            self._idle_play_pause_sec = random.uniform(2.2, 3.0)
            self._set_state(CompanionState.THINKING)
            self._set_motion("idle_daydream")
        elif act == "edge_peekaboo":
            if self._default_anchor == "bottom_left":
                edge_x = min(dpos.x(), geom.left() + 8)
            else:
                edge_x = max(dpos.x(), geom.right() - self.width() - 8 + 1)
            self._idle_play_target = QPoint(edge_x, dpos.y())
            self._set_state(CompanionState.WALK_CALM)
            self._set_motion("idle_peek_walk_out")
        elif act == "spin_and_dizzy":
            self._idle_play_wiggles_left = 6
            self._facing = -1
            self._set_state(CompanionState.WALK_CALM)
            self._set_motion("idle_spin_wiggle")
        else:
            # curious_chatter
            lines = [ln for ln in IDLE_CHATTER_LINES if ln != self._last_chatter_line] or list(IDLE_CHATTER_LINES)
            line = random.choice(lines)
            self._last_chatter_line = line
            self._idle_play_pause_sec = 2.0
            self._set_state(CompanionState.SPEAKING)
            self._set_motion("idle_chatter")
            self._idle_chatter_bubble_active = True
            self._micro_bubble.show_message(line, self.visual_anchor_rect(), duration_ms=2100)

        return act

    def _step_idle_play(self, now: float, dt: float, geom: QRect, dpos: QPoint) -> None:
        if self._is_idle_play_suppressed():
            self._micro_bubble.dismiss()
            if (self.pos() - dpos).manhattanLength() > 8:
                self._idle_play_act = ""
                self._returning_from_idle_play = False
                self._sleep_on_home = False
                self._walk_mood = CompanionState.WALK_CALM
                self._set_motion("walk_home")
            else:
                self._finish_idle_play()
            return

        self._user_inactivity_elapsed += dt
        if (
            self._sleep_enabled
            and self._user_inactivity_elapsed >= self._sleep_after_seconds
            and self._motion_mode != "idle_hop_air"
        ):
            self._micro_bubble.dismiss()
            if self._motion_mode in ("idle_peek_in", "idle_peek_hold"):
                if self._peek_edge == "left":
                    self._pos_x = float(geom.left() + 8)
                else:
                    self._pos_x = float(geom.right() - self.width() - 8 + 1)
                self.move(round(self._pos_x), round(self._pos_y))
            if (self.pos() - dpos).manhattanLength() > 8:
                self._idle_play_act = ""
                self._returning_from_idle_play = True
                self._sleep_on_home = True
                self._walk_mood = CompanionState.WALK_CALM
                self._set_motion("walk_home")
            else:
                self._enter_sleep()
            return

        elapsed = now - self._phase_started_at

        if self._motion_mode == "idle_wander_walk":
            if self._step_walk_to(dt, self._idle_play_target, speed=78.0, state=CompanionState.WALK_CALM):
                self._idle_play_pause_sec = random.uniform(1.4, 2.3)
                self._idle_play_pause_state = random.choice((CompanionState.IDLE, CompanionState.THINKING))
                self._facing = 1
                self._set_state(self._idle_play_pause_state)
                self._set_motion("idle_wander_pause")

        elif self._motion_mode == "idle_wander_pause":
            if elapsed >= self._idle_play_pause_sec:
                if self._idle_play_step == 0 and random.random() < 0.45:
                    self._idle_play_step = 1
                    if self._default_anchor == "bottom_left":
                        min_x = dpos.x() + 40
                        max_x = max(min_x, geom.right() - self.width() - 24)
                    else:
                        min_x = geom.left() + 24
                        max_x = max(min_x, dpos.x() - 40)
                    next_x = random.randint(min_x, max_x)
                    self._idle_play_target = QPoint(next_x, dpos.y())
                    self._set_state(CompanionState.WALK_CALM)
                    self._set_motion("idle_wander_walk")
                else:
                    self._idle_play_act = ""
                    self._returning_from_idle_play = True
                    self._walk_mood = CompanionState.WALK_CALM
                    self._set_motion("walk_home")

        elif self._motion_mode == "idle_hop_air":
            self._vel_y += 2200.0 * dt
            self._pos_y += self._vel_y * dt
            if self._pos_y >= self._idle_play_ground_y:
                self._pos_y = self._idle_play_ground_y
                self._vel_y = 0.0
                self._landing_squash = 0.55
                self.move(round(self._pos_x), round(self._pos_y))
                self._idle_play_hops_left -= 1
                self._set_motion("idle_hop_land")
            else:
                self.move(round(self._pos_x), round(self._pos_y))

        elif self._motion_mode == "idle_hop_land":
            self._landing_squash = max(0.0, 0.55 * (1.0 - elapsed / 0.16))
            if elapsed >= 0.18:
                self._landing_squash = 0.0
                if self._idle_play_hops_left > 0:
                    self._vel_y = -320.0
                    self._set_state(CompanionState.TAP_REACT)
                    self._set_motion("idle_hop_air")
                else:
                    self._finish_idle_play()

        elif self._motion_mode == "idle_daydream":
            if elapsed >= self._idle_play_pause_sec:
                self._set_state(random.choice((CompanionState.SURPRISED, CompanionState.TAP_REACT)))
                self._set_motion("idle_daydream_aha")

        elif self._motion_mode == "idle_daydream_aha":
            if elapsed >= 0.85:
                self._finish_idle_play()

        elif self._motion_mode == "idle_peek_walk_out":
            if self._step_walk_to(dt, self._idle_play_target, speed=80.0, state=CompanionState.WALK_CALM):
                if self._default_anchor == "bottom_left":
                    self._peek_edge = "left"
                    self._peek_start_x = self._pos_x
                    self._peek_target_x = float(geom.left() - 24)
                    self._facing = 1
                else:
                    self._peek_edge = "right"
                    self._peek_start_x = self._pos_x
                    self._peek_target_x = float(geom.right() - self.width() + 24)
                    self._facing = -1
                self._set_state(CompanionState.PEEK_ANNOYED)
                self._set_motion("idle_peek_in")

        elif self._motion_mode == "idle_peek_in":
            progress = min(1.0, elapsed / 0.38)
            eased = 1.0 - (1.0 - progress) ** 3
            self._pos_x = self._peek_start_x + (self._peek_target_x - self._peek_start_x) * eased
            self.move(round(self._pos_x), round(self._pos_y))
            if progress >= 1.0:
                self._set_motion("idle_peek_hold")

        elif self._motion_mode == "idle_peek_hold":
            if elapsed >= 1.75:
                if self._peek_edge == "left":
                    self._pos_x = float(geom.left() + 8)
                else:
                    self._pos_x = float(geom.right() - self.width() - 8 + 1)
                self.move(round(self._pos_x), round(self._pos_y))
                self._idle_play_act = ""
                self._returning_from_idle_play = True
                self._walk_mood = CompanionState.WALK_CALM
                self._set_motion("walk_home")

        elif self._motion_mode == "idle_spin_wiggle":
            if elapsed >= 0.18:
                self._idle_play_wiggles_left -= 1
                if self._idle_play_wiggles_left > 0:
                    self._facing *= -1
                    self._set_motion("idle_spin_wiggle")
                else:
                    self._facing = 1
                    self._set_state(CompanionState.DIZZY)
                    self._set_motion("idle_spin_dizzy")

        elif self._motion_mode == "idle_spin_dizzy":
            if elapsed >= 1.45:
                self._set_state(CompanionState.TAP_REACT)
                self._set_motion("idle_spin_recover")

        elif self._motion_mode == "idle_spin_recover":
            if elapsed >= 0.65:
                self._finish_idle_play()

        elif self._motion_mode == "idle_chatter":
            if elapsed >= self._idle_play_pause_sec:
                self._finish_idle_play()

    def _step_walk_to(
        self,
        dt: float,
        target: QPoint,
        speed: float,
        state: CompanionState,
    ) -> bool:
        """Advance one frame toward `target`; return True when reached."""
        self._set_state(state)
        dx = float(target.x()) - self._pos_x
        dy = float(target.y()) - self._pos_y
        dist = math.hypot(dx, dy)

        if abs(dx) > 1.0:
            self._facing = 1 if dx > 0 else -1

        step = speed * dt
        if dist <= step:
            self._pos_x = float(target.x())
            self._pos_y = float(target.y())
            self.move(target)
            self.reposition_anchored_windows()
            return True

        self._pos_x += (dx / dist) * step
        self._pos_y += (dy / dist) * step
        self.move(round(self._pos_x), round(self._pos_y))
        self.reposition_anchored_windows()
        return False

    def _step_anchor_walk(self, dt: float, target: QPoint) -> None:
        if self._step_walk_to(dt, target, speed=ANCHOR_WALK_SPEED, state=self._walk_mood):
            self._facing = 1
            self._walk_mood = CompanionState.WALK_CALM
            self.reset_idle_play_timer(reset_user_inactivity=True)
            self._set_state(self._resting_state())
            self._set_motion("idle")

    def _step_walk_home(self, dt: float, target: QPoint) -> None:
        speed = 105.0 if self._walk_mood == CompanionState.WALK_ANNOYED else 85.0
        if self._step_walk_to(dt, target, speed=speed, state=self._walk_mood):
            self._facing = 1
            reset_user = not self._returning_from_idle_play
            should_sleep = self._sleep_on_home or (
                self._sleep_enabled and self._user_inactivity_elapsed >= self._sleep_after_seconds
            )
            self._returning_from_idle_play = False
            self._sleep_on_home = False
            self.reset_idle_play_timer(reset_user_inactivity=reset_user)
            if (
                should_sleep
                and self._sleep_enabled
                and self._emotion_tier == 0
                and not self._is_idle_play_suppressed()
                and not self.has_blocking_ui()
            ):
                self._enter_sleep()
            else:
                self._set_state(self._resting_state())
                self._set_motion("idle")

    def _step_peak_rage(self, dt: float, dpos: QPoint) -> None:
        """Walk home on fire (if displaced), then burn 10s at default before cooling to Anger Tier 2."""
        if self._peak_phase == "rage_walk":
            if self._step_walk_to(dt, dpos, speed=125.0, state=CompanionState.RAGE):
                self._facing = 1
                self._peak_phase = "rage_default"
                self._peak_timer = RAGE_DEFAULT_COOLDOWN_SEC
            return

        # rage_default: 10s countdown starts only once at default_pos
        self._set_state(CompanionState.RAGE)
        self._peak_timer -= dt
        if self._peak_timer <= 0.0:
            self._peak_phase = ""
            self._emotion_track = "anger"
            self._emotion_tier = 2
            self._emotion_points = 25
            self._emotion_timer = EMOTION_T2_DECAY_SEC
            self.reset_idle_play_timer(reset_user_inactivity=True)
            self._set_state(CompanionState.ANGRY_T2)
            self._set_motion("idle")

    def _step_peak_sad(self, dt: float, geom: QRect, dpos: QPoint) -> None:
        """Run crying loudly to nearest edge -> hide 5s -> walk crying medium -> 10s at default -> Sad T2."""
        if self._peak_phase == "sad_run_hide":
            if self._step_walk_to(dt, self._idle_play_target, speed=185.0, state=CompanionState.CRY_LOUD):
                self._peek_edge = self._sad_hide_edge
                if self._sad_hide_edge == "left":
                    self._pos_x = float(geom.left() - 24)
                    self._facing = 1
                else:
                    self._pos_x = float(geom.right() - self.width() + 24)
                    self._facing = -1
                self.move(round(self._pos_x), round(self._pos_y))
                self._peak_phase = "sad_hide"
                self._peak_timer = SAD_HIDE_SEC
                self._set_state(CompanionState.CRY_LOUD)
            return

        if self._peak_phase == "sad_hide":
            self._set_state(CompanionState.CRY_LOUD)
            self._peak_timer -= dt
            if self._peak_timer <= 0.0:
                if self._sad_hide_edge == "left":
                    self._pos_x = float(geom.left() + 8)
                else:
                    self._pos_x = float(geom.right() - self.width() - 8 + 1)
                self.move(round(self._pos_x), round(self._pos_y))
                self._peak_phase = "sad_walk_medium"
                self._set_state(CompanionState.CRY_MEDIUM)
            return

        if self._peak_phase == "sad_walk_medium":
            if self._step_walk_to(dt, dpos, speed=85.0, state=CompanionState.CRY_MEDIUM):
                self._facing = 1
                self._peak_phase = "sad_medium_default"
                self._peak_timer = SAD_MEDIUM_DEFAULT_SEC
            return

        # sad_medium_default: 10s countdown at default before dropping to Sad Tier 2
        self._set_state(CompanionState.CRY_MEDIUM)
        self._peak_timer -= dt
        if self._peak_timer <= 0.0:
            self._peak_phase = ""
            self._emotion_track = "sad"
            self._emotion_tier = 2
            self._emotion_points = 25
            self._emotion_timer = EMOTION_T2_DECAY_SEC
            self.reset_idle_play_timer(reset_user_inactivity=True)
            self._set_state(CompanionState.SAD_T2)
            self._set_motion("idle")

    def _step_throw_fly(self, dt: float, geom: QRect) -> None:
        # Smooth projectile arc with subtle gravity for left/right/up throws
        if self._throw_dir in ("left", "right", "up"):
            self._vel_y += 480.0 * dt
        self._pos_x += self._vel_x * dt
        self._pos_y += self._vel_y * dt
        self.move(round(self._pos_x), round(self._pos_y))

        off_left = self._pos_x <= geom.left() - self.width() - 8
        off_right = self._pos_x >= geom.right() + 9
        off_up = self._pos_y <= geom.top() - self.height() - 8
        off_down = self._pos_y >= geom.bottom() + 9

        if (
            (self._throw_dir == "left" and off_left)
            or (self._throw_dir == "right" and off_right)
            or (self._throw_dir == "up" and off_up)
            or (self._throw_dir == "down" and off_down)
        ):
            self._set_motion("offscreen_pause")

    def _begin_edge_recovery(self, geom: QRect, dpos: QPoint) -> None:
        self._apply_disturbance(2, preferred_track="anger")
        if self._emotion_tier == 3:
            return
        if self._throw_dir in ("left", "right"):
            self._peek_edge = self._throw_dir
            self._pos_y = float(max(geom.top() + 32, min(round(self._pos_y), geom.bottom() - self.height() - 24)))
            if self._throw_dir == "left":
                self._peek_start_x = float(geom.left() - self.width())
                self._peek_target_x = float(geom.left() - 24)
                self._facing = 1
            else:
                self._peek_start_x = float(geom.right() + 4)
                self._peek_target_x = float(geom.right() - self.width() + 24)
                self._facing = -1
            self._pos_x = self._peek_start_x
            self.move(round(self._pos_x), round(self._pos_y))
            self._set_state(CompanionState.PEEK_ANNOYED)
            self._set_motion("edge_peek_in")
        elif self._throw_dir == "down":
            self._pos_x = float(max(geom.left() + 24, min(round(self._pos_x), geom.right() - self.width() - 24)))
            self._climb_start_y = float(geom.bottom() + 8)
            self._climb_target_y = float(geom.bottom() - self.height() - DEFAULT_MARGIN_PX + 1)
            self._pos_y = self._climb_start_y
            self.move(round(self._pos_x), round(self._pos_y))
            self._set_state(CompanionState.CLIMB_SAD)
            self._set_motion("edge_climb")
        else:
            # Meteor fall upside-down 180 deg from top edge toward default position
            self._pos_x = float(dpos.x())
            self._pos_y = float(geom.top() - self.height())
            self._vel_y = 90.0
            self._landing_squash = 0.0
            self.move(round(self._pos_x), round(self._pos_y))
            self._set_state(CompanionState.FALL_FLAT)
            self._set_motion("meteor_fall")

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._whiplash_active:
            painter = QPainter(self)
            if self._whiplash_variant == "auto_jump":
                self._whiplash_renderer.render(
                    painter,
                    self._whiplash_physics,
                    companion_pos=(self._auto_whip.char_x, self._auto_whip.char_y),
                    companion_pose=self._auto_whip_pose,
                    companion_ground_y=self._auto_whip.ground_y,
                )
            else:
                self._whiplash_renderer.render(painter, self._whiplash_physics)
            return

        now = time.monotonic()
        display_state = self._state
        elapsed = now - self._state_started_at
        if self._zone_react_state is not None and now < self._zone_react_until:
            display_state = self._zone_react_state
            elapsed = max(0.0, ZONE_REACT_DURATION_SEC - (self._zone_react_until - now))

        gaze_x, gaze_y = 0.0, 0.0
        if display_state in (
            CompanionState.IDLE,
            CompanionState.SPEAKING,
            CompanionState.ANNOYED_T1,
            CompanionState.ANGRY_T2,
            CompanionState.SAD_T1,
        ):
            cursor = QCursor.pos()
            center = self.frameGeometry().center()
            dx = cursor.x() - center.x()
            dy = cursor.y() - center.y()
            dist = math.hypot(dx, dy)
            if dist > 8.0:
                gaze_x = max(-2.8, min(2.8, (dx / max(120.0, dist)) * 3.0))
                gaze_y = max(-2.0, min(2.0, (dy / max(120.0, dist)) * 2.2))

        is_walking = self._motion_mode in (
            "walk_home",
            "anchor_walk",
            "idle_wander_walk",
            "idle_peek_walk_out",
        ) or self._peak_phase in ("rage_walk", "sad_run_hide", "sad_walk_medium")

        overlay = "none"
        if self._emotion_tier in (1, 2) and display_state in (
            CompanionState.IDLE,
            CompanionState.THINKING,
            CompanionState.SPEAKING,
            CompanionState.TAP_REACT,
            CompanionState.EYE_POKE,
            CompanionState.CHEEK_PINCH_L,
            CompanionState.CHEEK_PINCH_R,
            CompanionState.SURPRISED,
            CompanionState.WALK_CALM,
            CompanionState.WALK_ANNOYED,
        ):
            if self._emotion_track == "anger":
                overlay = "angry_t2" if self._emotion_tier == 2 else "angry_t1"
            elif self._emotion_track == "sad":
                overlay = "sad_t2" if self._emotion_tier == 2 else "sad_t1"

        soothed = self._emotion_tier in (1, 2) and now < self._soothed_until

        pose = build_pose_for_state(
            state=display_state,
            elapsed_sec=elapsed,
            gaze_x=gaze_x,
            gaze_y=gaze_y,
            facing=self._facing,
            peek_edge=self._peek_edge,
            landing_squash=self._landing_squash,
            walking=is_walking,
            emotion_overlay=overlay,
            soothed=soothed,
        )

        painter = QPainter(self)
        self._renderer.render(painter, pose, size=float(self.width()))
