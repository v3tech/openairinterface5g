import unittest
import numpy as np
from scipy import fft
from mirror import suppress

class TestMirror(unittest.TestCase):
    def make(self,both=True,wide=True,f=20.55):
        t=np.arange(1600)
        self.i=t[t%20<15]
        self.w=np.hanning(len(t))
        self.a=np.ones(len(self.i))
        signal=np.exp(2j*np.pi*f*t/len(t))
        x=np.zeros((len(t),25),np.complex64)
        x[self.i,1:11 if wide else 3]=(signal+(signal.conj() if both else 0))[self.i,None]
        return x
    def run_case(self,x):
        rd=abs(fft.fft(x*self.w[:,None],axis=0))**2
        return suppress(x,self.i,self.a,self.w,rd,.103)
    def test_symmetric(self):
        x=self.make()
        rd,tones=self.run_case(x)
        self.assertEqual(len(tones),1)
        self.assertAlmostEqual(tones[0],20.55,delta=.03)
        self.assertLess(abs(x).max(),.12)
    def test_no_fixed_notch(self):
        for x in (self.make(False),self.make(True,False),self.make(f=7),self.make()*0):
            before=x.copy()
            self.assertFalse(self.run_case(x)[1])
            np.testing.assert_array_equal(before,x)
    def test_protect_strong(self):
        x=self.make(f=24.2)
        x[self.i,5]+=15*np.exp(-2j*np.pi*24.2*self.i/len(x))
        rd,tones=self.run_case(x)
        self.assertEqual(len(tones),1)
        self.assertGreater(rd[-24,5],1e7)
        self.assertLess(rd[-24,4],1000)
    def test_no_candidate_keeps_grid(self):
        x=self.make()
        before=x.copy()
        rd=abs(fft.fft(x*self.w[:,None],axis=0))**2
        actual,t=suppress(x,self.i,self.a,self.w,rd,.103,lambda v:False)
        self.assertIs(actual,rd)
        self.assertFalse(t)
        np.testing.assert_array_equal(before,x)
