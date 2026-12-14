"""Render the README screenshots from the real HUD code.

The images are produced by driving the actual renderer with synthetic hands, so
they always match the shipping interface. Run from the repository root::

    python tools/make_screenshots.py
"""

from __future__ import annotations

import math
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ironvision import config, poses  # noqa: E402
from ironvision.gestures import GestureEngine  # noqa: E402
from ironvision.hud import HUD  # noqa: E402
from ironvision.tracker import Hand  # noqa: E402

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "images")
WIDTH, HEIGHT = 820, 460


def fake_camera(w: int, h: int, seed: int = 7) -> np.ndarray:
    """A plausible webcam frame: gradient background, head, soft noise."""
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    base = 40 + 55 * yy
    img = np.dstack([base * 0.75, base * 0.85, base * 1.0]).astype(np.uint8)
    img = np.ascontiguousarray(img)
    cv2.ellipse(img, (int(w * 0.5), int(h * 1.05)), (int(w * 0.30), int(h * 0.55)), 0, 0, 360, (58, 62, 70), -1)
    cv2.circle(img, (int(w * 0.5), int(h * 0.30)), int(h * 0.16), (74, 78, 86), -1)
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, 5, img.shape).astype(np.float32)
    return np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)


def hand(pose_name: str, label: str = "Right", dx: float = 0.0, dy: float = 0.0) -> Hand:
    points = poses.get(pose_name, left=(label == "Left"))
    return Hand(label, 0.97, [(x + dx, y + dy, 0.0) for x, y in points])


def info_for(engine, state, **overrides) -> dict:
    data = {
        "fps": 29.4, "state": state, "events": list(engine.events),
        "controllers": {"volume": True, "brightness": True},
        "volume_level": 55, "brightness_level": 72,
        "volume_active": False, "brightness_active": False,
        "uptime": 137, "quality": 0.86, "light": 0.52, "lost_for": 0.0,
    }
    data.update(overrides)
    return data


def render_steady(hud: HUD, background: np.ndarray, info: dict, frames: int = 40) -> np.ndarray:
    """Render enough frames for the fade-in and animations to settle."""
    out = None
    for _ in range(frames):
        out = hud.render(background.copy(), info)
    return out


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    background = fake_camera(WIDTH, HEIGHT)
    saved = []

    # 1) pointer with trail -------------------------------------------------
    hud = HUD(config, WIDTH, HEIGHT)
    engine = GestureEngine(config, 1920, 1080)
    out = None
    for i in range(46):
        angle = i * 0.30
        state = engine.update([hand("POINT", dx=math.cos(angle) * 0.11 - 0.02,
                                    dy=math.sin(angle) * 0.06 - 0.03)], WIDTH, HEIGHT)
        out = hud.render(background.copy(), info_for(engine, state))
    saved.append(("main-interface.png", out))

    # 2) click burst + toast ------------------------------------------------
    hud = HUD(config, WIDTH, HEIGHT)
    engine = GestureEngine(config, 1920, 1080)
    for _ in range(30):
        engine.update([hand("POINT", dy=-0.03)], WIDTH, HEIGHT)
    pinch_points = [list(p) for p in poses.get("POINT")]
    pinch_points[4] = (pinch_points[7][0], pinch_points[7][1] + 0.005)
    pinch_hand = Hand("Right", 0.98, [(x, y, 0.0) for x, y in pinch_points])
    out = None
    for _ in range(14):
        state = engine.update([pinch_hand], WIDTH, HEIGHT)
        out = hud.render(background.copy(), info_for(engine, state, volume_active=True, volume_level=68))
    saved.append(("click-and-drag.png", out))

    # 3) radial menu --------------------------------------------------------
    hud = HUD(config, WIDTH, HEIGHT)
    engine = GestureEngine(config, 1920, 1080)
    out = None
    for _ in range(46):
        state = engine.update([hand("FOUR")], WIDTH, HEIGHT)
        out = hud.render(background.copy(), info_for(engine, state))
    saved.append(("control-menu.png", out))

    # 4) boot sequence ------------------------------------------------------
    hud = HUD(config, WIDTH, HEIGHT)
    lines = ["POWER CORE ......... ONLINE", "OPTICAL SENSOR ..... ONLINE",
             "NEURAL LINK ........ CALIBRATED", "HAND TRACKER ....... READY"]
    out = None
    for _ in range(12):
        out = hud.render_boot(background.copy(), 0.62, lines)
    saved.append(("boot-sequence.png", out))

    # 5) tutorial card ------------------------------------------------------
    from ironvision.tutorial import Tutorial

    hud = HUD(config, WIDTH, HEIGHT)
    tutor = Tutorial(config)
    tutor.index = 3
    info = {}
    for _ in range(24):
        info = tutor.update([hand("POINT")], WIDTH, HEIGHT)
    info["light"] = 0.55
    saved.append(("guided-setup.png", hud.render_tutorial(background.copy(), info)))

    # 6) hero banner --------------------------------------------------------
    banner = np.zeros((380, 1280, 3), np.uint8)
    hud = HUD(config, 1280, 380)
    glow = np.zeros_like(banner)
    colors = hud.colors
    # backdrop
    for (x, y) in hud._hexes:
        cv2.circle(banner, (int(x), int(y)), 1, tuple(int(v * 0.35) for v in colors["accent"]), -1, cv2.LINE_AA)
    for gx in range(0, 1280, 64):
        cv2.line(banner, (gx, 0), (gx, 380), (14, 16, 20), 1)
    cv2.line(banner, (0, 92), (1280, 92), colors["accent"], 1, cv2.LINE_AA)
    cv2.line(banner, (0, 292), (1280, 292), colors["accent"], 1, cv2.LINE_AA)
    cv2.rectangle(banner, (0, 0), (1279, 379), colors["accent"], 1, cv2.LINE_AA)
    hud._corners(banner, 10, 10, 1260, 360, 40, colors["accent2"], 3)
    # reactor
    for frame in range(40):
        glow[:] = 0
        hud._time = frame / 30.0
        hud._arc_reactor(banner, glow, 1060, 190, 78, frame / 30.0, 1.0, labels=False)
    halo = cv2.GaussianBlur(glow, (0, 0), 9)
    banner = cv2.addWeighted(banner, 1.0, halo, 0.85, 0)
    cv2.putText(banner, "", (0, 0), 0, 0, (0, 0, 0))
    # title
    hud._text(banner, "IRONVISION", (86, 200), 2.9, colors["accent2"], 4, spacing=12.0)
    hud._text(banner, "CONTROL YOUR COMPUTER WITH HAND GESTURES", (92, 250), 0.78, colors["text"], 2, spacing=4.0)
    hud._text(banner, "MEDIAPIPE  -  OPENCV  -  PYTHON  -  WINDOWS", (92, 332), 0.52, colors["dim"], 1, spacing=3.0)
    hud._text(banner, "github.com/PersianBearStudio/ironvision", (92, 62), 0.52, colors["accent"], 1, spacing=2.0)
    saved.append(("banner.png", banner))

    for name, image in saved:
        path = os.path.join(OUT_DIR, name)
        cv2.imwrite(path, image)
        print(f"wrote {os.path.relpath(path)}  {image.shape[1]}x{image.shape[0]}")

    # 7) application icon (used by the Linux desktop entry) ----------------
    icon = np.zeros((256, 256, 3), np.uint8)
    hud = HUD(config, 256, 256)
    glow = np.zeros_like(icon)
    colors = hud.colors
    for (x, y) in hud._hexes:
        if 0 <= x < 256 and 0 <= y < 256:
            cv2.circle(icon, (int(x), int(y)), 1, tuple(int(v * 0.3) for v in colors["accent"]), -1, cv2.LINE_AA)
    for frame in range(24):
        glow[:] = 0
        hud._time = frame / 30.0
        hud._arc_reactor(icon, glow, 128, 128, 74, frame / 30.0, 1.0, labels=False)
    icon = cv2.addWeighted(icon, 1.0, cv2.GaussianBlur(glow, (0, 0), 8), 0.9, 0)
    icon = cv2.addWeighted(icon, 1.0, cv2.GaussianBlur(glow, (0, 0), 20), 0.4, 0)
    cv2.rectangle(icon, (0, 0), (255, 255), colors["accent"], 2, cv2.LINE_AA)
    hud._corners(icon, 6, 6, 244, 244, 22, colors["accent2"], 3)
    cv2.imwrite(os.path.join(OUT_DIR, "icon.png"), icon)
    print(f"wrote {os.path.relpath(os.path.join(OUT_DIR, 'icon.png'))}  256x256")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
