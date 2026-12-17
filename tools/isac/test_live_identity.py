import unittest
from track_labels import TrackLabels,FS
from precision import Estimate
from harmonics import screen,keep_points,attenuate
import numpy as np

class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.ids=TrackLabels()
    def run_at(self,t,data,key=1):
        tracks={k:Estimate(d,v,False,i) for i,(k,(d,v)) in enumerate(data.items())}
        out=self.ids.assign(round(t*FS),tracks,key)
        self.assertEqual(sorted(map(id,tracks.values())),sorted(map(id,out.values())))
        return {k:p.distance for k,p in out.items()}
    def test_turn_and_gap(self):
        self.assertEqual(self.run_at(0,{1:(4,-.55)}),{0:4})
        self.assertFalse(self.run_at(.3,{}))
        self.assertEqual(self.run_at(.6,{0:(4.1,.75)}),{0:4.1})
        self.assertEqual(self.run_at(.6,{0:(4.1,.75)}),{0:4.1})
    def test_lost_first(self):
        self.run_at(0,{0:(4,1),1:(9,-1)})
        self.assertEqual(self.run_at(.5,{0:(8.5,-1)}),{1:8.5})
        self.assertEqual(self.run_at(.9,{1:(4.9,1),0:(8.1,-1)}),{0:4.9,1:8.1})
        self.assertEqual(self.run_at(1,{1:(8.2,-1)},2),{0:8.2})
    def test_expiration_and_rewind(self):
        self.run_at(0,{0:(3,1),1:(8,-1)})
        self.assertEqual(self.run_at(3.1,{1:(8,1)}),{0:8})
        self.assertEqual(self.run_at(.1,{1:(3,1)}),{0:3})
    def test_cross(self):
        for i in range(30):
            a,b=4+i*.1,7-i*.1
            self.assertEqual(self.run_at(.1*i,{0:(a,1),1:(b,-1)}),{0:a,1:b})

class LineTests(unittest.TestCase):
    def test_evidence(self):
        x=np.full((101,16),-90.)
        x[70,1:]=-75.
        self.assertFalse(screen(x,.1))
        x[30,1:]=-75.
        self.assertFalse(screen(x,.1))
        x[[10,90],1:]=-77.
        x[30,2]=-54.
        lines=screen(x,.1)
        pts=[(1.,-2.),(2.,-2.),(4.,-2.),(1.,1.5)]
        self.assertEqual(keep_points(pts,lines,.1,1.),pts[1:])
        raw=x.copy()
        out=attenuate(x,np.arange(-50,51)*.1,lines,-100)
        np.testing.assert_array_equal(raw,x)
        self.assertEqual(out[30,2],-54)
        self.assertLess(out[30,1],-85)
