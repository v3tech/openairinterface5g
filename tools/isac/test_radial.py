import unittest
import numpy as np
from precision import Estimate
from radial import Radial,paired_lines
from indoor import HOP

class RadialTest(unittest.TestCase):
    def setUp(self):
        self.r=np.arange(16)*1.22
        self.v=np.arange(-51,52)*.103
        self.db=np.full((len(self.v),16),-92.)
        self.a=Radial()
    def enter(self,i,points,key=1):
        tr={j:Estimate(x,y,False,j) for j,(x,y) in enumerate(points)}
        return self.a.update(i*HOP,key,tr,points,(points,points),self.r,self.v,(self.db,)*3)
    def test_clutter(self):
        t=[(3.5,2.1),(1.22,-2.11)]
        for k in (1,3):
            self.db[[31,71],k]=-66
        self.assertEqual(paired_lines(t,self.r,self.v,self.db),[])
        for item in t:
            self.assertEqual(paired_lines([item],self.r,self.v,self.db),[item])
        self.db[71,3]=-43
        self.assertIn(t[0],paired_lines(t,self.r,self.v,self.db))
    def test_stationary_fast_near(self):
        for n in range(15):
            self.assertFalse(self.enter(n,[(1.22,-2.11)]))
    def test_near_approach(self):
        for n in range(18):
            x=3.6-.105*n
            out=self.enter(n,[(x,-2.1)])
            self.assertAlmostEqual(out[0].distance,x)
    def test_near_outbound(self):
        for n in range(10):
            out=self.enter(n,[(1.25+.105*n,2.1)])
        self.assertAlmostEqual(out[0].speed,2.1)
    def test_never_coast(self):
        for i in range(8):self.enter(i,[(5+.05*i,1)])
        for i in range(8,35):self.assertEqual(self.enter(i,[]),{})
    def test_no_birth_from_map(self):
        self.db[47,5]=-60
        for i in range(20):self.assertFalse(self.enter(i,[]))
    def test_recovery(self):
        for i in range(9):self.enter(i,[(5.5+.05*i,1)])
        self.db[55,5]=-64
        self.assertFalse(self.enter(9,[]))
        self.assertEqual(self.enter(10,[])[0].index,-1)
        self.assertFalse(self.enter(11,[],key=2))
    def test_measured_only(self):
        self.enter(0,[(5.,1.)])
        self.assertEqual(self.enter(1,[(5.09,1.)])[0].distance,5.09)
        self.assertLess(self.enter(2,[(6.3,1.)])[0].distance,5.4)
    def test_distinct(self):
        self.enter(0,[(5.,1.)])
        self.assertEqual(len(self.enter(1,[(5.1,1.),(6.,-1.)])),2)
    def test_same_direction(self):
        self.enter(0,[(4.,1.)])
        for i in range(1,16):
            data=self.enter(i,[(4+i*.05,1.),(6+i*.05,1.)])
        self.assertEqual(len(data),2)

class BubbleTest(unittest.TestCase):
    def test_place_hide(self):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from track_bubbles import Readouts
        fig=Figure(figsize=(6,3))
        canvas=FigureCanvasAgg(fig)
        ax=fig.subplots()
        ax.set(xlim=(0,50),ylim=(-5,5))
        boxes=Readouts(ax)
        canvas.draw()
        for x,y in [(49,4.9),(1,-4.9),(2,2),(25,0)]:
            boxes.update({i:Estimate(x+.1*i,y,False,i) for i in range(2)})
            boxes.draw()
            a,b=[t.get_window_extent(canvas.get_renderer()) for t in boxes.tags]
            self.assertFalse(a.overlaps(b))
            for box in (a,b):
                self.assertTrue(ax.bbox.contains(*box.p0) and ax.bbox.contains(*box.p1))
        boxes.update({})
        self.assertFalse(any(t.get_visible() for t in boxes.tags))
