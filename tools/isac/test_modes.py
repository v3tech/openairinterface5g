"""No radio, network or desktop required."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from srs import SHIFT, SLOT, SPAN, SRS, project, spectrum
from test_srs import example, FC
from tracker import centerline


class ModeTest(unittest.TestCase):
    def test_window(self):
        reader = SRS.__new__(SRS)
        reader.ul = {"tag": np.array([0, (1234 * SLOT) + SHIFT + 1])}
        self.assertEqual(reader.latest_start(), (1200 - SPAN)*SLOT)
        reader.ul["tag"][1] += 1
        with self.assertRaises(ValueError):
            reader.latest_start()

    def test_inverse(self):
        for distance, speed, angle in [(6., 1., 15.), (9., -.7, -30.), (8., 1.2, 0.)]:
            peak = (*project(distance, speed, FC, 4., angle), -28.)
            np.testing.assert_allclose(centerline([peak], FC, 4., angle), [(distance, speed)])
        self.assertEqual(centerline([(0.,20.,-24.)], FC, 4., 0.), [])
        self.assertEqual(centerline([(4.,20.,-24.)], FC, 12., 45.), [])

    def test_ul_motion(self):
        for speed in (.62, -.62):
            ul = spectrum(example(speed))
            d, s = centerline(ul.peaks, FC, 4., 15.)[0]
            self.assertAlmostEqual(d, 7.32, delta=.5)
            self.assertAlmostEqual(s, speed, delta=.1)
        self.assertEqual(spectrum(example()).peaks, [])

    def test_srs_only(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from gui import Q, Viewer
        app = Q.QApplication.instance() or Q.QApplication([])
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"in.npz"
            out = Path(td)/"out.npz"
            u = example(.62)
            np.savez(path, fc=FC, **{"srs_"+k: v for k,v in vars(u).items()})
            args = SimpleNamespace(rings=None,snapshot=path,reference_delay=0,
                                   check_slots=False,fixture=None,near_pair=False)
            with patch.object(Viewer,"update_indoor",side_effect=AssertionError("DL processing")):
                view = Viewer(args)
                try:
                    self.assertEqual(view.mode, "srs")
                    self.assertFalse(view.mode_buttons["echo"].isEnabled())
                    self.assertFalse(view.mode_buttons["fusion"].isEnabled())
                    self.assertTrue(view.ul_result.peaks)
                    view.pause(True)
                    view.clean.toggle()
                    with patch.object(Q.QFileDialog, "getSaveFileName",return_value=(str(out),"")):
                        view.record()
                    with np.load(out) as z:
                        np.testing.assert_array_equal(z["srs_a"],u.a)
                        self.assertNotIn("rx",z.files)
                finally:
                    view.close()
