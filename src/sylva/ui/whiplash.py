"""Real bullwhip physics, QPainter renderer, and low-latency Windows MP3 SFX player."""

from __future__ import annotations

import ctypes
import logging
import math
import queue
import random
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

logger = logging.getLogger("sylva.ui.whiplash")

# Diagonal top-left handle orientation (-135 deg in screen coordinates).
# +X local axis points top-left (-0.707, -0.707) where whip exits; -X points bottom-right.
BASE_HANDLE_ANGLE = -math.pi * 0.75
HANDLE_HALF_LEN = 31.0
HANDLE_GRAB_RADIUS = 44.0

WHIP_NODE_COUNT = 22
SWING_ARM_SPEED = 420.0
SWING_STRONG_SPEED = 850.0
TIP_CRACK_SPEED = 1380.0
SWING_STOP_SPEED = 240.0
SWING_GRACE_SEC = 0.44


@dataclass(slots=True)
class WhipNode:
    """Single Verlet particle along the bullwhip cord."""

    x: float
    y: float
    old_x: float
    old_y: float


@dataclass(slots=True)
class CrackBurst:
    """Expanding sonic air-compression starburst at the whip cracker tip."""

    x: float
    y: float
    progress: float
    power: float
    angle: float


@dataclass(slots=True)
class WhipSpark:
    """Short-lived luminous spark particle emitted at crack apex."""

    x: float
    y: float
    vx: float
    vy: float
    life: float
    size: float


class WhipSfxPlayer:
    """Non-blocking Windows MCI MP3 player using a dedicated worker thread."""

    def __init__(self, sfx_path: Path, enabled: bool = True) -> None:
        self._sfx_path = sfx_path
        self.enabled = enabled
        self._queue: queue.Queue[str | None] = queue.Queue(maxsize=8)
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._slot = 0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        if sys.platform != "win32" or not self._sfx_path.exists():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._worker, name="sylva-whip-sfx", daemon=True)
        self._thread.start()

    def play(self) -> None:
        """Queue a non-blocking whip crack playback."""
        if not self.enabled:
            return
        if sys.platform != "win32" or not self._sfx_path.exists():
            return
        self.start()
        try:
            self._queue.put_nowait("play")
        except queue.Full:
            pass

    def close(self) -> None:
        self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _worker(self) -> None:
        winmm = getattr(ctypes, "windll", None)
        if winmm is None:
            return
        mci = winmm.winmm.mciSendStringW
        buf = ctypes.create_unicode_buffer(256)
        aliases = [f"sylva_whip_{id(self)}_{i}" for i in range(2)]
        opened: list[str] = []

        path_str = str(self._sfx_path.resolve())
        for alias in aliases:
            rc = mci(f'open "{path_str}" type mpegvideo alias {alias}', buf, 256, 0)
            if rc == 0:
                mci(f"set {alias} time format milliseconds", buf, 256, 0)
                opened.append(alias)

        if not opened:
            logger.warning("Could not open whip SFX via MCI: %s", path_str)
            return

        try:
            while not self._stop_event.is_set():
                try:
                    cmd = self._queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                if cmd is None:
                    break
                if not self.enabled:
                    continue
                alias = opened[self._slot % len(opened)]
                self._slot += 1
                mci(f"seek {alias} to start", buf, 256, 0)
                mci(f"play {alias}", buf, 256, 0)
        finally:
            for alias in opened:
                try:
                    mci(f"close {alias}", buf, 256, 0)
                except Exception:
                    pass


class WhiplashPhysics:
    """Verlet bullwhip simulation with gravity, stylish S-wave, and left-tip crack detection."""

    def __init__(
        self,
        handle_x: float = 400.0,
        handle_y: float = 300.0,
        whip_length_px: float = 255.0,
        gravity_scale: float = 1.15,
        snap_scale: float = 1.25,
    ) -> None:
        self.whip_length_px = max(160.0, min(380.0, float(whip_length_px)))
        self.gravity_scale = max(0.4, min(2.5, float(gravity_scale)))
        self.snap_scale = max(0.6, min(1.8, float(snap_scale)))

        self.handle_x = float(handle_x)
        self.handle_y = float(handle_y)
        self._prev_handle_x = self.handle_x
        self._prev_handle_y = self.handle_y
        self.handle_vx = 0.0
        self.handle_vy = 0.0
        self._smooth_vx = 0.0
        self._smooth_vy = 0.0
        self.handle_angle = BASE_HANDLE_ANGLE

        self.dragging = False
        self._swing_active = False
        self._cracked_this_swing = False
        self._peak_handle_speed = 0.0
        self._swing_slow_timer = 0.0
        self._last_crack_at = 0.0
        self.crack_flash_timer = 0.0
        self.energy = 0.0
        self.tip_speed = 0.0
        self.handle_speed = 0.0

        self.nodes: list[WhipNode] = []
        self.trails: deque[list[tuple[float, float]]] = deque(maxlen=8)
        self.bursts: list[CrackBurst] = []
        self.sparks: list[WhipSpark] = []
        self._reset_nodes()

    def emitter_pos(self, angle: float | None = None) -> tuple[float, float, float, float]:
        """Return (emit_x, emit_y, dir_x, dir_y) at the top-left brass collar."""
        ang = self.handle_angle if angle is None else angle
        cos_a = math.cos(ang)
        sin_a = math.sin(ang)
        return (
            self.handle_x + cos_a * 33.0,
            self.handle_y + sin_a * 33.0,
            cos_a,
            sin_a,
        )

    def _reset_nodes(self) -> None:
        self.nodes.clear()
        seg_len = self.whip_length_px / (WHIP_NODE_COUNT - 1)
        emit_x, emit_y, dir_x, dir_y = self.emitter_pos()
        for i in range(WHIP_NODE_COUNT):
            u = i / (WHIP_NODE_COUNT - 1)
            px = emit_x + dir_x * min(24.0, i * 6.0) * (1.0 - u)
            py = emit_y + dir_y * min(24.0, i * 6.0) * (1.0 - u) + i * seg_len * 0.85
            self.nodes.append(WhipNode(x=px, y=py, old_x=px, old_y=py))

    def reset_at(self, handle_x: float, handle_y: float) -> None:
        """Snap handle and rest chain cleanly at a new canvas coordinate."""
        self.handle_x = float(handle_x)
        self.handle_y = float(handle_y)
        self._prev_handle_x = self.handle_x
        self._prev_handle_y = self.handle_y
        self.handle_vx = 0.0
        self.handle_vy = 0.0
        self._smooth_vx = 0.0
        self._smooth_vy = 0.0
        self.handle_angle = BASE_HANDLE_ANGLE
        self.dragging = False
        self.reset_swing_state()
        self.trails.clear()
        self.bursts.clear()
        self.sparks.clear()
        self.crack_flash_timer = 0.0
        self.energy = 0.0
        self.tip_speed = 0.0
        self.handle_speed = 0.0
        self._reset_nodes()

    def reset_swing_state(self) -> None:
        self._swing_active = False
        self._cracked_this_swing = False
        self._peak_handle_speed = 0.0
        self._swing_slow_timer = 0.0

    def begin_drag(self, x: float, y: float) -> None:
        self.dragging = True
        self.handle_x = float(x)
        self.handle_y = float(y)
        self._prev_handle_x = self.handle_x
        self._prev_handle_y = self.handle_y
        self._smooth_vx = 0.0
        self._smooth_vy = 0.0
        self.reset_swing_state()

    def move_handle(self, x: float, y: float) -> None:
        self.handle_x = float(x)
        self.handle_y = float(y)

    def end_drag(self) -> None:
        self.dragging = False
        self.reset_swing_state()

    def hit_test_handle(self, x: float, y: float) -> bool:
        return math.hypot(x - self.handle_x, y - self.handle_y) <= HANDLE_GRAB_RADIUS

    def step(
        self,
        dt: float,
        bounds_width: float,
        bounds_height: float,
        now: float | None = None,
    ) -> bool:
        """Advance physics one frame. Returns True when a whip crack fires this frame."""
        dt = max(0.004, min(0.032, float(dt)))
        now_sec = time.monotonic() if now is None else float(now)

        self.handle_vx = (self.handle_x - self._prev_handle_x) / dt
        self.handle_vy = (self.handle_y - self._prev_handle_y) / dt
        self._prev_handle_x = self.handle_x
        self._prev_handle_y = self.handle_y

        self._smooth_vx += (self.handle_vx - self._smooth_vx) * 0.45
        self._smooth_vy += (self.handle_vy - self._smooth_vy) * 0.45
        self.handle_speed = math.hypot(self._smooth_vx, self._smooth_vy)

        # Single-crack-per-strong-left-swing gesture tracking
        if self.dragging:
            if self.handle_speed >= SWING_ARM_SPEED:
                self._swing_slow_timer = 0.0
                dir_x = self._smooth_vx / self.handle_speed
                if dir_x < -0.25:
                    if not self._swing_active:
                        self._swing_active = True
                        self._cracked_this_swing = False
                        self._peak_handle_speed = self.handle_speed
                    else:
                        self._peak_handle_speed = max(self._peak_handle_speed, self.handle_speed)
                elif dir_x > 0.30:
                    # Pulling right acts strictly as wind-up / reset
                    self._swing_active = False
                    self._cracked_this_swing = False
                    self._peak_handle_speed = 0.0
            elif self._swing_active:
                if self.handle_speed < SWING_STOP_SPEED:
                    self._swing_slow_timer += dt
                    if self._swing_slow_timer >= SWING_GRACE_SEC:
                        self.reset_swing_state()
                else:
                    self._swing_slow_timer = 0.0
        else:
            self.reset_swing_state()

        dynamic_tilt = max(-0.55, min(0.55, (self.handle_vx * 0.00045) + (self.handle_vy * 0.00025)))
        target_angle = BASE_HANDLE_ANGLE + dynamic_tilt
        self.handle_angle += (target_angle - self.handle_angle) * 0.22

        emit_x, emit_y, dir_x, dir_y = self.emitter_pos()
        gravity_px = 1150.0 * self.gravity_scale
        damping = 0.985
        seg_len = self.whip_length_px / (WHIP_NODE_COUNT - 1)

        self.nodes[0].x = emit_x
        self.nodes[0].y = emit_y
        self.nodes[0].old_x = emit_x
        self.nodes[0].old_y = emit_y

        for i in range(1, WHIP_NODE_COUNT):
            node = self.nodes[i]
            vx = (node.x - node.old_x) * damping
            vy = (node.y - node.old_y) * damping
            node.old_x = node.x
            node.old_y = node.y

            t = i / (WHIP_NODE_COUNT - 1)
            collar_bias = (3 - i) * 38.0 if i <= 2 else 0.0
            wave_boost = min(1.6, self.snap_scale) * (0.042 * t * t)
            node.x += vx + self.handle_vx * dt * wave_boost * 0.15 + dir_x * collar_bias * dt * dt * 10.0
            node.y += vy + gravity_px * dt * dt + dir_y * collar_bias * dt * dt * 10.0

        max_y = max(40.0, bounds_height - 10.0)
        max_x = max(40.0, bounds_width - 10.0)

        for _ in range(15):
            self.nodes[0].x = emit_x
            self.nodes[0].y = emit_y

            stiff_x = emit_x + dir_x * seg_len
            stiff_y = emit_y + dir_y * seg_len
            self.nodes[1].x += (stiff_x - self.nodes[1].x) * 0.18
            self.nodes[1].y += (stiff_y - self.nodes[1].y) * 0.18

            for i in range(WHIP_NODE_COUNT - 1):
                a = self.nodes[i]
                b = self.nodes[i + 1]
                dx = b.x - a.x
                dy = b.y - a.y
                dist = math.hypot(dx, dy) or 0.0001
                diff = (dist - seg_len) / dist
                if i == 0:
                    b.x -= dx * diff
                    b.y -= dy * diff
                else:
                    a.x += dx * diff * 0.42
                    a.y += dy * diff * 0.42
                    b.x -= dx * diff * 0.58
                    b.y -= dy * diff * 0.58

            for i in range(1, WHIP_NODE_COUNT):
                node = self.nodes[i]
                if node.y > max_y:
                    node.y = max_y
                elif node.y < 10.0:
                    node.y = 10.0
                if node.x < 10.0:
                    node.x = 10.0
                elif node.x > max_x:
                    node.x = max_x

        tip = self.nodes[-1]
        tip_vx = (tip.x - tip.old_x) / dt
        tip_vy = (tip.y - tip.old_y) / dt
        self.tip_speed = math.hypot(tip_vx, tip_vy)

        target_energy = min(1.0, self.tip_speed / 1550.0)
        self.energy += (target_energy - self.energy) * 0.25

        leftmost_x = min(n.x for n in self.nodes)
        far_left_reach_x = self.handle_x - self.whip_length_px * 0.64
        in_far_left_tip_zone = (
            tip.x <= far_left_reach_x
            and tip.x <= leftmost_x + 24.0
            and tip_vx < -260.0
        )

        cracked_now = False
        if (
            self._swing_active
            and not self._cracked_this_swing
            and in_far_left_tip_zone
            and self._peak_handle_speed >= SWING_STRONG_SPEED
            and self.tip_speed >= TIP_CRACK_SPEED
            and (now_sec - self._last_crack_at) > 0.22
        ):
            self._cracked_this_swing = True
            self._last_crack_at = now_sec
            self.crack_flash_timer = 0.28
            power = min(1.35, self.tip_speed / 1450.0)
            self.bursts.append(
                CrackBurst(
                    x=tip.x,
                    y=tip.y,
                    progress=0.0,
                    power=power,
                    angle=math.atan2(tip_vy, tip_vx),
                )
            )
            self._spawn_sparks(tip.x, tip.y, tip_vx, tip_vy, count=12)
            cracked_now = True

        if self.crack_flash_timer > 0.0:
            self.crack_flash_timer = max(0.0, self.crack_flash_timer - dt)

        if self.energy > 0.18:
            self.trails.append([(n.x, n.y) for n in self.nodes])
        elif self.trails:
            self.trails.popleft()

        for i in range(len(self.bursts) - 1, -1, -1):
            self.bursts[i].progress += dt * 3.2
            if self.bursts[i].progress >= 1.0:
                self.bursts.pop(i)

        for i in range(len(self.sparks) - 1, -1, -1):
            sp = self.sparks[i]
            sp.x += sp.vx * dt
            sp.y += sp.vy * dt
            sp.vy += 420.0 * dt
            sp.life -= dt * 3.0
            if sp.life <= 0.0:
                self.sparks.pop(i)

        return cracked_now

    def _spawn_sparks(self, x: float, y: float, vx: float, vy: float, count: int = 12) -> None:
        base_angle = math.atan2(vy, vx)
        for _ in range(count):
            ang = base_angle + (random.random() - 0.5) * 1.8
            speed = 130.0 + random.random() * 240.0
            self.sparks.append(
                WhipSpark(
                    x=x,
                    y=y,
                    vx=math.cos(ang) * speed,
                    vy=math.sin(ang) * speed,
                    life=1.0,
                    size=1.2 + random.random() * 2.0,
                )
            )


class WhiplashRenderer:
    """QPainter renderer for the real braided leather bullwhip and swing VFX."""

    HANDLE_DARK = QColor("#23130A")
    HANDLE_MID = QColor("#4A2816")
    HANDLE_LIGHT = QColor("#734226")
    HANDLE_THREAD = QColor("#180C06")
    BRASS_DARK = QColor("#7C5A24")
    BRASS_MID = QColor("#C59A4B")
    BRASS_BRIGHT = QColor("#F1D48A")
    THONG_DARK = QColor("#2D170C")
    THONG_MID = QColor("#5A311B")
    THONG_LIGHT = QColor("#854C2C")
    FALL_LEATHER = QColor("#1E110B")
    CRACKER = QColor("#F3EBDC")
    CRACKER_TIP = QColor("#FFFDF8")

    def render(self, painter: QPainter, physics: WhiplashPhysics) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Near-invisible hit target around the handle so Windows WS_EX_LAYERED
        # layered window always catches clicks smoothly while rest of desktop is click-through.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 2))
        painter.drawEllipse(QPointF(physics.handle_x, physics.handle_y), HANDLE_GRAB_RADIUS, HANDLE_GRAB_RADIUS)

        self._draw_whip_cord(painter, physics.nodes, list(physics.trails), physics.energy)

        for burst in physics.bursts:
            self._draw_crack_burst(painter, burst)

        for sp in physics.sparks:
            alpha = max(0, min(255, int(sp.life * 255)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 248, 232, alpha))
            painter.drawEllipse(QPointF(sp.x, sp.y), sp.size, sp.size)

        wrist_swing = max(-0.5, min(0.5, -physics.handle_vx * 0.0005))
        self._draw_handle(
            painter,
            physics.handle_x,
            physics.handle_y,
            physics.handle_angle,
            swing_intensity=physics.energy,
            wrist_swing=wrist_swing,
        )

        painter.restore()

    def _draw_handle(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        angle_rad: float,
        swing_intensity: float = 0.0,
        wrist_swing: float = 0.0,
    ) -> None:
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(math.degrees(angle_rad))

        # Dangling wrist-loop strap from pommel (-X end)
        painter.save()
        painter.translate(-HANDLE_HALF_LEN - 4.0, 0.0)
        painter.rotate(math.degrees(-angle_rad + wrist_swing))
        strap_path = QPainterPath()
        strap_path.moveTo(0.0, 0.0)
        strap_path.cubicTo(-9.0, 10.0, -7.0, 26.0, 0.0, 30.0)
        strap_path.cubicTo(7.0, 26.0, 9.0, 10.0, 0.0, 0.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self.HANDLE_DARK, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(strap_path)

        sheen_path = QPainterPath()
        sheen_path.moveTo(-1.0, 3.0)
        sheen_path.quadTo(-6.0, 16.0, 0.0, 27.0)
        painter.setPen(QPen(self.HANDLE_LIGHT, 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(sheen_path)
        painter.restore()

        # Soft handle shadow
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 62))
        painter.drawRoundedRect(QRectF(-HANDLE_HALF_LEN + 2.0, -3.5, HANDLE_HALF_LEN * 2.0, 13.0), 6.0, 6.0)

        # Wrapped leather grip cylinder
        grip_rect = QRectF(-28.0, -6.8, 52.0, 13.6)
        grip_grad = QLinearGradient(0.0, -8.0, 0.0, 8.0)
        grip_grad.setColorAt(0.0, self.HANDLE_LIGHT)
        grip_grad.setColorAt(0.35, self.HANDLE_MID)
        grip_grad.setColorAt(0.85, self.HANDLE_DARK)
        grip_grad.setColorAt(1.0, QColor("#140904"))
        painter.setBrush(grip_grad)
        painter.drawRoundedRect(grip_rect, 5.5, 5.5)

        # Braided diamond cross-hatch clipped inside handle
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(-27.0, -6.4, 50.0, 12.8), 5.0, 5.0)
        painter.setClipPath(clip)
        painter.setPen(QPen(QColor(18, 8, 3, 140), 1.25))
        for x in range(-34, 34, 7):
            painter.drawLine(QPointF(x, -8.0), QPointF(x + 14.0, 8.0))
            painter.drawLine(QPointF(x + 14.0, -8.0), QPointF(x, 8.0))
        painter.setPen(QPen(QColor(255, 224, 185, 62), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(-25.0, -4.2), QPointF(22.0, -4.2))
        painter.restore()

        # Pommel Turk's-Head knot at -X end
        knot_grad = QLinearGradient(-35.0, -9.0, -23.0, 9.0)
        knot_grad.setColorAt(0.0, self.HANDLE_LIGHT)
        knot_grad.setColorAt(0.5, self.HANDLE_MID)
        knot_grad.setColorAt(1.0, self.HANDLE_DARK)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knot_grad)
        painter.drawRoundedRect(QRectF(-35.0, -8.5, 11.0, 17.0), 5.0, 5.0)
        painter.setPen(QPen(self.HANDLE_THREAD, 1.1))
        painter.drawLine(QPointF(-32.0, -8.0), QPointF(-27.0, 8.0))
        painter.drawLine(QPointF(-27.0, -8.0), QPointF(-32.0, 8.0))

        # Antique brass pommel cap + brass ferrule collar
        brass_grad = QLinearGradient(0.0, -6.0, 0.0, 6.0)
        brass_grad.setColorAt(0.0, self.BRASS_BRIGHT)
        brass_grad.setColorAt(0.5, self.BRASS_MID)
        brass_grad.setColorAt(1.0, self.BRASS_DARK)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(brass_grad)
        painter.drawRoundedRect(QRectF(-37.5, -4.5, 3.5, 9.0), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(21.0, -7.2, 7.5, 14.4), 2.2, 2.2)

        painter.setPen(QPen(QColor(30, 18, 6, 165), 0.9))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(21.4, -6.8, 6.7, 13.6))

        # Transition knot at whip exit
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.THONG_MID)
        painter.drawRoundedRect(QRectF(27.5, -6.2, 6.0, 12.4), 3.0, 3.0)
        painter.setPen(QPen(self.HANDLE_THREAD, 1.0))
        painter.drawLine(QPointF(28.5, -5.5), QPointF(32.5, 5.5))
        painter.drawLine(QPointF(32.5, -5.5), QPointF(28.5, 5.5))

        if swing_intensity > 0.25:
            alpha = min(165, int(swing_intensity * 155))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 245, 215, alpha))
            painter.drawEllipse(QPointF(25.0, -3.5), 2.2 + swing_intensity * 2.5, 2.2 + swing_intensity * 2.5)

        painter.restore()

    def _draw_whip_cord(
        self,
        painter: QPainter,
        nodes: list[WhipNode],
        trails: list[list[tuple[float, float]]],
        energy: float,
    ) -> None:
        n = len(nodes)
        if n < 3:
            return

        # 1. Stylish motion-smear ribbon trails
        trail_count = len(trails)
        for t_idx, trail in enumerate(trails):
            age_ratio = (t_idx + 1) / max(1, trail_count)
            alpha = age_ratio * min(0.36, 0.08 + energy * 0.34)
            if alpha <= 0.01 or len(trail) < 4:
                continue
            start_idx = int(len(trail) * 0.25)
            path = QPainterPath()
            path.moveTo(trail[start_idx][0], trail[start_idx][1])
            for i in range(start_idx + 1, len(trail) - 1):
                mx = (trail[i][0] + trail[i + 1][0]) * 0.5
                my = (trail[i][1] + trail[i + 1][1]) * 0.5
                path.quadTo(trail[i][0], trail[i][1], mx, my)
            path.lineTo(trail[-1][0], trail[-1][1])
            width = 1.5 + age_ratio * 5.5 * min(1.0, energy + 0.2)
            pen = QPen(
                QColor(245, 226, 192, int(alpha * 255)),
                width,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        # Spine normals and bullwhip taper
        left_side: list[QPointF] = []
        right_side: list[QPointF] = []
        for i in range(n):
            prev_n = nodes[max(0, i - 1)]
            next_n = nodes[min(n - 1, i + 1)]
            dx = next_n.x - prev_n.x
            dy = next_n.y - prev_n.y
            length = math.hypot(dx, dy) or 1.0
            nx = -dy / length
            ny = dx / length
            t = i / (n - 1)
            if t < 0.72:
                u = t / 0.72
                half_w = 5.8 * ((1.0 - u) ** 1.15) + 1.4
            elif t < 0.90:
                u = (t - 0.72) / 0.18
                half_w = 1.4 - u * 0.55
            else:
                half_w = 0.85 * (1.0 - (t - 0.90) / 0.10) + 0.35
            left_side.append(QPointF(nodes[i].x + nx * half_w, nodes[i].y + ny * half_w))
            right_side.append(QPointF(nodes[i].x - nx * half_w, nodes[i].y - ny * half_w))

        belly_end = int(n * 0.74)
        fall_end = int(n * 0.90)

        # 2. Main braided leather belly polygon
        poly_points = left_side[: belly_end + 1] + list(reversed(right_side[: belly_end + 1]))
        thong_grad = QLinearGradient(nodes[0].x, nodes[0].y, nodes[belly_end].x, nodes[belly_end].y)
        thong_grad.setColorAt(0.0, self.THONG_DARK)
        thong_grad.setColorAt(0.35, self.THONG_MID)
        thong_grad.setColorAt(0.75, self.THONG_LIGHT)
        thong_grad.setColorAt(1.0, self.THONG_DARK)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(thong_grad)
        painter.drawPolygon(QPolygonF(poly_points))

        # Plait cross-ticks on belly
        painter.setPen(QPen(QColor(20, 9, 4, 108), 1.0))
        for i in range(1, int(n * 0.56)):
            painter.drawLine(left_side[i], right_side[i + 1])

        # Warm leather sheen ridge
        ridge = QPainterPath()
        ridge.moveTo(nodes[0].x, nodes[0].y)
        for i in range(1, belly_end):
            mx = (nodes[i].x + nodes[i + 1].x) * 0.5
            my = (nodes[i].y + nodes[i + 1].y) * 0.5
            ridge.quadTo(nodes[i].x, nodes[i].y, mx, my)
        painter.setPen(QPen(QColor(220, 165, 115, 82), 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(ridge)

        # 3. Oiled leather fall
        fall_path = QPainterPath()
        fall_path.moveTo(nodes[belly_end].x, nodes[belly_end].y)
        for i in range(belly_end + 1, fall_end + 1):
            fall_path.lineTo(nodes[i].x, nodes[i].y)
        painter.setPen(QPen(self.FALL_LEATHER, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(fall_path)

        # 4. Ivory cracker tassel + frayed tip tuft
        cracker_path = QPainterPath()
        cracker_path.moveTo(nodes[fall_end].x, nodes[fall_end].y)
        for i in range(fall_end + 1, n):
            cracker_path.lineTo(nodes[i].x, nodes[i].y)
        painter.setPen(QPen(self.CRACKER, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(cracker_path)

        tip = nodes[-1]
        prev_tip = nodes[-2]
        t_ang = math.atan2(tip.y - prev_tip.y, tip.x - prev_tip.x)
        painter.setPen(QPen(self.CRACKER_TIP, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for spread in (-0.28, 0.0, 0.28):
            painter.drawLine(
                QPointF(tip.x, tip.y),
                QPointF(tip.x + math.cos(t_ang + spread) * 6.0, tip.y + math.sin(t_ang + spread) * 6.0),
            )

        # Stylish wind-slash rim highlight during fast swing
        if energy > 0.28:
            start_s = int(n * 0.35)
            slash = QPainterPath()
            slash.moveTo(nodes[start_s].x, nodes[start_s].y)
            for i in range(start_s + 1, n - 1):
                mx = (nodes[i].x + nodes[i + 1].x) * 0.5
                my = (nodes[i].y + nodes[i + 1].y) * 0.5
                slash.quadTo(nodes[i].x, nodes[i].y, mx, my)
            slash.lineTo(tip.x, tip.y)
            alpha = min(165, int((energy - 0.25) * 0.8 * 255))
            painter.setPen(QPen(QColor(255, 250, 240, alpha), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(slash)

    def _draw_crack_burst(self, painter: QPainter, burst: CrackBurst) -> None:
        p = burst.progress
        alpha = max(0.0, 1.0 - p)
        painter.save()
        painter.translate(burst.x, burst.y)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 250, 240, int(alpha * 230)), max(1.0, (1.0 - p) * 3.2)))
        painter.drawEllipse(QPointF(0.0, 0.0), 6.0 + p * 40.0, 6.0 + p * 40.0)

        painter.setPen(QPen(QColor(241, 212, 138, int(alpha * 140)), max(0.8, (1.0 - p) * 2.0)))
        painter.drawEllipse(QPointF(0.0, 0.0), 3.0 + p * 58.0, 3.0 + p * 58.0)

        r_outer = (1.0 - p * 0.35) * (20.0 + burst.power * 13.0)
        r_inner = r_outer * 0.18
        painter.rotate(math.degrees(burst.angle))
        star = QPolygonF()
        for i in range(8):
            r = r_outer if i % 2 == 0 else r_inner
            ang = (i * math.pi) / 4.0
            star.append(QPointF(math.cos(ang) * r, math.sin(ang) * r))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 252, 245, int(alpha * 255)))
        painter.drawPolygon(star)

        painter.restore()
