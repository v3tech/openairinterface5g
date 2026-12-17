"""Exercise the common-phase path without a radio."""
import unittest
import numpy as np
from indoor import (align_clutter, prepare, doppler, FS, STEP, C, WIDTH,
                    CPI_BLOCKS, BLOCK_ROWS, RANGES, indoor_candidates)
from heatmap import denoise


class ClutterTest(unittest.TestCase):
    def test_bad_reference(self):
        mat = np.zeros((80, 4), np.complex64)
        self.assertFalse(align_clutter(mat, mat, np.ones(80))[1])
        mat[:, 0] = 1
        self.assertFalse(align_clutter(mat, -mat, np.ones(80))[1])

    def test_realistic_delay_and_phase(self):
        rng = np.random.default_rng(36)
        fc, lag = 3649380000, 279
        for weak in (0., .001):
            blocks = []
            for j in range(CPI_BLOCKS):
                t = (np.arange(BLOCK_ROWS) + BLOCK_ROWS*j)*STEP
                x = rng.standard_normal((BLOCK_ROWS, WIDTH), dtype=np.float32).astype(np.complex64)
                x[np.arange(BLOCK_ROWS)%20 >= 12] = 0
                x[::2] *= .35
                y = np.zeros_like(x)
                y[:,lag:] = x[:,:-lag]
                y[:,lag+6:] += weak*x[:,:-lag-6]*np.exp(-4j*np.pi*fc*1.2*t[:,None]/FS/C)
                y *= np.exp(.03j*rng.standard_normal((len(x),1)))
                if j == 4:
                    y[1] = 0
                blocks.append(prepare((x,y,t,FS,fc),lag))
            d = {}
            (_,v,rd,*_),_,_,pts = doppler(blocks,detect=True,diagnostics=d)
            self.assertTrue(d['aligned'])
            self.assertEqual(d['rejected'], 1)
            if weak:
                self.assertTrue(any(r == RANGES[6] and abs(s-1.2) < .06 for r,s in pts))
                self.assertEqual(indoor_candidates(v,rd,-2),[])
            else:
                self.assertEqual(pts,[])

    def test_display(self):
        x = np.full((73,len(RANGES)), -90.)
        x[12,6] = -61
        y = denoise(x, compensated=True)
        self.assertEqual(y[12,6], -61)
        self.assertTrue(np.all(y<=x))
