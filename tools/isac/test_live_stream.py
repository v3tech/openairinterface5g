import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS
from threading import Event
import time
import numpy as np
from live_stream import Stream, HOP, CPI_BLOCKS
from track_labels import TrackLabels
from precision import Estimate

class Labels(unittest.TestCase):
    def setUp(self):
        self.obj = TrackLabels()
    def step(self,n,a,b=None):
        t = {1:Estimate(*a,False,2)}
        if b:
            t[0]=Estimate(*b,False,1)
        result=self.obj.assign_echo(n*HOP,t,1)
        self.assertTrue(all(p in t.values() for p in result.values()))
        return result
    def test_brief_copy(self):
        self.step(0,(5,1))
        for n in range(1,6):
            r=self.step(n,(5+.05*n,1),(8+.05*n,1.1))
            self.assertEqual(list(r),[0])
            self.assertEqual(r[0].index,2)
        self.assertEqual(list(self.step(6,(7,1))),[0])
    def test_two_real_walkers(self):
        for n in range(9):
            r=self.step(n,(4+n*.05,1),(7+n*.05,1))
        self.assertEqual(len(r),2)
        self.assertEqual(len(self.step(9,(4.45,1),(7.45,1))),2)
    def test_opposite(self):
        self.assertEqual(len(self.step(0,(5,1),(6,-1))),2)
    def test_independent(self):
        self.assertEqual(len(self.step(0,(4,1),(9,1))),2)
    def test_srs_pair(self):
        r=self.obj.assign_echo(0,{k:Estimate(4+2*k,1,True,k) for k in range(2)},1)
        self.assertEqual(len(r),2)

class Reader:
    def __init__(self,level):
        self.level=level
        self.rings=self
        self.index=8
        self.blocks=[]
    def latest(self):
        return self.index
    def update(self,delay,index):
        return [NS(frame=(None,None,[i*HOP]),spectrum=(None,np.zeros(1),np.array([self.level])),check={})
                for i in range(index-CPI_BLOCKS+1,index+1)]

class AsyncTests(unittest.TestCase):
    def test_independent_psd(self):
        a,b=Reader(0.),Reader(-10.)
        done=Event()
        def slow(*args):
            done.wait(1)
            return 5
        def wait_for(pos):
            for _ in range(200):
                answer=st.poll((0,0,True,True,0,True),lambda t:t)[pos]
                if answer is not None:return answer
                time.sleep(.002)
            self.fail('timeout')
        with patch('live_stream.branch',slow):
            st=Stream(a,b)
            try:
                index,_,y=wait_for(0)
                self.assertEqual(index,8)
                self.assertAlmostEqual(y.item(),10*np.log10(.55))
                a.index=b.index=9
                self.assertEqual(wait_for(0)[0],9)
                self.assertFalse(st.running[2].done())
                done.set()
                one,two,f,g,u=wait_for(1)
                self.assertEqual(u.result(),HOP)
                self.assertEqual(one[0].frame[2],two[0].frame[2])
                self.assertEqual(f.result(),5)
                self.assertEqual(g.result()[0],5)
                st.reset()
                self.assertIsNone(st.pending)
            finally:
                done.set()
                st.close()
    def test_bad_time(self):
        r=Reader(0.)
        blocks=r.update(0,8)
        blocks[2].frame[2][0]+=1
        r.update=lambda *args:blocks
        with self.assertRaises(ValueError):
            Stream.read(r,0,8)
