"""Operating-system detection and capability reporting.

IronVision behaves differently on each platform, so it says so out loud: at
startup it prints exactly which system it detected and which capabilities are
live, and the HUD carries a platform chip in the title bar.

Nothing here has side effects; it only inspects the environment and the
controllers that were created.
"""

from __future__ import annotations

import os
import platform as _platform
import sys
from dataclasses import dataclass, field

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


@dataclass
class Capability:
    """One system feature and the backend that provides it."""

    name: str
    available: bool
    backend: str = "-"

    def render(self) -> str:
        state = "ON " if self.available else "OFF"
        return f"{self.name:<9} {state}  {self.backend}"


@dataclass
class SystemProfile:
    """Everything the app knows about the machine it is running on."""

    key: str                       # windows | macos | linux | other
    label: str                     # "Windows 11 (10.0.22631)"
    python: str
    session: str                   # x11 | wayland | quartz | win32
    capabilities: list[Capability] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def chip(self) -> str:
        """Short label for the HUD: WIN / MAC / LINUX."""
        return {"windows": "WIN", "macos": "MAC", "linux": "LINUX"}.get(self.key, "SYS")

    @property
    def capable(self) -> list[str]:
        return [c.name for c in self.capabilities if c.available]

    @property
    def missing(self) -> list[str]:
        return [c.name for c in self.capabilities if not c.available]

    def lines(self) -> list[str]:
        """The startup block, ready to print."""
        out = [
            f"PLATFORM : {self.label}",
            f"SESSION  : {self.session}",
            f"PYTHON   : {self.python}",
        ]
        for cap in self.capabilities:
            out.append("  " + cap.render())
        return out


def platform_key() -> str:
    """One of ``windows``, ``macos``, ``linux`` or ``other``."""
    if IS_WINDOWS:
        return "windows"
    if IS_MACOS:
        return "macos"
    if IS_LINUX:
        return "linux"
    return "other"


def platform_label() -> str:
    """A human-readable platform name with its version."""
    if IS_WINDOWS:
        return f"Windows {_platform.release()} ({_platform.version()})"
    if IS_MACOS:
        return f"macOS {_platform.mac_ver()[0] or _platform.release()}"
    if IS_LINUX:
        pretty = ""
        try:
            with open("/etc/os-release", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("PRETTY_NAME="):
                        pretty = line.split("=", 1)[1].strip().strip('"')
                        break
        except OSError:
            pass
        return pretty or f"{_platform.system()} {_platform.release()}"
    return f"{_platform.system()} {_platform.release()}"


def session_type() -> str:
    """Display session: ``x11``, ``wayland``, ``quartz`` or ``win32``.

    ``XDG_SESSION_TYPE`` is not set on every login (SSH sessions, older display
    managers, some compositors), so the environment is inspected as a fallback.
    Getting this right matters on Linux: Wayland blocks synthetic pointer input
    and needs a different set of helper tools than X11.
    """
    if IS_WINDOWS:
        return "win32"
    if IS_MACOS:
        return "quartz"
    declared = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if declared in ("wayland", "x11"):
        return declared
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return declared or "x11"


def camera_backends() -> list[tuple[int | None, str]]:
    """Ordered ``(cv2 backend, label)`` pairs to try when opening a camera.

    The backend is chosen per platform instead of always trying the Windows
    DirectShow constant first: on Linux that constant is not a valid backend,
    so the old code paid for a failed ``VideoCapture`` open on every launch.
    Linux now asks for V4L2 explicitly, which is faster to open and avoids
    surprises when other capture backends happen to be compiled in.
    """
    try:
        import cv2  # imported lazily so this module stays import-light
    except Exception:  # noqa: BLE001
        return [(None, "default")]
    if IS_WINDOWS:
        return [(cv2.CAP_DSHOW, "DirectShow"), (None, "default")]
    if IS_MACOS:
        return [(getattr(cv2, "CAP_AVFOUNDATION", None), "AVFoundation"), (None, "default")]
    if IS_LINUX:
        return [(getattr(cv2, "CAP_V4L2", None), "V4L2"), (None, "default")]
    return [(None, "default")]


def platform_chip() -> str:
    """Short platform label for the HUD title bar."""
    return {"windows": "WIN", "macos": "MAC", "linux": "LINUX"}.get(platform_key(), "SYS")


def profile(mouse=None, volume=None, brightness=None, media=None, keyboard=None) -> SystemProfile:
    """Build the profile from the live controllers."""
    key = platform_key()
    caps: list[Capability] = []
    notes: list[str] = []

    def add(name: str, controller, backend_attr: str = "backend", fallback: str = "-") -> None:
        if controller is None:
            return
        available = bool(getattr(controller, "available", False))
        backend = getattr(controller, backend_attr, None)
        if not backend:
            backend = getattr(controller, "source", None)
        caps.append(Capability(name, available, backend or fallback))

    add("pointer", mouse, "backend", "pyautogui")
    add("volume", volume, "source")
    add("display", brightness, "backend")
    add("media", media, "backend")
    add("keys", keyboard, "backend")
    if media is not None:
        caps.append(Capability("capture", bool(getattr(media, "_screenshot_tool", None)),
                               getattr(media, "_screenshot_tool", None) or "-"))

    # Capabilities that are unavailable are only interesting with an explanation.
    by_name = {c.name: c for c in caps}
    if "display" in by_name and not by_name["display"].available:
        if key == "macos":
            notes.append("screen brightness has no public macOS command; set it manually")
        elif key == "linux":
            notes.append("install 'brightnessctl' (add yourself to the 'video' group) or 'light' for brightness")
    if "volume" in by_name and not by_name["volume"].available:
        if key == "linux":
            notes.append("install 'pactl' (PulseAudio/PipeWire) or 'wpctl' (PipeWire) or 'amixer' for volume")
        elif key == "macos":
            notes.append("'osascript' is required for volume control")
    if "capture" in by_name and not by_name["capture"].available and key == "linux":
        notes.append("install a screenshot tool: 'grim' (Wayland), 'gnome-screenshot', "
                     "'spectacle', 'flameshot', 'scrot' or ImageMagick 'import'")
    if key == "linux":
        wayland = session_type() == "wayland"
        # Safe mode deliberately disables the pointer; do not report that as a
        # broken setup.
        pointer_disabled = mouse is not None and not getattr(mouse, "enabled", True)
        if "keys" in by_name and not by_name["keys"].available:
            notes.append("install 'wtype' (Wayland) or 'xdotool' (X11) for window shortcuts")
        if "pointer" in by_name and not by_name["pointer"].available and not pointer_disabled:
            if wayland:
                notes.append("Wayland blocks synthetic pointer input; install 'ydotool' and "
                             "start 'ydotoold', or log in with an X11 session")
            else:
                notes.append("pointer control could not start; check the X11 session "
                             "and the 'python3-xlib' package")
        elif wayland and not pointer_disabled:
            if "pointer" in by_name and by_name["pointer"].backend == "ydotool":
                notes.append("Wayland session: pointer control is routed through 'ydotool'")
            else:
                notes.append("Wayland session detected: some shortcuts depend on 'wtype'")
    if key == "macos":
        notes.append("grant Accessibility permission to your terminal for control to work")

    return SystemProfile(
        key=key,
        label=platform_label(),
        python=_platform.python_version(),
        session=session_type(),
        capabilities=caps,
        notes=notes,
    )
