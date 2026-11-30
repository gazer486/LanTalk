import unittest
import numpy as np
from lantalk.levels import measure


class LevelsTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(measure([])["dbfs"], -120)
    def test_silence(self):
        self.assertEqual(measure(np.zeros((10, 2)))["peak"], 0)
    def test_constant(self):
        s = measure([0.5, -0.5])
        self.assertAlmostEqual(s["rms"], 0.5)
        self.assertAlmostEqual(s["dbfs"], -6.020599913)
    def test_multichannel(self):
        self.assertAlmostEqual(measure([[1, 0], [0, -1]])["rms"], np.sqrt(0.5))
    def test_clipping(self):
        self.assertEqual(measure([1.1])["peak"], 1.1)
    def test_nonfinite(self):
        self.assertEqual(measure([float("nan"), float("inf")])["rms"], 0)
