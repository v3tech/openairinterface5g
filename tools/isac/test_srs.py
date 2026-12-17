"""No hardware or RAN access needed."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
import numpy as np
from srs import (FS, C, SLOT, ROW, WRAP, Sounding, associate,
                 project, spectrum, unwrap)

FC = 3649380000


def example(speed=None):
    rng = np.random.default_rng(42)
    ticks = (np.arange(80) * 10 + 8) * SLOT
    t = ticks[:, None] / FS
    f = np.arange(1632) * 60000.
    delay = rng.uniform(-15, 15, (80, 1)) / FS
    theta = rng.uniform(-np.pi, np.pi, (80, 1))
    common = (.75 + .5 * rng.random((80, 1))) * np.exp(1j * theta - 2j*np.pi * delay * f)
    a = common.copy()
    b = common * np.exp(-2j*np.pi * 144 * f / FS)
    if speed is not None:
        excess, fd = project(7.32, speed, FC)
        echo = np.exp(-2j*np.pi * (fd*t + f*excess/C))
        a *= 1 + .07*echo
        b *= 1 - .09j*echo
    return Sounding(ticks, a.astype(np.complex64), b.astype(np.complex64), 10, 1, 2, 0)


class SoundingTest(unittest.TestCase):
    def test_sfn_wrap(self):
        x = np.zeros(4, dtype=ROW)
        x['frame'] = [1023, 1023, 0, 0]
        x['slot'] = [8, 18, 8, 18]
        np.testing.assert_array_equal(unwrap(x, WRAP + 20), WRAP + np.array([-12, -2, 8, 18]))

    def test_common_timing_and_phase(self):
        z = spectrum(example())
        self.assertGreater(min(z.coherence), .999)
        self.assertEqual(z.peaks, [])

    def test_direction_and_one_to_one(self):
        for speed in (.62, -.62):
            z = spectrum(example(speed))
            self.assertEqual(len(z.peaks), 1)
            self.assertEqual(len(associate([(7.32, speed), (7.34, speed)], z, FC)), 1)
            self.assertFalse(associate([(7.32, -speed)], z, FC))

    def test_bad_capture(self):
        u = example()
        s = u.ticks.copy()
        s[4] += 1
        with self.assertRaises(ValueError):
            spectrum(replace(u, ticks=s))
        with self.assertRaises(ValueError):
            spectrum(replace(u, b=np.zeros_like(u.b)))
        with self.assertRaises(ValueError):
            spectrum(replace(u, ticks=u.ticks[:65]))
        keep = np.arange(80) != 34
        self.assertEqual(spectrum(replace(u, ticks=u.ticks[keep], a=u.a[keep], b=u.b[keep])).valid, 79)

    def test_blind_zone_and_alias(self):
        for d,v in [(2,.5), (7,.02), (7.3,4.9)]:
            ul = SimpleNamespace(peaks=[(*project(d,v,FC),-22)],period=10)
            self.assertFalse(associate([(d,v)],ul,FC))

    def test_track_handover_and_duplicate(self):
        from tracking import Tracks
        tracker = Tracks()
        def update(k, rnti=7):
            distance = 7.32 + .62 * k / 20
            ul = SimpleNamespace(period=10, peaks=[(*project(distance, .62, FC), -22)])
            return tracker.update(k*FS//20, [(distance,.62)], ul, {0:0}, FC, 4, 15, rnti)

        for k in range(8):
            self.assertFalse(update(k))
        result = update(8)[0]
        self.assertEqual(update(8)[0], result)
        self.assertAlmostEqual(result.distance, 7.568, delta=.05)
        self.assertAlmostEqual(result.speed, .62, delta=.08)
        self.assertFalse(update(9, 8))
        self.assertFalse(update(18, 8))


if __name__ == "__main__":
    unittest.main()
