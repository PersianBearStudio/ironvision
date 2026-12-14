"""Installation diagnostics.

``ironvision --doctor`` runs this: it verifies the Python version, the required
packages, the model cache, the data directory, the camera and every system
capability, then prints one clear report.

Exit code 0 means everything critical is working; 1 means something needs
fixing (and the report says what).
"""

from __future__ import annotations

import importlib
import os
import platform
import sys
import tempfile

from . import __app_name__, __version__, paths, system

MIN_PYTHON = (3, 10)

REQUIRED = (
    ("mediapipe", "hand tracking"),
    ("cv2", "opencv-python"),
    ("numpy", "numerical work"),
    ("pyautogui", "mouse control"),
)
OPTIONAL = {
    "win32": (),
    "darwin": (),
    "linux": (),
}


def _ok(mark: bool) -> str:
    return "OK  " if mark else "FAIL"


def _package_version(module_name: str) -> str | None:
    try:
        module = importlib.import_module(module_name)
    except Exception:  # noqa: BLE001
        return None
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
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if system.IS_WINDOWS else 0)
        try:
            if cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    height, width = frame.shape[:2]
                    return True, f"camera {index} ({width}x{height})"
        finally:
            cap.release()
    return False, "no camera answered on index 0-2"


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

    if critical_ok:
        print("\n  RESULT: everything critical is in place. Run:  ironvision\n")
        return 0
    print("\n  RESULT: some checks failed. Fix the FAIL lines above, then re-run.\n")
    return 1
