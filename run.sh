#!/usr/bin/env bash
# IronVision launcher and installer for Linux and macOS.
#
#   ./run.sh                 start IronVision (installs on first run)
#   ./run.sh --doctor        check the installation
#   ./run.sh --safe          visualise only, never control the system
#
# If the executable bit was lost (some archive tools drop it):
#   bash run.sh
set -uo pipefail

# Resolve the repository even when the script is reached through a symlink.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" >/dev/null 2>&1 && pwd)"
cd "$SCRIPT_DIR" || exit 1

say() { printf '%s\n' "$*"; }

PYTHON_BIN=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        PYTHON_BIN="$candidate"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    say "[!] Python 3 was not found on PATH."
    say "    Debian/Ubuntu: sudo apt install python3 python3-venv"
    say "    Fedora:        sudo dnf install python3"
    say "    Arch:          sudo pacman -S python"
    exit 1
fi

# Linux: check the interpreter version up front so the installer does not run
# for a minute only to reject it.
if [ "$(uname -s)" = "Linux" ]; then
    if ! "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
        say "[!] Python 3.10 or newer is required. Found: $("$PYTHON_BIN" -V 2>&1)"
        exit 1
    fi
fi

if [ ! -x ".venv/bin/python" ]; then
    say ""
    say "  IronVision is not installed yet. Starting the installer..."
    say ""
    "$PYTHON_BIN" install.py || exit 1
    say ""
elif ! ".venv/bin/python" -c 'import sys' >/dev/null 2>&1; then
    say "[!] The existing virtual environment is broken."
    say "    Rebuild it with:  $PYTHON_BIN install.py --reinstall"
    exit 1
fi

# Linux display/session sanity check: the app needs a graphical session, and a
# Wayland session needs extra helpers for synthetic input.
if [ "$(uname -s)" = "Linux" ]; then
    if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${XDG_SESSION_TYPE:-}" ]; then
        say "[!] No graphical session detected (DISPLAY and WAYLAND_DISPLAY are empty)."
        say "    Run IronVision from a desktop terminal, not a plain SSH shell."
    fi
    if [ "${XDG_SESSION_TYPE:-}" = "wayland" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
        if ! command -v ydotoold >/dev/null 2>&1; then
            say "[i] Wayland session: install 'ydotool' and start 'ydotoold'"
            say "    for pointer control (systemctl --user enable --now ydotoold)."
        fi
    fi
fi

exec ".venv/bin/python" -m ironvision "$@"