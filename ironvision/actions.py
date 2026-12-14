"""Operating-system control layer.

Every controller is defensive: if a capability is unavailable on this machine
it disables itself and reports ``available = False`` instead of crashing the
app. The HUD shows which links are live.

Provided:

* pointer movement, left/right click, dragging and scrolling
* system volume (exact, through the Windows audio API) and mute
* screen brightness (WMI, laptop panels)
* media keys and screenshots
* keyboard shortcuts for window management and zoom
"""

from __future__ import annotations

import contextlib
import ctypes
import subprocess
import sys
import threading
import time

IS_WINDOWS = sys.platform.startswith("win")

# ------------------------------------------------------------------ Win32 VK
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_SNAPSHOT = 0x2C
VK_LWIN = 0x5B
VK_TAB = 0x09
VK_MENU = 0x12          # Alt
VK_CONTROL = 0x11       # Ctrl
VK_ESCAPE = 0x1B
VK_RETURN = 0x0D
VK_KEY_D = 0x44
VK_OEM_PLUS = 0xBB
VK_OEM_MINUS = 0xBD

KEYEVENTF_KEYUP = 0x0002
CREATE_NO_WINDOW = 0x08000000


def enable_dpi_awareness() -> None:
    """Without this, mouse coordinates are wrong on high-DPI displays."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # per-monitor v2
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            ctypes.windll.user32.SetProcessDPIAware()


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


# ===========================================================================
#  Mouse
# ===========================================================================
class MouseController:
    """Pointer control through PyAutoGUI."""

    def __init__(self, enabled: bool = True):
        self.available = False
        self.enabled = enabled
        self.screen_w = 1920
        self.screen_h = 1080
        self._pg = None
        self._down = False
        try:
            import pyautogui

            self.screen_w, self.screen_h = pyautogui.size()
            if enabled:
                pyautogui.FAILSAFE = False
                pyautogui.PAUSE = 0
                self._pg = pyautogui
                self.available = True
        except Exception as exc:  # noqa: BLE001
            print(f"[ironvision] mouse control disabled: {exc}")

    def move(self, x: float, y: float) -> None:
        if not self.available:
            return
        x = min(max(x, 0), self.screen_w - 1)
        y = min(max(y, 0), self.screen_h - 1)
        with contextlib.suppress(Exception):
            self._pg.moveTo(int(x), int(y), _pause=False)

    def press(self) -> None:
        if not self.available or self._down:
            return
        with contextlib.suppress(Exception):
            self._pg.mouseDown(_pause=False)
            self._down = True

    def release(self) -> None:
        if not self.available or not self._down:
            return
        with contextlib.suppress(Exception):
            self._pg.mouseUp(_pause=False)
        self._down = False

    def right_click(self) -> None:
        if not self.available:
            return
        with contextlib.suppress(Exception):
            self._pg.click(button="right", _pause=False)

    def scroll(self, amount: int) -> None:
        if not self.available or amount == 0:
            return
        with contextlib.suppress(Exception):
            self._pg.scroll(amount, _pause=False)

    def scroll_h(self, amount: int) -> None:
        if not self.available or amount == 0:
            return
        with contextlib.suppress(Exception):
            self._pg.hscroll(amount, _pause=False)

    def cleanup(self) -> None:
        """Never leave a mouse button stuck down."""
        self.release()


# ===========================================================================
#  Volume
# ===========================================================================
class VolumeController:
    """System volume.

    Prefers the native Windows audio API (pycaw) which reads and writes the
    exact level and mute state. Falls back to volume keys when pycaw is not
    installed.
    """

    STEP = 2

    def __init__(self, calibrate: bool = True, start_level: int = 50):
        self.available = False
        self.native = False
        self.muted = False
        self.level = float(start_level)
        self.source = "none"
        self._vol = None

        # --- exact path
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

        # --- fallback: volume keys
        if IS_WINDOWS:
            self.available = True
            self.source = "keys"
            if calibrate:
                self._calibrate(start_level)

    def _calibrate(self, start_level: int) -> None:
        """Key-based mode only: push to the ceiling so the level is known."""
        try:
            _tap(VK_VOLUME_UP, 55, delay=0.004)
            self.level = 100.0
            self.set_level(start_level, force=True)
        except Exception:  # noqa: BLE001
            self.available = False

    def set_level(self, target: float, force: bool = False) -> None:
        if not self.available:
            return
        target = min(max(target, 0.0), 100.0)
        if not force and abs(target - self.level) < (0.5 if self.native else self.STEP):
            return
        if self.native:
            try:
                self._vol.SetMasterVolumeLevelScalar(target / 100.0, None)
                self.level = target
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

    def toggle_mute(self) -> None:
        if not self.available:
            return
        self.muted = not self.muted
        if self.native:
            try:
                self._vol.SetMute(self.muted, None)
                return
            except Exception:  # noqa: BLE001
                self.available = False
        _tap(VK_VOLUME_MUTE)


# ===========================================================================
#  Screen brightness
# ===========================================================================
class BrightnessController:
    """Laptop panel brightness through WMI.

    A single worker thread coalesces requests, so dragging the on-screen slider
    never spawns a PowerShell process per frame.
    """

    def __init__(self, start_level: float | None = None):
        self.available = False
        self.level = start_level if start_level is not None else 50.0
        self._lock = threading.Lock()
        self._target: float | None = None
        self._stop = False
        self._last_applied = -1.0
        current = self._read()
        if current is not None:
            self.level = float(current)
            self.available = True
            self._last_applied = self.level
            threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _run_powershell(script: str):
        try:
            return subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=6, creationflags=CREATE_NO_WINDOW,
            )
        except Exception:  # noqa: BLE001
            return None

    def _read(self) -> int | None:
        if not IS_WINDOWS:
            return None
        proc = self._run_powershell(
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
            proc = self._run_powershell(
                "$b=Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods;"
                f"$b.WmiSetBrightness(1,{value})"
            )
            if proc is None or proc.returncode != 0:
                self.available = False
                return
            self._last_applied = float(value)

    def close(self) -> None:
        self._stop = True


# ===========================================================================
#  Media keys and screenshots
# ===========================================================================
class MediaController:
    def __init__(self):
        self.available = IS_WINDOWS

    def play_pause(self) -> None:
        if self.available:
            _tap(VK_MEDIA_PLAY_PAUSE)

    def next_track(self) -> None:
        if self.available:
            _tap(VK_MEDIA_NEXT_TRACK)

    def prev_track(self) -> None:
        if self.available:
            _tap(VK_MEDIA_PREV_TRACK)

    def screenshot(self) -> None:
        """Win + PrtScr, which saves into ``Pictures\\Screenshots``."""
        if not self.available:
            return
        _key_down(VK_LWIN)
        _tap(VK_SNAPSHOT)
        _key_up(VK_LWIN)

    def beep(self, freq: int = 880, ms: int = 60) -> None:
        """Short audible feedback, played off the main thread."""
        if not IS_WINDOWS:
            return

        def _play() -> None:
            with contextlib.suppress(Exception):
                ctypes.windll.kernel32.Beep(freq, ms)

        threading.Thread(target=_play, daemon=True).start()


# ===========================================================================
#  Keyboard shortcuts
# ===========================================================================
class KeyboardController:
    """Window and application shortcuts used by the radial menu."""

    def __init__(self):
        self.available = IS_WINDOWS

    def tap(self, vk: int) -> None:
        if self.available:
            _tap(vk)

    def combo(self, *vks: int) -> None:
        """Press every key, tap the last one, then release in reverse."""
        if not self.available or not vks:
            return
        for vk in vks[:-1]:
            _key_down(vk)
        _tap(vks[-1])
        for vk in reversed(vks[:-1]):
            _key_up(vk)

    def switch_window(self) -> None:
        self.combo(VK_MENU, VK_TAB)

    def show_desktop(self) -> None:
        self.combo(VK_LWIN, VK_KEY_D)

    def task_view(self) -> None:
        self.combo(VK_LWIN, VK_TAB)

    def escape(self) -> None:
        self.tap(VK_ESCAPE)

    def enter(self) -> None:
        self.tap(VK_RETURN)

    def zoom_in(self) -> None:
        self.combo(VK_CONTROL, VK_OEM_PLUS)

    def zoom_out(self) -> None:
        self.combo(VK_CONTROL, VK_OEM_MINUS)

    def lock_workstation(self) -> None:
        if self.available:
            with contextlib.suppress(Exception):
                ctypes.windll.user32.LockWorkStation()
