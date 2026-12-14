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

cd "$(dirname "$0")"

PYTHON_BIN=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        PYTHON_BIN="$candidate"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "[!] Python 3 was not found on PATH."
    echo "    Install Python 3.10+ first:  https://www.python.org/downloads/"
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo
    echo "  IronVision is not installed yet. Starting the installer..."
    echo
    "$PYTHON_BIN" install.py || exit 1
    echo
fi

exec ".venv/bin/python" -m ironvision "$@"