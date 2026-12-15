<div align="center">

<img src="docs/images/banner.png" alt="IronVision — control your computer with hand gestures" width="100%">

# IronVision

**Control your computer with hand gestures through an ordinary webcam.**

🌍 **English** · [فارسی](README.fa.md)

Track 21 landmarks per hand in real time and turn gestures into real system actions —
pointer, clicks, dragging, scrolling, volume, brightness, media keys, window
management, zoom and screenshots — wrapped in a holographic HUD.

[![CI](https://github.com/PersianBearStudio/ironvision/actions/workflows/ci.yml/badge.svg)](https://github.com/PersianBearStudio/ironvision/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-38bdf8.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg?logo=python&logoColor=white)](pyproject.toml)
[![Platforms](https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux-supported-22c55e.svg)](#platform-support)
[![Release](https://img.shields.io/github/v/release/PersianBearStudio/ironvision?color=8b5cf6)](https://github.com/PersianBearStudio/ironvision/releases)
[![Tests](https://img.shields.io/badge/tests-90%20passing-22c55e.svg)](tests)
[![No cloud](https://img.shields.io/badge/runs-100%25%20offline-8b5cf6.svg)](#why-it-feels-good)

<img src="docs/images/main-interface.png" alt="IronVision main interface" width="100%">

</div>

---

## What's new in 2.3.0 — the Linux release

2.3.0 is a focused Linux overhaul. Every change below fixes a real problem that
made the app slow, silent or broken on a Linux desktop:

- **Wayland pointer control.** The pointer, clicks, dragging and scrolling now
  work on Wayland through `ydotool`, with a background sender that coalesces
  moves so the gesture loop never stalls. X11 keeps the faster `pyautogui` path.
- **Working Wayland shortcuts.** The old `wtype -k alt+Tab` call was invalid and
  did nothing. It now emits proper modifier press/release sequences, and picks
  `wtype` or `xdotool` to match the session.
- **No more bogus `~` directory.** Screenshots were written to the literal string
  `~/Desktop`; the tilde is now expanded and the folder follows the XDG pictures
  setting.
- **Faster camera start.** Linux no longer tries the Windows DirectShow backend
  first; it opens V4L2 directly.
- **Honest audio/brightness.** `pactl`, `wpctl`, `amixer` and `light` are probed
  before being trusted, so a half-installed audio stack no longer reports a fake
  volume.
- **XDG data location.** User data lives in `~/.local/share/ironvision` on Linux
  (the old `~/.ironvision` is still honoured).
- **Python 3.14 builds.** `opencv-python` 5.x is supported and the doctor now
  distinguishes "installed but headless" from "missing".
- **Better `--doctor`.** A dedicated Linux table shows every helper, the
  `/dev/uinput` permission and the `libGL` status, with the exact package to
  install.
- **Installer and launcher hardening.** The desktop entry quotes its paths and
  installs a themed icon; `run.sh` restores the executable bit, checks the Python
  version and warns about missing Wayland helpers.

> **2.3.1 (patch):** screenshots now fall back to the next installed tool when
> one cannot run on the current compositor, and the camera error points at
> `/dev/video*` and the `video` group.

See [`CHANGELOG.md`](CHANGELOG.md) for the full list.

---

## Table of contents

- [What's new in 2.3.0](#whats-new-in-230--the-linux-release)
- [Why it feels good](#why-it-feels-good)
- [Platform support](#platform-support)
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
| You cannot tell what it is driving | The operating system is detected at startup, printed with a capability table, and shown as a chip (`WIN` / `MAC` / `LINUX`) in the title bar. |

Everything runs **100 % offline** after a one-time model download. No account, no
telemetry, no network calls.

---

## Platform support

IronVision detects the operating system at startup and prints exactly what it
found and which features are live:

```
  +--------------------------------------------------------------+
  | PLATFORM : Windows 11 (10.0.22631)                           |
  | SESSION  : win32                                             |
  | PYTHON   : 3.14.6                                            |
  |   pointer   ON   pyautogui                                   |
  |   volume    ON   pycaw                                       |
  |   display   ON   wmi                                         |
  |   media     ON   keys                                        |
  |   keys      ON   keybd_event                                 |
  |   capture   ON   winkey                                      |
  +--------------------------------------------------------------+
```

| Capability | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Pointer, clicks, scroll | ✅ `pyautogui` | ✅ `pyautogui` | ✅ `pyautogui` (X11) / `ydotool` (Wayland) |
| Volume and mute | ✅ `pycaw` (exact) | ✅ `osascript` | ✅ `pactl` / `wpctl` / `amixer` |
| Screen brightness | ✅ WMI | ➖ not exposed by macOS | ✅ `brightnessctl` / `light` / sysfs |
| Media play/pause | ✅ media keys | ✅ Music / Spotify / VLC | ✅ `playerctl` |
| Window shortcuts | ✅ `keybd_event` | ✅ System Events | ✅ `xdotool` (X11) / `wtype` (Wayland) |
| Screenshot | ✅ Win + PrtScr | ✅ `screencapture` | ✅ `grim` / spectacle / gnome-screenshot / flameshot / scrot / maim / import |

Anything that is unavailable is reported as `OFF` with a one-line note telling
you exactly what to install. The app never crashes because a tool is missing.

> **macOS:** grant Accessibility permission to your terminal
> (System Settings → Privacy & Security → Accessibility), otherwise synthetic
> input is blocked by the system.
>
> **Linux:** the session is detected automatically. On **X11** the pointer uses
> `pyautogui` and shortcuts use `xdotool`. On **Wayland** the compositor blocks
> synthetic input from X11 clients, so the app drives the pointer through
> `ydotool` (start `ydotoold`, which needs `/dev/uinput` access) and shortcuts
> through `wtype`. `--doctor` prints exactly which helpers it found.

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
- A webcam. An external USB camera is strongly recommended over a built-in
  laptop camera; the difference in gesture reliability is large.
- Roughly 200 MB of RAM while running.

Optional system tools that unlock extra features:

| Platform | Install | Unlocks |
| --- | --- | --- |
| Windows | *nothing extra* | everything |
| macOS | *nothing extra*, but grant Accessibility | pointer, volume, shortcuts, capture |
| Linux (X11) | `xdotool` | window shortcuts |
| Linux (Wayland) | `wtype` | window shortcuts |
| Linux (Wayland) | `ydotool` + `ydotoold` | pointer, clicks and scrolling |
| Linux | `playerctl` | media keys |
| Linux | `brightnessctl` or `light` | screen brightness |
| Linux | `pactl` (PulseAudio / PipeWire) or `wpctl` | volume |
| Linux | `grim` (Wayland) or `spectacle` / `gnome-screenshot` / `flameshot` | screenshots |

Ubuntu / Debian:

```bash
sudo apt install xdotool wtype ydotool playerctl brightnessctl pulseaudio-utils grim python3-venv
```

Fedora:

```bash
sudo dnf install xdotool wtype ydotool playerctl brightnessctl pulseaudio-utils grim python3
```

Arch:

```bash
sudo pacman -S xdotool wtype ydotool playerctl brightnessctl libpulse grim python
```

> **Troubleshooting Linux installs**
> * `python3 -m venv` fails → install `python3-venv` (Debian/Ubuntu).
> * `ImportError: libGL.so.1` → install `libgl1` (Debian/Ubuntu) or `mesa` (Arch).
>   The pre-built `opencv-python` wheel links against it for the GUI window.
> * Wayland blocks synthetic pointer input from X11 clients. Install `ydotool`,
>   run `systemctl --user enable --now ydotoold`, and add yourself to the group
>   that owns `/dev/uinput` (or use a udev rule). An X11 session is the simplest
>   fallback.
> * If `./run.sh` says *Permission denied*, run `bash run.sh` (git stores the file
>   as executable, but some archive tools drop the bit). The installer also
>   restores the bit automatically.

---

## Installation

### Recommended: the installer (Windows, macOS and Linux)

```bash
# 1) get the code — only once
git clone https://github.com/PersianBearStudio/ironvision.git
cd ironvision

# 2) install and start (installs automatically on the first run)
./run.sh        # Linux / macOS
RUN.bat         # Windows
```

Prefer to install **without** starting the app?

```bash
python3 install.py     # Linux / macOS
python install.py      # Windows
```

> **Already have the folder?** If `git clone` says *destination path already
> exists*, the repository is already there — just `cd ironvision` and run step 2.
> **Do not run `cd ironvision` twice**: `ironvision/ironvision` is the Python
> package, not the project root.
>
> **`Command 'python' not found`?** On Linux and macOS the interpreter is called
> `python3`. `./run.sh` handles this for you.

The installer:

1. verifies your Python is 3.10 or newer,
2. creates a private `.venv`,
3. installs every dependency into it,
4. downloads the hand-tracking model once (about 7 MB),
5. adds a launcher to your desktop,
6. runs the full diagnostic so you can see it all works.

Then start it with `run.sh` (Linux / macOS), `RUN.bat` (Windows) or the shortcut
it created.

### One click

| Platform | Do this |
| --- | --- |
| Windows | double-click **`RUN.bat`** |
| Linux / macOS | run **`./run.sh`** |

Both detect a missing installation and run the installer automatically, then
launch the app.

### From a release wheel

```bash
pip install ironvision-2.3.1-py3-none-any.whl
ironvision
```

### Manual, from source

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt   # Windows
# .venv/bin/python -m pip install -r requirements.txt         # Linux / macOS
```

### Verify the installation

```bash
python install.py --doctor
```

```
  IronVision 2.3.1 - installation doctor
  ----------------------------------------------------------------
  [OK  ] python        3.14.6 64bit  (need >= 3.10)
  [OK  ] mediapipe     mediapipe 1.4.0
  [OK  ] cv2           cv2 5.1.0
  [OK  ] numpy         numpy 2.5.5
  [OK  ] pyautogui     pyautogui 0.9.54
  [OK  ] data dir      ~/.ironvision
  [OK  ] model         7635 KB cached
  [OK  ] camera        camera 0 (640x480)
  ----------------------------------------------------------------
  PLATFORM : Windows 11 (10.0.22621)
  ...
  RESULT: everything critical is in place. Run:  ironvision
```

If anything says `FAIL` or `MISSING`, the line tells you exactly what to fix.

---

## Usage

```bash
python -m ironvision                 # normal run (guided setup on first launch)
python -m ironvision --safe          # visualise only — never touches the system
python -m ironvision --doctor        # verify the installation and exit
python -m ironvision --prefetch-model  # download the model and exit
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
to `~/.local/share/ironvision/calibration.json` on Linux (`~/.ironvision` on
Windows/macOS) and reused on later runs. Press `C` at any time to redo it.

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
├── system.py      OS detection and the capability report
├── doctor.py      Installation diagnostics (--doctor)
├── tracker.py     MediaPipe wrapper, dropout recovery, hand model
├── vision.py      Frame enhancement, One-Euro filter, landmark smoothing
├── gestures.py    Pose geometry, gesture state machine, radial menu logic
├── actions.py     Cross-platform mouse, volume, brightness, media, shortcuts
├── hud.py         The entire interface: panels, arc reactor, effects, tutorial
├── tutorial.py    Guided setup state machine and calibration maths
├── poses.py       Canonical hand poses used by the tutorial diagrams
├── console.py     Console and native-logging helpers
└── paths.py       Per-user data locations (XDG on Linux, ~/.ironvision elsewhere)
install.py         One-command installer for all three platforms
RUN.bat / run.sh   One-click launchers (install on first use)
tests/             90 unittest cases — no MediaPipe required
tools/             make_screenshots.py, which renders the README images
docs/images/       Screenshots and the application icon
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
  `~/.local/share/ironvision` on Linux (following the XDG spec) and
  `~/.ironvision` on Windows/macOS. A pre-existing `~/.ironvision` is still
  honoured on Linux, and everything can be overridden with the
  `IRONVISION_HOME` environment variable.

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
| `fatal: destination path 'ironvision' already exists` | You already cloned it. Run `cd ironvision` and skip the clone. |
| `can't open file '.../ironvision/install.py'` | You are one level too deep, inside the Python package. Run `cd ..` to reach the project root (it contains `install.py`, `README.md`, `RUN.bat`). |
| `Command 'python' not found` | On Linux/macOS use `python3 install.py`. |
| `./run.sh: Permission denied` | Run `bash run.sh` instead. |
| “No camera was found” | Settings → Privacy → Camera; close Teams/Zoom; try `--camera 1`. |
| The hand keeps dropping out | Set `HAND_LOST_HOLD = 0.5`, `DETECT_CONFIDENCE = 0.35`, and add light in front of you. |
| The skeleton jitters | Lower `FILTER_MIN_CUTOFF` to `0.5` and `FILTER_MAX_SPEED` to `3.5`. |
| The pointer feels jumpy | Redo the calibration with `C` and use a fully stretched hand; then raise `CURSOR_SMOOTHING` to `0.9`. |
| Gestures are recognised wrongly | Raise `MODE_STABLE_FRAMES` to `4`; lower `PINCH_INDEX_THRESHOLD` to `0.28`. |
| The pointer cannot reach the corners | Press `C` and calibrate with your hand comfortably stretched. |
| It runs slowly | Set `PROCESS_WIDTH = 720`, `CPU_THREADS = 3`. |
| Brightness does nothing | Install `brightnessctl` and add yourself to the `video` group (or try `light`). Many desktops and all external monitors do not expose panel brightness; everything else keeps working. |
| The pointer does not move on Wayland | Install `ydotool`, run `systemctl --user enable --now ydotoold`, and allow `/dev/uinput` access. Or log in with an X11 session. |
| Window shortcuts do nothing on Wayland | Install `wtype`; `xdotool` cannot reach Wayland clients. |
| `ImportError: libGL.so.1` | Install `libgl1` (Debian/Ubuntu) or `mesa` (Arch). |
| Left and right hands swap | Keep both hands visible so the app can fall back to horizontal position. |

**The single biggest real-world improvement is lighting.** Light your face from
the front; never sit with a bright window behind you. The `LIGHT` meter in the
panel turns red when this is the problem.

---

## FAQ

<details>
<summary><b>Is anything sent to the internet?</b></summary>

No. The only network access is a one-time download of the MediaPipe hand model
into the data directory (`~/.local/share/ironvision/models` on Linux,
`~/.ironvision/models` elsewhere). Everything else is local.
</details>

<details>
<summary><b>Can I use it while working?</b></summary>

Yes — press `P` (or make a fist) to freeze the pointer, or `H` to hide the HUD
and keep control.
</details>

<details>
<summary><b>Does it work on Linux or macOS?</b></summary>

Yes — all three platforms are first-class. The app detects the OS at startup,
prints a capability table and adapts. Windows has the widest coverage (exact
volume, brightness via WMI, media keys, all shortcuts); macOS and Linux cover
everything except macOS screen brightness. See
[Platform support](#platform-support).
</details>

<details>
<summary><b>Which tools do I need on Linux?</b></summary>

Only `xdotool`/`wtype`, `playerctl`, `brightnessctl` and `pactl` for the optional
features — the app tells you what is missing at startup and keeps working.
</details>

<details>
<summary><b>How do I fully uninstall it?</b></summary>

Delete the folder and the data directory (`~/.local/share/ironvision` on
Linux, `~/.ironvision` elsewhere). Nothing is written anywhere else.
</details>

---

## Contributing

Issues and pull requests are welcome.

```bash
python -m pip install -r requirements.txt
python -m pip install ruff
python -m unittest discover -s tests -t .     # 90 tests, no MediaPipe needed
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
