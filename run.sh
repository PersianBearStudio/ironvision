#!/usr/bin/env bash
# IronVision launcher for Linux and macOS.
#
# Hand tracking works anywhere, but the system-control layer (volume,
# brightness, media keys, window shortcuts) is Windows-only. On other systems
# the app still runs and shows the full interface; use --safe for a pure demo.
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    echo "[1/3] Creating a virtual environment..."
    python3 -m venv .venv
    echo "[2/3] Installing dependencies (first run only)..."
    .venv/bin/python -m pip install --quiet --upgrade pip
    .venv/bin/python -m pip install --quiet -r requirements.txt
    echo "[3/3] Setup complete."
    echo
fi

echo "Starting... raise your hand in front of the camera. Press Q to quit."
echo
exec .venv/bin/python -m ironvision "$@"
