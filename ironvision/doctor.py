"""Installation diagnostics.

``ironvision --doctor`` runs this: it verifies the Python version, the required
packages, the model cache, the data directory, the camera and every system
capability, then prints one clear report.

Exit code 0 means everything critical is working; 1 means something needs
fixing (and the report says what).
"""

from __future__ import annotations

import ctypes.util
import importlib
import importlib.util
import os
import platform
import shutil
import sys
import tempfile

from . import __app_name__, __version__, paths, system
from .console import muted_output

MIN_PYTHON = (3, 10)

REQUIRED = (
    ("mediapipe", "hand tracking"),
    ("cv2", "opencv-python"),
    ("numpy", "numerical work"),
    ("pyautogui", "mouse control"),
)

# Linux helpers are optional: each unlocks one feature and the app keeps
# working without it. The third column names the package to install.
LINUX_TOOLS = (
    ("xdotool", "window shortcuts (X11)", "xdotool"),
    ("wtype", "window shortcuts (Wayland)", "wtype"),
    ("ydotool", "pointer on Wayland", "ydotool"),
    ("ydotoold", "ydotool background daemon", "ydotool"),
    ("playerctl", "media keys", "playerctl"),
    ("pactl", "volume (PulseAudio/PipeWire)", "pulseaudio-utils"),
    ("wpctl", "volume (PipeWire)", "wireplumber"),
    ("amixer", "volume (ALSA)", "alsa-utils"),
    ("brightnessctl", "screen brightness", "brightnessctl"),
    ("light", "screen brightness", "light"),
    ("grim", "screenshots (Wayland)", "grim"),
    ("gnome-screenshot", "screenshots (GNOME)", "gnome-screenshot"),
    ("spectacle", "screenshots (KDE)", "spectacle"),
    ("flameshot", "screenshots", "flameshot"),
    ("scrot", "screenshots (X11)", "scrot"),
)


def _ok(mark: bool) -> str:
    return "OK  " if mark else "FAIL"


def _package_version(module_name: str) -> str | None:
    try:
        module = importlib.import_module(module_name)
    except Exception:  # noqa: BLE001
        # A package can be installed correctly and still fail to import in a
        # headless session (pyautogui needs DISPLAY). Check that the files are
        # actually present so an SSH/CI run is not told the package is missing.
        try:
            spec = importlib.util.find_spec(module_name)
        except Exception:  # noqa: BLE001
            spec = None
        return "installed (needs a display)" if spec is not None else None
    if module_name == "cv2":
        return getattr(module, "__version__", "?")
    if module_name == "mediapipe":
        return getattr(module, "__version__", "?")
    return getattr(module, "_version", None) or getattr(module, "__version__", "?")


def _data_dir_writable() -> tuple[bool, str]:
    try:
        directory = paths.app_dir()
        with tempfile.NamedTemporaryFile(dir=directory, delete=True):
            pass
        return True, directory
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _model_status() -> tuple[bool, str]:
    try:
        from .tracker import _MODEL_MIN_BYTES, _model_ok  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return False, f"tracker unavailable: {exc}"
    path = paths.model_file("hand_landmarker.task")
    if not os.path.exists(path):
        return False, "not downloaded yet (it is fetched on first run)"
    if _model_ok(path):
        return True, f"{os.path.getsize(path) // 1024} KB cached"
    return False, "cached copy is corrupt (it will be re-downloaded)"


def _camera_status(max_index: int = 2) -> tuple[bool, str]:
    try:
        import cv2
    except Exception as exc:  # noqa: BLE001
        return False, f"opencv unavailable: {exc}"
    for index in range(max_index + 1):
        for backend, _name in system.camera_backends():
            opened = False
            # OpenCV prints a wall of native warnings for every missing camera;
            # mute the file descriptors so the probe stays readable.
            with muted_output():
                cap = cv2.VideoCapture(index, backend) if backend is not None else cv2.VideoCapture(index)
                try:
                    if cap.isOpened():
                        ok, frame = cap.read()
                        if ok and frame is not None:
                            opened = True
                            height, width = frame.shape[:2]
                finally:
                    cap.release()
            if opened:
                return True, f"camera {index} ({width}x{height})"
    hint = "check /dev/video* and add yourself to the 'video' group" if system.IS_LINUX else "check the camera permissions"
    return False, f"no camera answered on index 0-2 ({hint})"


def _linux_diagnostics() -> None:
    """Print the Linux helper-tool table and the two permissions that matter.

    Nothing here is fatal: it exists so a user can see at a glance which
    optional feature is missing and exactly which package provides it.
    """
    print(f"  LINUX SESSION : {system.session_type()}")
    for tool, purpose, package in LINUX_TOOLS:
        found = shutil.which(tool) is not None
        mark = "OK  " if found else "--  "
        detail = "found" if found else f"optional, install: {package}"
        print(f"  [{mark}] {tool:<18} {purpose:<30} {detail}")

    uinput = os.path.exists("/dev/uinput")
    writable = uinput and os.access("/dev/uinput", os.W_OK)
    detail = "writable" if writable else "needs ydotoold (root) or a udev rule"
    print(f"  [{'OK  ' if writable else '--  '}] {'/dev/uinput':<18} "
          f"{'Wayland pointer device':<30} {detail}")

    gl = ctypes.util.find_library("GL")
    detail = "found" if gl else "install: libgl1 (Debian) / mesa (Arch)"
    print(f"  [{'OK  ' if gl else 'FAIL'}] {'libGL':<18} "
          f"{'OpenCV windowing':<30} {detail}")


def run_doctor() -> int:
    """Print the full report. Returns a process exit code."""
    line = "-" * 64
    print()
    print(f"  {__app_name__} {__version__} - installation doctor")
    print("  " + line)

    critical_ok = True

    # --- Python -----------------------------------------------------------
    version = platform.python_version()
    bits = platform.architecture()[0]
    good = sys.version_info[:2] >= MIN_PYTHON
    critical_ok &= good
    print(f"  [{_ok(good)}] python        {version} {bits}  (need >= "
          f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]})")

    # --- packages ---------------------------------------------------------
    for module_name, _purpose in REQUIRED:
        found = _package_version(module_name)
        good = found is not None
        critical_ok &= good
        detail = f"{module_name} {found}" if good else "MISSING - run: python install.py"
        print(f"  [{_ok(good)}] {module_name:<13} {detail}")

    # --- data directory ---------------------------------------------------
    writable, detail = _data_dir_writable()
    critical_ok &= writable
    print(f"  [{_ok(writable)}] data dir      {detail}")

    # --- model ------------------------------------------------------------
    ready, detail = _model_status()
    print(f"  [{'OK  ' if ready else 'WAIT'}] model         {detail}")

    # --- camera -----------------------------------------------------------
    camera_ok, detail = _camera_status()
    critical_ok &= camera_ok
    print(f"  [{_ok(camera_ok)}] camera        {detail}")

    # --- platform and capabilities ---------------------------------------
    print("  " + line)
    profile = system.profile()
    for text in profile.lines():
        print("  " + text)
    print("  " + line)

    try:
        from .actions import (  # noqa: PLC0415
            BrightnessController,
            KeyboardController,
            MediaController,
            MouseController,
            VolumeController,
        )

        live = system.profile(
            MouseController(enabled=True),
            VolumeController(calibrate=False),
            BrightnessController(),
            MediaController(),
            KeyboardController(),
        )
        for cap in live.capabilities:
            print("  " + cap.render())
        for note in live.notes:
            print("  * " + note)
        print("  " + line)
    except Exception as exc:  # noqa: BLE001
        print(f"  [!] could not probe system capabilities: {exc}")
        print("  " + line)

    if system.IS_LINUX:
        _linux_diagnostics()
        print("  " + line)

    if critical_ok:
        print("\n  RESULT: everything critical is in place. Run:  ironvision\n")
        return 0
    print("\n  RESULT: some checks failed. Fix the FAIL lines above, then re-run.\n")
    return 1
