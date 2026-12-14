"""Locations where IronVision stores user data.

Nothing is ever written next to the source code, which keeps the repository
clean and lets the app work even from a read-only checkout.

Defaults to ``~/.ironvision`` and can be redirected with the
``IRONVISION_HOME`` environment variable.
"""

from __future__ import annotations

import os

APP_DIR_NAME = ".ironvision"
ENV_HOME = "IRONVISION_HOME"


def app_dir() -> str:
    """Return (and create) the per-user data directory."""
    base = os.environ.get(ENV_HOME)
    if not base:
        base = os.path.join(os.path.expanduser("~"), APP_DIR_NAME)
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
