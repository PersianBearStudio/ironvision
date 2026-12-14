"""Tests for platform detection and capability reporting."""

import unittest

from ironvision import system


class _FakeController:
    def __init__(self, available=True, backend="fake", source=None):
        self.available = available
        self.backend = backend
        if source is not None:
            self.source = source


class TestPlatformDetection(unittest.TestCase):
    def test_key_is_known(self):
        self.assertIn(system.platform_key(), ("windows", "macos", "linux", "other"))

    def test_label_is_readable(self):
        label = system.platform_label()
        self.assertIsInstance(label, str)
        self.assertGreater(len(label), 2)

    def test_session_type(self):
        self.assertIn(system.session_type(), ("win32", "quartz", "x11", "wayland", ""))

    def test_chip_matches_key(self):
        expected = {"windows": "WIN", "macos": "MAC", "linux": "LINUX"}.get(system.platform_key(), "SYS")
        self.assertEqual(system.platform_chip(), expected)

    def test_exactly_one_platform_flag(self):
        flags = [system.IS_WINDOWS, system.IS_MACOS, system.IS_LINUX]
        self.assertEqual(sum(1 for f in flags if f), 1)


class TestProfile(unittest.TestCase):
    def test_profile_without_controllers(self):
        profile = system.profile()
        self.assertIsInstance(profile.lines(), list)
        self.assertEqual(profile.capabilities, [])

    def test_profile_reads_controllers(self):
        mouse = _FakeController(True, "pyautogui")
        volume = _FakeController(True, source="pycaw")
        brightness = _FakeController(False, "none")
        media = _FakeController(True, "keys")
        media._screenshot_tool = "winkey"
        keyboard = _FakeController(True, "keybd_event")

        profile = system.profile(mouse, volume, brightness, media, keyboard)
        names = {c.name: c for c in profile.capabilities}
        self.assertTrue(names["pointer"].available)
        self.assertEqual(names["volume"].backend, "pycaw")
        self.assertFalse(names["display"].available)
        self.assertTrue(names["capture"].available)
        self.assertIn("display", profile.missing)
        self.assertIn("pointer", profile.capable)

    def test_lines_contain_platform_and_capabilities(self):
        profile = system.profile(_FakeController(True, "pyautogui"))
        text = "\n".join(profile.lines())
        self.assertIn("PLATFORM", text)
        self.assertIn("pointer", text)
        self.assertIn("ON", text)

    def test_notes_explain_missing_features(self):
        profile = system.profile(_FakeController(False, "none"))
        self.assertIsInstance(profile.notes, list)


if __name__ == "__main__":
    unittest.main()
