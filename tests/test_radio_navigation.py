import unittest
from bandplan import band_at, visible_edges
from models import DEFAULT_PROFILE, presets


class Region2Navigation(unittest.TestCase):
    def test_40m_and_20m_receive_targets_and_regional_edges(self):
        self.assertEqual(dict(presets(DEFAULT_PROFILE))["40m"], 7100000)
        self.assertEqual(dict(presets(DEFAULT_PROFILE))["20m"], 14200000)
        self.assertEqual(band_at(7100000), ("40m", 7000000, 7300000))
        self.assertIn(("40m", 7000000, "start"), visible_edges(6950000, 7050000))
        self.assertIn(("40m", 7300000, "end"), visible_edges(7250000, 7350000))
        self.assertFalse(visible_edges(7100000, 7150000))
        self.assertIsNone(band_at(7500000))

    def test_hf_presets_stay_inside_region2_receive_guides(self):
        for name, hz in presets(DEFAULT_PROFILE):
            if name in ("4m",):
                continue
            self.assertIsNotNone(band_at(hz), name)
        self.assertEqual(dict(presets(DEFAULT_PROFILE, cw=True))["40m"], 7025000)


class CWStatistics(unittest.TestCase):
    def test_tiny_window_statistics_match_previous_detector_math(self):
        import numpy as np
        from cw import Core

        rng = np.random.default_rng(73)
        decoder = Core(48000)
        for _ in range(50):
            power = rng.random(121) ** 3
            for center in (4, 10, 30, 56):
                neighbors = np.concatenate(
                    (
                        power[max(1, center - 8) : center - 2],
                        power[center + 3 : center + 9],
                    )
                )
                expected = max(
                    float(np.percentile(neighbors, 60)),
                    float(np.median(power[max(1, center - 3) : center + 4])),
                    1e-10,
                )
                actual = decoder.measures(power, center)[1]
                self.assertAlmostEqual(actual, expected, places=12)
