"""Canonical hand poses used to draw the tutorial diagrams.

Each pose is a list of 21 normalised ``(x, y)`` points following the MediaPipe
landmark order. They are validated against the very same recognition code that
the live app uses, so the picture and the behaviour always match.
"""

from __future__ import annotations

Point = tuple[float, float]

#: Right hand, palm towards the camera, all fingers extended.
OPEN: list[Point] = [
    (0.500, 0.860),
    (0.440, 0.800), (0.400, 0.740), (0.370, 0.690), (0.350, 0.640),
    (0.470, 0.620), (0.465, 0.500), (0.462, 0.430), (0.460, 0.360),
    (0.500, 0.600), (0.500, 0.470), (0.500, 0.400), (0.500, 0.330),
    (0.530, 0.620), (0.535, 0.500), (0.538, 0.430), (0.540, 0.370),
    (0.560, 0.660), (0.575, 0.570), (0.582, 0.510), (0.590, 0.460),
]

#: Index finger extended, everything else curled — the pointer pose.
POINT: list[Point] = [
    (0.500, 0.860),
    (0.430, 0.800), (0.405, 0.760), (0.430, 0.740), (0.470, 0.760),
    (0.470, 0.620), (0.465, 0.500), (0.462, 0.430), (0.460, 0.360),
    (0.500, 0.600), (0.510, 0.560), (0.510, 0.620), (0.500, 0.660),
    (0.530, 0.620), (0.540, 0.580), (0.540, 0.640), (0.530, 0.680),
    (0.560, 0.660), (0.570, 0.620), (0.570, 0.670), (0.560, 0.700),
]

#: Thumb and index tips touching — the click pose.
PINCH: list[Point] = [
    (0.500, 0.860),
    (0.450, 0.790), (0.420, 0.740), (0.440, 0.660), (0.470, 0.600),
    (0.470, 0.620), (0.465, 0.540), (0.462, 0.500), (0.478, 0.575),
    (0.510, 0.600), (0.515, 0.520), (0.515, 0.470), (0.515, 0.440),
    (0.540, 0.620), (0.545, 0.550), (0.545, 0.510), (0.545, 0.480),
    (0.565, 0.660), (0.575, 0.600), (0.575, 0.560), (0.575, 0.530),
]

#: Index and middle extended — scroll (right hand) or display (left hand).
PEACE: list[Point] = [
    (0.500, 0.860),
    (0.430, 0.800), (0.405, 0.760), (0.440, 0.720), (0.485, 0.700),
    (0.470, 0.620), (0.465, 0.500), (0.462, 0.430), (0.460, 0.360),
    (0.500, 0.600), (0.500, 0.470), (0.500, 0.400), (0.500, 0.330),
    (0.530, 0.620), (0.540, 0.580), (0.540, 0.640), (0.530, 0.680),
    (0.560, 0.660), (0.570, 0.620), (0.570, 0.670), (0.560, 0.700),
]

#: Three extended fingers — the volume pose.
THREE: list[Point] = [
    (0.500, 0.860),
    (0.430, 0.800), (0.405, 0.760), (0.440, 0.720), (0.485, 0.700),
    (0.470, 0.620), (0.465, 0.500), (0.462, 0.430), (0.460, 0.360),
    (0.500, 0.600), (0.500, 0.470), (0.500, 0.400), (0.500, 0.330),
    (0.530, 0.620), (0.535, 0.500), (0.538, 0.430), (0.540, 0.370),
    (0.560, 0.660), (0.570, 0.620), (0.570, 0.670), (0.560, 0.700),
]

#: Closed hand — locks the pointer.
FIST: list[Point] = [
    (0.500, 0.860),
    (0.430, 0.800), (0.420, 0.750), (0.460, 0.720), (0.510, 0.720),
    (0.470, 0.620), (0.470, 0.560), (0.485, 0.640), (0.500, 0.690),
    (0.500, 0.600), (0.500, 0.550), (0.510, 0.630), (0.520, 0.680),
    (0.530, 0.620), (0.535, 0.570), (0.540, 0.640), (0.545, 0.690),
    (0.560, 0.660), (0.570, 0.620), (0.575, 0.660), (0.575, 0.700),
]

#: Four extended fingers, thumb tucked — opens the radial menu.
FOUR: list[Point] = [
    (0.500, 0.860),
    (0.430, 0.800), (0.405, 0.760), (0.440, 0.720), (0.485, 0.700),
    (0.470, 0.620), (0.465, 0.500), (0.462, 0.430), (0.460, 0.360),
    (0.500, 0.600), (0.500, 0.470), (0.500, 0.400), (0.500, 0.330),
    (0.530, 0.620), (0.535, 0.500), (0.538, 0.430), (0.540, 0.370),
    (0.560, 0.660), (0.575, 0.570), (0.582, 0.510), (0.590, 0.460),
]

POSES: dict[str, list[Point]] = {
    "OPEN": OPEN,
    "POINT": POINT,
    "PINCH": PINCH,
    "PEACE": PEACE,
    "THREE": THREE,
    "FOUR": FOUR,
    "FIST": FIST,
}


def mirror(points: list[Point]) -> list[Point]:
    """Mirror a pose horizontally (used for the left hand)."""
    return [(1.0 - x, y) for x, y in points]


def get(name: str, left: bool = False) -> list[Point]:
    """Look up a pose by name, optionally mirrored."""
    pts = POSES.get(name.upper(), OPEN)
    return mirror(pts) if left else list(pts)


def to_pixels(points: list[Point], x: float, y: float, w: float, h: float) -> list[tuple[float, float]]:
    """Map normalised pose points into a rectangle on the image."""
    return [(x + px * w, y + py * h) for px, py in points]
