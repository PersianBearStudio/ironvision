"""Operating-system control layer, cross-platform.

Every capability has a native backend per platform and degrades gracefully: if
a tool is missing, the controller reports ``available = False`` instead of
crashing, and the HUD shows which links are live.

======================================  ==============  ===============  ==========================
Capability                              Windows         macOS            Linux
======================================  ==============  ===============  ==========================
Pointer, clicks, scroll                 pyautogui       pyautogui        pyautogui / ydotool
Volume, mute                            pycaw           osascript        pactl / wpctl / amixer
Screen brightness                       WMI             -                brightnessctl / light
Media play/pause/next/prev              media keys      Music/Spotify    playerctl
Window shortcuts (alt-tab, zoom, ...)   keybd_event     System Events    xdotool / wtype
Screenshot                              Win+PrtScr      screencapture    grim / spectacle / ...
======================================  ==============  ===============  ==========================

macOS needs Accessibility permission for the terminal app (System Settings ->
Privacy & Security -> Accessibility).

Linux is detected as X11 or Wayland and the matching backends are used:

* X11 (and XWayland): ``pyautogui`` for the pointer, ``xdotool`` for shortcuts.
* Wayland: the compositor refuses synthetic input from X11 clients, so the
  pointer is driven through ``ydotool`` (start ``ydotoold`` first) and
  shortcuts through ``wtype``.
"""

from __future__ import annotations

import collections
import contextlib
import ctypes
import glob
import os
import platform as _platform
import re
import shutil
import subprocess
import sys
import threading
import time

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

CREATE_NO_WINDOW = 0x08000000


def platform_name() -> str:
    """Human-readable platform label used in the console banner."""
    if IS_WINDOWS:
        return f"Windows ({_platform.release()})"
    if IS_MACOS:
        return f"macOS ({_platform.mac_ver()[0]})"
    return f"{_platform.system()} ({_platform.release()})"


def linux_session() -> str:
    """Return ``x11`` or ``wayland`` on Linux (best effort).

    Wayland and X11 need completely different input tools, so the choice is
    made once and reused by the pointer and keyboard backends.
    """
    declared = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if declared in ("x11", "wayland"):
        return declared
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return declared or "x11"


# ---------------------------------------------------------------------------
#  Small command helper
# ---------------------------------------------------------------------------
class _Cmd:
    """Runs tiny OS commands without ever raising."""

    @staticmethod
    def which(name: str) -> str | None:
        return shutil.which(name)

    @staticmethod
    def run(args: list[str], timeout: float = 3.0) -> tuple[int, str] | None:
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0,
            )
            return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def osascript(script: str, timeout: float = 3.0) -> tuple[int, str] | None:
        return _Cmd.run(["osascript", "-e", script], timeout=timeout)


def enable_dpi_awareness() -> None:
    """Without this, mouse coordinates are wrong on high-DPI Windows displays."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)          # per-monitor v2
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            ctypes.windll.user32.SetProcessDPIAware()


# ---------------------------------------------------------------------------
#  Linux screen geometry (needed when the pointer does not go through X11)
# ---------------------------------------------------------------------------
_XRANDR_MODE = re.compile(r"(\d+)x(\d+)")


def _parse_xrandr_size(output: str) -> tuple[int, int] | None:
    """Pick the active output resolution out of ``xrandr --current``.

    Lines look like::

        HDMI-1 connected primary 1920x1080+0+0 (normal ...) 527mm x 296mm

    The *current* mode (the one followed by ``+X+Y``) is the real desktop, so
    that is preferred over any mode listed further down the block.
    """
    for line in output.splitlines():
        if " connected" not in line:
            continue
        match = re.search(r"(\d+)x(\d+)\+", line)
        if match:
            return int(match.group(1)), int(match.group(2))
    for line in output.splitlines():
        if " connected" not in line:
            continue
        match = _XRANDR_MODE.search(line)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None


def linux_screen_size() -> tuple[int, int] | None:
    """Desktop resolution without relying on X11 or a GUI toolkit.

    Tries, in order: ``xrandr`` (X11 and XWayland), ``wlr-randr`` (wlroots
    compositors), ``hyprctl`` (Hyprland) and finally the kernel DRM mode list,
    which every desktop with a KMS driver exposes. Returns ``None`` when none
    of them answer, so the caller can fall back to a sane default.
    """
    result = _Cmd.run(["xrandr", "--current"], timeout=1.5)
    if result and result[0] == 0:
        size = _parse_xrandr_size(result[1])
        if size:
            return size

    result = _Cmd.run(["wlr-randr"], timeout=1.5)
    if result and result[0] == 0:
        best: tuple[int, int] | None = None
        for line in result[1].splitlines():
            match = re.search(r"(\d+)x(\d+)\s*px", line)
            if match:
                candidate = (int(match.group(1)), int(match.group(2)))
                if best is None or candidate[0] * candidate[1] > best[0] * best[1]:
                    best = candidate
        if best:
            return best

    result = _Cmd.run(["hyprctl", "monitors"], timeout=1.5)
    if result and result[0] == 0:
        best = None
        for line in result[1].splitlines():
            match = re.search(r"(\d+)x(\d+)@", line)
            if match:
                candidate = (int(match.group(1)), int(match.group(2)))
                if best is None or candidate[0] * candidate[1] > best[0] * best[1]:
                    best = candidate
        if best:
            return best

    best = None
    for path in sorted(glob.glob("/sys/class/drm/card*/card*/modes")):
        try:
            with open(path, encoding="utf-8") as handle:
                first = handle.readline().strip()
        except OSError:
            continue
        match = _XRANDR_MODE.fullmatch(first)
        if not match:
            continue
        candidate = (int(match.group(1)), int(match.group(2)))
        if best is None or candidate[0] * candidate[1] > best[0] * best[1]:
            best = candidate
    return best


# ===========================================================================
#  Mouse  (PyAutoGUI on X11/Windows/macOS, ydotool on Wayland)
# ===========================================================================
# ydotool button codes: 0x40 = press, 0x80 = release, low nibble = button
# (0 left, 1 right, 2 middle). 0xC0 is therefore a complete left click.
_YDOTOOL_LEFT_DOWN = "0x40"
_YDOTOOL_LEFT_UP = "0x80"
_YDOTOOL_RIGHT_CLICK = "0xC1"


class _YdotoolWorker:
    """Serialises ydotool commands on a background thread.

    Each ydotool invocation is a short-lived process that talks to the
    ``ydotoold`` daemon. Spawning one per rendered frame would add several
    milliseconds of latency to the gesture loop, so pointer moves are queued
    and coalesced off-thread: only the freshest position survives a busy
    period, while clicks and scrolls are kept in order.
    """

    def __init__(self) -> None:
        self._items: collections.deque[tuple[str, tuple]] = collections.deque()
        self._cond = threading.Condition()
        self._closed = False
        threading.Thread(target=self._loop, name="ydotool", daemon=True).start()

    def move(self, x: int, y: int) -> None:
        with self._cond:
            if self._items and self._items[-1][0] == "move":
                self._items[-1] = ("move", (x, y))
            else:
                self._items.append(("move", (x, y)))
            self._cond.notify()

    def command(self, *args: str) -> None:
        with self._cond:
            self._items.append(("cmd", args))
            self._cond.notify()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._items and not self._closed:
                    self._cond.wait()
                if self._closed and not self._items:
                    return
                kind, payload = self._items.popleft()
            if kind == "move":
                x, y = payload
                _Cmd.run(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)],
                         timeout=2.0)
            else:
                _Cmd.run(["ydotool", *payload], timeout=2.0)

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()


class MouseController:
    """Pointer control.

    Two backends:

    * ``pyautogui`` — Windows, macOS and Linux/X11 (fast, no daemon).
    * ``ydotool``   — Linux/Wayland, where the compositor refuses synthetic
      input from X11 clients. Requires ``ydotoold`` and access to ``/dev/uinput``.
    """

    def __init__(self, enabled: bool = True, wayland: bool | None = None):
        self.available = False
        self.enabled = enabled
        self.backend = "none"
        self.screen_w = 1920
        self.screen_h = 1080
        self._pg = None
        self._ydotool: _YdotoolWorker | None = None
        self._down = False
        if not enabled:
            return

        if wayland is None:
            wayland = IS_LINUX and linux_session() == "wayland"

        # On Wayland pyautogui cannot warp the pointer, so ydotool wins when
        # it is installed; otherwise the XWayland pointer is used as before.
        if wayland and _Cmd.which("ydotool"):
            self._init_ydotool()
            if self.available:
                return

        try:
            import pyautogui

            self.screen_w, self.screen_h = pyautogui.size()
            pyautogui.FAILSAFE = False
            pyautogui.PAUSE = 0
            self._pg = pyautogui
            self.available = True
            self.backend = "pyautogui"
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[ironvision] pyautogui unavailable: {exc}")

        # X11 import failed (or the X server is gone): ydotool is the fallback.
        if IS_LINUX and _Cmd.which("ydotool"):
            self._init_ydotool()

    def _init_ydotool(self) -> None:
        size = linux_screen_size()
        if size:
            self.screen_w, self.screen_h = size
        self._ydotool = _YdotoolWorker()
        self.available = True
        self.backend = "ydotool"

    # ---------------------------------------------------------------- movement
    def move(self, x: float, y: float) -> None:
        if not self.available:
            return
        px = int(min(max(x, 0), self.screen_w - 1))
        py = int(min(max(y, 0), self.screen_h - 1))
        if self.backend == "ydotool":
            self._ydotool.move(px, py)
            return
        with contextlib.suppress(Exception):
            self._pg.moveTo(px, py, _pause=False)

    def press(self) -> None:
        if not self.available or self._down:
            return
        if self.backend == "ydotool":
            self._ydotool.command("click", _YDOTOOL_LEFT_DOWN)
            self._down = True
            return
        with contextlib.suppress(Exception):
            self._pg.mouseDown(_pause=False)
            self._down = True

    def release(self) -> None:
        if not self.available or not self._down:
            return
        if self.backend == "ydotool":
            self._ydotool.command("click", _YDOTOOL_LEFT_UP)
            self._down = False
            return
        with contextlib.suppress(Exception):
            self._pg.mouseUp(_pause=False)
        self._down = False

    def right_click(self) -> None:
        if not self.available:
            return
        if self.backend == "ydotool":
            self._ydotool.command("click", _YDOTOOL_RIGHT_CLICK)
            return
        with contextlib.suppress(Exception):
            self._pg.click(button="right", _pause=False)

    def scroll(self, amount: int) -> None:
        if not self.available or amount == 0:
            return
        if self.backend == "ydotool":
            self._ydotool.command("mousemove", "--wheel", "-y", str(int(amount)))
            return
        with contextlib.suppress(Exception):
            self._pg.scroll(amount, _pause=False)

    def scroll_h(self, amount: int) -> None:
        if not self.available or amount == 0:
            return
        if self.backend == "ydotool":
            self._ydotool.command("mousemove", "--wheel", "-x", str(int(amount)))
            return
        with contextlib.suppress(Exception):
            self._pg.hscroll(amount, _pause=False)

    def cleanup(self) -> None:
        """Never leave a mouse button stuck down."""
        self.release()

    def close(self) -> None:
        """Release any button and stop the background sender."""
        self.cleanup()
        if self._ydotool is not None:
            self._ydotool.close()
            self._ydotool = None


# ===========================================================================
#  Volume
# ===========================================================================
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_SNAPSHOT = 0x2C
VK_LWIN = 0x5B
VK_TAB = 0x09
VK_MENU = 0x12
VK_CONTROL = 0x11
VK_ESCAPE = 0x1B
VK_RETURN = 0x0D
VK_KEY_D = 0x44
VK_OEM_PLUS = 0xBB
VK_OEM_MINUS = 0xBD
KEYEVENTF_KEYUP = 0x0002


def _key_down(vk: int) -> None:
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)


def _key_up(vk: int) -> None:
    ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def _tap(vk: int, times: int = 1, delay: float = 0.0) -> None:
    for _ in range(max(0, times)):
        _key_down(vk)
        _key_up(vk)
        if delay:
            time.sleep(delay)


class VolumeController:
    """System output volume, exact where the platform allows it."""

    STEP = 2

    def __init__(self, calibrate: bool = True, start_level: int = 50):
        self.available = False
        self.native = False
        self.muted = False
        self.level = float(start_level)
        self.source = "none"
        self._vol = None

        if IS_WINDOWS:
            self._init_windows(calibrate, start_level)
        elif IS_MACOS:
            self._init_macos()
        elif IS_LINUX:
            self._init_linux()

    # ----------------------------------------------------------------- windows
    def _init_windows(self, calibrate: bool, start_level: int) -> None:
        try:
            from ctypes import POINTER, cast

            import comtypes
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            with contextlib.suppress(Exception):
                comtypes.CoInitialize()
            getter = getattr(AudioUtilities, "GetSpeakers", None) or getattr(  # noqa: B009
                AudioUtilities, "get_speakers"
            )
            device = getter()
            volume = getattr(device, "EndpointVolume", None)
            if volume is None:                      # older pycaw releases
                interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
            self._vol = volume
            self.level = float(volume.GetMasterVolumeLevelScalar()) * 100.0
            self.muted = bool(volume.GetMute())
            self.available = True
            self.native = True
            self.source = "pycaw"
            return
        except Exception:  # noqa: BLE001
            self._vol = None

        self.available = True
        self.source = "keys"
        if calibrate:
            self._calibrate(start_level)

    def _calibrate(self, start_level: int) -> None:
        """Key-based Windows fallback: push to the ceiling so the level is known."""
        try:
            _tap(VK_VOLUME_UP, 55, delay=0.004)
            self.level = 100.0
            self.set_level(start_level, force=True)
        except Exception:  # noqa: BLE001
            self.available = False

    # ------------------------------------------------------------------- macOS
    def _init_macos(self) -> None:
        if not _Cmd.which("osascript"):
            return
        result = _Cmd.osascript("output volume of (get volume settings)")
        if result is None:
            return
        code, output = result
        text = output.strip().splitlines()[0] if output.strip() else ""
        if code == 0 and text.isdigit():
            self.level = float(text)
            self.available = True
            self.native = True
            self.source = "osascript"

    # ------------------------------------------------------------------- linux
    def _init_linux(self) -> None:
        """Pick the first audio backend that actually answers.

        Merely finding ``pactl`` on PATH is not enough: on a PipeWire system
        without the PulseAudio compatibility layer the binary exists but no
        server does. Each backend is therefore probed with a real query and
        only adopted when it returns a usable answer, so a half-broken setup
        falls through to the next tool instead of claiming a bogus volume.
        """
        if _Cmd.which("pactl"):
            result = _Cmd.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
            if result and result[0] == 0:
                level = _parse_pactl_percent(result[1])
                if level is not None:
                    self.level = level
                    mute = _Cmd.run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
                    if mute and mute[0] == 0:
                        self.muted = _parse_pactl_mute(mute[1])
                    self.available = True
                    self.native = True
                    self.source = "pactl"
                    return
        if _Cmd.which("wpctl"):
            result = _Cmd.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
            if result and result[0] == 0:
                self.level = _parse_wpctl_volume(result[1])
                self.muted = _parse_wpctl_muted(result[1])
                self.available = True
                self.native = True
                self.source = "wpctl"
                return
        if _Cmd.which("amixer"):
            result = _Cmd.run(["amixer", "-q", "get", "Master"])
            if result and result[0] == 0:
                level = _parse_amixer_percent(result[1])
                if level is not None:
                    self.level = level
                self.available = True
                self.native = True
                self.source = "amixer"

    # --------------------------------------------------------------------- api
    def set_level(self, target: float, force: bool = False) -> None:
        if not self.available:
            return
        target = min(max(target, 0.0), 100.0)
        threshold = 0.5 if self.native else self.STEP
        if not force and abs(target - self.level) < threshold:
            return

        if IS_WINDOWS:
            self._set_windows(target, force)
        elif IS_MACOS:
            _Cmd.osascript(f"set volume output volume {int(round(target))}")
            self.level = target
        elif IS_LINUX:
            self._set_linux(target)

    def _set_windows(self, target: float, force: bool) -> None:
        if self.native and self._vol is not None:
            try:
                self._vol.SetMasterVolumeLevelScalar(target / 100.0, None)
                self.level = target
                return
            except Exception:  # noqa: BLE001
                self.available = False
                return
        delta = target - self.level
        steps = int(round(abs(delta) / self.STEP))
        if steps == 0:
            self.level = target
            return
        _tap(VK_VOLUME_UP if delta > 0 else VK_VOLUME_DOWN, steps)
        self.level = target

    def _set_linux(self, target: float) -> None:
        value = int(round(target))
        if self.source == "pactl":
            _Cmd.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{value}%"])
        elif self.source == "wpctl":
            _Cmd.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{target / 100.0:.2f}"])
        elif self.source == "amixer":
            _Cmd.run(["amixer", "-q", "sset", "Master", f"{value}%"])
        self.level = target

    def toggle_mute(self) -> None:
        if not self.available:
            return
        self.muted = not self.muted
        if IS_WINDOWS:
            if self.native and self._vol is not None:
                try:
                    self._vol.SetMute(self.muted, None)
                    return
                except Exception:  # noqa: BLE001
                    self.available = False
            _tap(VK_VOLUME_MUTE)
        elif IS_MACOS:
            state = "true" if self.muted else "false"
            _Cmd.osascript(f"set volume output muted {state}")
        elif IS_LINUX:
            if self.source == "pactl":
                _Cmd.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
            elif self.source == "wpctl":
                _Cmd.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
            elif self.source == "amixer":
                _Cmd.run(["amixer", "-q", "sset", "Master", "toggle"])


def _parse_pactl_percent(output: str) -> float | None:
    """Extract the first ``NN%`` from ``pactl get-sink-volume`` output."""
    for token in output.replace("/", " ").split():
        if token.endswith("%"):
            try:
                return float(token[:-1])
            except ValueError:
                return None
    return None


def _parse_wpctl_volume(output: str) -> float:
    """``Volume: 0.42`` -> 42.0."""
    for token in output.split():
        try:
            return float(token) * 100.0
        except ValueError:
            continue
    return 50.0


def _parse_pactl_mute(output: str) -> bool:
    """``Mute: yes`` -> True."""
    return "yes" in output.lower()


def _parse_wpctl_muted(output: str) -> bool:
    """``Volume: 0.42 [MUTED]`` -> True."""
    return "[muted]" in output.lower()


def _parse_amixer_percent(output: str) -> float | None:
    """Extract the playback ``[75%]`` from ``amixer get Master`` output."""
    match = re.search(r"\[(\d{1,3})%\]", output)
    return float(match.group(1)) if match else None


# ===========================================================================
#  Screen brightness
# ===========================================================================
class BrightnessController:
    """Laptop panel brightness.

    Windows uses WMI, Linux uses ``brightnessctl`` or the sysfs interface.
    macOS has no supported command-line route, so it reports unavailable.
    """

    def __init__(self):
        self.available = False
        self.level = 50.0
        self.backend = "none"
        self._lock = threading.Lock()
        self._target: float | None = None
        self._stop = False
        self._last_applied = -1.0

        if IS_WINDOWS:
            self._init_windows()
        elif IS_LINUX:
            self._init_linux()

        if self.available:
            self._last_applied = self.level
            threading.Thread(target=self._loop, daemon=True).start()

    # ----------------------------------------------------------------- windows
    def _init_windows(self) -> None:
        current = self._read_wmi()
        if current is not None:
            self.level = float(current)
            self.available = True
            self.backend = "wmi"

    @staticmethod
    def _powershell(script: str):
        try:
            return subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=6, creationflags=CREATE_NO_WINDOW,
            )
        except Exception:  # noqa: BLE001
            return None

    def _read_wmi(self) -> int | None:
        proc = self._powershell(
            "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -EA SilentlyContinue)"
            ".CurrentBrightness | Select-Object -First 1"
        )
        if not proc or proc.returncode != 0:
            return None
        for line in (proc.stdout or "").strip().splitlines():
            line = line.strip()
            if line.isdigit():
                return int(line)
        return None

    # ------------------------------------------------------------------- linux
    def _init_linux(self) -> None:
        if _Cmd.which("brightnessctl"):
            result = _Cmd.run(["brightnessctl", "get"])
            maximum = _Cmd.run(["brightnessctl", "max"])
            if result and maximum and result[0] == 0 and maximum[0] == 0:
                try:
                    self.level = min(100.0, float(result[1].strip()) / float(maximum[1].strip()) * 100.0)
                except (ValueError, ZeroDivisionError):
                    self.level = 50.0
                self.available = True
                self.backend = "brightnessctl"
                return
        if _Cmd.which("light"):
            result = _Cmd.run(["light", "-G"])
            if result and result[0] == 0:
                try:
                    self.level = min(100.0, max(0.0, float(result[1].strip())))
                except ValueError:
                    self.level = 50.0
                self.available = True
                self.backend = "light"
                return
        # sysfs fallback -- only usable when the file is writable by this user,
        # otherwise report unavailable (the HUD then suggests brightnessctl).
        for path in sorted(glob.glob("/sys/class/backlight/*/brightness")):
            max_path = path.replace("brightness", "max_brightness")
            try:
                if not os.access(path, os.W_OK):
                    continue
                with open(path, encoding="utf-8") as handle:
                    current = float(handle.read().strip())
                with open(max_path, encoding="utf-8") as handle:
                    maximum = float(handle.read().strip())
                if maximum > 0:
                    self.level = min(100.0, current / maximum * 100.0)
                    self.available = True
                    self.backend = f"sysfs:{path}"
                    return
            except (OSError, ValueError):
                continue

    # --------------------------------------------------------------------- api
    def set_level(self, target: float, force: bool = False) -> None:
        if not self.available:
            return
        target = min(max(target, 0.0), 100.0)
        self.level = target
        with self._lock:
            self._target = target

    def _loop(self) -> None:
        while not self._stop:
            time.sleep(0.1)
            with self._lock:
                target = self._target
            if target is None or abs(target - self._last_applied) < 2.0:
                continue
            value = int(round(target))
            if self.backend == "wmi":
                proc = self._powershell(
                    "$b=Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods;"
                    f"$b.WmiSetBrightness(1,{value})"
                )
                if proc is None or proc.returncode != 0:
                    self.available = False
                    return
            elif self.backend == "brightnessctl":
                applied = _Cmd.run(["brightnessctl", "set", f"{value}%"])
                if applied is None or applied[0] != 0:
                    self.available = False
                    return
            elif self.backend == "light":
                applied = _Cmd.run(["light", "-S", f"{value}%"])
                if applied is None or applied[0] != 0:
                    self.available = False
                    return
            elif self.backend.startswith("sysfs:"):
                path = self.backend.split(":", 1)[1]
                max_path = path.replace("brightness", "max_brightness")
                try:
                    with open(max_path) as handle:
                        maximum = float(handle.read().strip())
                    with open(path, "w") as handle:
                        handle.write(str(int(round(maximum * value / 100.0))))
                except OSError:
                    self.available = False
                    return
            self._last_applied = float(value)

    def close(self) -> None:
        self._stop = True


# ===========================================================================
#  Media keys and screenshots
# ===========================================================================
def linux_pictures_dir() -> str:
    """Best directory for a saved screenshot, guaranteed to exist.

    Honours the XDG user-dirs setting (``xdg-user-dir PICTURES``) and falls
    back to ``~/Pictures``, ``~/Desktop`` and finally the home directory. The
    old code wrote to the literal string ``~/Desktop`` because subprocesses do
    not expand ``~``, which silently created a directory named ``~``.
    """
    home = os.path.expanduser("~")
    candidates: list[str] = []
    if IS_LINUX:
        result = _Cmd.run(["xdg-user-dir", "PICTURES"])
        if result and result[0] == 0:
            value = result[1].strip()
            if value and os.path.abspath(value) != os.path.abspath(home):
                candidates.append(value)
        env = os.environ.get("XDG_PICTURES_DIR")
        if env:
            candidates.append(env)
        candidates.append(os.path.join(home, "Pictures"))
    candidates.append(os.path.join(home, "Desktop"))
    candidates.append(home)
    for candidate in candidates:
        try:
            os.makedirs(candidate, exist_ok=True)
        except OSError:
            continue
        if os.path.isdir(candidate) and os.access(candidate, os.W_OK):
            return candidate
    return home


class MediaController:
    _SCREENSHOT_COMMANDS = {
        "grim": lambda target: ["grim", target],
        "gnome-screenshot": lambda target: ["gnome-screenshot", "-f", target],
        "spectacle": lambda target: ["spectacle", "-b", "-n", "-o", target],
        "flameshot": lambda target: ["flameshot", "full", "-p", target],
        "scrot": lambda target: ["scrot", target],
        "maim": lambda target: ["maim", target],
        "import": lambda target: ["import", "-window", "root", target],
        "xfce4-screenshooter": lambda target: [
            "xfce4-screenshooter", "-f", "-s", os.path.dirname(target)
        ],
    }

    def __init__(self):
        self.available = IS_WINDOWS or (IS_MACOS and _Cmd.which("osascript") is not None) \
            or (IS_LINUX and _Cmd.which("playerctl") is not None)
        self.backend = "keys" if IS_WINDOWS else ("osascript" if IS_MACOS else "playerctl")
        self._screenshot_tools = self._screenshot_order()
        self._screenshot_tool = self._find_screenshot_tool()

    @staticmethod
    def _screenshot_order() -> list[str]:
        """Installed Linux screenshot tools, best first (empty elsewhere).

        Kept as an ordered list rather than a single choice: a tool can be
        installed and still refuse at runtime (for example ``grim`` on a
        compositor without the screencopy protocol), so ``screenshot()`` walks
        the list until one succeeds.
        """
        if not IS_LINUX:
            return []
        wayland = linux_session() == "wayland"
        order = (["grim"] if wayland else []) + [
            "gnome-screenshot", "spectacle", "flameshot", "scrot", "maim", "import",
            "xfce4-screenshooter",
        ]
        if not wayland:
            order.append("grim")
        return [tool for tool in order if _Cmd.which(tool)]

    @classmethod
    def _find_screenshot_tool(cls) -> str | None:
        if IS_WINDOWS:
            return "winkey"
        if IS_MACOS:
            return "screencapture" if _Cmd.which("screencapture") else None
        tools = cls._screenshot_order()
        return tools[0] if tools else None

    def play_pause(self) -> None:
        if IS_WINDOWS:
            _tap(VK_MEDIA_PLAY_PAUSE)
        elif IS_MACOS:
            self._macos_media("playpause")
        elif IS_LINUX:
            _Cmd.run(["playerctl", "play-pause"])

    def next_track(self) -> None:
        if IS_WINDOWS:
            _tap(VK_MEDIA_NEXT_TRACK)
        elif IS_MACOS:
            self._macos_media("next track")
        elif IS_LINUX:
            _Cmd.run(["playerctl", "next"])

    def prev_track(self) -> None:
        if IS_WINDOWS:
            _tap(VK_MEDIA_PREV_TRACK)
        elif IS_MACOS:
            self._macos_media("previous track")
        elif IS_LINUX:
            _Cmd.run(["playerctl", "previous"])

    @staticmethod
    def _macos_media(command: str) -> None:
        # macOS has no public media-key API; target the common players in turn.
        for app in ("Music", "Spotify", "VLC"):
            result = _Cmd.osascript(
                f'if application "{app}" is running then tell application "{app}" to {command}'
            )
            if result and result[0] == 0:
                return

    def screenshot(self) -> None:
        if IS_WINDOWS:
            _key_down(VK_LWIN)
            _tap(VK_SNAPSHOT)
            _key_up(VK_LWIN)
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if IS_MACOS:
            target = os.path.join(os.path.expanduser("~/Desktop"), f"ironvision-{stamp}.png")
            _Cmd.run(["screencapture", "-x", target], timeout=8)
            return
        if IS_LINUX:
            target = os.path.join(linux_pictures_dir(), f"ironvision-{stamp}.png")
            # Walk the installed tools until one actually succeeds; a tool that
            # is present but unsupported by this compositor must not swallow the
            # screenshot silently.
            for tool in self._screenshot_tools:
                build = self._SCREENSHOT_COMMANDS.get(tool)
                if build is None:
                    continue
                result = _Cmd.run(build(target), timeout=8)
                if result is not None and result[0] == 0:
                    return

    def beep(self, freq: int = 880, ms: int = 60) -> None:
        """Short audible feedback, played off the main thread."""
        if IS_WINDOWS:
            def _play() -> None:
                with contextlib.suppress(Exception):
                    ctypes.windll.kernel32.Beep(freq, ms)

            threading.Thread(target=_play, daemon=True).start()
            return

        def _bell() -> None:
            with contextlib.suppress(Exception):
                sys.stdout.write("\a")
                sys.stdout.flush()

        threading.Thread(target=_bell, daemon=True).start()


# ===========================================================================
#  Keyboard shortcuts
# ===========================================================================
class KeyboardController:
    """Window and application shortcuts used by the radial menu."""

    # Logical action -> the string xdotool understands.
    _XDOTOOL_SHORTCUTS = {
        "switch_window": "alt+Tab",
        "show_desktop": "super+d",
        "task_view": "super",
        "zoom_in": "ctrl+plus",
        "zoom_out": "ctrl+minus",
        "escape": "Escape",
        "enter": "Return",
    }
    # wtype has no "mod+key" string syntax: modifiers and named keys are fed as
    # explicit press/release flags. The previous "-k alt+Tab" call was invalid
    # and silently did nothing on every Wayland desktop.
    _WTYPE_SHORTCUTS = {
        "switch_window": ["-M", "alt", "-P", "Tab", "-p", "Tab", "-m", "alt"],
        "show_desktop": ["-M", "logo", "-P", "d", "-p", "d", "-m", "logo"],
        "task_view": ["-P", "Super_L", "-p", "Super_L"],
        "zoom_in": ["-M", "ctrl", "-P", "plus", "-p", "plus", "-m", "ctrl"],
        "zoom_out": ["-M", "ctrl", "-P", "minus", "-p", "minus", "-m", "ctrl"],
        "escape": ["-P", "Escape", "-p", "Escape"],
        "enter": ["-P", "Return", "-p", "Return"],
    }

    def __init__(self):
        self.available = False
        self.backend = "none"
        if IS_WINDOWS:
            self.available = True
            self.backend = "keybd_event"
        elif IS_MACOS and _Cmd.which("osascript"):
            self.available = True
            self.backend = "osascript"
        elif IS_LINUX:
            # Match the tool to the session: xdotool cannot reach Wayland
            # clients, while wtype is the native way to type there.
            if linux_session() == "wayland" and _Cmd.which("wtype"):
                self.available = True
                self.backend = "wtype"
            elif _Cmd.which("xdotool"):
                self.available = True
                self.backend = "xdotool"
            elif _Cmd.which("wtype"):
                self.available = True
                self.backend = "wtype"

    # ------------------------------------------------------------- primitives
    def tap(self, name: str) -> None:
        if not self.available:
            return
        if self.backend == "osascript":
            key_codes = {"escape": 53, "return": 36, "tab": 48}
            if name.lower() in key_codes:
                _Cmd.osascript(
                    f"tell application \"System Events\" to key code {key_codes[name.lower()]}"
                )
        elif self.backend == "xdotool":
            _Cmd.run(["xdotool", "key", name])
        elif self.backend == "wtype":
            _Cmd.run(["wtype", "-P", name, "-p", name])

    def combo(self, *vks: int) -> None:
        """Windows-only raw key combination helper (kept for API symmetry)."""
        if not (IS_WINDOWS and vks):
            return
        for vk in vks[:-1]:
            _key_down(vk)
        _tap(vks[-1])
        for vk in reversed(vks[:-1]):
            _key_up(vk)

    # ------------------------------------------------------------------ actions
    def switch_window(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_MENU, VK_TAB)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to key code 48 using command down')
        elif IS_LINUX:
            self._linux_action("switch_window")

    def show_desktop(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_LWIN, VK_KEY_D)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to key code 103')   # F11
        elif IS_LINUX:
            self._linux_action("show_desktop")

    def task_view(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_LWIN, VK_TAB)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to key code 126 using control down')
        elif IS_LINUX:
            self._linux_action("task_view")

    def escape(self) -> None:
        if IS_WINDOWS:
            _tap(VK_ESCAPE)
        elif IS_LINUX:
            self._linux_action("escape")
        else:
            self.tap("Escape")

    def enter(self) -> None:
        if IS_WINDOWS:
            _tap(VK_RETURN)
        elif IS_LINUX:
            self._linux_action("enter")
        else:
            self.tap("Return")

    def zoom_in(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_CONTROL, VK_OEM_PLUS)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to keystroke "+" using command down')
        elif IS_LINUX:
            self._linux_action("zoom_in")

    def zoom_out(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_CONTROL, VK_OEM_MINUS)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to keystroke "-" using command down')
        elif IS_LINUX:
            self._linux_action("zoom_out")

    def lock_workstation(self) -> None:
        if IS_WINDOWS:
            with contextlib.suppress(Exception):
                ctypes.windll.user32.LockWorkStation()
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to keystroke "q" using {command down, control down}')
        elif IS_LINUX:
            # logind knows the right command on every desktop.
            _Cmd.run(["loginctl", "lock-session"])

    def _linux_action(self, action: str) -> None:
        if self.backend == "xdotool":
            keys = self._XDOTOOL_SHORTCUTS.get(action)
            if keys:
                _Cmd.run(["xdotool", "key", keys])
        elif self.backend == "wtype":
            args = self._WTYPE_SHORTCUTS.get(action)
            if args:
                _Cmd.run(["wtype", *args])
