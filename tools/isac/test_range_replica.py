import unittest
import numpy as np
from range_replica import explained, reject_sidelobes


class TestRangeReplica(unittest.TestCase):
    def setUp(self):
        self.r = np.arange(43, dtype=float)
        self.corr = np.sinc(.8*np.arange(67))
        self.signal = np.sinc(.8*(self.r-5.57)) * np.exp(.74j)

    def test_fractional_main(self):
        self.assertTrue(explained(self.signal, self.corr, 6, 1))

    def test_independent_weak_return(self):
        for phase in (0., .91, 1.7, 3.14):
            z = self.signal + .13*np.exp(1j*phase)*np.sinc(.8*(self.r-1))
            self.assertFalse(explained(z, self.corr, 6, 1))

    def test_phase_disagreement(self):
        z = self.signal.copy()
        z[1:3] *= 1j
        self.assertFalse(explained(z, self.corr, 6, 1))

    def test_invalid_or_uncertain(self):
        self.assertFalse(explained(self.signal, np.zeros(67), 6, 1))
        self.assertFalse(explained(self.signal, self.corr, 6, 4))
        self.assertFalse(explained(self.signal, self.corr, 1, 6))
        self.assertFalse(explained(self.signal, self.corr, 6, 0))
        self.assertFalse(explained(self.signal, self.corr[:6], 6, 1))

    def test_signed_doppler_and_tdd(self):
        n = 1600
        v = -np.fft.fftshift(np.fft.fftfreq(n))[::-1]*n
        taps = np.arange(n)
        active = taps[taps % 20 < 15]
        w = np.hanning(n)
        acf = np.tile(self.corr, (len(active),1))
        for k in (-11,9):
            g = np.zeros((n,len(self.r)),complex)
            g[active] = np.exp(-2j*np.pi*k*active[:,None]/n)*self.signal
            prev = g.copy()
            rd = 20*np.log10(np.maximum(1e-20,abs(np.fft.fftshift(np.fft.fft(g*w[:,None],axis=0),axes=0)[::-1])))
            def run(weak):
                return reject_sidelobes([(6.,k),(1.,weak)],self.r,v,rd,g,active,w,acf,np.ones(len(active)))
            self.assertEqual(run(k),[(6.,k)])
            self.assertEqual(len(run(-k)),2)
            self.assertEqual(len(run(k+1)),2)
            np.testing.assert_array_equal(g,prev)
