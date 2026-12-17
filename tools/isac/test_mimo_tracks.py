import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from mimo import reference, tx_fields
from tracking import Tracks
from indoor import HOP, FS
from processing import snapshot
from srs import associate, project
from tracker import centerline

FC = 3649380000


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(13)
        size = (20, 2, 1024)
        self.x = (rng.normal(size=size)+1j*rng.normal(size=size)).astype(np.complex64)

    def check_fit(self, x):
        for a,b in ((.1j+.3,.1-.2j),(.3-.1j,-.7j)):
            ref = x[:,0]*a+x[:,1]*b
            y = np.zeros_like(ref)
            y[:,279:] = ref[:,:-279]
            z = reference(x,y,279)
            self.assertGreater(abs(np.vdot(z,ref))/np.linalg.norm(z)/np.linalg.norm(ref),.9999)

    def test_two_inputs(self):
        self.check_fit(self.x)

    def test_rank_one_and_fallback(self):
        self.x[:,1] = 1j*self.x[:,0]
        self.check_fit(self.x)
        x = self.x[:,0]
        self.assertIs(reference(x,x,0),x)
        with self.assertRaises(ValueError):
            reference(self.x*0,x,0)

    def test_snapshot(self):
        x = np.full((1600,4096), 3j, np.complex64)
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/'snapshot.npz'
            np.savez_compressed(p, **tx_fields(np.stack([x,-x],axis=1)), rx=x,
                                rx2=-x, fs=FS, fc=FC, stamps=np.arange(len(x))*(FS//4000))
            tx,y,*_ = snapshot(p,rx_name='rx2')
            self.assertTrue(np.all(tx[:,0]==3j) and np.all(tx[:,1]==-3j) and np.all(y==-3j))


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.tracks = Tracks()

    def step(self,n,p,key=0,limit=2):
        return self.tracks.update(n*HOP,p,None,{},FC,4,15,key,(p,p),limit)

    def test_crossing(self):
        for n in range(30):
            p = [(5+.05*n,1.),(6-.05*n,-1.)]
            e = self.step(n,p[::-1] if n%2 else p)
            if n>=2:
                self.assertGreater(e[0].speed,0)
                self.assertLess(e[1].speed,0)
                self.assertEqual(e[0].index,n%2)
                self.assertNotEqual(e[0].index,e[1].index)

    def test_mode_and_gap(self):
        p = [(4,1.),(8,-1.)]
        for n in range(5):
            e = self.step(n,p)
        self.assertEqual(len(e),2)
        self.assertFalse(self.step(5,[]))
        self.assertEqual(len(self.step(6,p)),2)
        self.assertFalse(self.step(17,p))
        for n in range(18,23):
            e = self.step(n,p,limit=1)
        self.assertEqual(list(e),[0])
        self.assertFalse(self.step(23,p,key=1,limit=1))

    def test_one_walker(self):
        for n in range(10):
            p = [(4+.05*n,1.),(4.5+.05*n,1.1),(6+.05*n,1.4)]
            e = self.step(n,p)
            self.assertLessEqual(len(e),1)
        self.assertEqual(len(e),1)

    def test_ui_cadence(self):
        for n in (0,5,10):
            e = self.step(n,[(4+.05*n,1.),(9-.05*n,-1.)])
        self.assertEqual(len(e),2)
        self.assertFalse(self.step(11,[]))
        self.assertFalse(self.step(18,[(4.9,1.),(8.1,-1.)]))

    def test_converging_echo(self):
        for n in range(12):
            e = self.step(n, [(4+.05*n,1.), (4.25+.03*n,.30 if n==0 else .58)])
            self.assertLessEqual(len(e),1)
        self.assertEqual(len(e),1)

    def test_same_direction_separated(self):
        for n in range(12):
            e = self.step(n, [(4+.05*n,1.), (8+.05*n,1.)])
        self.assertEqual(len(e),2)

    def test_joint_and_srs(self):
        srs = Tracks()
        for n in range(12):
            p = [(6+.05*n,1.),(9-.05*n,-1.)]
            u = SimpleNamespace(period=10,peaks=[(*project(d,v,FC,4,15),-30) for d,v in p[::-1]])
            pairs = associate(p,u,FC,4,15)
            self.assertEqual(pairs,{0:1,1:0})
            e = self.tracks.update(n*HOP,p,u,pairs,FC,4,15,'joint')
            f = srs.update(n*HOP,centerline(u.peaks,FC,4,15),None,{},FC,4,15,'srs')
        self.assertEqual(sum(q.joint for q in e.values()),2)
        self.assertEqual(len(f),2)
