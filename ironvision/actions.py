"""Operating-system control layer, cross-platform.

Every capability has a native backend per platform and degrades gracefully: if
a tool is missing, the controller reports ``available = False`` instead of
crashing, and the HUD shows which links are live.

======================================  ==============  ===============  =================
Capability                              Windows         macOS            Linux
======================================  ==============  ===============  =================
Pointer, clicks, scroll                 pyautogui       pyautogui        pyautogui
Volume, mute                            pycaw           osascript        pactl / wpctl
Screen brightness                       WMI             -                brightnessctl
Media play/pause/next/prev              media keys      Music/Spotify    playerctl
Window shortcuts (alt-tab, zoom, ...)   keybd_event     System Events    xdotool / wtype
Screenshot                              Win+PrtScr      screencapture    gnome-screenshot
======================================  ==============  ===============  =================

macOS needs Accessibility permission for the terminal app (System Settings ->
Privacy & Security -> Accessibility). Linux needs an X11/XWayland session for
``xdotool``; Wayland users should install ``wtype``.
"""

from __future__ import annotations

import contextlib
import ctypes
import platform as _platform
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


# ===========================================================================
#  Mouse  (PyAutoGUI everywhere)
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
        if _Cmd.which("pactl"):
            props = _Cmd.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
            if props:
                level = _parse_pactl_percent(props[1])
                if level is not None:
                    self.level = level
            self.available = True
            self.native = True
            self.source = "pactl"
            return
        if _Cmd.which("wpctl"):
            result = _Cmd.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
            if result and result[0] == 0:
                self.level = _parse_wpctl_volume(result[1])
                self.available = True
                self.native = True
                self.source = "wpctl"
                return
        if _Cmd.which("amixer"):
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
        # sysfs fallback
        import glob

        for path in sorted(glob.glob("/sys/class/backlight/*/brightness")):
            max_path = path.replace("brightness", "max_brightness")
            try:
                with open(path) as handle:
                    current = float(handle.read().strip())
                with open(max_path) as handle:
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
                if _Cmd.run(["brightnessctl", "set", f"{value}%"]) is None:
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
class MediaController:
    def __init__(self):
        self.available = IS_WINDOWS or (IS_MACOS and _Cmd.which("osascript") is not None) \
            or (IS_LINUX and _Cmd.which("playerctl") is not None)
        self.backend = "keys" if IS_WINDOWS else ("osascript" if IS_MACOS else "playerctl")
        self._screenshot_tool = self._find_screenshot_tool()

    @staticmethod
    def _find_screenshot_tool() -> str | None:
        if IS_WINDOWS:
            return "winkey"
        if IS_MACOS:
            return "screencapture" if _Cmd.which("screencapture") else None
        for tool in ("gnome-screenshot", "spectacle", "scrot", "grim", "import"):
            if _Cmd.which(tool):
                return tool
        return None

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
        target = f"~/Desktop/ironvision-{stamp}.png"
        if IS_MACOS:
            _Cmd.run(["screencapture", "-x", target], timeout=8)
        elif IS_LINUX:
            tool = self._screenshot_tool
            if tool == "gnome-screenshot":
                _Cmd.run(["gnome-screenshot", "-f", target], timeout=8)
            elif tool == "spectacle":
                _Cmd.run(["spectacle", "-b", "-n", "-o", target], timeout=8)
            elif tool == "scrot":
                _Cmd.run(["scrot", target], timeout=8)
            elif tool == "grim":
                _Cmd.run(["grim", target], timeout=8)
            elif tool == "import":
                _Cmd.run(["import", "-window", "root", target], timeout=8)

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
            if _Cmd.which("xdotool"):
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
            if name in key_codes:
                _Cmd.osascript(f"tell application \"System Events\" to key code {key_codes[name]}")
        elif self.backend in ("xdotool", "wtype"):
            _Cmd.run(["xdotool", "key", name] if self.backend == "xdotool" else
                     ["wtype", "-k", name])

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
            self._linux("alt+Tab")

    def show_desktop(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_LWIN, VK_KEY_D)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to key code 103')   # F11
        elif IS_LINUX:
            self._linux("super+d")

    def task_view(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_LWIN, VK_TAB)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to key code 126 using control down')
        elif IS_LINUX:
            self._linux("super")

    def escape(self) -> None:
        if IS_WINDOWS:
            _tap(VK_ESCAPE)
        else:
            self.tap("Escape")

    def enter(self) -> None:
        if IS_WINDOWS:
            _tap(VK_RETURN)
        else:
            self.tap("Return")

    def zoom_in(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_CONTROL, VK_OEM_PLUS)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to keystroke "+" using command down')
        elif IS_LINUX:
            self._linux("ctrl+plus")

    def zoom_out(self) -> None:
        if IS_WINDOWS:
            self.combo(VK_CONTROL, VK_OEM_MINUS)
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to keystroke "-" using command down')
        elif IS_LINUX:
            self._linux("ctrl+minus")

    def lock_workstation(self) -> None:
        if IS_WINDOWS:
            with contextlib.suppress(Exception):
                ctypes.windll.user32.LockWorkStation()
        elif IS_MACOS:
            _Cmd.osascript('tell application "System Events" to keystroke "q" using {command down, control down}')

    def _linux(self, keys: str) -> None:
        if self.backend == "xdotool":
            _Cmd.run(["xdotool", "key", keys])
        elif self.backend == "wtype":
            # wtype uses "mod+key" too; drop the "super" alias to "logo"
            _Cmd.run(["wtype", "-M", "logo", "-k", "d"] if keys == "super+d" else ["wtype", "-k", keys])
