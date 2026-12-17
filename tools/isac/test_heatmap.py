"""Regression checks for the display layer, without radio access."""
import unittest
import numpy as np
from heatmap import denoise
from indoor import prepare, doppler, STEP, BLOCK_ROWS, CPI_BLOCKS, FS, C, WIDTH


class TestContrast(unittest.TestCase):
    def test_horizontal_and_vertical(self):
        for uplink in (False, True):
            z = np.full((80, 34), -65, dtype=np.float32)
            z[10, :] = z[64, :] = -41
            z[:, 1] = -44
            z[10, 7] = -29
            z[64, 7] = -30
            orig = z.copy()
            d = denoise(z, uplink=uplink)
            np.testing.assert_equal(orig, z)
            self.assertTrue(np.all(d <= z))
            self.assertLess(d[10, 18], -50)
            self.assertLess(d[18, 1], -50)
            np.testing.assert_allclose(d[[10, 64], 7], [-29, -30])

    def test_no_floor_boost_and_mask(self):
        a = np.ma.array(np.full((99,42), -75.), mask=False)
        a[49] = np.ma.masked
        a[50, 4] = -35
        z = denoise(a)
        self.assertTrue(np.all(z.mask[49]))
        self.assertEqual(z[50,4], -35)
        self.assertLess(z[51,4],-75)

    def test_projection_leaves_sensing_unchanged(self):
        rng = np.random.default_rng(42)
        blocks = []
        fc = 3649380000
        for b in range(CPI_BLOCKS):
            ticks = (b * BLOCK_ROWS + np.arange(BLOCK_ROWS)) * STEP
            x = rng.standard_normal((BLOCK_ROWS,WIDTH), dtype=np.float32).astype(np.complex64)
            x[np.arange(BLOCK_ROWS)%20 >= 12] = 0
            y = x * .7
            for v in (.3, .6):
                y[:, 6:] += .05 * x[:, :-6] * np.exp(-4j*np.pi*fc*v*ticks[:,None]/FS/C)
            blocks.append(prepare((x,y,ticks,FS,fc),0))
        before, hist, alias, peaks = doppler(blocks, detect=True)
        after, hist2, alias2, peaks2 = doppler(blocks, detect=True, clean=True)
        self.assertEqual(len(peaks), 2)
        self.assertEqual((alias,peaks), (alias2,peaks2))
        np.testing.assert_equal(hist.data, hist2.data)
        for j in (0,1,3,4,5,6):
            np.testing.assert_equal(before[j], after[j])
        self.assertTrue(np.all(after[2] <= before[2]+1e-5))
        for r,v in peaks:
            i,j = abs(before[1]-v).argmin(), abs(before[0]-r).argmin()
            self.assertEqual(before[2][i,j], after[2][i,j])


if __name__ == "__main__":
    unittest.main()
