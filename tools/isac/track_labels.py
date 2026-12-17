"""Short-lived display identities, independent of detector slots and confirmation."""
from itertools import permutations
from processing import FS


class TrackLabels:
    def __init__(self):
        self.reset()

    def reset(self):
        self.history = {}
        self.stamp = self.key = None
        self.mapping = {}
        self.pending_pair = None

    def assign_echo(self, stamp, tracks, key):
        """A new co-moving echo needs persistence before reserving a second label."""
        if self.key != key or (self.stamp is not None and stamp < self.stamp):
            self.reset()
            self.key = key
        live = {k:x for k,x in self.history.items() if stamp-x[0] <= 3*FS}
        if len(tracks)==2 and len(live)<2:
            a,b = tracks.values()
            gap = abs(a.distance-b.distance)
            # A shared Doppler alone cannot distinguish a delayed reflection
            # from a second walker. Wait one independent CPI for ambiguous births.
            if (a.speed*b.speed>0 and abs(a.speed-b.speed)<.24 and gap<3.6
                    and not (a.joint and b.joint)):
                if (not self.pending_pair or stamp-self.pending_pair[1]>.2*FS
                        or abs(gap-self.pending_pair[2])>.85):
                    self.pending_pair = stamp,stamp,gap
                start = self.pending_pair[0]
                self.pending_pair = start,stamp,gap
                if stamp-start < .4*FS:
                    if live:
                        when,slot,d,v = next(iter(live.values()))
                        def score(i):
                            q = tracks[i]
                            return (abs(q.distance-d-v*(stamp-when)/FS)
                                    +.5*abs(q.speed-v)-.25*(i==slot))
                        keep = min(tracks,key=score)
                    else:
                        keep = min(tracks,key=lambda i:(not tracks[i].joint,tracks[i].distance))
                    tracks = {keep:tracks[keep]}
            else:
                self.pending_pair = None
        if len(live)==2:
            self.pending_pair = None
        return self.assign(stamp,tracks,key)

    def assign(self, stamp, tracks, key):
        # Retain only identity across brief fades and turnarounds. There is
        # never a marker without a current confirmed measurement.
        if self.key != key or (self.stamp is not None and stamp < self.stamp):
            self.reset()
            self.key = key
        if stamp == self.stamp and set(self.mapping) == set(tracks):
            return {self.mapping[k]: v for k,v in tracks.items()}
        self.stamp = stamp
        self.history = {k:x for k,x in self.history.items() if stamp-x[0] <= 3*FS}
        if not tracks:
            self.mapping = {}
            return {}
        def cost(slot, label):
            if label not in self.history:
                return 2.4 + .01*label
            when,old_slot,d,v = self.history[label]
            dt = (stamp-when)/FS
            q = tracks[slot]
            # A returning walker may reverse direction while unobserved.
            predicted = d + .5*(v+q.speed)*dt
            error = abs(q.distance-predicted)/(.85+.55*dt)
            dv = abs(q.speed-v)/(.55+2.5*dt)
            same = slot==old_slot and dt<=.4
            return min(3.,error) + min(1.5,dv)*.65 + .35*dt - .55*same
        slots=sorted(tracks)
        orders=permutations((0,1),len(slots))
        best=min(orders,key=lambda order:sum(cost(s,k) for s,k in zip(slots,order)))
        # Do not introduce B just because an isolated A changed detector
        # slots after a fade. Preserve distinct identities once both were seen.
        if len(slots)==1 and set(self.history)=={0}:
            best=(0,)
        self.mapping=dict(zip(slots,best))
        for slot,label in self.mapping.items():
            p=tracks[slot]
            self.history[label]=(stamp,slot,p.distance,p.speed)
        return {self.mapping[k]:v for k,v in tracks.items()}
