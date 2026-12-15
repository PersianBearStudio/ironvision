"""Locations where IronVision stores user data.

Nothing is ever written next to the source code, which keeps the repository
clean and lets the app work even from a read-only checkout.

On Linux the freedesktop base-directory spec is honoured: data goes to
``$XDG_DATA_HOME/ironvision`` (``~/.local/share/ironvision`` by default). The
historical ``~/.ironvision`` directory is still used when it already exists so
an upgrade never loses the model or the calibration. Any location can be
overridden with the ``IRONVISION_HOME`` environment variable.
"""

from __future__ import annotations

import os
import sys

APP_DIR_NAME = ".ironvision"
APP_NAME = "ironvision"
ENV_HOME = "IRONVISION_HOME"


def _default_app_dir() -> str:
    """Pick the data directory, preferring an existing legacy one."""
    home = os.path.expanduser("~")
    legacy = os.path.join(home, APP_DIR_NAME)
    if os.path.isdir(legacy):
        return legacy
    if sys.platform.startswith("linux"):
        data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
        return os.path.join(data, APP_NAME)
    return legacy


def app_dir() -> str:
    """Return (and create) the per-user data directory."""
    base = os.environ.get(ENV_HOME) or _default_app_dir()
    os.makedirs(base, exist_ok=True)
    return base


def calibration_file() -> str:
    """Path of the saved tracking-region calibration."""
    return os.path.join(app_dir(), "calibration.json")


def models_dir() -> str:
    """Directory holding the downloaded MediaPipe model."""
    path = os.path.join(app_dir(), "models")
    os.makedirs(path, exist_ok=True)
    return path


def model_file(name: str) -> str:
    """Full path of a model asset inside :func:`models_dir`."""
    return os.path.join(models_dir(), name)
