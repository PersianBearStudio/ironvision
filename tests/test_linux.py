"""Tests for the Linux-specific control paths.

These exercise the pure helpers and the command construction, so they run on
every platform in CI without needing X11, Wayland, ydotool or a sound server.
"""

import collections
import os
import threading
import unittest
from unittest import mock

from ironvision import actions, system


class TestScreenGeometry(unittest.TestCase):
    def test_xrandr_current_mode_is_preferred(self):
        sample = (
            "Screen 0: minimum 320 x 200, current 1920 x 1080, maximum 8192 x 8192\n"
            "eDP-1 connected primary 1920x1080+0+0 (normal left inverted right) 344mm x 193mm\n"
            "   1920x1080     60.00*+\n"
            "   1280x720      59.94\n"
            "HDMI-1 disconnected (normal left inverted right)\n"
        )
        self.assertEqual(actions._parse_xrandr_size(sample), (1920, 1080))

    def test_xrandr_without_current_geometry_falls_back(self):
        sample = "eDP-1 connected 2560x1440 (normal left inverted)\n"
        self.assertEqual(actions._parse_xrandr_size(sample), (2560, 1440))

    def test_xrandr_without_connected_outputs(self):
        self.assertIsNone(actions._parse_xrandr_size("HDMI-1 disconnected\n"))


class TestLinuxSession(unittest.TestCase):
    def test_declared_session_wins(self):
        if not actions.IS_LINUX:
            self.skipTest("Linux only")
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=False):
            self.assertEqual(actions.linux_session(), "wayland")

    def test_wayland_display_env_is_detected(self):
        if not actions.IS_LINUX:
            self.skipTest("Linux only")
        env = {k: v for k, v in os.environ.items() if k not in ("XDG_SESSION_TYPE",)}
        env["WAYLAND_DISPLAY"] = "wayland-0"
        env.pop("DISPLAY", None)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(actions.linux_session(), "wayland")

    def test_x11_display_env_is_detected(self):
        if not actions.IS_LINUX:
            self.skipTest("Linux only")
        env = {k: v for k, v in os.environ.items() if k not in ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY")}
        env["DISPLAY"] = ":0"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(actions.linux_session(), "x11")


class TestCameraBackends(unittest.TestCase):
    def test_default_is_always_the_last_chance(self):
        backends = system.camera_backends()
        self.assertTrue(backends)
        self.assertEqual(backends[-1], (None, "default"))


class TestAudioParsing(unittest.TestCase):
    def test_pactl_mute(self):
        self.assertTrue(actions._parse_pactl_mute("Mute: yes\n"))
        self.assertFalse(actions._parse_pactl_mute("Mute: no\n"))

    def test_wpctl_mute(self):
        self.assertTrue(actions._parse_wpctl_muted("Volume: 0.42 [MUTED]\n"))
        self.assertFalse(actions._parse_wpctl_muted("Volume: 0.42\n"))

    def test_amixer_percent(self):
        sample = "Front Left: Playback 48 [75%] [-10.00dB] [on]\n"
        self.assertEqual(actions._parse_amixer_percent(sample), 75.0)

    def test_amixer_percent_missing(self):
        self.assertIsNone(actions._parse_amixer_percent("no levels here"))


class TestKeyboardShortcuts(unittest.TestCase):
    def setUp(self):
        self.controller = object.__new__(actions.KeyboardController)
        self.controller.available = True

    def test_every_x11_action_has_a_wayland_equivalent(self):
        self.assertEqual(
            set(actions.KeyboardController._XDOTOOL_SHORTCUTS),
            set(actions.KeyboardController._WTYPE_SHORTCUTS),
        )

    def test_wtype_combos_press_then_release_the_modifier(self):
        self.controller.backend = "wtype"
        with mock.patch.object(actions._Cmd, "run", return_value=(0, "")) as run:
            self.controller._linux_action("switch_window")
        self.assertEqual(
            run.call_args.args[0],
            ["wtype", "-M", "alt", "-P", "Tab", "-p", "Tab", "-m", "alt"],
        )

    def test_wtype_show_desktop_uses_logo_not_super(self):
        self.controller.backend = "wtype"
        with mock.patch.object(actions._Cmd, "run", return_value=(0, "")) as run:
            self.controller._linux_action("show_desktop")
        args = run.call_args.args[0]
        self.assertEqual(args[:3], ["wtype", "-M", "logo"])

    def test_xdotool_uses_a_single_combo_string(self):
        self.controller.backend = "xdotool"
        with mock.patch.object(actions._Cmd, "run", return_value=(0, "")) as run:
            self.controller._linux_action("zoom_in")
        self.assertEqual(run.call_args.args[0], ["xdotool", "key", "ctrl+plus"])

    def test_unknown_action_is_a_no_op(self):
        self.controller.backend = "wtype"
        with mock.patch.object(actions._Cmd, "run") as run:
            self.controller._linux_action("does-not-exist")
        run.assert_not_called()


class TestScreenshotSelection(unittest.TestCase):
    def setUp(self):
        if not actions.IS_LINUX:
            self.skipTest("Linux only")

    def test_wayland_prefers_grim(self):
        with mock.patch.object(actions._Cmd, "which", return_value="/usr/bin/tool"), \
                mock.patch.object(actions, "linux_session", return_value="wayland"):
            order = actions.MediaController._screenshot_order()
        self.assertEqual(order[0], "grim")

    def test_x11_prefers_the_classic_tools_and_grim_last(self):
        with mock.patch.object(actions._Cmd, "which", return_value="/usr/bin/tool"), \
                mock.patch.object(actions, "linux_session", return_value="x11"):
            order = actions.MediaController._screenshot_order()
        self.assertEqual(order[0], "gnome-screenshot")
        self.assertEqual(order[-1], "grim")

    def test_only_installed_tools_are_listed(self):
        def which(tool):
            return "/usr/bin/" + tool if tool == "grim" else None

        with mock.patch.object(actions._Cmd, "which", side_effect=which), \
                mock.patch.object(actions, "linux_session", return_value="x11"):
            self.assertEqual(actions.MediaController._screenshot_order(), ["grim"])

    def test_screenshot_falls_back_to_the_next_tool(self):
        controller = object.__new__(actions.MediaController)
        controller._screenshot_tool = "grim"
        controller._screenshot_tools = ["grim", "scrot"]
        calls = []

        def fake_run(args, timeout=3.0):
            calls.append(args[0])
            return (1, "unsupported compositor") if args[0] == "grim" else (0, "")

        with mock.patch.object(actions, "linux_pictures_dir", return_value="/tmp"), \
                mock.patch.object(actions._Cmd, "run", side_effect=fake_run):
            controller.screenshot()
        self.assertEqual(calls, ["grim", "scrot"])


class TestYdotoolCoalescing(unittest.TestCase):
    def test_moves_are_coalesced_but_clicks_are_kept(self):
        worker = object.__new__(actions._YdotoolWorker)
        worker._items = collections.deque()
        worker._cond = threading.Condition()
        worker._closed = False

        worker.move(10, 20)
        worker.move(30, 40)
        worker.command("click", actions._YDOTOOL_RIGHT_CLICK)
        worker.move(50, 60)

        self.assertEqual(
            list(worker._items),
            [
                ("move", (30, 40)),
                ("cmd", ("click", actions._YDOTOOL_RIGHT_CLICK)),
                ("move", (50, 60)),
            ],
        )


if __name__ == "__main__":
    unittest.main()
