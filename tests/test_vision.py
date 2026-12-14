"""Tests for the image/signal conditioning layer."""

import unittest

import numpy as np

from ironvision.vision import FrameEnhancer, LandmarkSmoother, OneEuro, frame_light


class TestOneEuro(unittest.TestCase):
    def test_returns_input_on_first_call(self):
        filt = OneEuro()
        self.assertEqual(filt(0.5, 1 / 30), 0.5)

    def test_smooths_a_step(self):
        filt = OneEuro(min_cutoff=1.0, beta=0.0)
        filt(0.0, 1 / 30)
        value = filt(1.0, 1 / 30)
        self.assertGreater(value, 0.0)      # it does move
        self.assertLess(value, 1.0)         # but not all at once

    def test_reset_forgets_state(self):
        filt = OneEuro()
        filt(0.2, 1 / 30)
        filt.reset()
        self.assertEqual(filt(0.9, 1 / 30), 0.9)


class TestLandmarkSmoother(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(1234)
        self.base = self.rng.random((21, 3)).astype(np.float32)

    def test_reduces_jitter(self):
        noise = 0.004
        smoother = LandmarkSmoother()
        raw, filtered = [], []
        for _ in range(90):
            sample = self.base.copy()
            sample[:, :2] += self.rng.normal(0, noise, (21, 2)).astype(np.float32)
            raw.append(sample[8, :2].copy())
            filtered.append(smoother.apply(sample, 1 / 30)[8].copy())
        raw_std = float(np.linalg.norm(np.std(np.array(raw), axis=0)))
        out_std = float(np.linalg.norm(np.std(np.array(filtered), axis=0)))
        self.assertLess(out_std, raw_std / 2.5, "filter should cut jitter substantially")

    def test_clamps_impossible_jumps(self):
        smoother = LandmarkSmoother(max_speed=4.5)
        smoother.apply(self.base, 1 / 30)
        jumped = self.base.copy()
        jumped[8, 0] += 0.45
        out = smoother.apply(jumped, 1 / 30)
        moved = float(abs(out[8, 0] - self.base[8, 0]))
        self.assertLessEqual(moved, 4.5 * (1 / 30) * 1.25)

    def test_handles_small_dt(self):
        smoother = LandmarkSmoother()
        smoother.apply(self.base, 0.0)       # must not divide by zero
        out = smoother.apply(self.base, 0.0)
        self.assertTrue(np.all(np.isfinite(out)))


class TestFrameEnhancer(unittest.TestCase):
    def test_brightens_a_dark_frame(self):
        dark = (np.ones((240, 320, 3), np.float32) * 26).astype(np.uint8)
        dark[80:160, 100:220] = 62
        enhanced, level = FrameEnhancer().apply(dark)
        self.assertLess(level, 0.2)
        self.assertGreater(float(enhanced.mean()), float(dark.mean()) * 1.4)

    def test_keeps_a_bright_frame_readable(self):
        bright = np.full((120, 160, 3), 190, np.uint8)
        enhanced, level = FrameEnhancer().apply(bright)
        self.assertGreater(level, 0.5)
        self.assertEqual(enhanced.shape, bright.shape)

    def test_frame_light_range(self):
        black = np.zeros((60, 80, 3), np.uint8)
        white = np.full((60, 80, 3), 255, np.uint8)
        self.assertAlmostEqual(frame_light(black), 0.0, places=2)
        self.assertAlmostEqual(frame_light(white), 1.0, places=2)


if __name__ == "__main__":
    unittest.main()
