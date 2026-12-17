import unittest
from precision import ConfirmedWalk, FS


class TestConfirmation(unittest.TestCase):
    def setUp(self):
        self.t = ConfirmedWalk()

    def push(self, n, speed=.3, both=False, distance=5., key=1):
        peaks = [(distance, speed)] if speed is not None else []
        return self.t.update(n*FS//20,peaks,None,{},3649380000,4.,15.,key,
                             (peaks,peaks if both else []))

    def test_clutter(self):
        for i in range(8):
            self.assertIsNone(self.push(i, .32, True))

    def test_persistent_slow(self):
        for i in range(15):
            value=self.push(i)
        self.assertIsNotNone(value)
        self.assertIsNone(self.push(15,None))

    def test_agreement(self):
        self.push(0,1.,True)
        self.push(1,1.,True)
        self.assertIsNotNone(self.push(2,1.,True))
        self.assertIsNone(self.push(3,1.,True,key=2))

    def test_repeat_and_dropout(self):
        for i in [0,0,0,1,1,1,11,12]:
            self.assertIsNone(self.push(i,1.,True))

    def test_wrong_direction(self):
        for i in range(14):
            self.assertIsNone(self.push(i,.35,True,7.-i*.09))

    def test_irregular_cadence(self):
        self.push(0,1.,True)
        self.push(6,1.,True)
        self.assertIsNotNone(self.push(12,1.,True))
