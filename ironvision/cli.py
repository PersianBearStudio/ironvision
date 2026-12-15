"""Command-line entry point: argument parsing, startup and the main loop.

Usage::

    python -m ironvision                  # normal run
    python -m ironvision --safe           # visualise only, never touch the system
    python -m ironvision --no-tutorial    # skip the guided setup
    python -m ironvision --camera 1       # use the second camera
"""

from __future__ import annotations

import argparse
import sys
import time

from . import __app_name__, __version__, system
from . import config as cfg
from .actions import (
    BrightnessController,
    KeyboardController,
    MediaController,
    MouseController,
    VolumeController,
    enable_dpi_awareness,
)
from .console import enable_utf8, quiet_logs, shield_c_stderr

enable_utf8()
quiet_logs()

try:
    import cv2  # noqa: E402  (must come after the environment is prepared)
except ImportError as _exc:  # pragma: no cover - only on a broken install
    print(
        "\n[!] OpenCV is not installed.\n"
        "    Run the installer once:   python install.py\n"
        "    or install manually:      pip install -r requirements.txt\n"
    )
    raise SystemExit(2) from _exc

from .gestures import GestureEngine  # noqa: E402
from .hud import HUD  # noqa: E402
from .tracker import HandTracker  # noqa: E402
from .tutorial import Tutorial  # noqa: E402

BOOT_STEPS = [
    (0.10, "POWER CORE ......... ONLINE"),
    (0.45, "OPTICAL SENSOR ..... ONLINE"),
    (0.80, "NEURAL LINK ........ CALIBRATED"),
    (1.15, "HAND TRACKER ....... READY"),
    (1.50, "GESTURE MATRIX ..... LOADED"),
    (1.85, "ALL SYSTEMS NOMINAL"),
]
BOOT_DURATION = 2.2

BANNER = r"""
  ██╗██████╗  ██████╗ ███╗   ██╗██╗   ██╗██╗███████╗██╗ ██████╗ ███╗   ██╗
  ██║██╔══██╗██╔═══██╗████╗  ██║██║   ██║██║██╔════╝██║██╔═══██╗████╗  ██║
  ██║██████╔╝██║   ██║██╔██╗ ██║██║   ██║██║███████╗██║██║   ██║██╔██╗ ██║
  ██║██╔══██╗██║   ██║██║╚██╗██║╚██╗ ██╔╝██║╚════██║██║██║   ██║██║╚██╗██║
  ██║██║  ██║╚██████╔╝██║ ╚████║ ╚████╔╝ ██║███████║██║╚██████╔╝██║ ╚████║
  ╚═╝╚═╝  ╚═╝ ╚═════╝ ╚═╝  ╚═══╝  ╚═══╝  ╚═╝╚══════╝╚═╝ ╚═════╝ ╚═╝  ╚═══╝
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ironvision",
        description="Control your computer with hand gestures through a webcam.",
    )
    parser.add_argument("--camera", type=int, default=cfg.CAMERA_INDEX, help="camera index (default 0)")
    parser.add_argument("--safe", action="store_true", help="visualise only, never control the system")
    parser.add_argument("--width", type=int, default=cfg.PROCESS_WIDTH, help="processing width in pixels")
    parser.add_argument("--fullscreen", action="store_true", help="start full screen")
    parser.add_argument("--no-boot", action="store_true", help="skip the boot animation")
    parser.add_argument("--no-tutorial", action="store_true", help="skip the guided setup")
    parser.add_argument("--doctor", action="store_true", help="check the installation and exit")
    parser.add_argument("--prefetch-model", action="store_true",
                        help="download the hand model and exit (used by the installer)")
    parser.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    return parser.parse_args(argv)


def open_camera(index: int, width: int, height: int):
    """Open the camera with the best backend for this platform.

    ``system.camera_backends`` returns DirectShow on Windows, AVFoundation on
    macOS and V4L2 on Linux. Trying the Windows constant first everywhere (as
    the old code did) made every Linux launch pay for a failed capture open.
    """
    for backend, name in system.camera_backends():
        cap = cv2.VideoCapture(index, backend) if backend is not None else cv2.VideoCapture(index)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            cap.set(cv2.CAP_PROP_FPS, 30)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ok, _ = cap.read()
            if ok:
                print(f"[{__app_name__.lower()}] camera {index} opened with {name}")
                return cap
        cap.release()
    return None


def print_banner(calibrated: bool) -> None:
    print(BANNER)
    print(f"                     {__app_name__.upper()}  {__version__}   //   HAND CONTROL INTERFACE")
    print()
    print("  RIGHT HAND (pointer) ------------------------------------------------")
    print("    one finger        move the pointer")
    print("    thumb+index pinch left click  (hold = drag, twice fast = double click)")
    print("    thumb+middle      right click")
    print("    two fingers       scroll vertically and horizontally")
    print("    four fingers      open the radial control menu")
    print("    fist              lock the pointer")
    print("  LEFT HAND (system) --------------------------------------------------")
    print("    two fingers       screen brightness")
    print("    three fingers     system volume")
    print("    four fingers      screenshot")
    print("    open palm         play / pause media")
    print("    fist              mute")
    print("  KEYS ----------------------------------------------------------------")
    print("    P pause   H hud   K skeleton   C recalibrate   T tutorial")
    print("    F fullscreen   M mute   S screenshot   Q / Esc quit")
    print("  ---------------------------------------------------------------------")
    state = "loaded from a previous run" if calibrated else "not done yet"
    print(f"  calibration: {state}\n")


def apply_menu_action(index: int, keyboard: KeyboardController, media: MediaController,
                      engine: GestureEngine) -> None:
    """Run the action chosen in the radial menu."""
    actions = (
        ("switch window", keyboard.switch_window),
        ("show desktop", keyboard.show_desktop),
        ("task view", keyboard.task_view),
        ("cancel (esc)", keyboard.escape),
        ("confirm (enter)", keyboard.enter),
        ("screenshot", media.screenshot),
        ("zoom in", keyboard.zoom_in),
        ("zoom out", keyboard.zoom_out),
    )
    if 0 <= index < len(actions):
        name, function = actions[index]
        function()
        media.beep(1000, 40)
        engine.log(name)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.doctor:
        from .doctor import run_doctor

        return run_doctor()

    if args.prefetch_model:
        from .tracker import HandDetector

        print(f"[{__app_name__.lower()}] preparing the hand model...")
        detector = HandDetector(max_hands=1, verbose=False)
        detector.close()
        print(f"[{__app_name__.lower()}] model ready")
        return 0

    print_banner(cfg.CALIBRATED)
    shield_c_stderr()
    enable_dpi_awareness()

    cap = open_camera(args.camera, cfg.CAPTURE_WIDTH, cfg.CAPTURE_HEIGHT)
    if cap is None:
        print("\n[!] No camera was found.")
        print("    * Enable it in Settings > Privacy > Camera.")
        print("    * Try --camera 1 or --camera 2 for an external webcam.")
        print("    * Close other apps (Teams, Zoom) that may hold the camera.\n")
        return 1

    width = args.width
    ok, probe = cap.read()
    if not ok:
        print("[!] Could not read a frame from the camera.")
        cap.release()
        return 1
    height = int(probe.shape[0] * (width / probe.shape[1]))
    height -= height % 2

    if args.fullscreen:
        cfg.FULLSCREEN = True
    if args.safe:
        cfg.SAFE_MODE = True

    tracker = HandTracker(
        max_hands=cfg.MAX_HANDS,
        detection_confidence=cfg.DETECT_CONFIDENCE,
        tracking_confidence=cfg.TRACK_CONFIDENCE,
        enhance=cfg.ENHANCE_FRAME,
        flip_fallback=cfg.FLIP_FALLBACK,
        lost_hold=cfg.HAND_LOST_HOLD,
        filter_min_cutoff=cfg.FILTER_MIN_CUTOFF,
        filter_beta=cfg.FILTER_BETA,
        filter_max_speed=cfg.FILTER_MAX_SPEED,
        cpu_threads=cfg.CPU_THREADS,
    )

    mouse = MouseController(enabled=not cfg.SAFE_MODE)
    volume = VolumeController(not cfg.SAFE_MODE, 50)
    brightness = BrightnessController()
    media = MediaController()
    keyboard = KeyboardController()

    profile = system.profile(mouse, volume, brightness, media, keyboard)
    width_line = "-" * 62
    print()
    print("  +" + width_line + "+")
    for line in profile.lines():
        print("  | " + f"{line:<60}" + " |")
    print("  +" + width_line + "+")
    for note in profile.notes:
        print("  * " + note)
    print()

    if not mouse.available and not cfg.SAFE_MODE:
        print("  [!] Pointer control is unavailable on this system;")
        print("      the app will still run and visualise.")
        print()
    elif cfg.SAFE_MODE:
        print("  SAFE MODE: system control is disabled (visualisation only)")
        print()

    status = {cap.name: cap.available for cap in profile.capabilities}
    status.setdefault("volume", volume.available)
    status.setdefault("brightness", brightness.available)

    engine = GestureEngine(cfg, mouse.screen_w, mouse.screen_h)
    hud = HUD(cfg, width, height)

    win = cfg.WINDOW_TITLE
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    if cfg.FULLSCREEN:
        cv2.setWindowProperty(win, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
    else:
        scale = min(1.55, max(1.0, mouse.screen_w / (width * 1.30)))
        cv2.resizeWindow(win, int(width * scale), int(height * scale))

    def read_frame():
        ok, raw = cap.read()
        if not ok or raw is None:
            return None
        if cfg.FLIP_MIRROR:
            raw = cv2.flip(raw, 1)
        return cv2.resize(raw, (width, height), interpolation=cv2.INTER_AREA)

    def key_of(timeout: int = 1) -> str:
        key = cv2.waitKey(timeout) & 0xFF
        return chr(key).lower() if key != 255 else ""

    def window_alive() -> bool:
        """False once the window has been closed with the X button."""
        try:
            return cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) >= 1
        except cv2.error:
            return False

    # =====================================================================
    #  1) Boot animation
    # =====================================================================
    running = True
    if cfg.BOOT_ANIMATION and not args.no_boot:
        lines: list[str] = []
        started = time.perf_counter()
        while True:
            frame = read_frame()
            if frame is None:
                continue
            elapsed = time.perf_counter() - started
            for offset, text in BOOT_STEPS:
                if elapsed >= offset and text not in lines:
                    lines.append(text)
            cv2.imshow(win, hud.render_boot(frame, min(1.0, elapsed / BOOT_DURATION), lines))
            key = key_of()
            if not window_alive() or key == "q":
                running = False
                break
            if key == "t" or elapsed >= BOOT_DURATION:
                break
        hud.reset()

    # =====================================================================
    #  2) Guided setup
    # =====================================================================
    def run_tutorial(start_at_calibration: bool = False) -> bool:
        tutor = Tutorial(cfg)
        if start_at_calibration:
            tutor.jump_to_calibration()
        print(f"[{__app_name__.lower()}] guided setup started")
        while running and not tutor.done:
            frame = read_frame()
            if frame is None:
                continue
            hands = tracker.update(frame)
            info = tutor.update(hands, width, height)
            info["light"] = tracker.light
            info["quality"] = tracker.quality
            info["lost_for"] = tracker.lost_for
            cv2.imshow(win, hud.render_tutorial(frame, info))
            key = key_of()
            if not window_alive() or key == "q":
                return False
            if key in ("n", " "):
                tutor.next_step()
            elif key in ("\r", "\x1b"):
                tutor.skip_all()
        if tutor.calibrated_now:
            print(f"[{__app_name__.lower()}] calibration saved: "
                  f"ROI=({cfg.ROI_LEFT}, {cfg.ROI_RIGHT}, {cfg.ROI_TOP}, {cfg.ROI_BOTTOM})")
        elif tutor.calib_skipped:
            print(f"[{__app_name__.lower()}] calibration was not reliable, keeping the previous settings")
            print("             press C at any time to try again")
        print(f"[{__app_name__.lower()}] control is active")
        hud.reset()
        engine.reset_cursor()
        return True

    if cfg.SHOW_TUTORIAL and not args.no_tutorial and not cfg.SAFE_MODE:
        running = run_tutorial()

    # =====================================================================
    #  3) Main loop
    # =====================================================================
    fps = 0.0
    started = time.perf_counter()
    last = time.perf_counter()
    budget = 1.0 / max(int(cfg.TARGET_FPS), 5)

    try:
        while running:
            frame_start = time.perf_counter()
            frame = read_frame()
            if frame is None:
                time.sleep(0.01)
                continue
            now = time.perf_counter()

            hands = tracker.update(frame)
            state = engine.update(hands, width, height)

            # in a very dark room show the brightened frame so you can see your hand
            display = frame
            if cfg.ENHANCE_FRAME and tracker.light < 0.22 and tracker.display_frame is not None:
                display = tracker.display_frame

            if not cfg.SAFE_MODE and not state.paused:
                if state.menu_action is not None:
                    apply_menu_action(state.menu_action, keyboard, media, engine)
                if state.cursor is not None:
                    mouse.move(state.cursor[0], state.cursor[1])
                if state.click_down:
                    mouse.press()
                    media.beep(1200, 35)
                if state.click_up:
                    mouse.release()
                if state.right_click:
                    mouse.right_click()
                    media.beep(680, 45)
                if state.scroll:
                    mouse.scroll(state.scroll)
                if state.scroll_h:
                    mouse.scroll_h(state.scroll_h)
                if state.volume is not None:
                    volume.set_level(state.volume)
                if state.brightness is not None:
                    brightness.set_level(state.brightness)
                if state.media_toggle:
                    media.play_pause()
                    media.beep(900, 60)
                if state.mute_toggle:
                    volume.toggle_mute()
                    media.beep(520, 60)
                if state.screenshot:
                    media.screenshot()

            delta = max(now - last, 1e-6)
            last = now
            fps = fps * 0.9 + (1.0 / delta) * 0.1 if fps else 1.0 / delta

            if cfg.SHOW_HUD:
                output = hud.render(display, {
                    "fps": fps,
                    "state": state,
                    "events": list(engine.events),
                    "controllers": status,
                    "volume_level": volume.level,
                    "brightness_level": brightness.level,
                    "volume_active": state.volume is not None,
                    "brightness_active": state.brightness is not None,
                    "uptime": now - started,
                    "quality": tracker.quality,
                    "light": tracker.light,
                    "lost_for": tracker.lost_for,
                })
            else:
                output = display
            cv2.imshow(win, output)

            key = key_of()
            if not window_alive():
                running = False
                break
            if not key:
                spent = time.perf_counter() - frame_start
                if spent < budget:
                    time.sleep(budget - spent)
                continue

            if key == "q" or key == "\x1b":
                running = False
            elif key == "p":
                paused = engine.toggle_pause()
                mouse.cleanup()
                engine.log("paused" if paused else "resumed")
            elif key == "h":
                cfg.SHOW_HUD = not cfg.SHOW_HUD
            elif key == "k":
                cfg.SHOW_SKELETON = not cfg.SHOW_SKELETON
            elif key == "m":
                volume.toggle_mute()
                engine.log("mute toggle")
            elif key == "s":
                media.screenshot()
                engine.log("screenshot saved")
            elif key == "c":
                mouse.cleanup()
                if not run_tutorial(start_at_calibration=True):
                    running = False
            elif key == "t":
                mouse.cleanup()
                if not run_tutorial():
                    running = False
            elif key == "f":
                current = cv2.getWindowProperty(win, cv2.WND_PROP_FULLSCREEN)
                target = cv2.WINDOW_NORMAL if current == cv2.WINDOW_FULLSCREEN else cv2.WINDOW_FULLSCREEN
                cv2.setWindowProperty(win, cv2.WND_PROP_FULLSCREEN, target)

            spent = time.perf_counter() - frame_start
            if spent < budget:
                time.sleep(budget - spent)
    except KeyboardInterrupt:
        print(f"\n[{__app_name__.lower()}] interrupted")
    finally:
        mouse.close()
        try:
            brightness.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            tracker.close()
        except Exception:  # noqa: BLE001
            pass
        cap.release()
        cv2.destroyAllWindows()

    print(f"\n[{__app_name__.lower()}] shut down cleanly. Goodbye.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
