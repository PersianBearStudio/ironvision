#!/usr/bin/env python3
"""IronVision installer - one command, all three platforms.

What it does:

1. checks that the Python version is supported (3.10+)
2. creates a private virtual environment in ``.venv``
3. installs every dependency into it
4. pre-downloads the hand-tracking model so the first launch is instant
5. creates a desktop launcher (Start Menu / Desktop on Windows, a ``.desktop``
   entry on Linux, a ``.command`` app on macOS)
6. runs the doctor so you can see that everything is wired up

Usage::

    python install.py                 # full install
    python install.py --no-shortcut   # skip the desktop launcher
    python install.py --no-doctor     # skip the final report
    python install.py --reinstall     # recreate the virtual environment

Afterwards, start the app with ``run.sh`` (Linux/macOS) or ``RUN.bat``
(Windows), or simply ``.venv/bin/python -m ironvision``.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import venv

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV_DIR = os.path.join(ROOT, ".venv")
IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
MIN_PYTHON = (3, 10)


# ---------------------------------------------------------------------------
#  Helpers
# ---------------------------------------------------------------------------
def say(message: str = "") -> None:
    print(f"  {message}")


def step(number: int, total: int, text: str) -> None:
    print(f"\n  [{number}/{total}] {text}")


def venv_python() -> str:
    if IS_WINDOWS:
        return os.path.join(VENV_DIR, "Scripts", "python.exe")
    return os.path.join(VENV_DIR, "bin", "python")


def run(command: list[str], check: bool = True) -> int:
    """Run a command, echoing it so the user can see what is happening."""
    say("$ " + " ".join(command))
    try:
        result = subprocess.run(command, cwd=ROOT)
    except FileNotFoundError as exc:
        print(f"\n  [!] Could not run {command[0]}: {exc}")
        return 127
    if check and result.returncode != 0:
        print(f"\n  [!] Command failed with exit code {result.returncode}")
    return result.returncode


def check_python() -> bool:
    if sys.version_info[:2] < MIN_PYTHON:
        print(
            f"\n  [!] Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required, "
            f"but this is {sys.version.split()[0]}.\n"
            "      Download a current Python from https://www.python.org/downloads/ "
            "and run this installer again.\n"
        )
        return False
    say(f"python {sys.version.split()[0]} ({8 * 8 if sys.maxsize > 2**32 else 32}-bit) - OK")
    return True


def ensure_executable(path: str) -> None:
    """Make sure a launcher keeps its executable bit.

    Git stores the bit, but archives, Windows checkouts and some download
    tools drop it; without this ``./run.sh`` fails with "Permission denied".
    """
    if IS_WINDOWS:
        return
    try:
        os.chmod(path, os.stat(path).st_mode | 0o111)
    except OSError:
        pass


def create_venv(reinstall: bool = False) -> bool:
    if reinstall and os.path.isdir(VENV_DIR):
        say("removing the previous environment...")
        shutil.rmtree(VENV_DIR, ignore_errors=True)

    if os.path.exists(venv_python()):
        say("virtual environment already present")
        return True

    say(f"creating {VENV_DIR}")
    try:
        venv.EnvBuilder(with_pip=True, clear=False, upgrade_deps=False).create(VENV_DIR)
    except Exception as exc:  # noqa: BLE001
        print(
            f"\n  [!] Could not create the virtual environment: {exc}\n"
            "      On Debian/Ubuntu install the 'python3-venv' package first:\n"
            "        sudo apt install python3-venv\n"
        )
        return False
    return os.path.exists(venv_python())


def install_dependencies() -> bool:
    python = venv_python()
    requirements = os.path.join(ROOT, "requirements.txt")
    run([python, "-m", "pip", "install", "--quiet", "--upgrade", "pip"], check=False)
    code = run([python, "-m", "pip", "install", "--quiet", "-r", requirements])
    if code != 0:
        print(
            "\n  [!] Dependency installation failed.\n"
            "      Check your internet connection and try again.\n"
        )
        return False
    return True


def prefetch_model() -> bool:
    say("downloading the hand-tracking model (about 7 MB, one time)")
    code = run([venv_python(), "-m", "ironvision", "--prefetch-model"])
    if code != 0:
        print(
            "\n  [!] The model could not be downloaded.\n"
            "      The app will retry on first launch when you have a connection.\n"
        )
        return False
    return True


# ---------------------------------------------------------------------------
#  Desktop launchers
# ---------------------------------------------------------------------------
def create_launcher() -> str | None:
    """Create a desktop entry and return a human description, or None."""
    if IS_WINDOWS:
        return _launcher_windows()
    if IS_MACOS:
        return _launcher_macos()
    if IS_LINUX:
        return _launcher_linux()
    return None


def _launcher_windows() -> str | None:
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.isdir(desktop):
        return None
    target = os.path.join(ROOT, "RUN.bat")
    link = os.path.join(desktop, "IronVision.lnk")
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f'$s = $ws.CreateShortcut("{link}"); '
        f'$s.TargetPath = "{target}"; '
        f'$s.WorkingDirectory = "{ROOT}"; '
        '$s.Description = "Control your computer with hand gestures"; '
        "$s.Save()"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=30,
        )
    except Exception:  # noqa: BLE001
        return None
    return link if os.path.exists(link) else None


def _install_icon() -> str | None:
    """Copy the icon into the freedesktop icon theme; return its name."""
    source = os.path.join(ROOT, "docs", "images", "icon.png")
    if not os.path.exists(source):
        return None
    target_dir = os.path.join(
        os.path.expanduser("~"), ".local", "share", "icons", "hicolor", "256x256", "apps"
    )
    try:
        os.makedirs(target_dir, exist_ok=True)
        shutil.copyfile(source, os.path.join(target_dir, "ironvision.png"))
    except OSError:
        return None
    return "ironvision"


def _launcher_linux() -> str | None:
    apps = os.path.join(os.path.expanduser("~"), ".local", "share", "applications")
    try:
        os.makedirs(apps, exist_ok=True)
    except OSError:
        return None
    path = os.path.join(apps, "ironvision.desktop")
    runner = os.path.join(ROOT, "run.sh")
    # A themed icon name is picked up by the desktop; an absolute path is the
    # fallback when the icon theme directory could not be written.
    icon = _install_icon() or os.path.join(ROOT, "docs", "images", "icon.png")
    ensure_executable(runner)
    # Exec and Path are quoted because a checkout can live under a directory
    # whose name contains spaces (e.g. "~/My Projects/ironvision").
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Version=1.0\n"
            "Name=IronVision\n"
            "GenericName=Gesture Control\n"
            "Comment=Control your computer with hand gestures\n"
            f'Exec="{runner}"\n'
            f'Path="{ROOT}"\n'
            f"Icon={icon}\n"
            "Terminal=true\n"
            "StartupNotify=false\n"
            "Categories=Utility;Accessibility;\n"
            "Keywords=gesture;hand;webcam;mouse;accessibility;\n"
        )
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    return path


def _launcher_macos() -> str | None:
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.isdir(desktop):
        return None
    path = os.path.join(desktop, "IronVision.command")
    runner = os.path.join(ROOT, "run.sh")
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/bash\n")
            handle.write(f'cd "{ROOT}"\n')
            handle.write(f'"{runner}"\n')
        os.chmod(path, 0o755)
    except OSError:
        return None
    return path


# ---------------------------------------------------------------------------
#  Entry point
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install IronVision and its dependencies.")
    parser.add_argument("--no-shortcut", action="store_true", help="skip the desktop launcher")
    parser.add_argument("--no-doctor", action="store_true", help="skip the final check")
    parser.add_argument("--reinstall", action="store_true", help="recreate the virtual environment")
    args = parser.parse_args(argv)

    print()
    print("  ============================================================")
    print("     I R O N V I S I O N   -   installer")
    print("  ============================================================")

    total = 4
    step(1, total, "Checking Python")
    if not check_python():
        return 1

    step(2, total, "Preparing the virtual environment")
    if not create_venv(args.reinstall):
        return 1

    # Keep the launchers runnable even if the checkout lost the executable bit.
    for launcher in ("run.sh", "install.py"):
        ensure_executable(os.path.join(ROOT, launcher))

    step(3, total, "Installing dependencies")
    if not install_dependencies():
        return 1

    step(4, total, "Preparing the model")
    model_ready = prefetch_model()

    shortcut = None
    if not args.no_shortcut:
        say("creating a desktop launcher")
        shortcut = create_launcher()

    print("\n  ------------------------------------------------------------")
    if shortcut:
        say(f"launcher created: {shortcut}")
    if not model_ready:
        say("note: the model will download on first launch instead")
    say("")
    say("Start IronVision with:")
    if IS_WINDOWS:
        say("    RUN.bat")
        say(f'    or: "{venv_python()}" -m ironvision')
    else:
        say("    ./run.sh")
        say(f"    or: {venv_python()} -m ironvision")
    print("  ------------------------------------------------------------")

    if IS_LINUX:
        say("Linux extras (optional, each unlocks one feature):")
        say("    sudo apt install xdotool wtype ydotool playerctl brightnessctl \\")
        say("                     pulseaudio-utils grim        # Debian / Ubuntu")
        say("    sudo dnf install xdotool wtype ydotool playerctl brightnessctl grim")
        say("    sudo pacman -S xdotool wtype ydotool playerctl brightnessctl libpulse grim")
        say("    Wayland pointer control needs:  systemctl --user enable --now ydotoold")

    if not args.no_doctor:
        print("\n  Running the installation doctor...")
        run([venv_python(), "-m", "ironvision", "--doctor"], check=False)

    print("  Installation complete. Enjoy.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
