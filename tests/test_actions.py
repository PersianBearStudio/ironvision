"""Tests for the cross-platform control layer.

Only the parts that can be exercised without the real OS tools are covered:
command-output parsing, graceful degradation and the public API shape.
"""

import unittest

from ironvision import actions
from ironvision.actions import (
    BrightnessController,
    KeyboardController,
    MediaController,
    MouseController,
    VolumeController,
    _parse_pactl_percent,
    _parse_wpctl_volume,
    platform_name,
)


class TestParsing(unittest.TestCase):
    def test_pactl_volume(self):
        sample = "Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: 26214 /  40% / -23.88 dB"
        self.assertAlmostEqual(_parse_pactl_percent(sample), 40.0)

    def test_pactl_malformed(self):
        self.assertIsNone(_parse_pactl_percent("no percentages here"))

    def test_wpctl_volume(self):
        self.assertAlmostEqual(_parse_wpctl_volume("Volume: 0.42"), 42.0)

    def test_wpctl_malformed_falls_back(self):
        self.assertEqual(_parse_wpctl_volume("Volume: n/a"), 50.0)


class TestGracefulDegradation(unittest.TestCase):
    def test_platform_name_is_a_string(self):
        self.assertIsInstance(platform_name(), str)
        self.assertTrue(platform_name())

    def test_volume_controller_constructs(self):
        controller = VolumeController(calibrate=False)
        self.assertIsInstance(controller.level, float)
        self.assertGreaterEqual(controller.level, 0.0)
        self.assertLessEqual(controller.level, 100.0)
        self.assertIsInstance(controller.available, bool)
        self.assertIsInstance(controller.source, str)

    def test_volume_set_level_never_raises(self):
        controller = VolumeController(calibrate=False)
        controller.set_level(-50)
        controller.set_level(500)
        controller.toggle_mute()
        controller.toggle_mute()

    def test_brightness_controller_constructs(self):
        controller = BrightnessController()
        controller.set_level(70)
        controller.set_level(9999)
        controller.close()

    def test_media_controller_constructs(self):
        controller = MediaController()
        self.assertIsInstance(controller.available, bool)

    def test_keyboard_controller_constructs(self):
        controller = KeyboardController()
        self.assertIsInstance(controller.available, bool)
        # Every shortcut must be safe to call even when unsupported.
        for method in ("switch_window", "show_desktop", "task_view", "escape",
                       "enter", "zoom_in", "zoom_out", "lock_workstation"):
            getattr(controller, method)()

    def test_mouse_controller_disabled(self):
        controller = MouseController(enabled=False)
        self.assertFalse(controller.available)
        controller.move(10, 10)
        controller.press()
        controller.release()
        controller.scroll(3)
        controller.cleanup()

    def test_constants_exist(self):
        self.assertEqual(actions.VK_VOLUME_UP, 0xAF)
        self.assertTrue(actions.IS_WINDOWS or actions.IS_MACOS or actions.IS_LINUX)


if __name__ == "__main__":
    unittest.main()
