"""Image and signal conditioning that sits between the camera and recognition.

Two jobs:

* :class:`FrameEnhancer` brightens and equalises dark or back-lit frames so the
  hand model can actually see your hand.
* :class:`LandmarkSmoother` applies a One-Euro filter to the 21 hand landmarks.
  The filter is designed for exactly this case: it removes jitter while the hand
  is still and adds almost no lag while it moves.
"""

from __future__ import annotations

import math

import cv2
import numpy as np


# ===========================================================================
#  Frame enhancement
# ===========================================================================
class FrameEnhancer:
    """Contrast/brightness boost for weak cameras and dim rooms."""

    def __init__(self, clip_limit: float = 2.4, tiles: int = 8, dark_threshold: float = 92.0):
        self._clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tiles, tiles))
        self.dark_threshold = dark_threshold
        self._gamma_tables: dict[float, np.ndarray] = {}

    def _gamma_table(self, gamma: float) -> np.ndarray:
        key = round(gamma, 2)
        table = self._gamma_tables.get(key)
        if table is None:
            inverse = 1.0 / max(gamma, 0.05)
            table = np.array(
                [((i / 255.0) ** inverse) * 255 for i in range(256)], dtype=np.uint8
            )
            self._gamma_tables[key] = table
        return table

    def apply(self, bgr: np.ndarray) -> tuple[np.ndarray, float]:
        """Return ``(enhanced_image, estimated_light_level)``.

        The light level is the mean luminance of the *original* frame, in 0..1.
        """
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        lum = lab[:, :, 0]
        level = float(cv2.mean(lum)[0]) / 255.0

        # Very dark frames get a gamma lift first, applied to luminance only.
        if level < self.dark_threshold / 255.0:
            gamma = 1.0 + (self.dark_threshold / 255.0 - level) * 2.2
            lum = cv2.LUT(lum, self._gamma_table(gamma))

        lab[:, :, 0] = self._clahe.apply(lum)
        enhanced = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
        # A light blur removes sensor noise, which makes the landmarks steadier.
        cv2.GaussianBlur(enhanced, (3, 3), 0, dst=enhanced)
        return enhanced, level


def frame_light(bgr: np.ndarray) -> float:
    """Mean brightness of a frame in 0..1 (cheap, for the HUD meter)."""
    small = cv2.resize(bgr, (64, 36), interpolation=cv2.INTER_AREA)
    return float(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).mean()) / 255.0


# ===========================================================================
#  One-Euro filter
# ===========================================================================
def _alpha(cutoff: float, dt: float) -> float:
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / max(dt, 1e-6))


class OneEuro:
    """Low-pass filter whose cutoff rises with speed.

    Slow movement is smoothed heavily (kills jitter), fast movement is barely
    filtered (kills lag).
    """

    __slots__ = ("min_cutoff", "beta", "d_cutoff", "x", "dx")

    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.03, d_cutoff: float = 1.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.x: float | None = None
        self.dx = 0.0

    def reset(self) -> None:
        self.x = None
        self.dx = 0.0

    def __call__(self, value: float, dt: float) -> float:
        if self.x is None:
            self.x = value
            self.dx = 0.0
            return value
        dt = max(dt, 1e-6)
        dx = (value - self.x) / dt
        alpha_d = _alpha(self.d_cutoff, dt)
        dx_hat = alpha_d * dx + (1.0 - alpha_d) * self.dx
        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        alpha = _alpha(cutoff, dt)
        x_hat = alpha * value + (1.0 - alpha) * self.x
        self.x = x_hat
        self.dx = dx_hat
        return x_hat


# ===========================================================================
#  Landmark smoothing
# ===========================================================================
class LandmarkSmoother:
    """Smooths 21 hand landmarks given in normalised coordinates.

    Besides filtering, a landmark that jumps further than physically possible in
    one frame is clamped onto the reachable path, so the skeleton never teleports.
    """

    def __init__(
        self,
        n_points: int = 21,
        min_cutoff: float = 0.8,
        beta: float = 4.0,
        max_speed: float = 4.5,
    ):
        self.n = n_points
        self.max_speed = max_speed          # unit: frame widths per second
        self.fx = [OneEuro(min_cutoff, beta) for _ in range(n_points)]
        self.fy = [OneEuro(min_cutoff, beta) for _ in range(n_points)]
        self.prev: np.ndarray | None = None

    def reset(self) -> None:
        for filt in self.fx + self.fy:
            filt.reset()
        self.prev = None

    def apply(self, points: np.ndarray, dt: float) -> np.ndarray:
        """Filter ``points`` shaped (N, 3) and return the smoothed x/y pairs."""
        dt = min(max(dt, 1e-3), 0.25)
        pts = np.asarray(points, dtype=np.float32)[:, :2].copy()
        out = np.empty_like(pts)

        # Reject impossible jumps relative to the previous frame.
        if self.prev is not None:
            delta = pts - self.prev
            dist = np.linalg.norm(delta, axis=1)
            limit = self.max_speed * dt
            too_far = dist > limit
            if np.any(too_far):
                scale = (limit / np.maximum(dist, 1e-6))[too_far][:, None]
                pts[too_far] = self.prev[too_far] + delta[too_far] * scale

        for i in range(min(self.n, len(pts))):
            out[i, 0] = self.fx[i](float(pts[i, 0]), dt)
            out[i, 1] = self.fy[i](float(pts[i, 1]), dt)
        self.prev = out.copy()
        return out


class HandTrackMemory:
    """Keeps per-hand smoothers alive across frames by nearest-palm matching."""

    def __init__(self, **smoother_kwargs):
        self._kwargs = smoother_kwargs
        self._slots: list[tuple[np.ndarray, LandmarkSmoother]] = []

    def reset(self) -> None:
        self._slots.clear()

    def match(self, palm: np.ndarray) -> LandmarkSmoother:
        """Return the smoother whose previous palm centre is nearest."""
        best = None
        best_distance = 1e9
        for centre, smoother in self._slots:
            distance = float(np.linalg.norm(centre - palm))
            if distance < best_distance:
                best_distance, best = distance, smoother
        if best is None or best_distance > 0.25:
            best = LandmarkSmoother(**self._kwargs)
        return best

    def commit(self, palm: np.ndarray, smoother: LandmarkSmoother) -> None:
        self._slots = [(c, s) for c, s in self._slots if s is not smoother]
        self._slots.append((np.asarray(palm, dtype=np.float32), smoother))
        if len(self._slots) > 4:
            self._slots.pop(0)
