"""Two gated indoor tracks. Identity is local to one continuous observation."""
from dataclasses import replace
import numpy as np
from scipy.optimize import linear_sum_assignment
from precision import ConfirmedWalk, FS


class Tracks:
    def __init__(self):
        self.reset()

    def reset(self):
        self.key = self.last = self.separated = None
        self.slots = [ConfirmedWalk(), ConfirmedWalk()]
        self.results = {}

    def update(self, stamp, peaks, ul, pairs, fc, baseline, angle, key, branches=None, limit=2):
        group = (key, limit)
        if group != self.key or self.last is None or not 0 <= stamp-self.last <= ConfirmedWalk.max_gap:
            self.reset()
            self.key = group
        if self.last == stamp:
            return self.results
        self.last = stamp
        self.results = {}
        if limit == 1:
            est = self.slots[0].update(stamp, peaks, ul, pairs, fc, baseline, angle, group, branches)
            if est:
                self.results[0] = est
            return self.results

        def support(j):
            d, v = peaks[j]
            both = branches is not None and len(branches)==2 and all(
                any(abs(x-d)<=1.25 and abs(y-v)<=.22 for x,y in port) for port in branches)
            return int(both) + int(j in pairs)

        # Suppress duplicate candidates, but allow opposite velocities at a crossing.
        ids = []
        for j in sorted(range(len(peaks)), key=lambda j: (-support(j), j)):
            d,v=peaks[j]
            if np.isfinite([d,v]).all() and not any(
                    abs(d-peaks[k][0])<1.3 and abs(v-peaks[k][1])<.24 for k in ids):
                ids.append(j)
        for tr in self.slots:
            if tr.state is not None and stamp-tr.measured > (tr.max_gap if tr.confirmed or tr.last == tr.measured else FS//5):
                tr.reset()
        # Two additional columns represent missed observations. Never force a
        # distant peak onto a confirmed trajectory just to keep both slots full.
        cost = np.full((2,len(ids)+2),1.1)
        for i,tr in enumerate(self.slots):
            cost[i,:len(ids)] = 10.
            if tr.state is None:
                continue
            dt = (stamp-tr.measured)/FS
            d,v = tr.state
            for col,j in enumerate(ids):
                r,s=peaks[j]
                err=((r-d-v*dt)/(1.65+dt))**2+((s-v)/(.62+2*dt))**2
                if err <= 1 and not (v*s<0 and abs(v-s)>.65):
                    cost[i,col]=err-.10*support(j)-.12*int(tr.confirmed)
        selected={i:ids[c] for i,c in zip(*linear_sum_assignment(cost)) if c<len(ids)}
        remaining=[j for j in ids if j not in selected.values()]
        for i,tr in enumerate(self.slots):
            if tr.state is None:
                # An extended walking body often generates several co-moving
                # peaks. Gate births only; keep established tracks through a crossing.
                for k in remaining:
                    r,v=peaks[k]
                    if any(v*peaks[j][1]>0 and abs(r-peaks[j][0])<2.45
                           and abs(v-peaks[j][1])<.65 for j in selected.values()):
                        continue
                    selected[i]=k
                    remaining.remove(k)
                    break
            j=selected.get(i)
            local = {0:pairs[j]} if j in pairs else {}
            est=tr.update(stamp, [peaks[j]] if j is not None else [], ul, local, fc, baseline, angle, group, branches)
            if est is not None:
                self.results[i]=replace(est, index=j)
        # A transient limb return can start outside the birth gate and
        # then converge on the torso before confirmation. Keep independent
        # histories internally, but do not count two nearly co-moving peaks
        # in one range cell without evidence of earlier separation.
        if any(t.state is None or not t.confirmed for t in self.slots):
            self.separated = None
        if len(self.results) == 2:
            a,b = self.results.values()
            gap = abs(a.distance-b.distance)
            if a.speed*b.speed < 0 or gap >= 1.55:
                self.separated = stamp
            elif (gap < 1.25 and abs(a.speed-b.speed) < .65 and
                  (self.separated is None or stamp-self.separated > FS)):
                keep = max(self.results, key=lambda k: (
                    self.results[k].joint, self.slots[k].hits, -k))
                del self.results[1-keep]
        if len(self.results) == 2:
            a,b = self.results.values()
            if max(abs(a.speed),abs(b.speed)) < .65 and a.speed*b.speed < 0:
                # Opposite slow lobes commonly accompany lateral motion.
                # Require independent, consistent distance histories before
                # reporting a second slow return. Keep both internal tracks.
                def quality(tr):
                    t,r,v,dual,paired = np.asarray(tr.support).T
                    dr = r-(t-t[0])*np.median(v)/FS
                    spread = np.median(abs(dr-np.median(dr)))
                    return (t[-1]-t[0]>=.65*FS and spread<.32,
                            -spread, np.sum(dual+paired))
                qa,qb=map(quality,self.slots)
                if not (qa[0] and qb[0]):
                    del self.results[1 if qa>=qb else 0]
        return self.results
