"""Holographic heads-up display.

The renderer is deliberately built as two layers so it stays fast enough to
share the CPU with hand tracking:

**Static layer**
    Everything that never changes — panel frames, titles, row labels, the hex
    grid, the active-region frame, corner brackets — is drawn once into a
    cached image. Every frame it is composited with a single ``cv2.copyTo``
    (about 0.6 ms instead of roughly 15 ms of redrawing).

**Dynamic layer**
    Only the values that actually change are drawn per frame: numbers, bars,
    the hand skeleton, the arc reactor, the pointer, notifications and the
    radial menu.
"""

from __future__ import annotations

import math
import time
from collections import deque

import cv2
import numpy as np

from .system import platform_chip
from .tracker import FINGER_TIPS, HAND_CONNECTIONS

# ---------------------------------------------------------------------------
#  Colour themes (BGR)
# ---------------------------------------------------------------------------
THEMES = {
    "cyan": {
        "accent": (255, 214, 0),
        "accent2": (0, 190, 255),
        "hot": (60, 62, 255),
        "ok": (120, 235, 140),
        "text": (238, 244, 250),
        "dim": (150, 160, 170),
        "panel": (10, 12, 16),
    },
    "gold": {
        "accent": (0, 190, 255),
        "accent2": (255, 214, 0),
        "hot": (60, 62, 255),
        "ok": (140, 235, 150),
        "text": (243, 245, 250),
        "dim": (168, 166, 152),
        "panel": (14, 12, 8),
    },
    "iron": {
        "accent": (235, 235, 235),
        "accent2": (40, 90, 255),
        "hot": (60, 62, 255),
        "ok": (140, 235, 150),
        "text": (245, 245, 245),
        "dim": (150, 150, 150),
        "panel": (12, 12, 14),
    },
}


def _safe(value, default: float = 0.0) -> float:
    """Coerce to a finite float; NaN and infinities fall back to the default."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


class HUD:
    """Draws every screen: main interface, boot sequence and tutorial."""

    ROWS = ("HANDS", "MODE", "R-HAND", "L-HAND", "CURSOR", "MOTION", "LIGHT")

    def __init__(self, cfg, frame_w: int, frame_h: int):
        self.cfg = cfg
        self.w = int(frame_w)
        self.h = int(frame_h)
        self.s = self.h / 540.0
        self.colors = THEMES.get(getattr(cfg, "COLOR_THEME", "cyan"), THEMES["cyan"])
        self.font = cv2.FONT_HERSHEY_DUPLEX
        self.font_mono = cv2.FONT_HERSHEY_PLAIN

        self.t0 = time.perf_counter()
        self._time = 0.0
        self._fade = 0.0
        self.pulses: list[list[float]] = []
        self.trail: deque = deque(maxlen=16)
        self.bursts: list[tuple] = []
        self._activity: deque = deque(maxlen=72)

        # --- layout (shared by the static and dynamic layers)
        s = self.s
        self.rect_status = (16 * s, 46 * s, 250 * s, 206 * s)
        self.rect_control = (16 * s, 262 * s, 250 * s, 132 * s)
        self.rect_events = (16 * s, self.h - 142 * s, 312 * s, 124 * s)
        self.rect_gesture = (self.w - 330 * s, self.h - 142 * s, 312 * s, 124 * s)
        self.row_y0 = self.rect_status[1] + 48 * s
        self.row_dy = 21 * s
        self.bar_y0 = self.rect_control[1] + 46 * s
        self.bar_dy = 30 * s
        self.reactor = (self.w - 118 * s, 112 * s, 60 * s)
        self.pill = (292 * s, 42 * s, self.w - 560 * s, 26 * s)
        self.ribbon = ((16 + 312) * s + 22 * s, self.h - 38 * s,
                       self.w - 330 * s - (16 + 312) * s - 44 * s, 9 * s)

        self._vignette = self._make_vignette()
        self._hexes = self._make_hex_grid()
        self._panels: list[tuple] = []
        self._static = np.zeros((self.h, self.w, 3), np.uint8)
        self._static_mask = np.zeros((self.h, self.w), np.uint8)
        self._bar_anim: dict[str, float] = {}
        self._build_static()

        self._hints = {
            "CURSOR": "PINCH = CLICK    FIST = LOCK    PEACE = SCROLL",
            "CLICK": "RELEASE TO DROP  -  TWICE FAST = DOUBLE CLICK",
            "DRAG": "MOVE AND RELEASE TO DROP",
            "RIGHT CLICK": "THUMB + MIDDLE PINCH",
            "SCROLL": "MOVE YOUR HAND UP/DOWN OR LEFT/RIGHT",
            "LOCKED": "RAISE ONE FINGER TO MOVE AGAIN",
            "MENU": "POINT AT AN ITEM, THEN PINCH TO SELECT",
            "VOLUME": "LEFT HAND  -  MOVE UP / DOWN",
            "BRIGHTNESS": "LEFT HAND  -  MOVE UP / DOWN",
            "MEDIA": "LEFT HAND OPEN PALM",
            "SCREENSHOT": "LEFT HAND: FOUR FINGERS",
            "MUTE": "LEFT HAND: FIST",
            "IDLE": "MAKE A GESTURE TO CONTROL",
            "STANDBY": "RAISE YOUR RIGHT HAND TO START",
            "PAUSED": "PRESS  P  TO RESUME",
        }

    # =====================================================================
    #  Preparation
    # =====================================================================
    def _px(self, value: float) -> int:
        return int(round(value * self.s))

    def _make_vignette(self) -> np.ndarray:
        h, w = self.h, self.w
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = w / 2.0, h / 2.0
        distance = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2)
        value = np.clip(1.12 - 0.52 * (distance ** 2.3), 0.44, 1.0)
        value[::3, :] *= 0.94                       # faint CRT scanlines
        mask = np.clip(value * 255.0, 0, 255).astype(np.uint8)
        return cv2.merge([mask, mask, mask])

    def _make_hex_grid(self) -> list[tuple[int, int]]:
        step = max(26, int(46 * self.s))
        points, row, y = [], 0, 0
        while y < self.h:
            offset = (step // 2) if (row % 2) else 0
            x = -step
            while x < self.w:
                points.append((x + offset, y))
                x += step
            y += step
            row += 1
        return points

    def reset(self) -> None:
        """Restart animations (after boot or the tutorial)."""
        self.t0 = time.perf_counter()
        self.pulses.clear()
        self.trail.clear()
        self.bursts.clear()
        self._activity.clear()
        self._fade = 0.0

    # =====================================================================
    #  Primitives
    # =====================================================================
    def _text(self, img, text, xy, scale=0.42, color=None, thick=1, spacing=0.0,
              center=False, shadow=True, font=None) -> int:
        """Draw text, optionally with extra letter spacing for a techy look."""
        color = color if color is not None else self.colors["text"]
        font = font or self.font
        scale_px = scale * self.s
        thick_px = max(1, int(round(thick * self.s)))
        x, y = float(xy[0]), float(xy[1])
        if spacing and len(text) > 1:
            widths = [cv2.getTextSize(ch, font, scale_px, thick_px)[0][0] for ch in text]
            total = int(sum(widths) + spacing * self.s * (len(text) - 1))
            if center:
                x -= total / 2
            for ch, width in zip(text, widths, strict=False):
                if shadow:
                    cv2.putText(img, ch, (int(x) + 1, int(y) + 1), font, scale_px, (0, 0, 0), thick_px + 1, cv2.LINE_AA)
                cv2.putText(img, ch, (int(x), int(y)), font, scale_px, color, thick_px, cv2.LINE_AA)
                x += width + spacing * self.s
            return total
        size = cv2.getTextSize(text, font, scale_px, thick_px)[0]
        if center:
            x -= size[0] / 2
        if shadow:
            cv2.putText(img, text, (int(x) + 1, int(y) + 1), font, scale_px, (0, 0, 0), thick_px + 1, cv2.LINE_AA)
        cv2.putText(img, text, (int(x), int(y)), font, scale_px, color, thick_px, cv2.LINE_AA)
        return size[0]

    def _text_width(self, text, scale, spacing=0.0, thick=1, font=None) -> int:
        font = font or self.font
        scale_px = scale * self.s
        thick_px = max(1, int(round(thick * self.s)))
        if spacing and len(text) > 1:
            widths = [cv2.getTextSize(ch, font, scale_px, thick_px)[0][0] for ch in text]
            return int(sum(widths) + spacing * self.s * (len(text) - 1))
        return int(cv2.getTextSize(text, font, scale_px, thick_px)[0][0])

    def _cut_poly(self, x, y, w, h, cut) -> np.ndarray:
        """Rectangle polygon with clipped corners."""
        c = cut * self.s
        return np.array([
            [x + c, y], [x + w - c, y], [x + w, y + c],
            [x + w, y + h - c], [x + w - c, y + h],
            [x + c, y + h], [x, y + h - c], [x, y + c],
        ], dtype=np.int32)

    def _corners(self, img, x, y, w, h, size, color=None, thick=2) -> None:
        """Targeting-style corner brackets."""
        color = color or self.colors["accent"]
        length = size * self.s
        t = max(1, self._px(thick))
        x0, y0, x1, y1 = int(x), int(y), int(x + w), int(y + h)
        for (px, py, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            cv2.line(img, (px, py), (int(px + dx * length), py), color, t, cv2.LINE_AA)
            cv2.line(img, (px, py), (px, int(py + dy * length)), color, t, cv2.LINE_AA)

    # =====================================================================
    #  Static layer
    # =====================================================================
    def _register_panel(self, rect, alpha=0.55, cut=14.0, border=None, ticks=True) -> None:
        """Cache a panel's mask and background, and draw its frame once."""
        x, y, w, h = rect
        x0, y0 = max(int(x), 0), max(int(y), 0)
        x1, y1 = min(int(x + w), self.w), min(int(y + h), self.h)
        if x1 <= x0 or y1 <= y0:
            return
        mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
        poly = self._cut_poly(x, y, w, h, cut)
        cv2.fillPoly(mask, [poly - np.array([x0, y0])], 255)
        dark = np.empty((y1 - y0, x1 - x0, 3), np.uint8)
        dark[:] = self.colors["panel"]
        self._panels.append((x0, y0, x1, y1, float(alpha), mask, dark))
        cv2.polylines(self._static, [poly], True, border or self.colors["accent"], max(1, self._px(1)), cv2.LINE_AA)
        if ticks:
            self._corners(self._static, x, y, w, h, 12, self.colors["accent2"], 2)

    def _blend_panels(self, canvas) -> None:
        for x0, y0, x1, y1, alpha, mask, dark in self._panels:
            roi = canvas[y0:y1, x0:x1]
            blended = cv2.addWeighted(roi, 1.0 - alpha, dark, alpha, 0)
            cv2.copyTo(blended, mask, roi)

    def _build_static(self) -> None:
        c = self.colors
        s = self.s
        st = self._static

        # hex texture
        dot = tuple(int(v * 0.30) for v in c["accent"])
        for (x, y) in self._hexes:
            cv2.circle(st, (int(x), int(y)), 1, dot, -1, cv2.LINE_AA)

        # panels
        self._register_panel(self.rect_status)
        self._register_panel(self.rect_control)
        self._register_panel(self.rect_events)
        self._register_panel(self.rect_gesture)

        # top bar
        bar = int(36 * s)
        cv2.rectangle(st, (0, 0), (self.w, bar), tuple(int(v * 0.72) for v in c["panel"]), -1)
        cv2.line(st, (0, bar), (self.w, bar), c["accent"], 1, cv2.LINE_AA)
        tw = self._text(st, "IRONVISION", (18 * s, 24 * s), 0.58, c["accent2"], 2, spacing=3.0)
        sub_x = 18 * s + tw + 16 * s
        sub_w = self._text(st, "HAND CONTROL INTERFACE", (sub_x, 24 * s), 0.34, c["dim"], 1, spacing=1.6)
        # platform chip, so it is always obvious which OS is being driven
        chip = platform_chip()
        chip_x = sub_x + sub_w + 18 * s
        chip_w = self._text_width(chip, 0.30, spacing=1.6) + 14 * s
        if chip_x + chip_w < self.w - 250 * s:
            cv2.rectangle(st, (int(chip_x), int(13 * s)), (int(chip_x + chip_w), int(29 * s)),
                          c["accent2"], 1, cv2.LINE_AA)
            self._text(st, chip, (chip_x + 7 * s, 24 * s), 0.30, c["accent2"], 1, spacing=1.6)
        self._text(st, "REC", (self.w - 22 * s, 23 * s), 0.34, c["hot"], 1, center=True)

        # panel titles
        for rect, title in (
            (self.rect_status, "SYSTEM STATUS"),
            (self.rect_control, "CONTROL LINK"),
            (self.rect_events, "EVENT LOG"),
            (self.rect_gesture, "RECOGNIZING NOW"),
        ):
            x, y, w, h = rect
            self._text(st, title, (x + 14 * s, y + 22 * s), 0.42, c["accent"], 1, spacing=2.4)
            cv2.line(st, (int(x + 14 * s), int(y + 28 * s)), (int(x + w - 14 * s), int(y + 28 * s)), c["accent"], 1)
            cv2.line(st, (int(x + 14 * s), int(y + 29 * s)), (int(x + 60 * s), int(y + 29 * s)), c["accent2"], max(1, self._px(2)))
            cv2.circle(st, (int(x + w - 18 * s), int(y + 22 * s)), self._px(3), c["accent2"], -1, cv2.LINE_AA)

        # status row labels
        for index, label in enumerate(self.ROWS):
            yy = self.row_y0 + index * self.row_dy
            self._text(st, label, (self.rect_status[0] + 14 * s, yy), 0.36, c["dim"], 1, spacing=1.2)
            cv2.circle(st, (int(self.rect_status[0] + 152 * s), int(yy - 4 * s)), self._px(1.6),
                       tuple(int(v * 0.6) for v in c["accent"]), -1, cv2.LINE_AA)

        # bar labels
        for index, label in enumerate(("VOLUME", "DISPLAY", "TRACKING")):
            yy = self.bar_y0 + index * self.bar_dy
            self._text(st, label, (self.rect_control[0] + 14 * s, yy - 7 * s), 0.34, c["dim"], 1, spacing=1.2)

        # active tracking region
        cfg = self.cfg
        rx0, ry0 = int(cfg.ROI_LEFT * self.w), int(cfg.ROI_TOP * self.h)
        rx1, ry1 = int(cfg.ROI_RIGHT * self.w), int(cfg.ROI_BOTTOM * self.h)
        rc = tuple(int(v * 0.5) for v in c["accent"])
        cv2.rectangle(st, (rx0, ry0), (rx1, ry1), rc, 1, cv2.LINE_AA)
        self._corners(st, rx0, ry0, rx1 - rx0, ry1 - ry0, 16, c["accent"], 1)
        label = "ACTIVE TRACKING AREA"
        lw = self._text_width(label, 0.30, spacing=1.4)
        self._text(st, label, (rx1 - 8 * s - lw, ry1 - 8 * s), 0.30, rc, 1, spacing=1.4)

        # arc reactor label
        rcx, rcy, rr = self.reactor
        self._text(st, "ARC REACTOR", (rcx, rcy + rr + 20 * s), 0.32, c["dim"], 1, spacing=2.0, center=True)

        # gesture panel R/L prefixes
        gx, gy, gw, gh = self.rect_gesture
        self._text(st, "R", (gx + 16 * s, gy + 54 * s), 0.36, c["dim"], 1)
        self._text(st, "L", (gx + 16 * s, gy + 78 * s), 0.36, c["dim"], 1)

        # outer frame
        cv2.rectangle(st, (0, 0), (self.w - 1, self.h - 1), c["accent"], max(1, self._px(1)), cv2.LINE_AA)
        self._corners(st, 6, 6, self.w - 12, self.h - 12, 26, c["accent2"], 2)

        gray = cv2.cvtColor(st, cv2.COLOR_BGR2GRAY)
        _, self._static_mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY)

    # =====================================================================
    #  Dynamic elements
    # =====================================================================
    def _top_stats(self, canvas, info) -> None:
        c = self.colors
        uptime = int(max(0.0, min(_safe(info.get("uptime", 0)), 359999.0)))
        clock = f"{uptime // 3600:02d}:{(uptime // 60) % 60:02d}:{uptime % 60:02d}"
        fps = max(0.0, min(_safe(info.get("fps", 0)), 999.0))
        self._text(canvas, f"FPS {int(round(fps)):03d}    UPTIME {clock}",
                   (self.w - 210 * self.s, 23 * self.s), 0.36, c["text"], 1)
        if not info["state"].paused and int(self._time * 2) % 2 == 0:
            cv2.circle(canvas, (int(self.w - 224 * self.s), int(18 * self.s)), self._px(3), c["hot"], -1, cv2.LINE_AA)

    def _draw_values(self, canvas, info) -> None:
        c = self.colors
        state = info["state"]
        x = self.rect_status[0]

        light = _safe(info.get("light", 0.5), 0.5)
        if light < 0.16:
            light_text, light_col = f"{int(light * 100):3d}% LOW", c["hot"]
        elif light > 0.88:
            light_text, light_col = f"{int(light * 100):3d}% HIGH", c["accent2"]
        else:
            light_text, light_col = f"{int(light * 100):3d}% OK", c["ok"]

        cursor_text = "LOCK" if state.mode == "LOCKED" else ("ACTIVE" if state.cursor else "IDLE")
        values = (
            (str(len(state.hands)), c["accent"]),
            (state.mode, c["accent2"]),
            (state.gesture_r, c["accent"]),
            (state.gesture_l, c["hot"]),
            (cursor_text, c["accent"]),
            (f"{int(_safe(state.activity) * 100):3d}%", c["accent"]),
            (light_text, light_col),
        )
        for index, (text, col) in enumerate(values):
            self._text(canvas, text, (x + 162 * self.s, self.row_y0 + index * self.row_dy), 0.36, col, 1, spacing=0.8)

    def _bar(self, canvas, key: str, index: int, value: float, text: str,
             active: bool = False, available: bool = True) -> None:
        """Segmented percentage bar with a smooth animated fill and leading edge."""
        c = self.colors
        x = self.rect_control[0] + 14 * self.s
        y = self.bar_y0 + index * self.bar_dy
        w = self.rect_control[2] - 28 * self.s
        h = 8 * self.s
        value = max(0.0, min(100.0, _safe(value)))

        shown = self._bar_anim.get(key, value)
        shown += (value - shown) * 0.25
        self._bar_anim[key] = shown

        col = c["accent"] if available else c["dim"]
        if active:
            col = c["accent2"]

        self._text(canvas, text, (x + w - self._text_width(text, 0.34), y - 7 * self.s), 0.34, col, 1)
        cv2.rectangle(canvas, (int(x), int(y)), (int(x + w), int(y + h)),
                      tuple(int(v * 0.5) for v in c["accent"]), 1)
        seg = w / 22.0
        for i in range(22):
            sx0 = int(x + i * seg + seg * 0.18)
            sx1 = int(x + (i + 1) * seg - seg * 0.18)
            if sx1 <= sx0:
                continue
            on = (i + 0.5) * 100.0 / 22.0 <= shown
            cv2.rectangle(canvas, (sx0, int(y)), (sx1, int(y + h)),
                          col if on else tuple(int(v * 0.22) for v in c["accent"]), -1)
        fill = int(w * shown / 100.0)
        if fill > 1:
            cv2.line(canvas, (int(x + fill), int(y - 2 * self.s)), (int(x + fill), int(y + h + 2 * self.s)),
                     (255, 255, 255) if available else c["dim"], max(1, self._px(1)), cv2.LINE_AA)

    def _draw_bars(self, canvas, info) -> None:
        controllers = info.get("controllers", {})
        volume = _safe(info.get("volume_level", 0))
        brightness = _safe(info.get("brightness_level", 0))
        self._bar(canvas, "vol", 0, volume, f"{int(volume):3d}%",
                  active=info.get("volume_active", False), available=controllers.get("volume", True))
        self._bar(canvas, "bri", 1, brightness, f"{int(brightness):3d}%",
                  active=info.get("brightness_active", False), available=controllers.get("brightness", True))
        quality = _safe(info.get("quality", 0.0)) * 100.0
        weak = quality < 35.0 or _safe(info.get("lost_for", 0.0)) > 1.5
        self._bar(canvas, "trk", 2, quality, f"{int(quality):3d}%", active=False, available=not weak)

    def _skeleton(self, canvas, glow, hand, color) -> None:
        px = hand.px
        t = max(1, self._px(1.6))
        gt = max(2, self._px(5))
        for a, b in HAND_CONNECTIONS:
            p1 = (int(px[a][0]), int(px[a][1]))
            p2 = (int(px[b][0]), int(px[b][1]))
            cv2.line(canvas, p1, p2, color, t, cv2.LINE_AA)
            cv2.line(glow, p1, p2, color, gt, cv2.LINE_AA)
        for index in range(21):
            p = (int(px[index][0]), int(px[index][1]))
            if index in FINGER_TIPS:
                cv2.circle(canvas, p, self._px(4), color, -1, cv2.LINE_AA)
                cv2.circle(canvas, p, self._px(8), color, max(1, self._px(1)), cv2.LINE_AA)
                cv2.circle(glow, p, self._px(7), color, -1, cv2.LINE_AA)
            else:
                cv2.circle(canvas, p, self._px(2), color, -1, cv2.LINE_AA)

    def _palm_hud(self, canvas, glow, hand, label, color) -> None:
        cx, cy = float(hand.palm[0]), float(hand.palm[1])
        r = max(28.0, float(hand.hand_size) * 1.22)
        a0 = int((self._time * 46) % 360)
        for (start, end) in ((a0, a0 + 62), (a0 + 180, a0 + 242)):
            cv2.ellipse(canvas, (int(cx), int(cy)), (int(r), int(r)), 0, start, end, color, self._px(1), cv2.LINE_AA)
            cv2.ellipse(glow, (int(cx), int(cy)), (int(r), int(r)), 0, start, end, color, self._px(3), cv2.LINE_AA)
        # thin outer ring with rotating ticks
        rr = int(r * 1.16)
        cv2.circle(canvas, (int(cx), int(cy)), rr, tuple(int(v * 0.35) for v in color), 1, cv2.LINE_AA)
        for k in range(12):
            angle = k * math.pi / 6.0 - self._time * 0.35
            ca, sa = math.cos(angle), math.sin(angle)
            cv2.line(canvas, (int(cx + ca * rr), int(cy + sa * rr)),
                     (int(cx + ca * (rr + 6 * self.s)), int(cy + sa * (rr + 6 * self.s))),
                     tuple(int(v * 0.6) for v in color), max(1, self._px(1)), cv2.LINE_AA)
        self._text(canvas, label, (cx, cy + r + 15 * self.s), 0.32, color, 1, spacing=1.2, center=True)

    def _reticle(self, canvas, glow, cx, cy, r, t, dragging=False) -> None:
        c = self.colors
        col = c["accent2"] if dragging else c["accent"]
        cxi, cyi, ri = int(cx), int(cy), int(r)
        gap = int(r * 0.55)
        for ang in (0, 90, 180, 270):
            a = math.radians(ang)
            p_in = (int(cx + math.cos(a) * gap), int(cy + math.sin(a) * gap))
            p_out = (int(cx + math.cos(a) * ri), int(cy + math.sin(a) * ri))
            cv2.line(canvas, p_in, p_out, col, self._px(1.4), cv2.LINE_AA)
            cv2.line(glow, p_in, p_out, col, self._px(5), cv2.LINE_AA)
        cv2.circle(canvas, (cxi, cyi), int(r * 0.22), col, -1, cv2.LINE_AA)
        cv2.circle(glow, (cxi, cyi), int(r * 0.30), col, -1, cv2.LINE_AA)
        a0 = int((t * 120) % 360)
        cv2.ellipse(canvas, (cxi, cyi), (ri + self._px(6), ri + self._px(6)), 0, a0, a0 + 70, col, self._px(1), cv2.LINE_AA)
        cv2.ellipse(canvas, (cxi, cyi), (ri + self._px(6), ri + self._px(6)), 0, a0 + 180, a0 + 250, col, self._px(1), cv2.LINE_AA)

    def _effects(self, canvas, glow, t: float) -> None:
        """Pointer trail and click sparks."""
        c = self.colors
        live = deque((x, y, ts) for (x, y, ts) in self.trail if 0.0 <= t - ts < 0.5)
        self.trail = live
        for index, (x, y, ts) in enumerate(live):
            age = (t - ts) / 0.5
            alpha = (1.0 - age) ** 1.6 * 0.55
            radius = max(1, int(self._px(8) * (1.0 - age)))
            col = tuple(int(v * alpha) for v in c["accent"])
            if any(col):
                cv2.circle(canvas, (int(x), int(y)), radius, col, -1, cv2.LINE_AA)
                if index > len(live) - 4:
                    cv2.circle(glow, (int(x), int(y)), radius, col, -1, cv2.LINE_AA)

        alive = []
        for (x, y, ts) in self.bursts:
            age = (t - ts) / 0.6
            if age >= 1.0:
                continue
            alive.append((x, y, ts))
            for k in range(8):
                angle = math.radians(k * 45 + age * 60)
                r0 = 6 * self.s + age * 26 * self.s
                r1 = r0 + 12 * self.s
                alpha = (1.0 - age) ** 2
                col = tuple(int(v * alpha) for v in c["accent2"])
                p0 = (int(x + math.cos(angle) * r0), int(y + math.sin(angle) * r0))
                p1 = (int(x + math.cos(angle) * r1), int(y + math.sin(angle) * r1))
                cv2.line(canvas, p0, p1, col, max(1, self._px(1.6)), cv2.LINE_AA)
                cv2.circle(glow, p1, self._px(3), col, -1, cv2.LINE_AA)
            radius = int(8 * self.s + age * 54 * self.s)
            cv2.circle(canvas, (int(x), int(y)), radius,
                       tuple(int(v * (1 - age) * 0.8) for v in c["accent2"]), max(1, self._px(1.2)), cv2.LINE_AA)
        self.bursts = alive

    def _ribbon(self, canvas, info) -> None:
        """Bottom strip: a live waveform of hand motion."""
        c = self.colors
        self._activity.append(max(0.0, min(1.0, _safe(info["state"].activity))))
        x, y, w, h = self.ribbon
        if w <= 30:
            return
        cv2.rectangle(canvas, (int(x - 5 * self.s), int(y - 5 * self.s)),
                      (int(x + w + 5 * self.s), int(y + h + 5 * self.s)),
                      tuple(int(v * 0.45) for v in c["accent"]), 1, cv2.LINE_AA)
        step = w / 72.0
        for i, activity in enumerate(self._activity):
            bar = int(h * (0.12 + 0.88 * activity))
            px = int(x + i * step)
            col = c["accent2"] if activity > 0.55 else c["accent"]
            cv2.line(canvas, (px, int(y + h)), (px, int(y + h - bar)), col, max(1, int(step) + 1), cv2.LINE_AA)
        self._text(canvas, "MOTION", (x - 4 * self.s, y - 9 * self.s), 0.30, c["dim"], 1, spacing=1.2)

    def _mini_hand(self, canvas, hand, bx: float, by: float, size: float, color) -> None:
        """Thumbnail of the live hand pose — exactly what the model sees."""
        pts = np.asarray(hand.norm[:, :2], dtype=np.float32)
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        span = np.maximum(hi - lo, 1e-3)
        scale = size / float(max(span[0], span[1]))
        ox = bx + (size - span[0] * scale) * 0.5 - lo[0] * scale
        oy = by + (size - span[1] * scale) * 0.5 - lo[1] * scale
        pix = [(int(px * scale + ox), int(py * scale + oy)) for px, py in pts]
        cv2.rectangle(canvas, (int(bx - 4 * self.s), int(by - 4 * self.s)),
                      (int(bx + size + 4 * self.s), int(by + size + 4 * self.s)),
                      tuple(int(v * 0.35) for v in color), 1, cv2.LINE_AA)
        for a, b in HAND_CONNECTIONS:
            cv2.line(canvas, pix[a], pix[b], color, max(1, self._px(1)), cv2.LINE_AA)
        for tip in FINGER_TIPS:
            cv2.circle(canvas, pix[tip], max(1, self._px(2)), color, -1, cv2.LINE_AA)

    def _arc_reactor(self, canvas, glow, cx, cy, r, t, energy, labels=True) -> None:
        c = self.colors
        col = c["accent"]
        cxi, cyi, ri = int(cx), int(cy), int(r)
        pulse = 0.5 + 0.5 * math.sin(t * 2.4)
        # glowing core
        for i in range(14, 0, -1):
            f = i / 14.0
            k = (1.0 - f) * (0.55 + 0.45 * energy) * (0.78 + 0.22 * pulse)
            cv2.circle(glow, (cxi, cyi), max(int(ri * 0.46 * f), 1),
                       (int(col[0] * k), int(col[1] * k), int(col[2] * k)), -1, cv2.LINE_AA)
        cv2.circle(canvas, (cxi, cyi), int(ri * 0.20), (255, 255, 255), -1, cv2.LINE_AA)
        # outer dashed ring
        n = 30
        for i in range(n):
            a0 = int((i * (360.0 / n) + t * 26) % 360)
            cv2.ellipse(canvas, (cxi, cyi), (ri, ri), 0, a0, a0 + 7, col, max(1, self._px(1.6)), cv2.LINE_AA)
            cv2.ellipse(glow, (cxi, cyi), (ri, ri), 0, a0, a0 + 7, col, max(2, self._px(5)), cv2.LINE_AA)
        # counter-rotating middle ring
        rm = int(ri * 0.76)
        for i in range(8):
            a0 = int((i * 45 - t * 40) % 360)
            cv2.ellipse(canvas, (cxi, cyi), (rm, rm), 0, a0, a0 + 26, c["accent2"], max(1, self._px(1.2)), cv2.LINE_AA)
            cv2.ellipse(glow, (cxi, cyi), (rm, rm), 0, a0, a0 + 26, c["accent2"], max(2, self._px(4)), cv2.LINE_AA)
        # triangular coils
        rt = int(ri * 0.58)
        for k in range(3):
            angle = math.radians(k * 120 + t * 12)
            px = int(cx + math.cos(angle) * rt)
            py = int(cy + math.sin(angle) * rt)
            size = int(ri * 0.14)
            pts = np.array([[px, py - size], [px + size, py + size * 0.7], [px - size, py + size * 0.7]], np.int32)
            cv2.polylines(canvas, [pts], True, col, max(1, self._px(1.2)), cv2.LINE_AA)
            cv2.polylines(glow, [pts], True, col, max(2, self._px(4)), cv2.LINE_AA)
        if labels:
            self._text(canvas, f"OUTPUT {int(40 + 60 * _safe(energy)):3d}%",
                       (cx, cy + ri + 34 * self.s), 0.32, col, 1, center=True)

    # =====================================================================
    #  Panels drawn every frame
    # =====================================================================
    def _mode_pill(self, canvas, info, t) -> None:
        """Top-centre pill: the current mode, a live hint, or a warning."""
        c = self.colors
        state = info["state"]
        light = _safe(info.get("light", 0.5), 0.5)
        lost = _safe(info.get("lost_for", 999.0), 999.0)
        quality = _safe(info.get("quality", 0.0))

        if self.cfg.SHOW_DIAGNOSTICS and light < 0.16:
            msg, col = "IMAGE TOO DARK  -  ADD LIGHT OR MOVE CLOSER", c["hot"]
        elif self.cfg.SHOW_DIAGNOSTICS and light > 0.90:
            msg, col = "BACKLIT  -  AVOID THE WINDOW BEHIND YOU", c["hot"]
        elif lost > 2.5:
            msg, col = "HAND NOT DETECTED  -  HOLD YOUR OPEN HAND CLOSER", c["accent2"]
        elif self.cfg.SHOW_DIAGNOSTICS and quality < 0.35 and lost < 1.2:
            msg, col = "WEAK TRACKING  -  BRIGHTEN THE ROOM OR MOVE CLOSER", c["accent2"]
        else:
            msg = state.mode
            col = c["accent2"] if state.mode not in ("STANDBY", "IDLE") else c["accent"]
            if state.paused:
                msg, col = "PAUSED", c["hot"]

        x, y, w, h = self.pill
        x0, y0 = int(x), int(y)
        x1, y1 = int(min(x + w, self.w)), int(min(y + h, self.h))
        if x1 > x0 and y1 > y0:
            roi = canvas[y0:y1, x0:x1]
            tile = roi.copy()
            tile[:] = tuple(int(v * 0.55) for v in c["panel"])
            cv2.addWeighted(tile, 0.78, roi, 0.22, 0, roi)
            cv2.rectangle(canvas, (x0, y0), (x1, y1), col, 1, cv2.LINE_AA)
        self._text(canvas, msg, ((x0 + x1) / 2, y + 18 * self.s), 0.40, col, 1, spacing=1.6, center=True)

        hint = self._hints.get(state.mode, "")
        if hint and int(t * 1.4) % 2 == 0:
            self._text(canvas, hint, ((x0 + x1) / 2, y + h + 18 * self.s), 0.34, c["text"], 1, spacing=0.8, center=True)

    def _toasts(self, canvas, info, now) -> None:
        """Glass notifications for completed actions."""
        c = self.colors
        events = info.get("events") or []
        fresh = [(ts, msg) for ts, msg in events if 0.0 <= _safe(now - ts, 99.0) < 1.3]
        if not fresh:
            return
        fresh = fresh[-3:]
        x, y, w, h = self.pill
        y0 = y + h + 34 * self.s
        for index, (ts, msg) in enumerate(reversed(fresh)):
            age = _safe(now - ts, 9.0)
            slide = min(1.0, age / 0.16)
            fade = 1.0 if age < 0.9 else max(0.0, 1.0 - (age - 0.9) / 0.4)
            width = self._text_width(msg, 0.42, spacing=1.2) + 34 * self.s
            bx0 = (self.w - width) / 2
            bx1 = bx0 + width
            by0 = y0 + index * 30 * self.s + (1.0 - slide) * -14 * self.s
            by1 = by0 + 24 * self.s

            low = msg.lower()
            if "click" in low or "menu" in low:
                col = c["accent2"]
            elif "screenshot" in low or "media" in low:
                col = c["ok"]
            elif "release" in low:
                col = c["dim"]
            else:
                col = c["accent"]

            bx0i, by0i, bx1i, by1i = int(bx0), int(by0), int(bx1), int(by1)
            if bx1i > bx0i and by1i > by0i:
                roi = canvas[by0i:by1i, bx0i:bx1i]
                blob = np.empty_like(roi)
                blob[:] = tuple(int(v * 0.5) for v in c["panel"])
                cv2.addWeighted(blob, 0.72 * fade, roi, 1.0 - 0.72 * fade, 0, roi)
                cv2.rectangle(canvas, (bx0i, by0i), (bx1i, by1i),
                              tuple(int(v * fade) for v in col), 1, cv2.LINE_AA)
            dot = (int(bx0 + 14 * self.s), int((by0 + by1) / 2))
            cv2.circle(canvas, dot, self._px(5), tuple(int(v * fade) for v in col), -1, cv2.LINE_AA)
            if col == c["ok"]:
                mark = tuple(int(v * fade) for v in (14, 26, 20))
                cv2.line(canvas, (dot[0] - 3, dot[1]), (dot[0] - 1, dot[1] + 3), mark, max(1, self._px(1.6)), cv2.LINE_AA)
                cv2.line(canvas, (dot[0] - 1, dot[1] + 3), (dot[0] + 4, dot[1] - 3), mark, max(1, self._px(1.6)), cv2.LINE_AA)
            self._text(canvas, msg, ((bx0 + bx1) / 2 + 8 * self.s, by1 - 8 * self.s), 0.42,
                       tuple(int(v * fade) for v in c["text"]), 1, spacing=1.2, center=True)

    def _event_log(self, canvas, info, now) -> None:
        c = self.colors
        x, y, w, h = self.rect_events
        events = list(info.get("events") or [])[-5:]
        yy = y + 44 * self.s
        if not events:
            self._text(canvas, "> awaiting input", (x + 16 * self.s, yy), 0.36, c["dim"], 1)
            return
        for (ts, msg) in events:
            age = _safe(now - ts, 9.0)
            col = c["accent2"] if age < 1.0 else c["text"]
            try:
                stamp = time.strftime(
                    "%H:%M:%S",
                    time.localtime(_safe(ts, 0.0) + time.time() - time.perf_counter()),
                )
            except (ValueError, OSError, OverflowError):
                stamp = "--:--:--"
            self._text(canvas, f"[{stamp}]  {msg}", (x + 16 * self.s, yy), 0.34, col, 1)
            yy += 17 * self.s

    def _gesture_readout(self, canvas, info) -> None:
        c = self.colors
        state = info["state"]
        x, y, w, h = self.rect_gesture
        self._text(canvas, state.gesture_r if state.gesture_r != "-" else "IDLE",
                   (x + 40 * self.s, y + 54 * self.s), 0.46, c["accent"], 1, spacing=1.2)
        self._text(canvas, state.gesture_l if state.gesture_l != "-" else "IDLE",
                   (x + 40 * self.s, y + 78 * self.s), 0.46, c["hot"], 1, spacing=1.2)

        progress = _safe(getattr(state, "hold_progress", 0.0))
        if progress > 0.02:
            cx, cy, radius = int(x + 26 * self.s), int(y + 74 * self.s), int(11 * self.s)
            cv2.circle(canvas, (cx, cy), radius, tuple(int(v * 0.35) for v in c["accent2"]), 1, cv2.LINE_AA)
            cv2.ellipse(canvas, (cx, cy), (radius, radius), 0, -90, -90 + 360 * min(1.0, progress),
                        c["ok"] if progress >= 1.0 else c["accent2"], max(2, self._px(2)), cv2.LINE_AA)

        hint = self._hints.get(state.mode, "")
        if hint:
            self._text(canvas, hint, (x + 16 * self.s, y + 106 * self.s), 0.32, c["text"], 1, spacing=0.4)

        right = next((h for h in state.hands if h.label == "Right"), None)
        left = next((h for h in state.hands if h.label == "Left"), None)
        shown = right or left
        if shown is not None:
            self._mini_hand(canvas, shown, x + w - 74 * self.s, y + 32 * self.s, 60 * self.s,
                            c["accent"] if right is not None else c["hot"])

    # ------------------------------------------------------------- radial menu
    def _radial_menu(self, canvas, glow, state) -> None:
        if not getattr(state, "menu_open", False) or not getattr(state, "menu_origin", None):
            return
        c = self.colors
        cx, cy = float(state.menu_origin[0]), float(state.menu_origin[1])
        radius = self.cfg.RADIAL_MENU_RADIUS * self.s
        inner = self.cfg.RADIAL_MENU_DEADZONE * self.s
        count = len(self.cfg.RADIAL_ITEMS)

        pad = int(radius + 46 * self.s)
        x0, y0 = max(0, int(cx - pad)), max(0, int(cy - pad))
        x1, y1 = min(self.w, int(cx + pad)), min(self.h, int(cy + pad))
        if x1 <= x0 or y1 <= y0:
            return
        sub = canvas[y0:y1, x0:x1]
        mask = np.zeros(sub.shape[:2], np.uint8)
        cv2.circle(mask, (int(cx - x0), int(cy - y0)), int(radius + 34 * self.s), 255, -1)
        selected = mask > 0
        base = np.empty_like(sub)
        base[:] = self.colors["panel"]
        sub[selected] = (sub[selected].astype(np.float32) * 0.28
                         + base[selected].astype(np.float32) * 0.72).astype(np.uint8)

        hovered = int(getattr(state, "menu_index", -1))
        for i, label in enumerate(self.cfg.RADIAL_ITEMS):
            a0 = -90 + i * (360.0 / count) - 180.0 / count
            a1 = a0 + 360.0 / count
            mid = math.radians(a0 + 180.0 / count)
            hot = i == hovered
            col = c["accent2"] if hot else c["dim"]
            if hot:
                pts = [np.array([[cx, cy]], np.float32)]
                for a in np.linspace(a0, a1, 14):
                    rad = math.radians(a)
                    pts.append(np.array([[cx + math.cos(rad) * radius, cy + math.sin(rad) * radius]], np.float32))
                poly = np.vstack(pts).astype(np.int32)
                px0, py0 = poly.min(axis=0)
                px1, py1 = poly.max(axis=0)
                px0, py0 = max(0, int(px0)), max(0, int(py0))
                px1, py1 = min(self.w, int(px1) + 1), min(self.h, int(py1) + 1)
                if px1 > px0 and py1 > py0:
                    roi = canvas[py0:py1, px0:px1]
                    tile = np.zeros_like(roi)
                    cv2.fillPoly(tile, [poly - np.array([px0, py0])], c["accent2"])
                    mask_tile = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
                    cv2.copyTo(cv2.addWeighted(roi, 0.78, tile, 0.22, 0), mask_tile, roi)
                cv2.polylines(glow, [poly], True, c["accent2"], self._px(4), cv2.LINE_AA)
            cv2.line(canvas,
                     (int(cx + math.cos(math.radians(a0)) * inner), int(cy + math.sin(math.radians(a0)) * inner)),
                     (int(cx + math.cos(math.radians(a0)) * radius), int(cy + math.sin(math.radians(a0)) * radius)),
                     tuple(int(v * 0.6) for v in c["accent"]), 1, cv2.LINE_AA)
            lx = cx + math.cos(mid) * (radius * 0.74)
            ly = cy + math.sin(mid) * (radius * 0.74)
            width = self._text_width(label, 0.32, spacing=0.6)
            cosv = math.cos(mid)
            if cosv < -0.25:
                self._text(canvas, label, (lx - width / 2 - 34 * self.s, ly + 4 * self.s), 0.32, col, 2 if hot else 1, spacing=0.6)
            elif cosv > 0.25:
                self._text(canvas, label, (lx - width / 2 + 34 * self.s, ly + 4 * self.s), 0.32, col, 2 if hot else 1, spacing=0.6)
            else:
                self._text(canvas, label, (lx, ly + 4 * self.s), 0.32, col, 2 if hot else 1, spacing=0.6, center=True)

        cv2.circle(canvas, (int(cx), int(cy)), int(radius), c["accent"], self._px(1), cv2.LINE_AA)
        cv2.circle(glow, (int(cx), int(cy)), int(radius), c["accent"], self._px(3), cv2.LINE_AA)
        cv2.circle(canvas, (int(cx), int(cy)), int(inner), tuple(int(v * 0.7) for v in c["accent"]), 1, cv2.LINE_AA)
        cv2.circle(canvas, (int(cx), int(cy)), self._px(5), c["accent"], -1, cv2.LINE_AA)

        right = next((h for h in state.hands if h.label == "Right"), None)
        if right is None and state.hands:
            right = state.hands[-1]
        if right is not None:
            tip = right.px[8]
            cv2.line(canvas, (int(cx), int(cy)), (int(tip[0]), int(tip[1])), c["accent2"], self._px(1), cv2.LINE_AA)
            cv2.circle(canvas, (int(tip[0]), int(tip[1])), self._px(4), c["accent2"], -1, cv2.LINE_AA)
        self._text(canvas, "POINT AT AN ITEM   -   PINCH TO SELECT   -   FIST TO CANCEL",
                   (cx, cy + radius + 24 * self.s), 0.32, c["text"], 1, spacing=1.0, center=True)

    def _scan_sweep(self, canvas, t) -> None:
        """Slow horizontal refresh band, for the CRT feel."""
        band = 46 * self.s
        y = ((t * 0.42) % 1.0) * (self.h + 2 * band) - band
        y0 = max(0, int(y - band))
        y1 = min(self.h, int(y + band))
        if y1 <= y0:
            return
        rows = np.arange(y0, y1, dtype=np.float32)
        alpha = np.clip(1.0 - np.abs(rows - y) / band, 0.0, None) ** 2 * 0.24
        alpha = alpha[:, None, None]
        color = np.array(self.colors["accent"], np.float32)[None, None, :]
        region = canvas[y0:y1].astype(np.float32)
        canvas[y0:y1] = np.clip(region * (1.0 - alpha) + color * alpha, 0, 255).astype(np.uint8)

    # =====================================================================
    #  Main render
    # =====================================================================
    def render(self, frame: np.ndarray, info: dict) -> np.ndarray:
        now = time.perf_counter()
        t = self._time = now - self.t0
        self._fade = min(1.0, self._fade + 0.09)
        state = info["state"]

        canvas = cv2.multiply(frame, self._vignette, scale=1.0 / 255.0)
        glow = np.zeros_like(canvas)

        # hands and pointer
        if self.cfg.SHOW_SKELETON:
            for hs in state.hands:
                color = self.colors["hot"] if hs.label == "Left" else self.colors["accent"]
                self._skeleton(canvas, glow, hs, color)
            for hs in state.hands:
                label = "L-HAND" if hs.label == "Left" else "R-HAND"
                self._palm_hud(canvas, glow, hs, label,
                               self.colors["hot"] if hs.label == "Left" else self.colors["accent"])

        right = next((h for h in state.hands if h.label == "Right"), None)
        if right is None and state.hands:
            right = state.hands[-1]
        if right is not None and state.mode in ("CURSOR", "CLICK", "DRAG", "RIGHT CLICK"):
            tip = right.px[8]
            self.trail.append((float(tip[0]), float(tip[1]), t))
            self._reticle(canvas, glow, float(tip[0]), float(tip[1]),
                          20 * self.s + 8 * self.s * _safe(state.activity), t, dragging=state.drag)
            if state.click_down:
                self.pulses.append([float(tip[0]), float(tip[1]), t])
                self.bursts.append((float(tip[0]), float(tip[1]), t))
        self._effects(canvas, glow, t)

        self.pulses = [p for p in self.pulses if (t - p[2]) < 0.55]
        for pulse in self.pulses:
            age = (t - pulse[2]) / 0.55
            radius = int(14 * self.s + age * 92 * self.s)
            alpha = 1.0 - age
            col = tuple(int(v * alpha) for v in self.colors["accent2"])
            cv2.circle(canvas, (int(pulse[0]), int(pulse[1])), radius, col, max(1, self._px(1.6)), cv2.LINE_AA)
            cv2.circle(glow, (int(pulse[0]), int(pulse[1])), radius, col, max(2, self._px(4)), cv2.LINE_AA)

        self._arc_reactor(canvas, glow, self.reactor[0], self.reactor[1], self.reactor[2], t, state.activity)

        # composite the glow before the panels so the panels stay crisp
        sw, sh = max(self.w // 5, 1), max(self.h // 5, 1)
        small = cv2.resize(glow, (sw, sh), interpolation=cv2.INTER_AREA)
        halo = cv2.resize(cv2.GaussianBlur(small, (0, 0), 2.4), (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        wide = cv2.resize(cv2.GaussianBlur(small, (0, 0), 5.6), (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        canvas = cv2.addWeighted(canvas, 1.0, halo, 0.85, 0)
        canvas = cv2.addWeighted(canvas, 1.0, wide, 0.38, 0)

        self._blend_panels(canvas)
        cv2.copyTo(self._static, self._static_mask, canvas)
        if self._fade < 1.0:
            canvas = cv2.addWeighted(canvas, self._fade, frame, 1.0 - self._fade, 0)

        self._top_stats(canvas, info)
        self._draw_values(canvas, info)
        self._draw_bars(canvas, info)
        self._gesture_readout(canvas, info)
        self._event_log(canvas, info, now)
        self._radial_menu(canvas, glow, state)
        self._mode_pill(canvas, info, t)
        self._toasts(canvas, info, now)
        self._ribbon(canvas, info)
        self._scan_sweep(canvas, t)

        if state.paused:
            self._paused_overlay(canvas)
        if not state.hands:
            self._no_subject(canvas, t)
        if self.cfg.SAFE_MODE:
            self._badge(canvas, "SAFE MODE", self.w - 130 * self.s, self.h - 22 * self.s, self.colors["accent2"])
        return canvas

    def _no_subject(self, canvas, t) -> None:
        c = self.colors
        cx, cy = self.w / 2, self.h * 0.36
        if int(t * 1.6) % 2 == 0:
            self._text(canvas, "NO SUBJECT IN RANGE", (cx, cy), 0.62, c["accent2"], 2, spacing=3.0, center=True)
        self._text(canvas, "RAISE YOUR HAND TOWARD THE CAMERA", (cx, cy + 26 * self.s), 0.38, c["dim"], 1, spacing=1.6, center=True)

    def _paused_overlay(self, canvas) -> None:
        c = self.colors
        canvas[:] = cv2.addWeighted(canvas, 0.5, np.zeros_like(canvas), 0.5, 0)
        y = int(self.h // 2)
        cv2.line(canvas, (0, y - 28), (self.w, y - 28), c["hot"], 1, cv2.LINE_AA)
        cv2.line(canvas, (0, y + 28), (self.w, y + 28), c["hot"], 1, cv2.LINE_AA)
        self._text(canvas, "SYSTEM PAUSED", (self.w / 2, y + 12), 0.9, c["hot"], 2, spacing=6.0, center=True)
        self._text(canvas, "PRESS  P  TO RESUME", (self.w / 2, y + 48), 0.4, c["text"], 1, spacing=2.0, center=True)

    def _badge(self, canvas, text, cx, cy, color) -> None:
        width = self._text_width(text, 0.36, spacing=1.6)
        cv2.rectangle(canvas, (int(cx - width / 2 - 10 * self.s), int(cy - 13 * self.s)),
                      (int(cx + width / 2 + 10 * self.s), int(cy + 7 * self.s)), color, 1, cv2.LINE_AA)
        self._text(canvas, text, (cx, cy), 0.36, color, 1, spacing=1.6, center=True)

    # =====================================================================
    #  Boot sequence
    # =====================================================================
    def render_boot(self, frame, progress, lines) -> np.ndarray:
        t = self._time = time.perf_counter() - self.t0
        c = self.colors
        canvas = cv2.multiply(frame, self._vignette, scale=1.0 / 255.0)
        canvas = cv2.addWeighted(canvas, 0.32, np.zeros_like(canvas), 0.68, 0)
        glow = np.zeros_like(canvas)

        # slowly drifting background grid
        offset = int((t * 34) % 64)
        grid_col = (18, 20, 24)
        for gx in range(-64 + offset, self.w, 64):
            cv2.line(canvas, (gx, 0), (gx, self.h), grid_col, 1)
        for gy in range(-64, self.h, 64):
            cv2.line(canvas, (0, gy), (self.w, gy), grid_col, 1)
        for (x, y) in self._hexes:
            cv2.circle(canvas, (int(x), int(y)), 1, tuple(int(v * 0.3) for v in c["accent"]), -1, cv2.LINE_AA)

        cx, cy = self.w / 2, self.h / 2
        self._arc_reactor(canvas, glow, cx, cy, 70 * self.s, t, min(1.0, progress * 1.2), labels=False)

        radius = 108 * self.s
        cv2.ellipse(canvas, (int(cx), int(cy)), (int(radius), int(radius)), 0, -90, -90 + 360 * progress,
                    c["accent2"], max(2, self._px(3)), cv2.LINE_AA)
        cv2.ellipse(glow, (int(cx), int(cy)), (int(radius), int(radius)), 0, -90, -90 + 360 * progress,
                    c["accent2"], max(3, self._px(8)), cv2.LINE_AA)
        cv2.ellipse(canvas, (int(cx), int(cy)), (int(radius), int(radius)), 0, 0, 360,
                    tuple(int(v * 0.4) for v in c["accent"]), 1, cv2.LINE_AA)

        halo = cv2.resize(
            cv2.GaussianBlur(cv2.resize(glow, (max(self.w // 4, 1), max(self.h // 4, 1)),
                                        interpolation=cv2.INTER_AREA), (0, 0), 3.0),
            (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        canvas = cv2.addWeighted(canvas, 1.0, halo, 0.9, 0)

        self._text(canvas, "INITIALIZING IRONVISION", (cx, 74 * self.s), 0.62, c["accent"], 2, spacing=3.4, center=True)
        self._text(canvas, "J.A.R.V.I.S. CLASS INTERFACE  //  BOOT SEQUENCE", (cx, 96 * self.s), 0.34, c["dim"], 1, spacing=1.8, center=True)

        bx, by = 68 * self.s, 168 * self.s
        self._text(canvas, "BOOT LOG", (bx, by - 18 * self.s), 0.36, c["dim"], 1, spacing=2.0)
        cv2.line(canvas, (int(bx), int(by - 12 * self.s)), (int(bx + 250 * self.s), int(by - 12 * self.s)),
                 tuple(int(v * 0.5) for v in c["accent"]), 1)
        tail = lines[-7:]
        for index, line in enumerate(tail):
            last = index == len(tail) - 1
            self._text(canvas, "> " + line, (bx, by + 8 * self.s), 0.40, c["accent"] if last else c["text"],
                       1, font=self.font_mono)
            if last and int(t * 10) % 2 == 0:          # blinking cursor
                width = self._text_width("> " + line, 0.40, font=self.font_mono)
                cv2.rectangle(canvas, (int(bx + width + 4 * self.s), int(by - 2 * self.s)),
                              (int(bx + width + 8 * self.s), int(by + 8 * self.s)), c["accent2"], -1)
            by += 18 * self.s
        self._text(canvas, f"{int(progress * 100):3d} %", (cx, cy + 132 * self.s), 0.62, c["accent2"], 2,
                   spacing=2.0, center=True)
        self._corners(canvas, 6, 6, self.w - 12, self.h - 12, 26, c["accent2"], 2)
        return canvas

    # =====================================================================
    #  Tutorial
    # =====================================================================
    def _panel_now(self, canvas, x, y, w, h, alpha=0.6, cut=14.0) -> None:
        """Draw a translucent panel immediately (used by the tutorial)."""
        x0, y0 = int(x), int(y)
        x1, y1 = int(min(x + w, self.w)), int(min(y + h, self.h))
        if x1 <= x0 or y1 <= y0:
            return
        sub = canvas[y0:y1, x0:x1]
        mask = np.zeros(sub.shape[:2], np.uint8)
        poly = self._cut_poly(x, y, w, h, cut)
        cv2.fillPoly(mask, [poly - np.array([x0, y0])], 255)
        selected = mask > 0
        base = np.empty_like(sub)
        base[:] = self.colors["panel"]
        sub[selected] = (sub[selected].astype(np.float32) * (1 - alpha)
                         + base[selected].astype(np.float32) * alpha).astype(np.uint8)
        cv2.polylines(canvas, [poly], True, self.colors["accent"], max(1, self._px(1)), cv2.LINE_AA)

    def _pose_diagram(self, canvas, glow, pts_norm, bx, by, bw, bh, color=None) -> None:
        color = color or self.colors["accent"]
        pts = [(bx + p[0] * bw, by + p[1] * bh) for p in pts_norm]
        palm = np.array([pts[i] for i in (0, 5, 9, 13, 17)], np.int32)
        ov = canvas.copy()
        cv2.fillConvexPoly(ov, palm, tuple(int(v * 0.5) for v in color))
        cv2.addWeighted(ov, 0.18, canvas, 0.82, 0, canvas)
        for a, b in HAND_CONNECTIONS:
            cv2.line(canvas, (int(pts[a][0]), int(pts[a][1])), (int(pts[b][0]), int(pts[b][1])),
                     color, max(2, self._px(2)), cv2.LINE_AA)
        for tip in FINGER_TIPS:
            p = (int(pts[tip][0]), int(pts[tip][1]))
            cv2.circle(canvas, p, max(4, self._px(6)), color, -1, cv2.LINE_AA)
            cv2.circle(glow, p, max(5, self._px(9)), color, -1, cv2.LINE_AA)

    def _hold_bar(self, canvas, x, y, w, h, value, active) -> None:
        c = self.colors
        col = c["ok"] if value >= 1.0 else (c["accent2"] if active else c["dim"])
        cv2.rectangle(canvas, (int(x), int(y)), (int(x + w), int(y + h)),
                      tuple(int(v * 0.6) for v in c["accent"]), 1)
        fill = int(w * max(0.0, min(1.0, _safe(value))))
        if fill > 0:
            cv2.rectangle(canvas, (int(x), int(y)), (int(x + fill), int(y + h)), col, -1)

    def render_tutorial(self, frame, info) -> np.ndarray:
        t = self._time = time.perf_counter() - self.t0
        c = self.colors
        calib = info.get("calib")
        canvas = cv2.multiply(frame, self._vignette, scale=1.0 / 255.0)
        canvas = cv2.addWeighted(canvas, 0.52 if not calib else 0.74,
                                 np.zeros_like(canvas), 0.48 if not calib else 0.26, 0)
        glow = np.zeros_like(canvas)
        for (x, y) in self._hexes:
            cv2.circle(canvas, (int(x), int(y)), 1, tuple(int(v * 0.3) for v in c["accent"]), -1, cv2.LINE_AA)
        for hs in info.get("states", []):
            self._skeleton(canvas, glow, hs, c["hot"] if hs.label == "Left" else c["accent"])

        bar = int(36 * self.s)
        cv2.rectangle(canvas, (0, 0), (self.w, bar), tuple(int(v * 0.72) for v in c["panel"]), -1)
        cv2.line(canvas, (0, bar), (self.w, bar), c["accent"], 1, cv2.LINE_AA)
        tw = self._text(canvas, "IRONVISION", (18 * self.s, 24 * self.s), 0.58, c["accent2"], 2, spacing=3.0)
        self._text(canvas, "SETUP  /  GESTURE GUIDE", (18 * self.s + tw + 16 * self.s, 24 * self.s),
                   0.34, c["dim"], 1, spacing=1.6)
        light = _safe(info.get("light", 0.5), 0.5)
        self._text(canvas, f"LIGHT {int(light * 100):3d}%", (self.w - 24 * self.s, 23 * self.s), 0.34,
                   c["hot"] if light < 0.16 else c["dim"], 1, center=True)

        if calib:
            self._tutorial_calibration(canvas, glow, info, calib, t)
        else:
            self._tutorial_card(canvas, glow, info, t)

        halo = cv2.resize(
            cv2.GaussianBlur(cv2.resize(glow, (max(self.w // 4, 1), max(self.h // 4, 1)),
                                        interpolation=cv2.INTER_AREA), (0, 0), 3.0),
            (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        canvas = cv2.addWeighted(canvas, 1.0, halo, 0.85, 0)
        self._corners(canvas, 6, 6, self.w - 12, self.h - 12, 26, c["accent2"], 2)
        return canvas

    def _tutorial_card(self, canvas, glow, info, t) -> None:
        c = self.colors
        s = self.s
        x0, y0 = 44 * s, 96 * s
        cw, ch = self.w - 88 * s, self.h - 192 * s
        self._panel_now(canvas, x0, y0, cw, ch, alpha=0.66)

        total = max(info.get("total", 1), 1)
        index = info.get("index", 0)
        self._text(canvas, f"STEP {index + 1} / {total}", (x0 + 18 * s, y0 + 26 * s), 0.42, c["accent"], 1, spacing=1.8)
        dx = x0 + cw - 24 * s
        for i in range(total - 1, -1, -1):
            col = c["ok"] if i < index else (c["accent2"] if i == index else tuple(int(v * 0.45) for v in c["accent"]))
            cv2.circle(canvas, (int(dx), int(y0 + 22 * s)), int(4 * s if i != index else 6 * s), col, -1, cv2.LINE_AA)
            dx -= 16 * s
        cv2.line(canvas, (int(x0 + 14 * s), int(y0 + 40 * s)), (int(x0 + cw - 14 * s), int(y0 + 40 * s)), c["accent"], 1)

        box = min(ch - 70 * s, 230 * s)
        dbx = x0 + 24 * s
        dby = y0 + (ch - box) / 2 + 6 * s
        is_left = info.get("pose_left", False)
        self._pose_diagram(canvas, glow, info.get("pose_norm", []), dbx, dby, box, box,
                           color=c["hot"] if is_left else c["accent"])

        hold = _safe(info.get("hold", 0.0))
        ccx, ccy = dbx + box / 2, dby + box / 2
        ring = int(box * 0.62)
        cv2.circle(canvas, (int(ccx), int(ccy)), ring, tuple(int(v * 0.35) for v in c["accent"]), 1, cv2.LINE_AA)
        ring_col = c["ok"] if hold >= 1.0 else c["accent2"]
        if hold > 0.002:
            cv2.ellipse(canvas, (int(ccx), int(ccy)), (ring, ring), 0, -90, -90 + 360 * hold,
                        ring_col, max(2, self._px(3)), cv2.LINE_AA)
            cv2.ellipse(glow, (int(ccx), int(ccy)), (ring, ring), 0, -90, -90 + 360 * hold,
                        ring_col, max(3, self._px(7)), cv2.LINE_AA)
        self._text(canvas, "LEFT HAND" if is_left else "RIGHT HAND", (ccx, dby + box + 22 * s), 0.34,
                   c["hot"] if is_left else c["accent"], 1, spacing=1.6, center=True)

        tx = x0 + box + 60 * s
        mid_x = (tx + x0 + cw) / 2
        cv2.line(canvas, (int(tx - 26 * s), int(y0 + 50 * s)), (int(tx - 26 * s), int(y0 + ch - 16 * s)),
                 tuple(int(v * 0.5) for v in c["accent"]), 1)
        self._text(canvas, info.get("title", ""), (tx, y0 + 74 * s), 0.56, c["accent"], 2, spacing=1.6)

        # description block
        text_x = x0 + cw - 26 * s
        self._text(canvas, info.get("headline", ""), (text_x, y0 + 108 * s), 0.46, c["text"], 1,
                   spacing=0.8, center=False)
        lines = info.get("lines", [])
        yy = y0 + 140 * s
        for line in lines[:3]:
            cv2.circle(canvas, (int(text_x - self._text_width(line, 0.36) - 14 * s), int(yy - 5 * s)),
                       self._px(3), c["accent2"], -1, cv2.LINE_AA)
            self._text(canvas, line, (text_x, yy), 0.36, c["accent2"], 1, spacing=0.4)
            yy += 22 * s
        tip = info.get("tip", "")
        if tip:
            self._text(canvas, tip, (text_x, y0 + ch - 46 * s), 0.32, tuple(int(v * 0.85) for v in c["dim"]), 1)

        status_y = y0 + ch - 24 * s
        if info.get("phase") == "ready":
            for i, line in enumerate((
                "POINT = MOVE     PINCH = CLICK     PEACE = SCROLL     FIST = LOCK",
                "4 FINGERS (R) = CONTROL MENU     L: 2 = DISPLAY   3 = VOLUME   4 = SHOT   5 = MEDIA",
            )):
                self._text(canvas, line, (mid_x, status_y - 34 * s + i * 18 * s), 0.36, c["text"], 1,
                           spacing=0.4, center=True)
        else:
            matched = bool(info.get("matched"))
            detected = bool(info.get("detected"))
            if not detected:
                light = _safe(info.get("light", 0.5), 0.5)
                if light < 0.16:
                    msg, col = "IMAGE TOO DARK  -  ADD LIGHT OR MOVE CLOSER", c["hot"]
                elif light > 0.90:
                    msg, col = "BACKLIT  -  MOVE AWAY FROM THE WINDOW BEHIND YOU", c["hot"]
                else:
                    msg, col = "NO HAND DETECTED  -  SHOW YOUR HAND TO THE CAMERA", c["hot"]
            elif matched:
                msg, col = "PERFECT!  HOLD IT THERE...", c["ok"]
            else:
                msg, col = "TRY THE POSE SHOWN ON THE LEFT  (N = SKIP)", c["accent2"]
            if int(t * 2.2) % 2 == 0 or matched or not detected:
                self._text(canvas, msg, (mid_x, status_y - 26 * s), 0.42, col, 1, spacing=1.4, center=True)
            self._hold_bar(canvas, mid_x - 150 * s, status_y - 12 * s, 300 * s, 7 * s, hold, matched)

        by = self.h - 62 * s
        self._panel_now(canvas, x0, by, cw, 44 * s, alpha=0.64, cut=10)
        self._text(canvas, "N / SPACE : NEXT STEP", (x0 + 20 * s, by + 27 * s), 0.38, c["accent"], 1, spacing=1.0)
        self._text(canvas, "ENTER : SKIP TUTORIAL", (x0 + 250 * s, by + 27 * s), 0.38, c["accent"], 1, spacing=1.0)
        self._text(canvas, "Q : QUIT", (x0 + 480 * s, by + 27 * s), 0.38, c["accent"], 1, spacing=1.0)
        self._text(canvas, "hold each pose for a moment", (x0 + cw - 20 * s, by + 27 * s), 0.34,
                   c["dim"], 1, center=False)

    def _tutorial_calibration(self, canvas, glow, info, calib, t) -> None:
        c = self.colors
        s = self.s
        targets = calib.get("targets", ())
        done = calib.get("done", [])
        current = calib.get("current", 0)
        roi = calib.get("roi")
        if roi:
            x0, x1, y0, y1 = roi[0] * self.w, roi[1] * self.w, roi[2] * self.h, roi[3] * self.h
            cv2.rectangle(canvas, (int(x0), int(y0)), (int(x1), int(y1)), c["ok"], max(1, self._px(1.5)), cv2.LINE_AA)
            self._corners(canvas, x0, y0, x1 - x0, y1 - y0, 20, c["ok"], 2)

        for index, (tx, ty) in enumerate(targets):
            px, py = int(tx * self.w), int(ty * self.h)
            hit = index < len(done) and done[index]
            now_target = (index == current) and not hit
            col = c["ok"] if hit else (c["accent2"] if now_target else tuple(int(v * 0.55) for v in c["accent"]))
            radius = 26 * s
            cv2.circle(canvas, (px, py), int(radius), col, max(1, self._px(1.5)), cv2.LINE_AA)
            if now_target:
                cv2.circle(canvas, (px, py), int(radius + 10 * s * (1 + math.sin(t * 5.0))), col,
                           max(1, self._px(1)), cv2.LINE_AA)
                cv2.circle(glow, (px, py), int(radius), col, self._px(6), cv2.LINE_AA)
            if hit:
                cv2.line(canvas, (px - int(radius * 0.45), py), (px - int(radius * 0.1), py + int(radius * 0.4)),
                         col, max(2, self._px(3)), cv2.LINE_AA)
                cv2.line(canvas, (px - int(radius * 0.1), py + int(radius * 0.4)),
                         (px + int(radius * 0.5), py - int(radius * 0.4)), col, max(2, self._px(3)), cv2.LINE_AA)
            else:
                self._text(canvas, str(index + 1), (px, py + 7 * s), 0.5, col, 1, center=True)

        tip = calib.get("tip")
        if tip:
            cv2.circle(canvas, (int(tip[0] * self.w), int(tip[1] * self.h)), self._px(6), c["accent2"], -1, cv2.LINE_AA)
            cv2.circle(glow, (int(tip[0] * self.w), int(tip[1] * self.h)), self._px(6), c["accent2"], -1, cv2.LINE_AA)

        x0, cw = 44 * s, self.w - 88 * s
        by = self.h - 124 * s
        self._panel_now(canvas, x0, by, cw, 96 * s, alpha=0.7)
        if calib.get("finished") and calib.get("skipped"):
            self._text(canvas, "CALIBRATION SKIPPED - HAND NOT TRACKED PROPERLY", (x0 + 20 * s, by + 30 * s),
                       0.44, c["hot"], 1, spacing=1.2)
            self._text(canvas, "PREVIOUS SETTINGS KEPT  -  PRESS  C  TO RETRY", (x0 + 20 * s, by + 56 * s),
                       0.36, c["dim"], 1, spacing=1.0)
            return
        self._text(canvas, "CALIBRATION", (x0 + 20 * s, by + 28 * s), 0.5, c["accent"], 1, spacing=2.4)
        self._text(canvas, info.get("title", ""), (x0 + 20 * s, by + 48 * s), 0.36, c["dim"], 1, spacing=1.2)
        self._text(canvas, info.get("headline", ""), (x0 + cw - 20 * s, by + 12 * s), 0.44, c["text"], 1,
                   center=False)
        self._text(canvas, info.get("lines", [""])[0], (x0 + cw - 20 * s, by + 42 * s), 0.36, c["accent2"], 1)
        progress = _safe(calib.get("progress", 0.0))
        self._hold_bar(canvas, x0 + 20 * s, by + 70 * s, cw * 0.34, 9 * s, progress, True)
        self._text(canvas, f"CALIBRATION {int(progress * 100):3d}%", (x0 + 20 * s + cw * 0.34 + 12 * s, by + 79 * s),
                   0.34, c["dim"], 1, spacing=0.8)
        self._text(canvas, "N : NEXT     ESC : SKIP", (x0 + cw * 0.52, by + 79 * s), 0.36, c["accent"], 1, spacing=1.0)
