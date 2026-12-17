import unittest
import numpy as np
from precision import refine, reject_replicas, vertex, WalkingTrack, FS
from srs import project
from types import SimpleNamespace


class PrecisionTest(unittest.TestCase):
    def test_peak(self):
        x=np.arange(10.)
        v=np.arange(-30,31)*.1
        m=-43-3*(x[None,:]-4.32)**2-95*(v[:,None]+1.17)**2
        np.testing.assert_allclose(refine(x,v,m,[(4.,-1.2)])[0],(4.32,-1.17))
        self.assertEqual(vertex(-3,-3,-5),0)
        self.assertEqual(vertex(float('nan'),-2,-5),0)
        self.assertEqual(refine(x,v,m,[(1.,v[-1])])[0],(1.,v[-1]))

    def test_mirror_evidence(self):
        r=np.arange(10.)
        v=np.arange(-30,31)*.1
        m=np.full((61,10),-90.)
        pts=[(4.,2.)]
        m[50,4]=-55
        m[30,4]=-35
        self.assertEqual(reject_replicas(r,v,m,pts),pts)
        m[10,4]=-56
        self.assertFalse(reject_replicas(r,v,m,pts))
        m[30,4]=-75
        self.assertEqual(reject_replicas(r,v,m,pts),pts)

    def test_causal_track(self):
        a=WalkingTrack()
        def feed(i,p,key=1):
            return a.update(i*FS//20,p,None,{},3649380000,4,15,key)
        p=[(8.,1.)]
        self.assertIsNone(feed(0,p))
        self.assertIsNone(feed(0,p))
        self.assertIsNone(feed(1,p))
        self.assertFalse(feed(2,p).joint)
        self.assertIsNone(feed(3,[]))
        self.assertEqual(feed(4,[(2.,-1.),(8.2,1.)]).index,1)
        self.assertIsNone(feed(5,p,key=2))
        self.assertIsNone(feed(11,p,key=2))

    def test_joint_requires_current_evidence(self):
        tr=WalkingTrack()
        fc=3649380000
        ul=SimpleNamespace(peaks=[(*project(8.,1.,fc),-25)])
        def push(n,links):
            return tr.update(n*FS//20,[(8.,1.)],ul,links,fc,4,15,1)
        for i in range(3):
            x=push(i,{0:0})
        self.assertTrue(x.joint)
        self.assertFalse(push(3,{}).joint)
