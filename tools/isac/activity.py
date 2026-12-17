"""Motion evidence on radio time. No coordinates or person count inferred here."""
from collections import deque
import numpy as np
from processing import FS


def band_score(level, doppler, excess):
    # Both branches contribute to the dB map. Include bins in the direct
    # path's vicinity only for motion, never for geometric ranging.
    f = np.abs(doppler)
    near = level[:,excess <= 13.]
    moving = near[(f>=7.5)&(f<=35.)]
    noise = near[(f>=.55*f.max()) & (f<=.95*f.max()) & (f>35)]
    if moving.size == 0 or noise.size == 0:
        return -np.inf, -np.inf
    db = float(10*np.log10(np.maximum(1e-15,np.mean(10**(.1*moving)))))
    return db, db-float(np.median(noise))


class Activity:
    def __init__(self):
        self.reset()

    def reset(self):
        self.key = self.last = self.hit = None
        self.samples = deque()
        self.active = False

    def update(self, stamp, key, score, echo=None):
        if score is None or not np.isfinite(score).all():
            self.reset()
            return False
        if self.key != key or self.last is None or not 0<=stamp-self.last<=FS*.4:
            self.reset()
            self.key = key
        if stamp == self.last:
            return self.active
        self.last = stamp
        level, contrast = score
        strong = level >= -45 and contrast >= 15
        self.samples.append((stamp,strong,bool(echo)))
        while self.samples and stamp-self.samples[0][0] > .4*FS:
            self.samples.popleft()
        times = [t for t,s,_ in self.samples if s]
        # Require more than one isolated downlink peak in fusion mode.
        echoes = [t for t,_,e in self.samples if e]
        support = echo is None or (len(echoes) >= max(2,len(self.samples)/2) and stamp-echoes[-1] <= .15*FS)
        if strong and support and len(times)>=2 and times[-1]-times[0]>=.1*FS:
            self.hit = stamp
        self.active = self.hit is not None and stamp-self.hit <= .1*FS
        return self.active


class Source:
    """Preserve DL identity through a brief lost UL window, never reuse UL peaks."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.last_seen = self.rnti = None

    def key(self, stamp, rnti):
        if rnti is not None:
            self.rnti, self.last_seen = rnti, stamp
        elif self.last_seen is None or not 0 <= stamp-self.last_seen <= .4*FS:
            self.reset()
        return self.rnti
