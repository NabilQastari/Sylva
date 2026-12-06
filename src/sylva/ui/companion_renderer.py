"""Pure Python QPainter vector renderer for the 96x96 Capsule Bot desktop companion."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)


class CompanionState(str, Enum):
    """Supported visual states for Desktop Companion."""

    IDLE = "idle"
    TAP_REACT = "tap_react"
    THINKING = "thinking"
    SPEAKING = "speaking"
    SURPRISED = "surprised"
    DIZZY = "dizzy"
    CRYING = "crying"
    PEEK_ANNOYED = "peek_annoyed"
    CLIMB_SAD = "climb_sad"
    FALL_FLAT = "fall_flat"
    WALK_CALM = "walk_calm"
    WALK_ANNOYED = "walk_annoyed"
    SLEEPING = "sleeping"
    HEAD_PAT = "head_pat"
    EYE_POKE = "eye_poke"
    CHEEK_PINCH_L = "cheek_pinch_l"
    CHEEK_PINCH_R = "cheek_pinch_r"
    ANNOYED_T1 = "annoyed_t1"
    ANGRY_T2 = "angry_t2"
    RAGE = "rage"
    SAD_T1 = "sad_t1"
    SAD_T2 = "sad_t2"
    CRY_LOUD = "cry_loud"
    CRY_MEDIUM = "cry_medium"


@dataclass(slots=True)
class CompanionPose:
    """Resolved per-frame geometry and facial parameters for Capsule Bot."""

    state: CompanionState
    sx: float = 1.0
    sy: float = 1.0
    tilt_deg: float = 0.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    gaze_x: float = 0.0
    gaze_y: float = 0.0
    facing: int = 1  # 1 = right, -1 = left
    blink: bool = False
    eye_mode: str = "normal"  # normal, happy, wide, dizzy, sad, annoyed, angry, flat
    mouth_mode: str = "none"  # none, speak, small_o, frown, flat
    speak_level: float = 0.6
    show_feet: bool = False
    feet_phase: float = 0.0
    show_hands: str = "none"  # none, climb, peek
    hand_phase: float = 0.0
    show_shadow: bool = True
    accent_mode: str = "none"  # none, thinking, speaking, crying
    think_phase: float = 0.0
    tear_phase: float = 0.0
    head_mood: str = "neutral"  # neutral, angry, annoyed, sad, sad_deep, rage, dizzy
    blush_mode: str = "none"  # none, soft, pinch_left, pinch_right
    anger_mark: bool = False
    flame_aura: bool = False
    flame_phase: float = 0.0
    tear_level: str = "none"  # none, light, medium, heavy_trail
    body_bulge: str = "none"  # none, left, right
    brow_overlay: str = "none"  # none, annoyed, angry, sad


def blend_color(base: QColor, target: QColor, ratio: float) -> QColor:
    """Linearly blend two QColors with ratio clamped to [0.0, 1.0]."""
    t = max(0.0, min(1.0, ratio))
    r = round(base.red() * (1.0 - t) + target.red() * t)
    g = round(base.green() * (1.0 - t) + target.green() * t)
    b = round(base.blue() * (1.0 - t) + target.blue() * t)
    return QColor(r, g, b)


def build_pose_for_state(
    state: CompanionState,
    elapsed_sec: float = 0.0,
    gaze_x: float = 0.0,
    gaze_y: float = 0.0,
    facing: int = 1,
    peek_edge: str = "left",
    landing_squash: float = 0.0,
    walking: bool = False,
    emotion_overlay: str = "none",
    soothed: bool = False,
) -> CompanionPose:
    """Compute animated pose parameters for any CompanionState at elapsed_sec."""
    gx = max(-3.0, min(3.0, gaze_x))
    gy = max(-2.5, min(2.5, gaze_y))
    dir_sign = -1 if facing < 0 else 1

    def _apply_soothed(pose: CompanionPose) -> CompanionPose:
        if not soothed:
            return pose
        sway = math.sin(elapsed_sec * 7.5)
        pose.sx = round(pose.sx * 1.04, 4)
        pose.sy = round(pose.sy * 0.96, 4)
        pose.tilt_deg += 2.5 * sway
        pose.offset_y += 1.5
        if pose.blush_mode == "none":
            pose.blush_mode = "soft"
        if pose.mouth_mode == "grit_frown":
            pose.mouth_mode = "frown"
        elif pose.mouth_mode in ("frown", "quiver"):
            pose.mouth_mode = "flat"
        return pose

    def _apply_overlay(pose: CompanionPose) -> CompanionPose:
        if emotion_overlay == "angry_t1":
            pose.head_mood = "annoyed"
            if pose.eye_mode in ("normal", "happy"):
                pose.eye_mode = "annoyed"
            else:
                pose.brow_overlay = "annoyed"
            if pose.mouth_mode == "none":
                pose.mouth_mode = "frown"
        elif emotion_overlay == "angry_t2":
            pose.head_mood = "angry"
            pose.anger_mark = True
            if pose.eye_mode in ("normal", "happy"):
                pose.eye_mode = "angry_glare"
            else:
                pose.brow_overlay = "angry"
            if pose.mouth_mode == "none":
                pose.mouth_mode = "grit_frown"
        elif emotion_overlay == "sad_t1":
            pose.head_mood = "sad"
            if pose.tear_level == "none":
                pose.tear_level = "light"
            pose.tear_phase = (elapsed_sec * 1.2) % 1.0
            if pose.eye_mode in ("normal", "happy"):
                pose.eye_mode = "sad"
            else:
                pose.brow_overlay = "sad"
            if pose.mouth_mode == "none":
                pose.mouth_mode = "frown"
        elif emotion_overlay == "sad_t2":
            pose.head_mood = "sad_deep"
            pose.tear_level = "medium"
            pose.tear_phase = (elapsed_sec * 1.5) % 1.0
            if pose.eye_mode in ("normal", "happy"):
                pose.eye_mode = "sad_deep"
            else:
                pose.brow_overlay = "sad"
            if pose.mouth_mode == "none":
                pose.mouth_mode = "quiver"
        return _apply_soothed(pose)

    if state == CompanionState.IDLE:
        breath = math.sin(elapsed_sec * 2.2)
        blink_cycle = elapsed_sec % 4.2
        is_blink = 3.95 <= blink_cycle <= 4.10
        return _apply_overlay(
            CompanionPose(
                state=state,
                sx=1.0 - 0.012 * breath,
                sy=1.0 + 0.022 * breath,
                offset_y=-0.6 * breath,
                gaze_x=gx,
                gaze_y=gy,
                facing=dir_sign,
                blink=is_blink,
                eye_mode="normal",
            )
        )

    if state == CompanionState.TAP_REACT:
        bounce = math.sin(min(elapsed_sec, 0.55) * math.pi / 0.55)
        return _apply_overlay(
            CompanionPose(
                state=state,
                sx=1.0 + 0.09 * (1.0 - bounce),
                sy=1.0 - 0.09 * (1.0 - bounce),
                offset_y=-5.0 * bounce,
                eye_mode="happy",
            )
        )

    if state == CompanionState.THINKING:
        sway = math.sin(elapsed_sec * 2.0)
        return _apply_overlay(
            CompanionPose(
                state=state,
                tilt_deg=-5.5 + 1.5 * sway,
                gaze_x=2.4,
                gaze_y=-2.2,
                eye_mode="normal",
                accent_mode="thinking",
                think_phase=elapsed_sec * 3.0,
            )
        )

    if state == CompanionState.SPEAKING:
        pulse = 0.5 + 0.5 * math.sin(elapsed_sec * 12.0)
        return _apply_overlay(
            CompanionPose(
                state=state,
                sy=1.0 + 0.02 * math.sin(elapsed_sec * 6.0),
                gaze_x=gx * 0.5,
                gaze_y=gy * 0.5,
                eye_mode="normal",
                mouth_mode="speak",
                speak_level=0.35 + 0.65 * pulse,
                accent_mode="speaking",
            )
        )

    if state == CompanionState.SURPRISED:
        bob = math.sin(elapsed_sec * 10.0)
        return CompanionPose(
            state=state,
            sx=0.93,
            sy=1.08,
            offset_y=-2.0 + 1.0 * bob,
            gaze_x=gx * 0.4,
            gaze_y=gy * 0.4,
            eye_mode="wide",
            mouth_mode="small_o",
        )

    if state == CompanionState.DIZZY:
        wobble = math.sin(elapsed_sec * 9.0)
        return CompanionPose(
            state=state,
            tilt_deg=9.0 * wobble,
            sx=1.03,
            sy=0.97,
            offset_x=2.0 * wobble,
            eye_mode="dizzy",
            head_mood="dizzy",
        )

    if state == CompanionState.CRYING:
        tremble = math.sin(elapsed_sec * 28.0)
        return CompanionPose(
            state=state,
            sx=1.04,
            sy=0.94,
            offset_x=1.1 * tremble,
            offset_y=2.0,
            eye_mode="sad",
            mouth_mode="frown",
            accent_mode="crying",
            tear_phase=(elapsed_sec * 1.6) % 1.0,
            head_mood="sad",
        )

    if state == CompanionState.PEEK_ANNOYED:
        peek_dir = -1 if peek_edge == "right" else 1
        return CompanionPose(
            state=state,
            tilt_deg=10.0 * peek_dir,
            offset_x=-10.0 * peek_dir,
            gaze_x=2.5 * peek_dir,
            facing=peek_dir,
            eye_mode="annoyed",
            show_hands="peek",
            show_shadow=False,
            head_mood="annoyed",
        )

    if state == CompanionState.CLIMB_SAD:
        pull = math.sin(elapsed_sec * 8.0)
        pant = 0.5 + 0.5 * math.sin(elapsed_sec * 9.0)
        return CompanionPose(
            state=state,
            sx=0.92,
            sy=1.08,
            offset_y=3.0 + 1.5 * abs(pull),
            gaze_y=-0.5,
            eye_mode="exhausted",
            mouth_mode="pant",
            speak_level=0.5 + 0.5 * pant,
            show_hands="climb",
            hand_phase=pull,
            show_shadow=False,
            accent_mode="sweat",
            tear_phase=(elapsed_sec * 1.2) % 1.0,
            head_mood="sad",
        )

    if state == CompanionState.FALL_FLAT:
        sq = max(0.0, min(1.0, landing_squash))
        return CompanionPose(
            state=state,
            sx=1.06 + 0.12 * sq,
            sy=0.94 - 0.12 * sq,
            tilt_deg=180.0,
            eye_mode="flat",
            mouth_mode="flat",
            show_shadow=False,
            head_mood="annoyed",
        )

    if state == CompanionState.WALK_CALM:
        stride = math.sin(elapsed_sec * 8.0)
        hop = abs(stride)
        return _apply_overlay(
            CompanionPose(
                state=state,
                tilt_deg=4.0 * dir_sign,
                offset_y=-3.0 * hop,
                gaze_x=2.2 * dir_sign,
                facing=dir_sign,
                eye_mode="normal",
                show_feet=True,
                feet_phase=stride,
            )
        )

    if state == CompanionState.SLEEPING:
        breath = math.sin(elapsed_sec * 1.15)
        sway = math.sin(elapsed_sec * 0.8)
        return CompanionPose(
            state=state,
            tilt_deg=4.5 + 1.2 * sway,
            sx=1.03 - 0.018 * breath,
            sy=0.94 + 0.028 * breath,
            offset_y=4.0 - 0.8 * breath,
            eye_mode="sleeping",
            mouth_mode="sleep",
            speak_level=0.5 + 0.5 * breath,
            accent_mode="sleeping",
            think_phase=(elapsed_sec * 0.55) % 1.0,
        )

    if state == CompanionState.HEAD_PAT:
        sway = math.sin(elapsed_sec * 7.5)
        return CompanionPose(
            state=state,
            sx=1.06 + 0.02 * abs(sway),
            sy=0.94 - 0.02 * abs(sway),
            tilt_deg=3.5 * sway,
            offset_y=2.0,
            eye_mode="happy",
            mouth_mode="soft_smile",
            blush_mode="soft",
        )

    if state == CompanionState.EYE_POKE:
        recoil = math.sin(min(elapsed_sec, 0.35) * math.pi / 0.35)
        return _apply_overlay(
            CompanionPose(
                state=state,
                sx=0.95,
                sy=1.05,
                tilt_deg=-7.0 * recoil,
                offset_y=-1.5 * recoil,
                eye_mode="wince",
                mouth_mode="wavy",
            )
        )

    if state in (CompanionState.CHEEK_PINCH_L, CompanionState.CHEEK_PINCH_R):
        is_left = state == CompanionState.CHEEK_PINCH_L
        pull = -1.0 if is_left else 1.0
        return _apply_overlay(
            CompanionPose(
                state=state,
                sx=1.07,
                sy=0.96,
                tilt_deg=5.0 * pull,
                offset_x=2.0 * pull,
                eye_mode="pinch_squint_l" if is_left else "pinch_squint_r",
                mouth_mode="pinch_o",
                blush_mode="pinch_left" if is_left else "pinch_right",
                body_bulge="left" if is_left else "right",
            )
        )

    if state == CompanionState.ANNOYED_T1:
        breath = math.sin(elapsed_sec * 3.0)
        return _apply_soothed(
            CompanionPose(
                state=state,
                sx=1.0 - 0.01 * breath,
                sy=1.0 + 0.015 * breath,
                gaze_x=gx * 0.7,
                gaze_y=gy * 0.5,
                eye_mode="annoyed",
                mouth_mode="frown",
                head_mood="annoyed",
            )
        )

    if state == CompanionState.ANGRY_T2:
        tremble = math.sin(elapsed_sec * 18.0)
        return _apply_soothed(
            CompanionPose(
                state=state,
                tilt_deg=-3.0 + 0.8 * tremble,
                gaze_x=gx * 0.6,
                gaze_y=gy * 0.4,
                eye_mode="angry_glare",
                mouth_mode="grit_frown",
                head_mood="angry",
                anger_mark=True,
            )
        )

    if state == CompanionState.RAGE:
        stride = math.sin(elapsed_sec * 14.0) if walking else 0.0
        stomp = abs(stride)
        tremble = math.sin(elapsed_sec * 26.0)
        return CompanionPose(
            state=state,
            tilt_deg=(7.5 * dir_sign) if walking else (1.5 * tremble),
            sx=1.04,
            sy=1.01,
            offset_x=0.9 * tremble if not walking else 0.0,
            offset_y=(-3.2 * stomp) if walking else 0.0,
            facing=dir_sign,
            eye_mode="rage_glow",
            mouth_mode="roar",
            show_feet=walking,
            feet_phase=stride,
            head_mood="rage",
            anger_mark=True,
            flame_aura=True,
            flame_phase=elapsed_sec,
        )

    if state == CompanionState.SAD_T1:
        breath = math.sin(elapsed_sec * 1.8)
        return _apply_soothed(
            CompanionPose(
                state=state,
                sy=0.98 + 0.015 * breath,
                offset_y=1.0,
                gaze_x=gx * 0.5,
                gaze_y=0.8,
                eye_mode="sad",
                mouth_mode="frown",
                head_mood="sad",
                tear_level="light",
                tear_phase=(elapsed_sec * 1.2) % 1.0,
            )
        )

    if state == CompanionState.SAD_T2:
        sway = math.sin(elapsed_sec * 2.2)
        return _apply_soothed(
            CompanionPose(
                state=state,
                sx=0.96,
                sy=1.02,
                tilt_deg=-5.5 + 1.2 * sway,
                offset_y=2.2,
                eye_mode="sad_deep",
                mouth_mode="quiver",
                head_mood="sad_deep",
                tear_level="medium",
                tear_phase=(elapsed_sec * 1.6) % 1.0,
            )
        )

    if state == CompanionState.CRY_LOUD:
        stride = math.sin(elapsed_sec * 16.0) if walking else 0.0
        hop = abs(stride)
        tremble = math.sin(elapsed_sec * 28.0)
        return CompanionPose(
            state=state,
            tilt_deg=(10.5 * dir_sign) if walking else (-8.0 + 1.5 * tremble),
            sx=0.98,
            sy=1.03,
            offset_x=1.0 * tremble if not walking else 0.0,
            offset_y=(-3.5 * hop) if walking else 2.5,
            facing=dir_sign,
            eye_mode="cry_squint",
            mouth_mode="wail",
            show_feet=walking,
            feet_phase=stride,
            show_hands="peek" if not walking else "none",
            show_shadow=walking,
            head_mood="sad_deep",
            tear_level="heavy_trail" if walking else "medium",
            tear_phase=(elapsed_sec * 2.4) % 1.0,
        )

    if state == CompanionState.CRY_MEDIUM:
        stride = math.sin(elapsed_sec * 9.0) if walking else 0.0
        hop = abs(stride)
        sway = math.sin(elapsed_sec * 2.4)
        return CompanionPose(
            state=state,
            tilt_deg=(5.0 * dir_sign) if walking else (-4.5 + 1.0 * sway),
            sx=0.98,
            sy=1.01,
            offset_y=(-2.5 * hop) if walking else 2.0,
            facing=dir_sign,
            eye_mode="cry_squint",
            mouth_mode="quiver",
            show_feet=walking,
            feet_phase=stride,
            head_mood="sad_deep",
            tear_level="medium",
            tear_phase=(elapsed_sec * 1.5) % 1.0,
        )

    # WALK_ANNOYED
    stride = math.sin(elapsed_sec * 12.0)
    stomp = abs(stride)
    return _apply_overlay(
        CompanionPose(
            state=state,
            tilt_deg=7.5 * dir_sign,
            sx=1.02,
            sy=0.98,
            offset_y=-3.5 * stomp,
            gaze_x=2.4 * dir_sign,
            facing=dir_sign,
            eye_mode="annoyed",
            mouth_mode="frown",
            show_feet=True,
            feet_phase=stride,
            head_mood="annoyed",
        )
    )


class CompanionRenderer:
    """Pure Python QPainter renderer for the 96x96 Lavender Capsule Bot."""

    PRIMARY_LAVENDER = QColor("#B9A7D0")
    SECONDARY_PURPLE = QColor("#7663A6")
    MIDNIGHT_NAVY = QColor("#20243D")
    ACCENT_SOFT = QColor("#D8C9E8")

    # Subtle muted mood tints blended gently at the crown of the head
    MOOD_TINTS = {
        "angry": QColor("#D64B55"),
        "rage": QColor("#E03E36"),
        "annoyed": QColor("#D98E54"),
        "sad": QColor("#679AD4"),
        "sad_deep": QColor("#4A7AB8"),
        "dizzy": QColor("#66B287"),
    }

    LIMB_FRONT = QColor("#7663A6")
    LIMB_BACK = QColor("#5F4E8A")

    EYE_PRIMARY = QColor("#EAE7F2")
    EYE_MUTED = QColor("#B9A7D0")
    ACCENT_SPEAK = QColor("#D8C9E8")
    ACCENT_TEAR = QColor("#7EB6E8")
    ACCENT_DIZZY = QColor("#98D4B0")

    def render(self, painter: QPainter, pose: CompanionPose, size: float = 96.0) -> None:
        """Draw Capsule Bot into a 96x96 logical canvas scaled to `size`."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(size / 96.0, size / 96.0)

        if pose.show_shadow:
            self._draw_ground_shadow(painter, pose)

        cx = 48.0 + pose.offset_x
        cy = 48.0 + pose.offset_y

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(pose.tilt_deg)
        painter.scale(pose.sx, pose.sy)

        if pose.flame_aura:
            self._draw_flame_aura(painter, pose.flame_phase)

        if pose.show_feet:
            self._draw_feet(painter, pose.feet_phase, pose.facing, front=False)

        self._draw_body(painter, pose.head_mood, pose.body_bulge)

        if pose.show_feet:
            self._draw_feet(painter, pose.feet_phase, pose.facing, front=True)

        if pose.anger_mark:
            self._draw_anger_mark(painter, fiery=pose.flame_aura)

        self._draw_visor(painter)
        self._draw_face(painter, pose)

        if pose.show_hands != "none":
            self._draw_hands(painter, pose.show_hands, pose.facing, pose.hand_phase)

        painter.restore()
        painter.restore()

    def _draw_ground_shadow(self, painter: QPainter, pose: CompanionPose) -> None:
        w = 38.0 * pose.sx
        h = 7.0
        cx = 48.0 + pose.offset_x
        grad = QRadialGradient(QPointF(cx, 82.0), w * 0.6)
        grad.setColorAt(0.0, QColor(32, 36, 61, 56))
        grad.setColorAt(1.0, QColor(32, 36, 61, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QRectF(cx - w / 2, 82.0 - h / 2, w, h))

    def _draw_flame_aura(self, painter: QPainter, phase: float) -> None:
        flick = math.sin(phase * 15.0)
        flick2 = math.cos(phase * 19.0)

        glow = QRadialGradient(QPointF(0.0, -4.0), 44.0)
        glow.setColorAt(0.0, QColor(255, 110, 45, 135))
        glow.setColorAt(0.65, QColor(255, 65, 25, 60))
        glow.setColorAt(1.0, QColor(255, 50, 15, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(0.0, -4.0), 42.0 + 2.0 * flick, 44.0 + 2.0 * flick2)

        outer = QPainterPath()
        outer.moveTo(-22.0, 24.0)
        outer.quadTo(-32.0, 14.0, -35.0 - 2.0 * flick, 2.0)
        outer.quadTo(-29.0, 4.0, -27.0, -2.0)
        outer.quadTo(-36.0, -10.0, -32.0 - 1.5 * flick2, -24.0)
        outer.quadTo(-24.0, -18.0, -21.0, -24.0)
        outer.quadTo(-23.0, -38.0, -13.0, -41.0 - 2.5 * flick)
        outer.quadTo(-11.0, -31.0, -6.0, -33.0)
        outer.quadTo(-2.0, -45.0, 2.0, -46.0 + 2.5 * flick2)
        outer.quadTo(6.0, -34.0, 10.0, -33.0)
        outer.quadTo(14.0, -42.0, 20.0, -38.0 - 2.0 * flick)
        outer.quadTo(19.0, -26.0, 23.0, -23.0)
        outer.quadTo(33.0, -27.0, 34.0 + 1.5 * flick2, -14.0)
        outer.quadTo(27.0, -9.0, 29.0, -2.0)
        outer.quadTo(36.0, 3.0, 32.0 + 2.0 * flick, 15.0)
        outer.quadTo(25.0, 18.0, 22.0, 24.0)
        outer.quadTo(10.0, 30.0, 0.0, 28.0)
        outer.quadTo(-11.0, 30.0, -22.0, 24.0)
        outer.closeSubpath()

        outer_grad = QLinearGradient(0.0, -46.0, 0.0, 28.0)
        outer_grad.setColorAt(0.0, QColor("#FFD452"))
        outer_grad.setColorAt(0.42, QColor("#FF6826"))
        outer_grad.setColorAt(1.0, QColor("#C62222"))
        painter.setBrush(outer_grad)
        painter.drawPath(outer)

        inner = QPainterPath()
        inner.moveTo(-19.0, 20.0)
        inner.quadTo(-27.0, 9.0, -28.0 - 1.5 * flick2, -4.0)
        inner.quadTo(-22.0, -4.0, -22.0, -13.0)
        inner.quadTo(-25.0, -26.0, -14.0, -32.0 + 1.5 * flick)
        inner.quadTo(-10.0, -24.0, -5.0, -27.0)
        inner.quadTo(0.0, -39.0 - 2.0 * flick2, 5.0, -27.0)
        inner.quadTo(11.0, -25.0, 15.0, -32.0 + 1.5 * flick)
        inner.quadTo(24.0, -24.0, 23.0, -12.0)
        inner.quadTo(28.0 + 1.5 * flick, -5.0, 26.0, 9.0)
        inner.quadTo(21.0, 17.0, 18.0, 21.0)
        inner.closeSubpath()
        painter.setBrush(QColor(255, 226, 108, 175))
        painter.drawPath(inner)

    def _draw_anger_mark(self, painter: QPainter, fiery: bool = False) -> None:
        mark_pen = QPen(
            QColor("#FFE066" if fiery else "#F28B82"),
            1.8,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        painter.setPen(mark_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for sx, sy in ((1.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)):
            p = QPainterPath()
            p.moveTo(14.5 + sx * 1.4, -20.5 + sy * 4.0)
            p.quadTo(14.5 + sx * 1.2, -20.5 + sy * 1.2, 14.5 + sx * 4.0, -20.5 + sy * 1.4)
            painter.drawPath(p)

    def _draw_body(self, painter: QPainter, head_mood: str, body_bulge: str = "none") -> None:
        rect = QRectF(-25.0, -28.0, 50.0, 56.0)

        if head_mood in self.MOOD_TINTS:
            strength = 0.58 if head_mood in ("rage", "angry", "sad_deep") else 0.38
            top_color = blend_color(self.PRIMARY_LAVENDER, self.MOOD_TINTS[head_mood], strength)
            mid_color = blend_color(self.PRIMARY_LAVENDER, self.MOOD_TINTS[head_mood], strength * 0.35)
        else:
            top_color = blend_color(self.PRIMARY_LAVENDER, self.ACCENT_SOFT, 0.35)
            mid_color = self.PRIMARY_LAVENDER

        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, top_color)
        grad.setColorAt(0.38, mid_color)
        grad.setColorAt(0.70, self.PRIMARY_LAVENDER)
        grad.setColorAt(1.0, self.SECONDARY_PURPLE)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        if body_bulge in ("left", "right"):
            bp = QPainterPath()
            bp.addRoundedRect(rect, 23.0, 23.0)
            bx = -24.5 if body_bulge == "left" else 24.5
            bulge = QPainterPath()
            bulge.addEllipse(QPointF(bx, -1.0), 4.6, 6.6)
            painter.drawPath(bp.united(bulge))
        else:
            painter.drawRoundedRect(rect, 23.0, 23.0)

        rim_path = QPainterPath()
        rim_path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 22.5, 22.5)
        rim_grad = QLinearGradient(0, -28.0, 0, -10.0)
        rim_grad.setColorAt(0.0, QColor(255, 255, 255, 78))
        rim_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(QPen(rim_grad, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(rim_path)

    def _draw_visor(self, painter: QPainter) -> None:
        visor_rect = QRectF(-18.5, -14.0, 37.0, 21.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.MIDNIGHT_NAVY)
        painter.drawRoundedRect(visor_rect, 9.5, 9.5)

        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(visor_rect, 9.5, 9.5)
        painter.setClipPath(clip)

        inner_grad = QLinearGradient(0, -14.0, 0, -5.5)
        inner_grad.setColorAt(0.0, QColor(12, 14, 26, 110))
        inner_grad.setColorAt(1.0, QColor(12, 14, 26, 0))
        painter.setBrush(inner_grad)
        painter.drawRect(QRectF(-19.0, -14.0, 38.0, 9.5))
        painter.restore()

    def _draw_feet(self, painter: QPainter, phase: float, facing: int, front: bool) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        stride = 5.5 * phase * (1.0 if facing >= 0 else -1.0)
        if not front:
            painter.setBrush(self.LIMB_BACK)
            painter.drawRoundedRect(QRectF(-12.5 - stride, 24.0, 10.0, 6.0), 3.0, 3.0)
        else:
            painter.setBrush(self.LIMB_FRONT)
            painter.drawRoundedRect(QRectF(2.5 + stride, 23.0, 10.0, 6.0), 3.0, 3.0)

    def _draw_hands(self, painter: QPainter, mode: str, facing: int, phase: float) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.LIMB_FRONT)
        if mode == "climb":
            dy = 5.0 * phase
            painter.drawRoundedRect(QRectF(-29.0, -16.0 - dy, 7.0, 12.0), 3.5, 3.5)
            painter.drawRoundedRect(QRectF(22.0, -16.0 + dy, 7.0, 12.0), 3.5, 3.5)
        elif mode == "peek":
            if facing >= 0:
                painter.drawRoundedRect(QRectF(-28.0, 2.0, 8.0, 6.0), 3.0, 3.0)
                painter.drawRoundedRect(QRectF(-27.0, 12.0, 8.0, 6.0), 3.0, 3.0)
            else:
                painter.drawRoundedRect(QRectF(20.0, 2.0, 8.0, 6.0), 3.0, 3.0)
                painter.drawRoundedRect(QRectF(19.0, 12.0, 8.0, 6.0), 3.0, 3.0)

    def _draw_face(self, painter: QPainter, pose: CompanionPose) -> None:
        ex_l = -7.5 + pose.gaze_x
        ex_r = 7.5 + pose.gaze_x
        ey = -4.0 + pose.gaze_y

        painter.setPen(Qt.PenStyle.NoPen)
        if pose.blush_mode == "soft":
            painter.setBrush(QColor(242, 155, 178, 130))
            painter.drawEllipse(QPointF(-12.5, 1.5), 3.4, 2.0)
            painter.drawEllipse(QPointF(12.5, 1.5), 3.4, 2.0)
        elif pose.blush_mode == "pinch_left":
            painter.setBrush(QColor(242, 130, 155, 170))
            painter.drawEllipse(QPointF(-13.5, 1.0), 4.0, 2.6)
        elif pose.blush_mode == "pinch_right":
            painter.setBrush(QColor(242, 130, 155, 170))
            painter.drawEllipse(QPointF(13.5, 1.0), 4.0, 2.6)

        painter.setBrush(self.EYE_PRIMARY)

        if pose.blink and pose.eye_mode == "normal":
            pen = QPen(self.EYE_PRIMARY, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(ex_l - 2.6, ey), QPointF(ex_l + 2.6, ey))
            painter.drawLine(QPointF(ex_r - 2.6, ey), QPointF(ex_r + 2.6, ey))
        elif pose.eye_mode == "normal":
            painter.drawRoundedRect(QRectF(ex_l - 2.6, ey - 4.2, 5.2, 8.4), 2.6, 2.6)
            painter.drawRoundedRect(QRectF(ex_r - 2.6, ey - 4.2, 5.2, 8.4), 2.6, 2.6)
        elif pose.eye_mode == "happy":
            pen = QPen(self.EYE_PRIMARY, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for cx in (ex_l, ex_r):
                path = QPainterPath()
                path.moveTo(cx - 3.5, ey + 1.5)
                path.quadTo(cx, ey - 4.5, cx + 3.5, ey + 1.5)
                painter.drawPath(path)
        elif pose.eye_mode == "wide":
            painter.drawEllipse(QPointF(ex_l, ey), 3.6, 4.4)
            painter.drawEllipse(QPointF(ex_r, ey), 3.6, 4.4)
        elif pose.eye_mode == "dizzy":
            pen = QPen(self.ACCENT_DIZZY, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            for cx in (ex_l, ex_r):
                painter.drawLine(QPointF(cx - 3.0, ey - 3.0), QPointF(cx + 3.0, ey + 3.0))
                painter.drawLine(QPointF(cx + 3.0, ey - 3.0), QPointF(cx - 3.0, ey + 3.0))
        elif pose.eye_mode == "sad":
            painter.drawRoundedRect(QRectF(ex_l - 2.5, ey - 2.0, 5.0, 5.5), 2.5, 2.5)
            painter.drawRoundedRect(QRectF(ex_r - 2.5, ey - 2.0, 5.0, 5.5), 2.5, 2.5)
            pen = QPen(self.EYE_MUTED, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(ex_l - 3.5, ey - 3.0), QPointF(ex_l + 2.5, ey - 5.2))
            painter.drawLine(QPointF(ex_r + 3.5, ey - 3.0), QPointF(ex_r - 2.5, ey - 5.2))
        elif pose.eye_mode in ("annoyed", "angry"):
            painter.drawRoundedRect(QRectF(ex_l - 2.8, ey - 1.0, 5.6, 4.2), 2.0, 2.0)
            painter.drawRoundedRect(QRectF(ex_r - 2.8, ey - 1.0, 5.6, 4.2), 2.0, 2.0)
            brow_color = QColor("#E28E94") if pose.eye_mode == "angry" else QColor("#E5AE7E")
            pen = QPen(brow_color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            tilt = 3.2 if pose.eye_mode == "angry" else 2.5
            painter.drawLine(QPointF(ex_l - 3.5, ey - 5.0), QPointF(ex_l + 3.0, ey - 5.0 + tilt))
            painter.drawLine(QPointF(ex_r + 3.5, ey - 5.0), QPointF(ex_r - 3.0, ey - 5.0 + tilt))
        elif pose.eye_mode == "exhausted":
            pen = QPen(
                self.EYE_PRIMARY,
                2.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            left_p = QPainterPath()
            left_p.moveTo(ex_l - 3.2, ey - 2.6)
            left_p.lineTo(ex_l + 2.2, ey - 0.3)
            left_p.lineTo(ex_l - 3.2, ey + 2.0)
            painter.drawPath(left_p)

            right_p = QPainterPath()
            right_p.moveTo(ex_r + 3.2, ey - 2.6)
            right_p.lineTo(ex_r - 2.2, ey - 0.3)
            right_p.lineTo(ex_r + 3.2, ey + 2.0)
            painter.drawPath(right_p)
        elif pose.eye_mode == "flat":
            pen = QPen(self.EYE_PRIMARY, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(ex_l - 3.2, ey), QPointF(ex_l + 3.2, ey))
            painter.drawLine(QPointF(ex_r - 3.2, ey), QPointF(ex_r + 3.2, ey))
        elif pose.eye_mode == "sleeping":
            pen = QPen(self.EYE_MUTED, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for cx in (ex_l, ex_r):
                path = QPainterPath()
                path.moveTo(cx - 3.2, ey - 0.5)
                path.quadTo(cx, ey + 3.0, cx + 3.2, ey - 0.5)
                painter.drawPath(path)
        elif pose.eye_mode == "wince":
            pen = QPen(self.EYE_PRIMARY, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            lp = QPainterPath()
            lp.moveTo(ex_l - 3.0, ey - 2.6)
            lp.lineTo(ex_l + 2.2, ey)
            lp.lineTo(ex_l - 3.0, ey + 2.6)
            painter.drawPath(lp)
            rp = QPainterPath()
            rp.moveTo(ex_r + 3.0, ey - 2.6)
            rp.lineTo(ex_r - 2.2, ey)
            rp.lineTo(ex_r + 3.0, ey + 2.6)
            painter.drawPath(rp)
        elif pose.eye_mode == "pinch_squint_l":
            painter.drawRoundedRect(QRectF(ex_r - 2.6, ey - 2.5, 5.2, 6.2), 2.4, 2.4)
            pen = QPen(self.EYE_PRIMARY, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            lp = QPainterPath()
            lp.moveTo(ex_l - 2.8, ey - 2.4)
            lp.lineTo(ex_l + 2.0, ey)
            lp.lineTo(ex_l - 2.8, ey + 2.4)
            painter.drawPath(lp)
        elif pose.eye_mode == "pinch_squint_r":
            painter.drawRoundedRect(QRectF(ex_l - 2.6, ey - 2.5, 5.2, 6.2), 2.4, 2.4)
            pen = QPen(self.EYE_PRIMARY, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            rp = QPainterPath()
            rp.moveTo(ex_r + 2.8, ey - 2.4)
            rp.lineTo(ex_r - 2.0, ey)
            rp.lineTo(ex_r + 2.8, ey + 2.4)
            painter.drawPath(rp)
        elif pose.eye_mode == "angry_glare":
            painter.setBrush(QColor("#FFE5E7"))
            painter.drawRoundedRect(QRectF(ex_l - 3.0, ey - 1.5, 6.0, 4.8), 1.8, 1.8)
            painter.drawRoundedRect(QRectF(ex_r - 3.0, ey - 1.5, 6.0, 4.8), 1.8, 1.8)
            painter.setPen(QPen(QColor("#FF8080"), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(ex_l - 4.0, ey - 5.8), QPointF(ex_l + 3.4, ey - 2.0))
            painter.drawLine(QPointF(ex_r + 4.0, ey - 5.8), QPointF(ex_r - 3.4, ey - 2.0))
        elif pose.eye_mode == "rage_glow":
            painter.setBrush(QColor(255, 210, 90, 125))
            painter.drawEllipse(QPointF(ex_l, ey + 0.5), 5.2, 4.2)
            painter.drawEllipse(QPointF(ex_r, ey + 0.5), 5.2, 4.2)
            painter.setBrush(QColor("#FFF6B3"))
            for sgn, cx in ((-1.0, ex_l), (1.0, ex_r)):
                p = QPainterPath()
                p.moveTo(cx + sgn * 3.8, ey - 2.0)
                p.lineTo(cx - sgn * 3.4, ey + 0.5)
                p.lineTo(cx + sgn * 2.8, ey + 2.6)
                p.closeSubpath()
                painter.drawPath(p)
        elif pose.eye_mode == "sad_deep":
            painter.drawRoundedRect(QRectF(ex_l - 2.5, ey - 1.6, 5.0, 4.6), 2.5, 2.5)
            painter.drawRoundedRect(QRectF(ex_r - 2.5, ey - 1.6, 5.0, 4.6), 2.5, 2.5)
            pen = QPen(self.EYE_MUTED, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(ex_l - 3.6, ey - 2.6), QPointF(ex_l + 2.6, ey - 5.4))
            painter.drawLine(QPointF(ex_r + 3.6, ey - 2.6), QPointF(ex_r - 2.6, ey - 5.4))
        elif pose.eye_mode == "cry_squint":
            pen = QPen(self.EYE_PRIMARY, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for sgn, cx in ((-1.0, ex_l), (1.0, ex_r)):
                p = QPainterPath()
                p.moveTo(cx + sgn * 3.0, ey - 2.4)
                p.lineTo(cx - sgn * 2.0, ey)
                p.lineTo(cx + sgn * 3.0, ey + 2.4)
                painter.drawPath(p)
            painter.setPen(QPen(self.EYE_MUTED, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(ex_l - 3.6, ey - 3.8), QPointF(ex_l + 2.4, ey - 6.0))
            painter.drawLine(QPointF(ex_r + 3.6, ey - 3.8), QPointF(ex_r - 2.4, ey - 6.0))

        # Persistent brow overlay during THINKING / SPEAKING / TAP_REACT / EYE_POKE / CHEEK_PINCH
        if pose.brow_overlay == "annoyed":
            painter.setPen(QPen(QColor("#E5AE7E"), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(ex_l - 3.5, ey - 5.0), QPointF(ex_l + 3.0, ey - 2.6))
            painter.drawLine(QPointF(ex_r + 3.5, ey - 5.0), QPointF(ex_r - 3.0, ey - 2.6))
        elif pose.brow_overlay == "angry":
            painter.setPen(QPen(QColor("#FF8080"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(ex_l - 3.8, ey - 5.6), QPointF(ex_l + 3.2, ey - 2.2))
            painter.drawLine(QPointF(ex_r + 3.8, ey - 5.6), QPointF(ex_r - 3.2, ey - 2.2))
        elif pose.brow_overlay == "sad":
            painter.setPen(QPen(self.EYE_MUTED, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(ex_l - 3.6, ey - 2.8), QPointF(ex_l + 2.4, ey - 5.4))
            painter.drawLine(QPointF(ex_r + 3.6, ey - 2.8), QPointF(ex_r - 2.4, ey - 5.4))

        # Mouth / speaking indicator
        if pose.mouth_mode == "speak":
            bar_w = 6.0 + 4.0 * pose.speak_level
            bar_h = 2.2 + 1.2 * pose.speak_level
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_SPEAK)
            painter.drawRoundedRect(QRectF(-bar_w / 2.0, 2.5 - bar_h / 2.0, bar_w, bar_h), 1.4, 1.4)
        elif pose.mouth_mode == "small_o":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.EYE_MUTED)
            painter.drawEllipse(QPointF(pose.gaze_x, 3.0), 2.2, 2.4)
        elif pose.mouth_mode == "frown":
            pen = QPen(self.EYE_MUTED, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            path.moveTo(-3.2, 4.2)
            path.quadTo(0.0, 1.6, 3.2, 4.2)
            painter.drawPath(path)
        elif pose.mouth_mode == "pant":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_SOFT)
            pw = 4.6 + 0.8 * pose.speak_level
            ph = 2.6 + 1.2 * pose.speak_level
            painter.drawRoundedRect(QRectF(-pw / 2.0, 2.8 - ph / 2.0, pw, ph), 1.8, 1.8)
        elif pose.mouth_mode == "flat":
            pen = QPen(self.EYE_MUTED, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(-3.0, 3.4), QPointF(3.0, 3.4))
        elif pose.mouth_mode == "sleep":
            r_w = 1.6 + 0.7 * pose.speak_level
            r_h = 1.3 + 0.6 * pose.speak_level
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.EYE_MUTED)
            painter.drawEllipse(QPointF(0.0, 3.2), r_w, r_h)
        elif pose.mouth_mode == "soft_smile":
            painter.setPen(QPen(self.EYE_PRIMARY, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            p = QPainterPath()
            p.moveTo(-3.0, 2.2)
            p.quadTo(0.0, 4.8, 3.0, 2.2)
            painter.drawPath(p)
        elif pose.mouth_mode == "wavy":
            painter.setPen(QPen(self.EYE_MUTED, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            p = QPainterPath()
            p.moveTo(-4.0, 3.0)
            p.quadTo(-2.0, 1.4, 0.0, 3.0)
            p.quadTo(2.0, 4.6, 4.0, 3.0)
            painter.drawPath(p)
        elif pose.mouth_mode == "pinch_o":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.EYE_MUTED)
            painter.drawEllipse(QPointF(0.0, 3.2), 2.4, 2.0)
        elif pose.mouth_mode == "grit_frown":
            painter.setPen(QPen(QColor("#FF9999"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            p = QPainterPath()
            p.moveTo(-4.4, 4.5)
            p.quadTo(0.0, 0.8, 4.4, 4.5)
            painter.drawPath(p)
        elif pose.mouth_mode == "roar":
            painter.setPen(QPen(QColor("#FFE066"), 1.2))
            painter.setBrush(QColor("#FF6B4A"))
            painter.drawRoundedRect(QRectF(-5.5, 0.8, 11.0, 5.2), 2.5, 2.5)
        elif pose.mouth_mode == "quiver":
            painter.setPen(QPen(QColor("#8FC1F0"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            p = QPainterPath()
            p.moveTo(-3.8, 4.2)
            p.quadTo(-1.8, 2.2, 0.0, 3.6)
            p.quadTo(1.8, 2.2, 3.8, 4.2)
            painter.drawPath(p)
        elif pose.mouth_mode == "wail":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#8FC1F0"))
            painter.drawRoundedRect(QRectF(-4.2, 1.2, 8.4, 4.6), 2.2, 2.2)

        # Tiered tears (independent of accent_mode so overlays work during THINKING/SPEAKING)
        if pose.tear_level == "light":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_TEAR)
            painter.drawRoundedRect(QRectF(ex_l - 2.2, ey + 2.4, 4.4, 2.0), 1.0, 1.0)
            painter.drawRoundedRect(QRectF(ex_r - 2.2, ey + 2.4, 4.4, 2.0), 1.0, 1.0)
        elif pose.tear_level == "medium":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_TEAR)
            drop = 2.4 * pose.tear_phase
            painter.drawRoundedRect(QRectF(ex_l - 1.1, ey + 3.4 + drop, 2.2, 4.4), 1.1, 1.1)
            painter.drawRoundedRect(QRectF(ex_r - 1.1, ey + 4.2 + ((drop + 1.2) % 2.4), 2.2, 4.4), 1.1, 1.1)
        elif pose.tear_level == "heavy_trail":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_TEAR)
            painter.drawRoundedRect(QRectF(ex_l - 2.0, ey + 2.0, 3.6, 8.8), 1.7, 1.7)
            painter.drawRoundedRect(QRectF(ex_r - 1.4, ey + 2.0, 3.6, 8.8), 1.7, 1.7)
            d = -1.0 if pose.facing >= 0 else 1.0
            shift = 6.0 * pose.tear_phase
            for px, py, rx, ry, alpha in (
                (d * (25.0 + shift), -7.0, 2.4, 1.7, 220),
                (d * (32.0 + shift), -11.0, 2.0, 1.4, 185),
                (d * (29.0 + shift * 0.8), 1.0, 2.2, 1.5, 195),
                (d * (37.0 + shift * 1.1), -4.0, 1.6, 1.2, 145),
            ):
                c = QColor(self.ACCENT_TEAR)
                c.setAlpha(alpha)
                painter.setBrush(c)
                painter.drawEllipse(QPointF(px, py), rx, ry)

        # Thinking dots / crying tears
        if pose.accent_mode == "thinking":
            painter.setPen(Qt.PenStyle.NoPen)
            active_idx = int(pose.think_phase) % 3
            for idx, dx in enumerate((-4.5, 0.0, 4.5)):
                c = QColor(self.ACCENT_SOFT)
                c.setAlpha(240 if idx == active_idx else 110)
                painter.setBrush(c)
                r = 1.5 if idx == active_idx else 1.2
                painter.drawEllipse(QPointF(dx, 3.2), r, r)
        elif pose.accent_mode == "sweat":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_TEAR)
            dy = 2.0 * pose.tear_phase
            drop = QPainterPath()
            drop.moveTo(15.5, -18.5 + dy)
            drop.quadTo(18.2, -14.2 + dy, 18.2, -12.8 + dy)
            drop.arcTo(QRectF(12.8, -15.5 + dy, 5.4, 5.4), 0, -180)
            drop.quadTo(12.8, -14.2 + dy, 15.5, -18.5 + dy)
            painter.drawPath(drop)
        elif pose.accent_mode == "crying":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.ACCENT_TEAR)
            drop = 2.5 * pose.tear_phase
            painter.drawRoundedRect(QRectF(ex_l - 1.1, ey + 4.5 + drop, 2.2, 4.2), 1.1, 1.1)
            painter.drawRoundedRect(QRectF(ex_r - 1.1, ey + 5.5 + ((drop + 1.2) % 2.5), 2.2, 4.2), 1.1, 1.1)
        elif pose.accent_mode == "sleeping":
            for idx, (base_x, base_y, size_z, phase_off) in enumerate(
                ((14.0, -24.0, 4.2, 0.0), (20.5, -31.0, 5.4, 0.45))
            ):
                p = (pose.think_phase + phase_off) % 1.0
                alpha = int(225 * math.sin(p * math.pi))
                if alpha <= 8:
                    continue
                zy = base_y - 5.0 * p
                zx = base_x + 1.5 * math.sin(p * math.pi * 2.0)
                c = QColor(self.ACCENT_SOFT if idx == 0 else self.EYE_PRIMARY)
                c.setAlpha(alpha)
                pen = QPen(c, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                z_path = QPainterPath()
                z_path.moveTo(zx, zy)
                z_path.lineTo(zx + size_z, zy)
                z_path.lineTo(zx, zy + size_z)
                z_path.lineTo(zx + size_z, zy + size_z)
                painter.drawPath(z_path)
