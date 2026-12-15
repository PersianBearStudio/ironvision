"""IronVision — control your computer with hand gestures through a webcam.

IronVision watches your hands through an ordinary webcam, tracks 21 landmarks
per hand in real time and turns gestures into real system actions: pointer
movement, clicks, dragging, scrolling, volume, screen brightness, media keys,
window management, zoom and screenshots — all wrapped in a holographic
heads-up display.

The package is intentionally dependency-light and runs fully offline after the
one-time MediaPipe model download.
"""

__version__ = "2.3.0"
__app_name__ = "IronVision"
__license__ = "MIT"
__url__ = "https://github.com/PersianBearStudio/ironvision"

__all__ = ["__version__", "__app_name__", "__license__", "__url__"]
