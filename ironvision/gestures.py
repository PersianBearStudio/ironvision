"""Gesture recognition engine.

Turns smoothed hand landmarks into a :class:`ControlState` describing exactly
what the system should do this frame.

Gesture map
-----------
Right hand — pointer:

    ================  ==================================================
    one finger        move the pointer
    thumb+index pinch left click / hold to drag (two quick taps = double)
    thumb+middle      right click
    two fingers       scroll vertically and horizontally
    four fingers      open the radial control menu
    fist              lock the pointer
    ================  ==================================================

Left hand — system:

    ================  ==================================================
    two fingers       screen brightness
    three fingers     system volume
    four fingers      screenshot
    open palm         play / pause media
    fist              mute
    ================  ==================================================

Robustness notes
----------------
* Pinch detection always asks *which finger is closest to the thumb* instead
  of using one absolute threshold, so index and middle pinches never collide.
* Finger extension uses the tip-to-wrist distance relative to the knuckle
  distance (roughly 2.0 extended vs 0.8 curled) plus hysteresis, which is far
  more stable than comparing the tip with the middle joint.
* Modes must persist for a few frames before they engage.
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .tracker import FINGER_MCPS, FINGER_TIPS, WRIST

#: Consecutive frames a one-shot left-hand pose must be held before it fires.
LEFT_STABLE_FRAMES = 8


# ===========================================================================
#  Geometry of a single hand
# ===========================================================================
class HandState:
    """Geometric analysis of one hand in one frame."""

    #: tip-to-wrist distance divided by knuckle-to-wrist distance.
    #: A straight finger measures about 2.0, a curled one about 0.8.
    _EXTEND_K = (1.15, 1.36, 1.36, 1.36, 1.36)
    _EXTEND_HYST = 0.14

    def __init__(self, hand, width: int, height: int, prev: HandState | None = None):
        self.label = hand.label or "Unknown"
        self.score = hand.score
        self.stale = getattr(hand, "stale", False)

        # Sanitise and clamp: MediaPipe can occasionally emit NaN or values far
        # outside the frame, and that used to crash the renderer.
        norm = np.nan_to_num(
            np.asarray(hand.landmarks, dtype=np.float32),
            nan=0.5, posinf=1.25, neginf=-0.25,
        )
        self.norm = np.clip(norm, -0.25, 1.25)
        self.px = (self.norm[:, :2] * np.array([width, height], dtype=np.float32)).astype(np.float32)
        self.width, self.height = width, height

        self.palm = self.px[[0, 5, 9, 13, 17]].mean(axis=0)
        self.hand_size = max(float(np.linalg.norm(self.px[9] - self.px[WRIST])), 1e-6)

        self.ratios = self._finger_ratios()
        self.fingers = self._fingers_up(prev)
        self.n_up = int(sum(self.fingers))

        thumb = self.px[4]
        self.thumb_dists = [
            float(np.linalg.norm(thumb - self.px[tip]) / self.hand_size)
            for tip in (8, 12, 16, 20)
        ]
        self.pinch_index = self.thumb_dists[0]
        self.pinch_middle = self.thumb_dists[1]

    def _finger_ratios(self) -> np.ndarray:
        wrist = self.px[WRIST]
        ratios = []
        for tip, knuckle in zip(FINGER_TIPS, FINGER_MCPS, strict=False):
            d_tip = float(np.linalg.norm(self.px[tip] - wrist))
            d_knuckle = float(np.linalg.norm(self.px[knuckle] - wrist))
            ratios.append(d_tip / max(d_knuckle, 1e-6))
        return np.asarray(ratios, dtype=np.float32)

    def _fingers_up(self, prev: HandState | None) -> list[bool]:
        """Hysteresis: once open, the finger needs a lower ratio to close."""
        prev_fingers = prev.fingers if prev is not None else None
        out: list[bool] = []
        for index, ratio in enumerate(self.ratios):
            base = self._EXTEND_K[index]
            if prev_fingers is None:
                out.append(bool(ratio > base))
            elif prev_fingers[index]:
                out.append(bool(ratio > base - self._EXTEND_HYST))
            else:
                out.append(bool(ratio > base + self._EXTEND_HYST))
        return out

    def pattern(self) -> str:
        """Five-character finger pattern, e.g. ``01100`` for a peace sign."""
        return "".join("1" if f else "0" for f in self.fingers)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<HandState {self.label} fingers={self.pattern()}>"


# ===========================================================================
#  Output of one engine step
# ===========================================================================
@dataclass
class ControlState:
    cursor: tuple[float, float] | None = None
    click_down: bool = False
    click_up: bool = False
    right_click: bool = False
    scroll: int = 0
    scroll_h: int = 0
    volume: float | None = None
    brightness: float | None = None
    media_toggle: bool = False
    screenshot: bool = False
    mute_toggle: bool = False
    mode: str = "STANDBY"
    gesture_r: str = "-"
    gesture_l: str = "-"
    hold_progress: float = 0.0
    hands: list = field(default_factory=list)
    activity: float = 0.0
    drag: bool = False
    paused: bool = False
    menu_open: bool = False
    menu_origin: tuple[float, float] | None = None
    menu_index: int = -1
    menu_action: int | None = None


# ===========================================================================
#  Engine
# ===========================================================================
class GestureEngine:
    """Stateful gesture interpreter."""

    def __init__(self, cfg, screen_w: int, screen_h: int):
        self.cfg = cfg
        self.screen_w = max(int(screen_w), 1)
        self.screen_h = max(int(screen_h), 1)

        self.paused = False
        self.mode = "STANDBY"
        self.gesture_r = "-"
        self.gesture_l = "-"
        self._right_mode = ""
        self._left_mode = ""

        self._sx: float | None = None
        self._sy: float | None = None
        self._last_cursor: tuple[float, float] | None = None

        self._index_run = 0
        self._middle_run = 0
        self._index_active = False
        self._middle_active = False
        self._pinch_suppressed = False
        self._pinch_ix_on = False
        self._pinch_mid_on = False
        self._down = False
        self._prev_states: dict[str, HandState] = {}
        self._scroll_pose_count = 0
        self._scroll_prev: tuple[float, float] | None = None
        self._scroll_acc = 0.0
        self._scroll_acc_x = 0.0
        self._cursor_time = 0.0

        self._vol_target: float | None = None
        self._bri_target: float | None = None
        self._vol_last_emit = 0.0
        self._bri_last_emit = 0.0
        self._last_single = 0.0

        self.menu_open = False
        self.menu_origin: tuple[float, float] | None = None
        self.menu_index = -1
        self.menu_deadline = 0.0
        self.menu_cooldown = 0.0

        self._left_pose = ""
        self._left_stable = 0

        self.activity = 0.0
        self.click_pulse = 0.0
        self.events: deque[tuple[float, str]] = deque(maxlen=6)

    # ------------------------------------------------------------------ utils
    def log(self, message: str) -> None:
        """Push an entry into the on-screen event log."""
        self.events.append((time.perf_counter(), message.upper()))

    def _cooldown_ok(self, now: float) -> bool:
        if (now - self._last_single) >= self.cfg.GESTURE_COOLDOWN:
            self._last_single = now
            return True
        return False

    def _map_to_screen(self, x: float, y: float, w: int, h: int) -> tuple[float, float]:
        """Map the calibrated active region onto the whole desktop."""
        cfg = self.cfg
        x0, x1 = cfg.ROI_LEFT * w, cfg.ROI_RIGHT * w
        y0, y1 = cfg.ROI_TOP * h, cfg.ROI_BOTTOM * h
        nx = min(max((x - x0) / max(x1 - x0, 1.0), 0.0), 1.0)
        ny = min(max((y - y0) / max(y1 - y0, 1.0), 0.0), 1.0)
        return nx * self.screen_w, ny * self.screen_h

    @staticmethod
    def _slider_value(y: float, h: int, top: float, bottom: float) -> float:
        span = max((bottom - top) * h, 1.0)
        return min(max((bottom * h - y) / span * 100.0, 0.0), 100.0)

    # ------------------------------------------------------------------ pause
    def toggle_pause(self) -> bool:
        """Pause or resume system control. Returns the new state."""
        self.paused = not self.paused
        if self.paused:
            self._sx = self._sy = None
            self._reset_pinch()
            self._close_menu(0.0)
            self.mode = "PAUSED"
        else:
            self.mode = "STANDBY"
        return self.paused

    def reset_cursor(self) -> None:
        """Forget the smoothed pointer position (used after calibration)."""
        self._sx = self._sy = None

    # ----------------------------------------------------------------- update
    def update(self, hands, width: int, height: int) -> ControlState:
        now = time.perf_counter()
        state = ControlState(paused=self.paused)

        if self.paused:
            state.mode = "PAUSED"
            state.click_up = self._release_if_down()
            self.activity *= 0.85
            state.activity = self.activity
            return state

        analyzed = []
        for hand in hands:
            previous = self._prev_states.get(hand.label or "Unknown")
            analyzed.append(HandState(hand, width, height, previous))
        self._prev_states = {hs.label: hs for hs in analyzed}
        state.hands = analyzed

        right = left = None
        for hs in analyzed:
            if hs.label == "Right" and right is None:
                right = hs
            elif hs.label == "Left" and left is None:
                left = hs
        leftover = [hs for hs in analyzed if hs is not right and hs is not left]
        if right is None and leftover:
            right = leftover.pop(0)
        if left is None and leftover:
            left = leftover.pop(0)
        # If the handedness labels look swapped, fall back to screen position.
        if right is not None and left is not None and (right.palm[0] - left.palm[0]) < -width * 0.25:
            right, left = left, right

        self._handle_left(left, state, height, now)
        self._handle_right(right, state, width, height, now)

        if right is not None:
            self.mode = self._right_mode
        elif left is not None:
            self.mode = self._left_mode
        else:
            self.mode = "STANDBY"
            self._close_menu(now)
        state.mode = self.mode
        state.gesture_r = self.gesture_r
        state.gesture_l = self.gesture_l

        # System "energy" drives the arc reactor animation.
        if state.cursor is not None:
            if self._last_cursor is not None:
                dx = state.cursor[0] - self._last_cursor[0]
                dy = state.cursor[1] - self._last_cursor[1]
                speed = (dx * dx + dy * dy) ** 0.5 / max(self.screen_w, 1)
                self.activity = min(1.0, self.activity * 0.86 + speed * 6.0)
            self._last_cursor = state.cursor
        else:
            self.activity *= 0.90
        if analyzed:
            self.activity = max(self.activity, 0.10)
        self.activity = max(0.0, min(1.0, self.activity))
        state.activity = self.activity

        self.click_pulse = max(0.0, self.click_pulse - 0.08)
        return state

    # -------------------------------------------------------------- right hand
    def _handle_right(self, hs, state: ControlState, w: int, h: int, now: float) -> None:
        cfg = self.cfg
        if hs is None:
            self.gesture_r = "-"
            self._right_mode = ""
            self._scroll_pose_count = 0
            self._close_menu(now)
            state.click_up = self._release_if_down()
            self._reset_pinch()
            return

        fingers = hs.fingers
        fist = hs.n_up == 0
        scroll_pose = fingers[1] and fingers[2] and not fingers[3] and not fingers[4]
        menu_pose = fingers[1] and fingers[2] and fingers[3] and fingers[4] and not fingers[0]

        # The scroll pose must persist, otherwise a twitchy middle finger would
        # constantly toggle scrolling on and off.
        self._scroll_pose_count = self._scroll_pose_count + 1 if scroll_pose else 0
        scroll_ready = self._scroll_pose_count >= cfg.MODE_STABLE_FRAMES

        if self.menu_open:
            self._update_menu(hs, state, now)
            return

        # --- pinch with hysteresis: which finger is nearest the thumb?
        if self._pinch_ix_on:
            self._pinch_ix_on = hs.pinch_index < cfg.PINCH_RELEASE_THRESHOLD
        else:
            self._pinch_ix_on = hs.pinch_index < cfg.PINCH_INDEX_THRESHOLD
        if self._pinch_mid_on:
            self._pinch_mid_on = hs.pinch_middle < cfg.PINCH_MIDDLE_RELEASE
        else:
            self._pinch_mid_on = hs.pinch_middle < cfg.PINCH_MIDDLE_THRESHOLD

        index_near = hs.thumb_dists[0] <= hs.thumb_dists[1]
        raw_index = self._pinch_ix_on and index_near
        raw_middle = self._pinch_mid_on and hs.pinch_middle < hs.pinch_index and hs.n_up >= 2
        if not raw_index:
            self._pinch_suppressed = False

        self._index_run = self._index_run + 1 if raw_index else 0
        self._middle_run = self._middle_run + 1 if raw_middle else 0
        pinch_index = self._index_run >= cfg.PINCH_CONFIRM_FRAMES
        pinch_middle = self._middle_run >= cfg.PINCH_CONFIRM_FRAMES

        gesture = "-"

        # --- radial menu
        if menu_pose and cfg.RADIAL_MENU and now >= self.menu_cooldown:
            self._open_menu(hs, now, w, h)
            self._right_mode = "MENU"
            self.gesture_r = "MENU"
            state.menu_open = True
            state.menu_origin = self.menu_origin
            self.log("control menu")
            return

        if pinch_middle and not pinch_index:
            self._right_mode = "RIGHT CLICK"
            gesture = "PINCH R"
            state.click_up = self._release_if_down()
            if not self._middle_active and self._cooldown_ok(now):
                state.right_click = True
                self.log("right click")
            self._middle_active = True
        else:
            self._middle_active = False

            if pinch_index:
                self._right_mode = "DRAG" if self._down else "CLICK"
                gesture = "PINCH"
                if not self._index_active and not self._pinch_suppressed:
                    state.click_down = True
                    self._down = True
                    self.click_pulse = 1.0
                    self.log("click / drag")
                state.drag = True
                state.cursor = self._cursor_from(hs, w, h)
            else:
                if self._index_active and self._down:
                    state.click_up = True
                    self._down = False
                    self.log("release")
                self._index_active = False

                if fist:
                    self._right_mode = "LOCKED"
                    gesture = "FIST"
                elif scroll_ready:
                    self._right_mode = "SCROLL"
                    gesture = "SCROLL"
                    self._handle_scroll(hs, state)
                elif fingers[1]:
                    self._right_mode = "CURSOR"
                    gesture = "TRACK"
                    self._cursor_time = now
                    state.cursor = self._cursor_from(hs, w, h)
                elif (now - self._cursor_time) < cfg.CURSOR_STICKY and self._sx is not None:
                    # A one-frame flicker of the index must not drop the pointer.
                    self._right_mode = "CURSOR"
                    gesture = "TRACK"
                    state.cursor = (self._sx, self._sy)
                else:
                    self._right_mode = "IDLE"
                    gesture = "IDLE"

        if pinch_index and not self._index_active:
            self._index_active = True
        self.gesture_r = gesture

    # ------------------------------------------------------------- radial menu
    def _open_menu(self, hs: HandState, now: float, w: int, h: int) -> None:
        """Open the menu, nudging the centre so the whole wheel stays visible."""
        radius = self.cfg.RADIAL_MENU_RADIUS
        need_x, need_y = radius + 60, radius + 56
        cx, cy = float(hs.palm[0]), float(hs.palm[1])
        cx = min(max(cx, need_x), w - need_x) if w > 2 * need_x else w / 2.0
        cy = min(max(cy, need_y), h - need_y) if h > 2 * need_y else h / 2.0
        self.menu_open = True
        self.menu_origin = (cx, cy)
        self.menu_index = -1
        self.menu_deadline = now + self.cfg.RADIAL_MENU_TIMEOUT

    def _close_menu(self, now: float) -> None:
        if self.menu_open:
            self.menu_cooldown = now + 0.6
        self.menu_open = False
        self.menu_index = -1
        self.menu_origin = None
        self._pinch_suppressed = True

    def _update_menu(self, hs: HandState, state: ControlState, now: float) -> None:
        cfg = self.cfg
        state.menu_open = True
        state.menu_origin = self.menu_origin
        self._right_mode = "MENU"
        self.gesture_r = "MENU"

        if hs.n_up == 0 or now > self.menu_deadline:
            self._close_menu(now)
            self.log("menu closed")
            state.menu_open = False
            return

        ox, oy = self.menu_origin or (float(hs.palm[0]), float(hs.palm[1]))
        tip = hs.px[8]
        dx, dy = float(tip[0]) - ox, float(tip[1]) - oy
        count = len(cfg.RADIAL_ITEMS)
        if math.hypot(dx, dy) >= cfg.RADIAL_MENU_DEADZONE:
            angle = math.degrees(math.atan2(dy, dx))
            self.menu_index = int(round(((angle + 90.0) % 360.0) / (360.0 / count))) % count
        else:
            self.menu_index = -1
        state.menu_index = self.menu_index

        pinch = hs.pinch_index < cfg.PINCH_INDEX_THRESHOLD and hs.thumb_dists[0] <= hs.thumb_dists[1]
        self._index_run = self._index_run + 1 if pinch else 0
        if self._index_run >= cfg.PINCH_CONFIRM_FRAMES and self.menu_index >= 0:
            state.menu_action = self.menu_index
            self.log(f"menu: {cfg.RADIAL_ITEMS[self.menu_index]}")
            self._close_menu(now)
            state.menu_open = False

    # ----------------------------------------------------------------- scroll
    def _handle_scroll(self, hs: HandState, state: ControlState) -> None:
        """Pick the dominant axis so one hand scrolls both directions."""
        cfg = self.cfg
        x, y = float(hs.palm[0]), float(hs.palm[1])
        if self._scroll_prev is None:
            self._scroll_prev = (x, y)
            return
        px, py = self._scroll_prev
        self._scroll_acc += y - py
        self._scroll_acc_x += x - px
        self._scroll_prev = (x, y)

        deadzone = cfg.SCROLL_DEADZONE
        if abs(self._scroll_acc) >= deadzone and abs(self._scroll_acc) >= abs(self._scroll_acc_x):
            amount = int(-self._scroll_acc * cfg.SCROLL_SENSITIVITY)
            if amount:
                state.scroll = amount
            self._scroll_acc = self._scroll_acc_x = 0.0
        elif abs(self._scroll_acc_x) >= deadzone:
            amount = int(self._scroll_acc_x * cfg.SCROLL_H_SENSITIVITY)
            if amount:
                state.scroll_h = amount
            self._scroll_acc = self._scroll_acc_x = 0.0

    # ---------------------------------------------------------------- pointer
    def _cursor_from(self, hs: HandState, w: int, h: int) -> tuple[float, float]:
        """Map the index tip to the desktop with speed-adaptive smoothing."""
        cfg = self.cfg
        tip = hs.px[8]
        tx, ty = self._map_to_screen(float(tip[0]), float(tip[1]), w, h)
        if self._sx is None:
            self._sx, self._sy = tx, ty
            return (self._sx, self._sy)

        alpha = cfg.CURSOR_SMOOTHING
        if getattr(cfg, "CURSOR_PRECISION", False):
            speed = math.hypot(tx - self._sx, ty - self._sy)
            alpha *= 0.42 + 0.58 * min(1.0, speed / 70.0)
        if abs(tx - self._sx) > cfg.CURSOR_DEADZONE:
            self._sx += (tx - self._sx) * alpha
        if abs(ty - self._sy) > cfg.CURSOR_DEADZONE:
            self._sy += (ty - self._sy) * alpha
        return (self._sx, self._sy)

    def _release_if_down(self) -> bool:
        if self._down:
            self._down = False
            self._index_active = False
            return True
        return False

    def _reset_pinch(self) -> None:
        self._index_run = self._middle_run = 0
        self._index_active = self._middle_active = False
        self._scroll_prev = None
        self._scroll_acc = self._scroll_acc_x = 0.0

    # --------------------------------------------------------------- left hand
    def _handle_left(self, hs, state: ControlState, h: int, now: float) -> None:
        cfg = self.cfg
        if hs is None:
            self.gesture_l = "-"
            self._left_mode = ""
            self._left_pose = ""
            self._left_stable = 0
            return

        f = hs.fingers
        if hs.n_up == 0:
            pose = "MUTE"
        elif all(f):
            pose = "MEDIA"
        elif f[1] and f[2] and f[3] and f[4]:
            pose = "SCREENSHOT"
        elif f[1] and f[2] and f[3]:
            pose = "VOLUME"
        elif f[1] and f[2] and not f[3] and not f[4]:
            pose = "BRIGHTNESS"
        else:
            pose = "IDLE"

        # One-shot poses must be held: this is what stops an accidentally
        # visible hand from firing actions.
        if pose == self._left_pose:
            self._left_stable += 1
        else:
            self._left_pose = pose
            self._left_stable = 1

        if pose == "BRIGHTNESS":
            self._left_mode = "BRIGHTNESS"
            value = self._slider_value(float(hs.palm[1]), h, cfg.SLIDER_TOP, cfg.SLIDER_BOTTOM)
            value = round(value / cfg.SLIDER_STEP) * cfg.SLIDER_STEP
            changed = self._bri_target is None or abs(value - self._bri_target) >= cfg.SLIDER_STEP
            if changed and (now - self._bri_last_emit) >= cfg.SLIDER_THROTTLE:
                self._bri_target = value
                self._bri_last_emit = now
                state.brightness = value
        elif pose == "VOLUME":
            self._left_mode = "VOLUME"
            value = self._slider_value(float(hs.palm[1]), h, cfg.SLIDER_TOP, cfg.SLIDER_BOTTOM)
            value = round(value / cfg.SLIDER_STEP) * cfg.SLIDER_STEP
            changed = self._vol_target is None or abs(value - self._vol_target) >= cfg.SLIDER_STEP
            if changed and (now - self._vol_last_emit) >= cfg.SLIDER_THROTTLE:
                self._vol_target = value
                self._vol_last_emit = now
                state.volume = value
        elif self._left_stable >= LEFT_STABLE_FRAMES:
            self._left_mode = pose
            if self._cooldown_ok(now):
                if pose == "MEDIA":
                    state.media_toggle = True
                    self.log("media play/pause")
                elif pose == "SCREENSHOT":
                    state.screenshot = True
                    self.log("screenshot saved")
                elif pose == "MUTE":
                    state.mute_toggle = True
                    self.log("mute toggle")
        else:
            self._left_mode = pose if pose != "IDLE" else self._left_mode
            if pose in ("MEDIA", "SCREENSHOT", "MUTE"):
                state.hold_progress = min(1.0, self._left_stable / float(LEFT_STABLE_FRAMES))

        self.gesture_l = pose
