import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
import simde_ops as ops
from activity import Activity,Source,band_score
from mimo import reference
from slot_sync import waveform_check
from processing import FS
from tracking import Tracks


class ActivityTests(unittest.TestCase):
    def test_identity_no_old_measurement(self):
        key=Source()
        self.assertEqual(key.key(0,7),7)
        self.assertEqual(key.key(FS//10,None),7)
        self.assertEqual(key.key(FS//5,8),8)
        self.assertIsNone(key.key(FS,None))
        self.assertEqual(key.key(FS,3),3)
        self.assertIsNone(key.key(0,None))

    def test_band(self):
        r = np.arange(34)*1.53
        f = np.arange(-40,40)*2.5
        z = np.full((80,34), -65.)
        z[abs(f)<7.5,:] = -15.
        z[:,12:] = -18.
        self.assertLess(band_score(z,f,r)[0],-55)
        z[(abs(f)>=10)&(abs(f)<=25),:4] = -30.
        level,delta = band_score(z,f,r)
        self.assertGreater(level,-40)
        self.assertGreater(delta,15)
        self.assertLess(band_score(np.full_like(z,-30),f,r)[1],1)

    def test_hysteresis_and_reset(self):
        a=Activity()
        for n in (0,0,1):
            self.assertFalse(a.update(n*FS//20,5,(-33,19),True))
        self.assertTrue(a.update(2*FS//20,5,(-33,19),True))
        self.assertFalse(a.update(3*FS//20,6,(-33,19),True))
        self.assertTrue(a.update(5*FS//20,6,(-33,19),True))
        self.assertFalse(a.update(6*FS//20,6,None,True))
        self.assertFalse(a.update(7*FS//20,6,(-33,19),True))
        self.assertFalse(a.update(20*FS//20,6,(-33,19),True))

    def test_fusion_support(self):
        a=Activity()
        for n in range(20):
            self.assertFalse(a.update(n*FS//20,3,(-35,19),n==2))
        a.reset()
        for n in range(5):
            active = a.update(n*FS//20,4,(-35,19))
        self.assertTrue(active)
        self.assertFalse(a.update(7*FS//20,4,(-60,5)))

    def test_slow_independent_tracks(self):
        t=Tracks()
        ul=SimpleNamespace(moving=True)
        for n in range(18):
            p=[(5+.02*n,.4),(9-.02*n,-.4)]
            e=t.update(n*FS//20,p,ul,{},3649380000,4,15,1,(p,p))
            if n<13:
                self.assertLessEqual(len(e),1)
        self.assertEqual(len(e),2)
        self.assertEqual(t.update(18*FS//20,[],ul,{},3649380000,4,15,1),{})


class KernelTests(unittest.TestCase):
    @unittest.skipIf(ops.native is None,'optional native IQ kernel not built')
    def test_projection_and_control(self):
        rng=np.random.default_rng(78)
        x=rng.normal(size=(200,2,8192)).astype('f').view('complex64')
        x[np.arange(200)%20>=15]=0
        y=np.zeros((200,4096),np.complex64)
        y[:,279:]=.2j*x[:,0,:-279]+.5*x[:,1,:-279]
        z=reference(x,y,279)
        c=np.exp(-2j*np.pi*279*np.arange(4096)/4096)
        fast=waveform_check(z,y,279,cross=c)
        with patch.object(ops,'native',None):
            slow=reference(x,y,279)
            check=waveform_check(slow,y,279,cross=c)
        np.testing.assert_allclose(z,slow,rtol=2e-5,atol=2e-5)
        for key in fast:
            self.assertAlmostEqual(fast[key],check[key],places=5)
        with self.assertRaises(ValueError):
            waveform_check(z,np.roll(y,2,axis=0),279,cross=c)

    def test_fallback(self):
        x=np.zeros((200,4096),np.complex64)
        self.assertIsNone(ops.kernel(x[:,::-1],x,279,False))
        self.assertIsNone(ops.kernel(x,x,4096,False))
