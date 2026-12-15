"""Runtime configuration for IronVision.

Every tweakable value lives here so the behaviour can be tuned without touching
engine code. Values are plain module attributes: import the module and read
``config.CURSOR_SMOOTHING``.

The *active region* (ROI) maps a rectangle inside the camera frame onto the
whole desktop. Running the built-in calibration measures your own comfortable
hand reach and overwrites these values, persisting them next to the model in
the per-user data directory (``~/.local/share/ironvision`` on Linux,
``~/.ironvision`` elsewhere).
"""

from __future__ import annotations

import json
import os

from . import paths

# ---------------------------------------------------------------------------
#  Camera
# ---------------------------------------------------------------------------
CAMERA_INDEX = 0            # try 1 or 2 if the default camera is not found
CAPTURE_WIDTH = 1280        # resolution requested from the camera
CAPTURE_HEIGHT = 720
PROCESS_WIDTH = 820         # resolution used for tracking and rendering
TARGET_FPS = 30             # frame-rate cap; keeps the CPU from spinning
FLIP_MIRROR = True          # mirror the image so it feels like a mirror
MAX_HANDS = 2

# ---------------------------------------------------------------------------
#  Interactive tutorial / calibration
# ---------------------------------------------------------------------------
SHOW_TUTORIAL = True        # guided setup on first run
TUTORIAL_HOLD = 0.75        # seconds a pose must be held to be accepted
TUTORIAL_CALIBRATE = True   # include the active-region calibration step
CALIBRATE_SECONDS = 16      # length of the calibration phase
CALIBRATION_MARGIN = 0.035  # safety margin around the measured reach

# ---------------------------------------------------------------------------
#  Active region (ROI) -- fallback values when no calibration exists yet
# ---------------------------------------------------------------------------
ROI_LEFT = 0.22
ROI_RIGHT = 0.78
ROI_TOP = 0.12
ROI_BOTTOM = 0.72

# ---------------------------------------------------------------------------
#  Pointer
# ---------------------------------------------------------------------------
CURSOR_SMOOTHING = 0.80     # 0 = frozen, 1 = fastest (landmarks are pre-filtered)
CURSOR_DEADZONE = 0.6       # ignore movement smaller than this many pixels
CURSOR_PRECISION = False    # extra damping near the centre (costs responsiveness)

# ---------------------------------------------------------------------------
#  Gesture recognition
# ---------------------------------------------------------------------------
PINCH_INDEX_THRESHOLD = 0.34    # thumb-to-index distance / palm size (engage)
PINCH_RELEASE_THRESHOLD = 0.46  # hysteresis: release threshold
PINCH_MIDDLE_THRESHOLD = 0.42
PINCH_MIDDLE_RELEASE = 0.52
PINCH_CONFIRM_FRAMES = 2        # consecutive frames required before a click fires
SCROLL_SENSITIVITY = 0.10       # vertical scroll gain
SCROLL_H_SENSITIVITY = 0.10     # horizontal scroll gain
SCROLL_DEADZONE = 8             # pixels of travel before scrolling starts
GESTURE_COOLDOWN = 0.9          # minimum gap between one-shot actions (seconds)
MODE_STABLE_FRAMES = 3          # frames a mode must persist (anti-flicker)
CURSOR_STICKY = 0.18            # keep the pointer for this long if the finger blinks

# ---------------------------------------------------------------------------
#  Tracking quality -- matters a lot on weak cameras and in dim rooms
# ---------------------------------------------------------------------------
ENHANCE_FRAME = True            # low-light enhancement (gamma + CLAHE)
CPU_THREADS = 2                 # inference threads. MediaPipe's automatic choice
                                # can spawn many threads on some systems, making
                                # detection ~4x slower and burning CPU. 2-3 is best.
DETECT_CONFIDENCE = 0.45        # palm-detection threshold (lower = more sensitive)
TRACK_CONFIDENCE = 0.45         # tracking threshold
FLIP_FALLBACK = True            # retry on a mirrored frame when nothing is found
HAND_LOST_HOLD = 0.30           # hold the last position through brief dropouts
FILTER_MIN_CUTOFF = 0.8         # One-Euro filter: lower = smoother
FILTER_BETA = 4.0               # One-Euro filter: higher = more responsive
FILTER_MAX_SPEED = 4.5          # max plausible hand speed (frame widths / second)
SHOW_DIAGNOSTICS = True         # draw the LIGHT / TRACKING meters and warnings

# ---------------------------------------------------------------------------
#  Radial control menu
# ---------------------------------------------------------------------------
RADIAL_MENU = True
RADIAL_MENU_TIMEOUT = 5.0       # auto-close after this many seconds
RADIAL_MENU_RADIUS = 150        # circle radius in processing pixels
RADIAL_MENU_DEADZONE = 34       # minimum distance before an item is highlighted
RADIAL_ITEMS = (
    "SWITCH WINDOW",
    "SHOW DESKTOP",
    "TASK VIEW",
    "CANCEL  (ESC)",
    "CONFIRM (ENTER)",
    "SCREENSHOT",
    "ZOOM IN",
    "ZOOM OUT",
)

# ---------------------------------------------------------------------------
#  Volume / brightness sliders (left hand)
# ---------------------------------------------------------------------------
SLIDER_TOP = 0.12
SLIDER_BOTTOM = 0.90
SLIDER_STEP = 1
SLIDER_THROTTLE = 0.04

# ---------------------------------------------------------------------------
#  HUD appearance
# ---------------------------------------------------------------------------
SHOW_HUD = True
WINDOW_TITLE = "I R O N V I S I O N  //  Hand Control Interface"
SHOW_SKELETON = True
COLOR_THEME = "cyan"        # cyan | gold | iron
BOOT_ANIMATION = True
FULLSCREEN = False

# ---------------------------------------------------------------------------
#  Safety
# ---------------------------------------------------------------------------
SAFE_MODE = False           # True = visualise only, never touch the system
EXIT_KEYS = ("q", "Q")

_ROI_KEYS = ("ROI_LEFT", "ROI_RIGHT", "ROI_TOP", "ROI_BOTTOM")


def load_calibration() -> bool:
    """Load a previously saved active region. Returns True when applied."""
    try:
        with open(paths.calibration_file(), encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:  # noqa: BLE001
        return False
    applied = {}
    for key in _ROI_KEYS:
        try:
            value = float(data[key])
        except (KeyError, TypeError, ValueError):
            return False
        if not 0.0 <= value <= 1.0:
            return False
        applied[key] = value
    globals().update(applied)
    return True


def save_calibration(roi: dict) -> bool:
    """Persist the active region for future runs."""
    payload = {}
    for key in _ROI_KEYS:
        try:
            payload[key] = round(float(roi[key]), 4)
        except (KeyError, TypeError, ValueError):
            return False
    try:
        os.makedirs(os.path.dirname(paths.calibration_file()), exist_ok=True)
        with open(paths.calibration_file(), "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
    except OSError:
        return False
    globals().update(payload)
    return True


CALIBRATED = load_calibration()
