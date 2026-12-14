<div align="center">

<img src="docs/images/banner.png" alt="IronVision — control your computer with hand gestures" width="100%">

# IronVision

**Control your computer with hand gestures through an ordinary webcam.**

Track 21 landmarks per hand in real time and turn gestures into real system actions —
pointer, clicks, dragging, scrolling, volume, brightness, media keys, window
management, zoom and screenshots — wrapped in a holographic HUD.

[![CI](https://github.com/PersianBearStudio/ironvision/actions/workflows/ci.yml/badge.svg)](https://github.com/PersianBearStudio/ironvision/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-38bdf8.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg?logo=python&logoColor=white)](pyproject.toml)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078d4.svg?logo=windows&logoColor=white)](#requirements)
[![MediaPipe](https://img.shields.io/badge/MediaPipe-HandLandmarker-00bcd4.svg)](https://developers.google.com/mediapipe)
[![Tests](https://img.shields.io/badge/tests-29%20passing-22c55e.svg)](tests)
[![No cloud](https://img.shields.io/badge/runs-100%25%20offline-8b5cf6.svg)](#why-it-feels-good)

<img src="docs/images/main-interface.png" alt="IronVision main interface" width="100%">

</div>

---

## Table of contents

- [Why it feels good](#why-it-feels-good)
- [Screenshots](#screenshots)
- [Gesture reference](#gesture-reference)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Guided setup and calibration](#guided-setup-and-calibration)
- [Configuration](#configuration)
- [Architecture](#architecture)
- [Performance](#performance)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Contributing](#contributing)
- [License](#license)

---

## Why it feels good

Most webcam gesture demos are toys: the cursor jitters, gestures misfire, and the
moment the light drops the hand disappears. IronVision is engineered around the
things that actually break in the real world.

| Problem | How IronVision solves it |
| --- | --- |
| Skeleton jitters and jumps | A **One-Euro filter** on all 21 landmarks removes jitter while the hand is still and adds almost no lag while it moves. Physically impossible jumps are clamped onto the reachable path. Measured: pointer jitter drops from ~11 px to ~3 px. |
| Pointer does not reach the corners | A **calibration step measures your own comfortable reach** and maps exactly that region onto the whole desktop. Corners become effortless. |
| Hand disappears in dim rooms | **Gamma + CLAHE enhancement** before detection, a **mirrored-frame retry** when nothing is found, and the last position is held through brief dropouts. The HUD shows live `LIGHT` and `TRACKING` meters so you can see what to fix. |
| Gestures misfire | Finger extension is measured as *tip-to-wrist over knuckle-to-wrist* (≈2.0 open, ≈0.8 curled) with **hysteresis**; pinches always ask *which finger is closest to the thumb*; modes must stay stable for several frames before they engage. |
| It eats the CPU | The inference thread count is pinned to a sane value — MediaPipe's automatic choice can spawn a huge thread pool that is **~4× slower and burns CPU**. Plus a two-layer HUD that caches everything static. Result: ~0.4 CPU cores at ~80 % of camera rate. |
| It will not close | The window's X button is detected in every loop, and the launcher only waits on error. |

Everything runs **100 % offline** after a one-time model download. No account, no
telemetry, no network calls.

---

## Screenshots

| Gesture guide | Pointer, trail and click sparks |
| --- | --- |
| ![Guided setup](docs/images/guided-setup.png) | ![Pointer](docs/images/main-interface.png) |

| Click / drag feedback | Radial control menu |
| --- | --- |
| ![Click](docs/images/click-and-drag.png) | ![Menu](docs/images/control-menu.png) |

| Boot sequence |
| --- |
| ![Boot](docs/images/boot-sequence.png) |

---

## Gesture reference

### Right hand — the pointer

| Gesture | Action |
| --- | --- |
| ☝️ One finger (index) | Move the pointer |
| 🤏 Pinch **thumb + index** | Left click — hold to **drag** |
| 🤏 Pinch twice, fast | **Double click** |
| 🤏 Pinch **thumb + middle** | Right click |
| ✌️ Two fingers, move up/down or left/right | **Scroll** both directions |
| 🖖 Four fingers (thumb tucked) | Open the **control menu** |
| ✊ Fist | **Lock** the pointer |

### Left hand — the system

| Gesture | Action |
| --- | --- |
| ✌️ Two fingers, move up/down | Screen **brightness** |
| 🤟 Three fingers, move up/down | System **volume** |
| 🖖 Four fingers | **Screenshot** |
| 🖐 Open palm | **Play / pause** media |
| ✊ Fist | **Mute** |

### 🖖 Control menu

Raise four fingers on the right hand, aim at an item with your index finger and
pinch to select. Fist cancels.

| Item | Action |
| --- | --- |
| Switch window | `Alt + Tab` |
| Show desktop | `Win + D` |
| Task view | `Win + Tab` |
| Cancel / Confirm | `Esc` / `Enter` |
| Screenshot | `Win + PrtScr` |
| Zoom in / out | `Ctrl + +` / `Ctrl + -` |

---

## Requirements

- **Python 3.10 – 3.14**
- **Windows 10 / 11** for full system control (volume, brightness, media keys,
  window shortcuts).

  On Linux and macOS the app still runs and shows the complete interface, but the
  control layer is Windows-only — use `--safe` for a pure demo.
- A webcam. An external USB camera is strongly recommended over a built-in
  laptop camera; the difference in gesture reliability is large.
- Roughly 200 MB of RAM while running.

---

## Installation

### One click (Windows)

Double-click **`RUN.bat`**. On the first run it creates a virtual environment and
installs everything, then starts the app.

### Manual

```bash
git clone https://github.com/PersianBearStudio/ironvision.git
cd ironvision
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt   # Windows
# .venv/bin/python -m pip install -r requirements.txt         # Linux / macOS
```

Then run it:

```bash
.venv\Scripts\python.exe -m ironvision
```

Linux and macOS can use `./run.sh`.

---

## Usage

```bash
python -m ironvision                 # normal run (guided setup on first launch)
python -m ironvision --safe          # visualise only — never touches the system
python -m ironvision --no-tutorial   # skip the guided setup
python -m ironvision --no-boot       # skip the boot animation
python -m ironvision --camera 1      # use the second camera
python -m ironvision --width 720     # lighter processing resolution
python -m ironvision --fullscreen
```

> **Start with `--safe`** if you want to watch the interface before letting it
> drive your mouse.

### Keyboard shortcuts

| Key | Action |
| --- | --- |
| `P` | Pause / resume system control |
| `H` | Toggle the HUD |
| `K` | Toggle the hand skeleton |
| `C` | Re-run calibration |
| `T` | Replay the tutorial |
| `F` | Full screen |
| `M` | Mute |
| `S` | Screenshot |
| `Q` / `Esc` | Quit |

---

## Guided setup and calibration

On first launch IronVision coaches you through every gesture with diagrams, and
asks you to hold each pose until the progress ring fills.

The important part is **step 2 — calibration**. Four marks appear on screen; you
move your index finger to each one. The app records how far you comfortably
reach and maps exactly that region onto the whole desktop. The result is written
to `~/.ironvision/calibration.json` and reused on later runs. Press `C` at any
time to redo it.

A calibration run that never really tracked your hand is **rejected** rather than
saved, so a bad measurement can never leave you with an unusable pointer.

---

## Configuration

All tunables live in [`ironvision/config.py`](ironvision/config.py) — plain module
attributes with a comment on each one.

| Setting | What it does |
| --- | --- |
| `CAMERA_INDEX` | Which camera to open |
| `PROCESS_WIDTH` | Processing/rendering width. Lower it if the machine struggles |
| `TARGET_FPS` | Frame-rate cap; stops the CPU spinning |
| `CPU_THREADS` | **The single biggest performance knob.** Inference threads — `2` or `3` is best |
| `CURSOR_SMOOTHING` | Pointer smoothing (`0.6` steadier, `0.9` snappier) |
| `PINCH_INDEX_THRESHOLD` | Lower = harder to trigger a click |
| `MODE_STABLE_FRAMES` | Frames a mode must persist before engaging |
| `ENHANCE_FRAME` | Low-light enhancement |
| `FILTER_MIN_CUTOFF` / `FILTER_BETA` | Landmark filter: steadier vs more responsive |
| `ROI_LEFT/…/ROI_BOTTOM` | Active region; written by calibration |
| `RADIAL_MENU`, `RADIAL_ITEMS` | The control menu and its entries |
| `COLOR_THEME` | `cyan`, `gold` or `iron` |
| `SHOW_HUD`, `SHOW_SKELETON`, `BOOT_ANIMATION` | Interface switches |
| `SAFE_MODE` | Never control the system |

---

## Architecture

```
ironvision/
├── cli.py         Argument parsing, startup, the main loop
├── config.py      Every tunable value + calibration persistence
├── tracker.py     MediaPipe wrapper, dropout recovery, hand model
├── vision.py      Frame enhancement, One-Euro filter, landmark smoothing
├── gestures.py    Pose geometry, gesture state machine, radial menu logic
├── actions.py     Mouse, volume, brightness, media keys, keyboard shortcuts
├── hud.py         The entire interface: panels, arc reactor, effects, tutorial
├── tutorial.py    Guided setup state machine and calibration maths
├── poses.py       Canonical hand poses used by the tutorial diagrams
├── console.py     Console and native-logging helpers
└── paths.py       Per-user data locations (~/.ironvision)
tests/             unittest suite — no MediaPipe required
tools/             make_screenshots.py, which renders the README images
docs/images/       Screenshots
```

**Design notes**

- `tracker.py` works with **both** the modern `mediapipe.tasks.python.vision` API
  and the legacy `mediapipe.solutions` one, so the app survives MediaPipe
  upgrades.
- `hud.py` renders in two layers. Everything static is drawn once into a cached
  image and composited each frame with a single `cv2.copyTo` (~0.6 ms instead of
  ~15 ms of redrawing).
- Every controller in `actions.py` degrades gracefully: an unsupported feature
  reports `available = False` and the HUD shows it, instead of crashing.
- User data never lands in the repository. Models and calibration go to
  `~/.ironvision` (override with the `IRONVISION_HOME` environment variable).

---

## Performance

Measured on a mid-range Windows laptop, 820×460 processing resolution:

| Metric | Value |
| --- | --- |
| Hand inference | ~8.5 ms |
| HUD render | ~13.6 ms |
| Average CPU | ~0.4 cores |
| Memory | ~200 MB |
| Effective frame rate | 20–30 fps, depending on the machine |

Two optimisations matter more than the rest:

1. **`CPU_THREADS = 2`.** Left to itself, MediaPipe created a large thread pool on
   the test machine: inference took 37 ms and burned 28 ms of CPU per frame.
   Pinning it to two threads brought that to ~8.5 ms and ~3.6 ms.
2. **The cached static HUD layer**, which cut rendering from ~29 ms to ~13.6 ms.

If you need more headroom, lower `PROCESS_WIDTH` to `720` and try
`CPU_THREADS = 3`.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| “No camera was found” | Settings → Privacy → Camera; close Teams/Zoom; try `--camera 1`. |
| The hand keeps dropping out | Set `HAND_LOST_HOLD = 0.5`, `DETECT_CONFIDENCE = 0.35`, and add light in front of you. |
| The skeleton jitters | Lower `FILTER_MIN_CUTOFF` to `0.5` and `FILTER_MAX_SPEED` to `3.5`. |
| The pointer feels jumpy | Redo the calibration with `C` and use a fully stretched hand; then raise `CURSOR_SMOOTHING` to `0.9`. |
| Gestures are recognised wrongly | Raise `MODE_STABLE_FRAMES` to `4`; lower `PINCH_INDEX_THRESHOLD` to `0.28`. |
| The pointer cannot reach the corners | Press `C` and calibrate with your hand comfortably stretched. |
| It runs slowly | Set `PROCESS_WIDTH = 720`, `CPU_THREADS = 3`. |
| Brightness does nothing | Many desktops and all external monitors do not expose panel brightness; everything else keeps working. |
| Left and right hands swap | Keep both hands visible so the app can fall back to horizontal position. |

**The single biggest real-world improvement is lighting.** Light your face from
the front; never sit with a bright window behind you. The `LIGHT` meter in the
panel turns red when this is the problem.

---

## FAQ

<details>
<summary><b>Is anything sent to the internet?</b></summary>

No. The only network access is a one-time download of the MediaPipe hand model
into `~/.ironvision/models`. Everything else is local.
</details>

<details>
<summary><b>Can I use it while working?</b></summary>

Yes — press `P` (or make a fist) to freeze the pointer, or `H` to hide the HUD
and keep control.
</details>

<details>
<summary><b>Does it work on Linux or macOS?</b></summary>

Tracking, the interface and the tutorial work. System control (volume,
brightness, media keys, window shortcuts) is Windows-only; on other platforms
start with `--safe`.
</details>

<details>
<summary><b>How do I fully uninstall it?</b></summary>

Delete the folder and `~/.ironvision`. Nothing is written anywhere else.
</details>

---

## Contributing

Issues and pull requests are welcome.

```bash
python -m pip install -r requirements.txt
python -m pip install ruff
python -m unittest discover -s tests -t .     # 29 tests, no MediaPipe needed
ruff check .
```

The test suite covers the filter maths, gesture state machine, calibration and
robustness against corrupt input — it deliberately avoids MediaPipe so it runs
in seconds and in CI without a camera.

Please keep the code commented, keep the defensive style, and add a test with
every behaviour change.

---

## License

[MIT](LICENSE) © 2026 PersianBearStudio

MediaPipe is © Google LLC, licensed under Apache 2.0. IronVision is an
independent project and is not affiliated with Google or Marvel.

---

<div align="center">
<sub>Built with Python, MediaPipe and OpenCV. Runs on your machine, sees only your hands.</sub>
</div>
