"""Small console helpers.

Keeps the terminal readable: enables UTF-8 output on Windows, silences the
noisy C++ logging that MediaPipe prints, and lets the app mute raw file
descriptor output for the few milliseconds where it creates the model.
"""

from __future__ import annotations

import contextlib
import os
import sys


def enable_utf8() -> None:
    """Allow non-ASCII output on the Windows console."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass


def quiet_logs() -> None:
    """Reduce verbose logging from the bundled C++ libraries.

    Must run before MediaPipe is imported to take effect.
    """
    os.environ.setdefault("GLOG_minloglevel", "3")
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
    os.environ.setdefault("ABSL_MIN_LOG_LEVEL", "3")


def shield_c_stderr() -> None:
    """Permanently silence native-library logging while keeping Python errors.

    A private duplicate of stderr is handed to Python and file descriptor 2 is
    redirected to the null device. Python tracebacks still reach the console,
    but MediaPipe's INFO chatter (which ignores the environment variables) does
    not.
    """
    try:
        sys.stderr.flush()
        private = os.dup(2)
        sys.stderr = os.fdopen(private, "w", encoding="utf-8", errors="replace")
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 2)
        os.close(devnull)
    except Exception:  # noqa: BLE001
        pass


@contextlib.contextmanager
def muted_output():
    """Temporarily mute both stdout and stderr at the file-descriptor level."""
    saved = []
    try:
        for fd in (1, 2):
            with contextlib.suppress(Exception):
                sys.stdout.flush()
                sys.stderr.flush()
            with contextlib.suppress(Exception):
                saved.append((fd, os.dup(fd)))
                devnull = os.open(os.devnull, os.O_WRONLY)
                os.dup2(devnull, fd)
                os.close(devnull)
        yield
    finally:
        for fd, original in saved:
            with contextlib.suppress(Exception):
                os.dup2(original, fd)
                os.close(original)
