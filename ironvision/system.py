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
    """Display session: ``x11``, ``wayland``, ``quartz`` or ``win32``."""
    if IS_WINDOWS:
        return "win32"
    if IS_MACOS:
        return "quartz"
    return os.environ.get("XDG_SESSION_TYPE", "x11").lower() or "x11"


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
            notes.append("install 'brightnessctl' (or expose /sys/class/backlight) for brightness")
    if "volume" in by_name and not by_name["volume"].available:
        if key == "linux":
            notes.append("install 'pactl' (PulseAudio/PipeWire) or 'amixer' for volume")
        elif key == "macos":
            notes.append("'osascript' is required for volume control")
    if "keys" in by_name and not by_name["keys"].available and key == "linux":
        notes.append("install 'xdotool' (X11) or 'wtype' (Wayland) for window shortcuts")
    if "media" in by_name and not by_name["media"].available and key == "linux":
        notes.append("install 'playerctl' for media keys")
    if key == "linux" and session_type() == "wayland":
        if "pointer" in by_name and not by_name["pointer"].available:
            notes.append("Wayland blocks synthetic pointer input; use an X11 session")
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
