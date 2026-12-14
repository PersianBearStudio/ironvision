"""Tests for gesture recognition: poses, hysteresis, stability and safety."""

import math
import unittest

import numpy as np

from ironvision import config, poses
from ironvision.gestures import GestureEngine, HandState
from ironvision.tracker import Hand

WIDTH, HEIGHT = 900, 506


def hand_from(pose_name: str, label: str = "Right", left: bool = False) -> Hand:
    points = poses.get(pose_name, left=left)
    return Hand(label, 1.0, [(x, y, 0.0) for x, y in points])


class TestFingerPatterns(unittest.TestCase):
    """Every tutorial diagram must produce the pattern it advertises."""

    EXPECTED = {
        "OPEN": "11111",
        "POINT": "01000",
        "PEACE": "01100",
        "THREE": "01110",
        "FOUR": "01111",
        "FIST": "00000",
    }

    def test_patterns(self):
        for name, expected in self.EXPECTED.items():
            state = HandState(hand_from(name), WIDTH, HEIGHT)
            self.assertEqual(state.pattern(), expected, f"{name} pattern")

    def test_pinch_pose_is_a_pinch(self):
        state = HandState(hand_from("PINCH"), WIDTH, HEIGHT)
        self.assertLess(state.pinch_index, config.PINCH_INDEX_THRESHOLD)
        self.assertLessEqual(state.thumb_dists[0], state.thumb_dists[1])

    def test_hysteresis_keeps_a_marginal_finger_open(self):
        first = HandState(hand_from("OPEN"), WIDTH, HEIGHT)
        # Nudge the index ratio just under the engage threshold but above the
        # release threshold: with hysteresis it must stay open.
        raw = hand_from("OPEN")
        raw.landmarks[8, 1] = raw.landmarks[6, 1] - 0.02
        second = HandState(raw, WIDTH, HEIGHT, prev=first)
        self.assertTrue(second.fingers[1])


class TestModeStability(unittest.TestCase):
    def setUp(self):
        self.engine = GestureEngine(config, 1920, 1080)

    def test_single_frame_flicker_does_not_start_scrolling(self):
        modes = []
        for i in range(40):
            hands = [hand_from("PEACE" if i % 2 == 0 else "POINT")]
            modes.append(self.engine.update(hands, WIDTH, HEIGHT).mode)
        self.assertNotIn("SCROLL", modes)

    def test_a_held_peace_pose_does_start_scrolling(self):
        state = None
        for _ in range(12):
            state = self.engine.update([hand_from("PEACE")], WIDTH, HEIGHT)
        self.assertEqual(state.mode, "SCROLL")

    def test_pointer_survives_a_one_frame_dropout(self):
        engine = GestureEngine(config, 1920, 1080)
        for _ in range(10):
            engine.update([hand_from("POINT")], WIDTH, HEIGHT)
        broken = hand_from("PEACE")
        broken.landmarks[8] = broken.landmarks[9].copy()   # index folded, middle up
        state = engine.update([broken], WIDTH, HEIGHT)
        self.assertIsNotNone(state.cursor)
        self.assertEqual(state.mode, "CURSOR")


class TestPinchHysteresis(unittest.TestCase):
    @staticmethod
    def hand_with_pinch(ratio: float) -> Hand:
        points = [list(p) for p in poses.get("POINT")]
        px = [(x * WIDTH, y * HEIGHT) for x, y in points]
        hand_size = math.dist(px[9], px[0])
        ix, iy = px[8]
        points[4] = ((ix - ratio * hand_size) / WIDTH, iy / HEIGHT)
        return Hand("Right", 1.0, [(x, y, 0.0) for x, y in points])

    def test_ratio_wobble_produces_exactly_one_click(self):
        engine = GestureEngine(config, 1920, 1080)
        clicks = 0
        for ratio in (0.20, 0.20, 0.33, 0.40, 0.41, 0.35, 0.44, 0.50, 0.50):
            if engine.update([self.hand_with_pinch(ratio)], WIDTH, HEIGHT).click_down:
                clicks += 1
        self.assertEqual(clicks, 1)


class TestRobustness(unittest.TestCase):
    """Corrupt input must never crash the engine (regression: NaN landmarks)."""

    def test_nan_and_extreme_landmarks(self):
        engine = GestureEngine(config, 1920, 1080)
        for filler in (np.nan, np.inf, -np.inf, 1e9, -1e9):
            points = np.full((21, 3), filler, dtype=np.float32)
            hand = Hand("Right", 1.0, points)
            state = engine.update([hand], WIDTH, HEIGHT)
            self.assertIsInstance(state.mode, str)
            self.assertTrue(all(np.isfinite(h.px).all() for h in state.hands))

    def test_zero_size_hand(self):
        points = np.zeros((21, 3), dtype=np.float32)
        state = HandState(Hand("Right", 1.0, points), WIDTH, HEIGHT)
        self.assertGreater(state.hand_size, 0.0)
        self.assertIsInstance(state.pattern(), str)

    def test_engine_without_hands(self):
        engine = GestureEngine(config, 1920, 1080)
        state = engine.update([], WIDTH, HEIGHT)
        self.assertEqual(state.mode, "STANDBY")
        self.assertIsNone(state.cursor)


if __name__ == "__main__":
    unittest.main()
