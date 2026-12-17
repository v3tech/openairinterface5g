"""Run against the generated w47 frame; no radio is opened."""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from capture import BANKS, BLOCK_ROWS, CPI_BLOCKS, save
from indoor import STEP, doppler, prepare
from slot_sync import RECORD, SLOT, check_slots, waveform_check
from processing import FS, ROWS, WIDTH, analyze, downlink_spectra, echo, fixture, motion_candidates, CaptureRings, snapshot


class Bench(unittest.TestCase):
    def test_waveform_and_replay(self):
        x, _, t, fs, fc = fixture(FIXTURE)
        objects = [(50, 15, 0), (250, -10, -10)]
        y = echo(x, t, fs, fc, objects)
        r, v, rd, *_ = analyze(x, y, t, fs, fc)
        for distance, speed, _ in objects:
            ri = np.where(abs(r - distance) < 8)[0]
            vi = np.where(abs(v - speed) < 4)[0]
            i, j = np.unravel_index(rd[np.ix_(vi, ri)].argmax(), (len(vi), len(ri)))
            self.assertLess(abs(r[ri[j]] - distance), r[1] - r[0])
            self.assertLess(abs(v[vi[i]] - speed), v[1] - v[0])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'frame.npz'
            save(path, tx=x, rx=y, stamps=t, fs=fs, fc=fc)
            xx, yy, tt, ffs, ffc = snapshot(path)
            np.testing.assert_equal(analyze(xx, yy, tt, ffs, ffc)[2], rd)

    def test_fixture_range_sidelobes(self):
        x, _, t, fs, fc = fixture(FIXTURE)
        targets = [(187.78, 15, 0), (158.15, -10, -10)]
        y = echo(x, t, fs, fc, targets)
        r, v, rd, *_ = analyze(x, y, t, fs, fc, equalize_reference=True)
        outside = np.logical_and.reduce([abs(r - d) > 10 for d, _, _ in targets])
        self.assertLess(np.median(rd[np.argmin(abs(v - 15)), outside]), -52)
        for d, speed, _ in targets:
            vi, ri = np.unravel_index(np.where(abs(v[:, None] - speed) < 3, rd, -np.inf).argmax(), rd.shape)
            self.assertLess(abs(r[ri] - d), r[1] - r[0])
            self.assertLess(abs(v[vi] - speed), v[1] - v[0])

    def test_sparse_doppler_and_reference_delay(self):
        x, _, t, fs, fc = fixture(FIXTURE)
        lag = 279
        y = np.zeros_like(x)
        y[:, lag:] = x[:, :-lag]
        _, _, dense_alias = analyze(x, y, t, fs, fc, diagnostics=True)
        self.assertLess(dense_alias, -3)
        inactive = np.ones(len(t), dtype=bool)
        inactive[[21, 101]] = False
        x[inactive] = y[inactive] = 0
        raw, _, _ = analyze(x, y, t, fs, fc, diagnostics=True)
        self.assertEqual(raw[3].argmax(), lag)
        relative, history, alias = analyze(x, y, t, fs, fc, lag, diagnostics=True)
        self.assertEqual(relative[3].argmax(), 0)
        view = analyze(x, y, t, fs, fc, lag, max_range_m=100)
        self.assertLess(view[0][-2], 100)
        self.assertGreaterEqual(view[0][-1], 100)
        np.testing.assert_allclose(view[3], relative[3][:len(view[0])], atol=1e-4)
        self.assertGreater(alias, -0.01)
        np.testing.assert_array_equal(history.mask.all(axis=1), inactive)
        with self.assertRaises(ValueError):
            analyze(x * 0, y, t, fs, fc)

    def test_common_spectral_scale_and_matching_windows(self):
        idx = np.arange(WIDTH)
        tone = (32768 * np.exp(2j*np.pi*(-64/1024)*idx)).astype(np.complex64)
        tx = np.stack([tone, np.zeros_like(tone)])
        rx = np.stack([tone * 0.25, tone])
        f, sx, sy = downlink_spectra(tx, rx, FS)
        k = sx.argmax()
        self.assertAlmostEqual(f[k] * 1e6, -FS / 16)
        self.assertAlmostEqual(float(sy[k] - sx[k]), 20 * np.log10(.25), places=4)
        power = np.sum(10**(sx / 10)) * (f[1] - f[0]) * 1e6
        self.assertAlmostEqual(float(power), 1., places=4)

    def test_static_rejection_and_moving_return(self):
        x, _, t, fs, fc = fixture(FIXTURE)
        for y, moving in [(0.7*x, False), (0.7*x + echo(x,t,fs,fc,[(7.3,3.2,-40)]), True)]:
            (r,v,h,*_),_,alias = analyze(x,y,t,fs,fc, diagnostics=True,
                                         equalize_reference=True, suppress_static=True)
            peaks = motion_candidates(r,v,h,alias)
            self.assertLess(h[np.argmin(abs(v)),0], -35)
            if moving:
                self.assertTrue(any(abs(d-7.3)<1.25 and abs(s-3.2)<1.1 for d,s in peaks))
            else:
                self.assertEqual(peaks, [])
            self.assertEqual(motion_candidates(r,v,h,0), [])

    def test_indoor_low_speed_pair(self):
        rng = np.random.default_rng(7400)
        fc = 3649380000
        blocks = []
        for i in range(CPI_BLOCKS):
            t = (np.arange(BLOCK_ROWS) + i * BLOCK_ROWS) * STEP
            x = rng.standard_normal((BLOCK_ROWS, WIDTH), dtype=np.float32).astype(np.complex64)
            x[np.arange(BLOCK_ROWS) % 20 >= 12] = 0
            y = .7 * x
            for speed in (.3, .6):
                phase = np.exp(-2j * np.pi * 2 * fc * speed * t / (FS * 299792458))
                y[:, 6:] += .05 * x[:, :-6] * phase[:, None]
            blocks.append(prepare((x, y, t, FS, fc), 0))
        (r, v, rd, *_), _, alias, peaks = doppler(blocks, detect=True)
        self.assertAlmostEqual(v[1] - v[0], 299792458 / (2 * fc * .4))
        self.assertLess(alias, -3)
        self.assertLess(rd[np.argmin(abs(v)), 0], -40)
        self.assertEqual(len(peaks), 2)
        for (d, speed), expected in zip(sorted(peaks), (.3, .6)):
            self.assertEqual(d, r[6])
            self.assertLess(abs(speed - expected), .5 * (v[1] - v[0]))
        blocks[-1].frame[2][:] += 1
        with self.assertRaisesRegex(ValueError, "时戳跳变"):
            doppler(blocks)

    def test_indoor_gap(self):
        t = np.arange(BLOCK_ROWS) * STEP
        t[80:] += 1
        with self.assertRaisesRegex(ValueError, "时间不连续"):
            prepare((None, None, t, FS, 3649380000), 0)
        with self.assertRaisesRegex(ValueError, "400 ms"):
            doppler([])

    def test_slot_audit(self):
        tx = np.zeros(8, dtype=RECORD)
        rx = np.zeros(11, dtype=RECORD)
        start = 10 * SLOT
        tx['requested'] = start + np.arange(8) * SLOT
        tx['requested'][0] -= 320
        tx['hw'] = tx['requested'] - 276
        tx['samples'] = [61760] + [61440] * 6 + [30752]
        tx['burst'] = [2] + [1] * 6 + [3]
        rx['hw'] = start - SLOT + 68 + np.arange(11) * SLOT
        rx['samples'] = SLOT
        self.assertEqual(check_slots(tx, rx, start, 1)['rx_phase_samples'], 68)
        for delta in (-1, 1, SLOT, FS):
            broken = rx.copy()
            broken['hw'][4:] += delta
            with self.assertRaises(ValueError):
                check_slots(tx, broken, start, 1)
        tx['hw'][5] -= 1
        with self.assertRaises(ValueError):
            check_slots(tx, rx, start, 1)

    def test_adjacent_slot_control(self):
        rng = np.random.default_rng(42)
        x = rng.standard_normal((20, WIDTH)).astype(np.complex64)
        y = np.zeros_like(x)
        y[:, 280:] = x[:, :-280]
        self.assertEqual(waveform_check(x, y, 280)['lag'], 280)
        for shift in (-2, 2):
            with self.assertRaises(ValueError):
                waveform_check(x, np.roll(y, shift, axis=0), 280)
        with self.assertRaises(ValueError):
            waveform_check(x, y, 290)
        with self.assertRaises(ValueError):
            waveform_check(np.tile(x[0], (20, 1)), np.tile(y[0], (20, 1)), 280)

    def test_match_only_identical_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            dtype = np.dtype([('tag', '<u8'), ('iq', '<i2', (WIDTH, 2))])
            for side in ('tx', 'rx'):
                path = Path(tmp) / (side + '.iq')
                meta = [1, FS, 3500000000, WIDTH, BLOCK_ROWS, BANKS, FS//4000, BLOCK_ROWS]
                np.array(meta, dtype='<u8').tofile(path)
                with path.open('ab') as handle:
                    handle.truncate(64 + BANKS * BLOCK_ROWS * dtype.itemsize)
                ring = np.memmap(path, mode='r+', offset=64, dtype=dtype, shape=(BANKS, BLOCK_ROWS))
                ring[0]['tag'] = np.arange(BLOCK_ROWS) * (FS//4000) + 1
                ring[0]['iq'] = 1
                if side == 'rx':
                    ring[0]['tag'][0] += 1
                del ring
            x, y, *_ = CaptureRings(tmp).block(0, False)
            self.assertFalse(x[0].any() or y[0].any())
            self.assertTrue(np.all(x[1:] == 1 + 1j))


if __name__ == '__main__':
    FIXTURE = sys.argv.pop(1)
    unittest.main()
