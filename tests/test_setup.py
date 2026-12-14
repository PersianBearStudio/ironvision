"""Tests for the guided setup and the calibration maths."""

import os
import time
import unittest

import numpy as np

from ironvision import config, paths, poses
from ironvision.gestures import HandState
from ironvision.tracker import Hand
from ironvision.tutorial import CALIB_TARGETS, Tutorial

WIDTH, HEIGHT = 900, 506


def hand_from(pose_name: str, label: str = "Right", left: bool = False) -> Hand:
    points = poses.get(pose_name, left=left)
    return Hand(label, 1.0, [(x, y, 0.0) for x, y in points])


class TutorialTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = (config.TUTORIAL_HOLD, config.CALIBRATE_SECONDS, config.ROI_LEFT,
                       config.ROI_RIGHT, config.ROI_TOP, config.ROI_BOTTOM)
        config.TUTORIAL_HOLD = 0.05
        config.CALIBRATE_SECONDS = 1.0
        self._remove_calibration()

    def tearDown(self):
        (config.TUTORIAL_HOLD, config.CALIBRATE_SECONDS, config.ROI_LEFT,
         config.ROI_RIGHT, config.ROI_TOP, config.ROI_BOTTOM) = self._saved
        self._remove_calibration()

    @staticmethod
    def _remove_calibration():
        try:
            os.remove(paths.calibration_file())
        except OSError:
            pass


class TestSteps(TutorialTestCase):
    def test_holding_a_pose_advances(self):
        tutor = Tutorial(config)
        self.assertEqual(tutor.index, 0)
        deadline = time.time() + 5
        while time.time() < deadline and tutor.index < 1:
            tutor.update([hand_from("OPEN")], WIDTH, HEIGHT)
            time.sleep(0.01)
        self.assertGreaterEqual(tutor.index, 1)
        self.assertEqual(tutor.step.kind, "calibrate")

    def test_a_wrong_pose_does_not_advance(self):
        tutor = Tutorial(config)
        for _ in range(40):
            tutor.update([hand_from("FIST")], WIDTH, HEIGHT)
        self.assertEqual(tutor.index, 0)

    def test_left_hand_steps_accept_the_left_hand(self):
        tutor = Tutorial(config)
        tutor.index = 6                       # display step
        state = HandState(hand_from("PEACE", label="Left", left=True), WIDTH, HEIGHT)
        self.assertTrue(tutor._check("two", state))
        for _ in range(30):
            tutor.update([hand_from("PEACE", label="Left", left=True)], WIDTH, HEIGHT)
            time.sleep(0.005)
            if tutor.index > 6:
                break
        self.assertGreater(tutor.index, 6)

    def test_jump_to_calibration(self):
        tutor = Tutorial(config)
        tutor.jump_to_calibration()
        self.assertEqual(tutor.step.kind, "calibrate")


class TestCalibration(TutorialTestCase):
    def test_calibration_completes_and_saves(self):
        tutor = Tutorial(config)
        tutor.jump_to_calibration()
        deadline = time.time() + 6
        while time.time() < deadline:
            target = CALIB_TARGETS[min(tutor.target_index, len(CALIB_TARGETS) - 1)]
            hand = hand_from("POINT")
            hand.landmarks[8] = (target[0], target[1], 0.0)
            info = tutor.update([hand], WIDTH, HEIGHT)
            if info.get("calib") and info["calib"].get("finished"):
                break
            if tutor.step.kind != "calibrate":
                break
            time.sleep(0.01)
        self.assertTrue(tutor.calibrated_now)
        self.assertTrue(os.path.exists(paths.calibration_file()))
        self.assertLess(config.ROI_LEFT, config.ROI_RIGHT)
        self.assertLess(config.ROI_TOP, config.ROI_BOTTOM)
        self.assertLess(config.ROI_LEFT, 0.5)
        self.assertGreater(config.ROI_RIGHT, 0.5)

    def test_unreliable_run_is_rejected(self):
        """Never save a box measured from a hand that was not following marks."""
        tutor = Tutorial(config)
        tutor.jump_to_calibration()
        for _ in range(5):
            tutor.update([], WIDTH, HEIGHT)
        tutor.calib_start = time.perf_counter() - 999          # force the time limit
        tutor.update([], WIDTH, HEIGHT)
        self.assertFalse(tutor.calibrated_now)
        self.assertTrue(tutor.calib_skipped)
        self.assertFalse(os.path.exists(paths.calibration_file()))

    def test_ensure_span_grows_tiny_ranges(self):
        from ironvision.tutorial import _ensure_span

        low, high = _ensure_span(0.49, 0.51, 0.30, 0.02, 0.98)
        self.assertAlmostEqual(high - low, 0.30, places=5)
        low, high = _ensure_span(0.95, 0.99, 0.30, 0.02, 0.98)
        self.assertGreaterEqual(low, 0.02)
        self.assertLessEqual(high, 0.98)


class TestPoseTemplates(unittest.TestCase):
    def test_every_step_has_a_known_pose(self):
        for step in Tutorial(config).steps:
            self.assertIn(step.pose, poses.POSES, f"{step.title} references an unknown pose")

    def test_pose_points_are_normalised(self):
        for name, points in poses.POSES.items():
            self.assertEqual(len(points), 21, name)
            arr = np.array(points, dtype=np.float32)
            self.assertTrue(((arr >= 0.0) & (arr <= 1.0)).all(), name)

    def test_mirror_is_symmetric(self):
        original = poses.get("PEACE")
        mirrored = poses.get("PEACE", left=True)
        for (x0, y0), (x1, y1) in zip(original, mirrored, strict=False):
            self.assertAlmostEqual(x0, 1.0 - x1, places=6)
            self.assertAlmostEqual(y0, y1, places=6)


if __name__ == "__main__":
    unittest.main()
