"""Cross-check unsupported dual-RX track births without a velocity notch."""
import unittest
from precision import ConfirmedWalk, FS


class RangeSupportTest(unittest.TestCase):
    def setUp(self):
        self.track = ConfirmedWalk()

    def feed(self, i, r, speed=2.11, source='one'):
        peaks = [(r, speed)] if r is not None else []
        ports = None if source == 'single-rx' else (peaks, peaks if source == 'both' else [])
        return self.track.update(i*FS//20, peaks, None, {}, 3649380000, 4., 15., 1, ports)

    def test_false_birth_after_short_dropout(self):
        for i, d in enumerate([7.82, 7.67, 7.60, 7.54, None, None, None, 8.39, 8.44, 7.94,
                               7.97, None, None, 7.59, 7.63, None, None, 8.39, 7.83, 8.45]):
            self.assertIsNone(self.feed(i, d))

    def test_tone_on_one_port(self):
        for i in range(40):
            self.assertIsNone(self.feed(i, 8.+.04*(i%2), -2.13))

    def test_moving_on_one_port(self):
        for v in (2.11, -2.11, 1.6, -1.6):
            self.track.reset()
            for i in range(11):
                x = self.feed(i, 7.+v*i/20, v)
                if i<6:
                    self.assertIsNone(x)
                else:
                    self.assertIsNotNone(x)
            self.assertAlmostEqual(x.speed, v)

    def test_one_jump_is_not_progression(self):
        for i in range(25):
            self.assertIsNone(self.feed(i, 7. if i<5 else 7.7))

    def test_sparse_coherent_displacement(self):
        for i in (0,2,6,8,10):
            x = self.feed(i, 7.+.1055*i)
        self.assertIsNotNone(x)

    def test_wrong_direction(self):
        for i in range(20):
            self.assertIsNone(self.feed(i, 9.-.10*i))

    def test_existing_evidence(self):
        for i in range(3):
            x = self.feed(i, 7.+.1055*i, source='both')
        self.assertIsNotNone(x)
        self.assertIsNotNone(self.feed(3,7.3165))
        self.track.reset()
        for i in range(7):
            x = self.feed(i,7.+.1055*i,source='single-rx')
        self.assertIsNotNone(x)

    def test_slow_path(self):
        for i in range(7):
            x = self.feed(i, 7.+.05*i, 1.)
        self.assertIsNotNone(x)
