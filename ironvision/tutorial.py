"""Interactive setup wizard and tracking calibration.

On first run IronVision coaches you through the gestures:

1. It asks you to show your hand so tracking can be verified.
2. **Calibration** — you move your index finger to four marks on screen; the
   app measures how far you comfortably reach and maps exactly that region
   onto the whole desktop. The result is saved, so the pointer reaches every
   corner without stretching.
3. Each remaining gesture is demonstrated with a diagram and you must hold the
   pose until the progress ring fills.

The measured region is stored by :mod:`ironvision.config` and reused later.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import config as cfg
from . import poses
from .gestures import HandState
from .tracker import Hand

CALIB_TARGETS = ((0.14, 0.16), (0.86, 0.16), (0.14, 0.62), (0.86, 0.62))
TARGET_HIT_R = 0.07          # hit radius, relative to frame width
MIN_SPAN_X = 0.30            # minimum calibrated width, so it never gets twitchy
MIN_SPAN_Y = 0.22
MIN_CALIB_TIME = 2.0         # even if every target is hit instantly
MIN_CALIB_SAMPLES = 3
AUTO_ADVANCE = 9.0           # the final card advances by itself after this long


@dataclass
class Step:
    """One page of the tutorial."""

    kind: str = "gesture"        # gesture | calibrate | ready
    key: str = "any"
    pose: str = "OPEN"
    hand: str = "Right"          # Right | Left | Any
    title: str = ""
    headline: str = ""
    lines: list[str] = field(default_factory=list)
    tip: str = ""


STEPS: list[Step] = [
    Step(
        kind="gesture", key="open", pose="OPEN", hand="Right",
        title="STEP 1  -  SHOW YOUR HAND",
        headline="Open your right hand towards the camera",
        lines=["About 40-60 cm from the screen works best",
               "If you can see the skeleton, tracking is live"],
        tip="Keep your whole hand inside the frame",
    ),
    Step(
        kind="calibrate", key="calibrate", pose="POINT", hand="Right",
        title="STEP 2  -  CALIBRATION",
        headline="Move your index finger to the four marks",
        lines=["Stretch as far as you comfortably can",
               "This region is mapped onto the whole desktop"],
        tip="So the pointer reaches every corner without stretching",
    ),
    Step(
        kind="gesture", key="point", pose="POINT", hand="Right",
        title="STEP 3  -  POINTER",
        headline="Raise only your index finger",
        lines=["Curl the other fingers", "This moves the mouse pointer"],
        tip="Hold it steady for a moment",
    ),
    Step(
        kind="gesture", key="pinch", pose="PINCH", hand="Right",
        title="STEP 4  -  CLICK",
        headline="Touch your thumb and index tips together",
        lines=["Two quick pinches in a row = double click",
               "Keep holding to drag"],
        tip="Release to drop",
    ),
    Step(
        kind="gesture", key="peace", pose="PEACE", hand="Right",
        title="STEP 5  -  SCROLL",
        headline="Raise index and middle, then move your hand",
        lines=["Up / down scrolls vertically",
               "Left / right scrolls horizontally"],
        tip="The dominant direction wins",
    ),
    Step(
        kind="gesture", key="fist", pose="FIST", hand="Right",
        title="STEP 6  -  LOCK",
        headline="Close your hand into a fist",
        lines=["The pointer freezes", "Reposition your hand and carry on"],
        tip="Handy when you get tired",
    ),
    Step(
        kind="gesture", key="two", pose="PEACE", hand="Left",
        title="STEP 7  -  DISPLAY  (LEFT HAND)",
        headline="Left hand: two fingers, then move up or down",
        lines=["Higher = brighter", "Lower = dimmer"],
        tip="Only works on built-in laptop panels",
    ),
    Step(
        kind="gesture", key="three", pose="THREE", hand="Left",
        title="STEP 8  -  VOLUME  (LEFT HAND)",
        headline="Left hand: three fingers, then move up or down",
        lines=["Higher = louder", "Lower = quieter"],
        tip="Uses the exact Windows volume level",
    ),
    Step(
        kind="gesture", key="four", pose="FOUR", hand="Right",
        title="STEP 9  -  CONTROL MENU",
        headline="Right hand: four fingers, thumb tucked",
        lines=["Aim with your index finger",
               "Pinch to pick an item, fist to cancel"],
        tip="Window switching, desktop, task view, zoom, screenshots",
    ),
    Step(
        kind="ready", key="any", pose="OPEN", hand="Right",
        title="ALL SET  -  YOU'RE GOOD TO GO",
        headline="Everything is ready",
        lines=["Press N or SPACE to start controlling",
               "Press T to replay this guide, C to recalibrate",
               "Press Q to quit"],
        tip="Have fun",
    ),
]


class Tutorial:
    """Drives the tutorial state machine and the calibration measurement."""

    def __init__(self, config=cfg):
        self.cfg = config
        self.steps = STEPS
        self.index = 0
        self.handle_time = time.perf_counter()
        self.hold = 0.0
        self.ready_since = 0.0
        self.done = False
        self.calibrated_now = False

        self.target_index = 0
        self.target_start = time.perf_counter()
        self.samples: list[tuple[float, float]] = []
        self.target_done = [False] * len(CALIB_TARGETS)
        self.roi_result: tuple[float, float, float, float] | None = None
        self.calib_start = 0.0
        self.calib_done = False
        self.calib_skipped = False

    # ------------------------------------------------------------------ state
    @property
    def step(self) -> Step:
        return self.steps[min(self.index, len(self.steps) - 1)]

    def next_step(self) -> None:
        self.index += 1
        self.hold = 0.0
        self.ready_since = 0.0
        self.handle_time = time.perf_counter()
        if self.index >= len(self.steps):
            self.done = True
        elif self.step.kind == "calibrate":
            self._begin_calibration()

    def skip_all(self) -> None:
        self.done = True

    def jump_to_calibration(self) -> None:
        """Jump straight to calibration (bound to the C key)."""
        for i, step in enumerate(self.steps):
            if step.kind == "calibrate":
                self.index = i
                self.hold = 0.0
                self.handle_time = time.perf_counter()
                self._begin_calibration()
                return
        self.done = True

    def _begin_calibration(self) -> None:
        self.target_index = 0
        self.target_start = time.perf_counter()
        self.calib_start = time.perf_counter()
        self.samples.clear()
        self.target_done = [False] * len(CALIB_TARGETS)
        self.roi_result = None
        self.calib_done = False
        self.calib_skipped = False

    # ---------------------------------------------------------------- matching
    @staticmethod
    def _check(key: str, hs: HandState) -> bool:
        f = hs.fingers
        if key == "open":
            return hs.n_up >= 5
        if key == "point":
            return bool(f[1] and not f[3] and not f[4])
        if key == "pinch":
            return hs.pinch_index < cfg.PINCH_INDEX_THRESHOLD and hs.thumb_dists[0] <= hs.thumb_dists[1]
        if key in ("peace", "two"):
            return bool(f[1] and f[2] and not f[3] and not f[4])
        if key == "three":
            return bool(f[1] and f[2] and f[3] and not f[4])
        if key == "four":
            return bool(f[1] and f[2] and f[3] and f[4])
        if key == "fist":
            return hs.n_up == 0
        return True

    @staticmethod
    def _pick(states: list[HandState], hand: str) -> HandState | None:
        if not states:
            return None
        if hand == "Any":
            return states[0]
        for hs in states:
            if hs.label == hand:
                return hs
        # Fall back to horizontal position when the label looks wrong.
        return max(states, key=lambda h: h.palm[0]) if hand == "Right" else min(states, key=lambda h: h.palm[0])

    # ------------------------------------------------------------------ update
    def update(self, hands: list[Hand], width: int, height: int) -> dict:
        now = time.perf_counter()
        dt = min(max(now - self.handle_time, 0.0), 0.2)
        self.handle_time = now
        states = [HandState(hand, width, height) for hand in hands]
        step = self.step
        info: dict = {
            "states": states,
            "detected": bool(states),
            "index": self.index,
            "total": len(self.steps),
            "title": step.title,
            "headline": step.headline,
            "lines": step.lines,
            "tip": step.tip,
            "pose_norm": poses.get(step.pose, left=(step.hand == "Left")),
            "pose_left": step.hand == "Left",
            "hand_label": step.hand,
            "hold": 0.0,
            "phase": step.kind,
            "calib": None,
        }

        if step.kind == "calibrate":
            info["calib"] = self._update_calibration(states, width, dt)
            return info

        if step.kind == "ready":
            if not self.ready_since:
                self.ready_since = now
            info["hold"] = 1.0
            if now - self.ready_since > AUTO_ADVANCE:
                self.done = True
            return info

        target = self._pick(states, step.hand)
        matched = target is not None and self._check(step.key, target)
        info["matched"] = bool(matched)
        info["hand_ok"] = target is not None

        if matched:
            self.hold += dt
        else:
            self.hold = max(0.0, self.hold - dt * 2.5)

        info["hold"] = min(1.0, self.hold / max(cfg.TUTORIAL_HOLD, 0.05))
        if self.hold >= cfg.TUTORIAL_HOLD:
            self.next_step()
        return info

    # ------------------------------------------------------------- calibration
    def _update_calibration(self, states: list[HandState], width: int, dt: float) -> dict:
        now = time.perf_counter()
        total = max(cfg.CALIBRATE_SECONDS, 4.0)
        per_target = total / len(CALIB_TARGETS)
        elapsed = now - self.calib_start

        right = self._pick(states, "Right") or (states[0] if states else None)
        tip = None
        if right is not None:
            tip = (float(right.norm[8][0]), float(right.norm[8][1]))
            # Only sample while targets are still being chased: waiting around
            # afterwards would otherwise drag the measured box towards one spot.
            if self.target_index < len(CALIB_TARGETS):
                self.samples.append(tip)

        if tip is not None and self.target_index < len(CALIB_TARGETS):
            tx, ty = CALIB_TARGETS[self.target_index]
            if math_hypot(tip[0] - tx, tip[1] - ty) <= TARGET_HIT_R:
                self.target_done[self.target_index] = True
                self.target_index += 1
                self.target_start = now
        if (now - self.target_start) > per_target and self.target_index < len(CALIB_TARGETS):
            self.target_index += 1
            self.target_start = now

        progress = min(1.0, elapsed / total)
        all_hit = self.target_index >= len(CALIB_TARGETS)
        if (elapsed >= total or (all_hit and elapsed >= MIN_CALIB_TIME)) and not self.calib_done:
            self.calib_done = True
            result = self._finalize()
            if result is not None:
                self.roi_result = result
                self.calibrated_now = True
                self.cfg.save_calibration({
                    "ROI_LEFT": result[0], "ROI_RIGHT": result[1],
                    "ROI_TOP": result[2], "ROI_BOTTOM": result[3],
                })
            else:
                self.calib_skipped = True
            self.next_step()
            return {
                "targets": CALIB_TARGETS, "current": self.target_index,
                "done": list(self.target_done), "progress": 1.0,
                "roi": self.roi_result, "tip": tip,
                "finished": True, "skipped": self.calib_skipped,
            }

        return {
            "targets": CALIB_TARGETS, "current": self.target_index,
            "done": list(self.target_done), "progress": progress,
            "roi": self.roi_result, "tip": tip, "finished": False,
        }

    def _finalize(self) -> tuple[float, float, float, float] | None:
        """Compute the active region, or None when the run was not trustworthy."""
        hits = sum(1 for done in self.target_done if done)
        if len(self.samples) < MIN_CALIB_SAMPLES or hits < 2:
            return None
        xs = [p[0] for p in self.samples]
        ys = [p[1] for p in self.samples]
        # Percentiles keep a single jittery sample from wrecking the box.
        x0, x1 = _percentile(xs, 2), _percentile(xs, 98)
        y0, y1 = _percentile(ys, 2), _percentile(ys, 98)
        margin = self.cfg.CALIBRATION_MARGIN
        x0, x1 = x0 - margin, x1 + margin
        y0, y1 = y0 - margin, y1 + margin
        x0, x1 = _ensure_span(x0, x1, MIN_SPAN_X, 0.02, 0.98)
        y0, y1 = _ensure_span(y0, y1, MIN_SPAN_Y, 0.02, 0.98)
        return (round(x0, 4), round(x1, 4), round(y0, 4), round(y1, 4))


def math_hypot(dx: float, dy: float) -> float:
    return float((dx * dx + dy * dy) ** 0.5)


def _ensure_span(a: float, b: float, minimum: float, lo: float, hi: float) -> tuple[float, float]:
    """Grow a range to a minimum size and keep it inside ``lo..hi``."""
    if b - a < minimum:
        centre = (a + b) / 2.0
        a, b = centre - minimum / 2.0, centre + minimum / 2.0
    if a < lo:
        b += lo - a
        a = lo
    if b > hi:
        a -= b - hi
        b = hi
    return max(a, lo), min(b, hi)


def _percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile without a numpy dependency."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * (q / 100.0)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    frac = position - low
    return ordered[low] * (1 - frac) + ordered[high] * frac
