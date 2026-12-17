import unittest
import numpy as np
import simde_ops as ops

class SimdeTest(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(1234)
        self.assertIsNotNone(ops.native)
        self.save = ops.native

    def tearDown(self):
        ops.native = self.save

    def iq(self,*shape):
        return self.rng.normal(size=(*shape,2)).astype('f4').view('c8').reshape(shape)

    def compare(self,fn,*args):
        ref=ops.native
        ops.native=None
        gold=fn(*args)
        ops.native=ref
        np.testing.assert_array_equal(fn(*args),gold)

    def test_iq(self):
        x=self.iq(200,2,4096)
        y=self.iq(200,4096)
        for lag in [0,279,2047]:
            g=ops.kernel(x,y,lag,True)
            self.assertTrue(np.isfinite(g).all())
            a,b=x[:,0,:4096-lag].astype('c16'),x[:,1,:4096-lag].astype('c16')
            c=y[:,lag:].astype('c16')
            np.testing.assert_allclose(g,[np.vdot(u,v) for u,v in [(a,a),(b,b),(a,b),(a,c),(b,c)]],atol=1e-7)
            z=ops.kernel(x[:,0].copy(),y,lag,False)
            np.testing.assert_allclose(z[:,2],abs((a.conj()*c).sum(1))/(np.linalg.norm(a,axis=1)*np.linalg.norm(c,axis=1)))

    def test_mix(self):
        for n in (1,7,21,4096):
            x=self.iq(14,2,n)
            x[1::3]=0
            self.compare(ops.mix,x,self.iq(2))
            self.compare(ops.active,x[:,0].copy())
            self.compare(ops.active,x[:,0])
        self.compare(ops.mix,x[:,:,::-1],self.iq(2))

    def test_cross(self):
        for n in (1,7,256,4096,5120):
            for power in (True,False):
                x,y=self.iq(7,n),self.iq(7,n)
                X,Y=x.copy(),y.copy()
                ops.native=None
                ops.cross(X,Y,power)
                ops.native=self.save
                ops.cross(x,y,power)
                np.testing.assert_array_equal(x,X)
                np.testing.assert_array_equal(y,Y)

    def test_filter(self):
        for r,c in [(1,1),(2,3),(9,17),(1600,42)]:
            for w in [3,5]:
                x=self.rng.normal(size=(r,c)).astype('f4')
                self.compare(ops.maximum,x,w)
                self.compare(ops.maximum,x[::-1],w)
                x[0,0]=np.nan
                self.compare(ops.maximum,x,w)

    def test_static(self):
        self.compare(ops.project,self.iq(485,131),self.iq(66),66,12)
        self.compare(ops.project,self.iq(4,63),self.iq(32),32,6)

    def test_phase(self):
        for v in [np.linspace(-8192.,8192.,256003,dtype='f4'), self.rng.normal(size=(80,1632)).astype('f4'),
                  np.array([0,-1,1,-10000,30000,1,0,3,8],dtype='f4')]:
            np.testing.assert_allclose(ops.phase(v),np.exp(1j*v),rtol=0,atol=3e-7)
        self.compare(ops.phase,v[::-1])
        self.compare(ops.phase,v.astype('f8'))

if __name__=='__main__':
    print("Active tier",ops.tier)
    unittest.main()
