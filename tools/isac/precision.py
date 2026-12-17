"""Refine local peaks in the original, unfiltered dB map. Units are metres and m/s."""
from dataclasses import dataclass
import numpy as np
from processing import FS, C
from srs import project


def vertex(left, middle, right):
    """Offset inside a measured cell. Reject edge, plateau and non-peak fits."""
    if not (left < middle > right) or not np.isfinite([left,middle,right]).all():
        return 0.
    curvature = (middle-left)+(middle-right)
    if curvature < .2:
        return 0.
    return float(np.clip(.5*(right-left)/curvature, -.5, .5))


def refine(r, v, level, points):
    refined = []
    for dist, speed in points:
        j = int(abs(r-dist).argmin())
        i = int(abs(v-speed).argmin())
        # Tap zero was used for common gain estimation and has no ranging information.
        dr = vertex(*level[i,j-1:j+2]) if 1 < j < len(r)-1 else 0.
        dv = vertex(*level[i-1:i+2,j]) if 0 < i < len(v)-1 else 0.
        refined.append((float(dist + (r[1]-r[0])*dr), float(speed + (v[1]-v[0])*dv)))
    return refined


def reject_replicas(r, v, level, points):
    """Veto slow leakage and symmetric sidebands only with measured support.

    No fixed Doppler notch. A fast return needs both a much stronger central
    lobe in its range neighbourhood and a similar mirror to be rejected.
    """
    out = []
    dc = np.flatnonzero(abs(v) < .2)
    for dist, speed in points:
        j, i = abs(r-dist).argmin(), abs(v-speed).argmin()
        if dist <= 0 or not len(dc) or abs(speed) > 3.5:
            out.append((dist,speed))
            continue
        power = level[i,j]
        slab = level[:, max(1,j-2):j+3]
        low = slab[dc].max(axis=1)
        k = dc[low.argmax()]
        if abs(speed) <= .25 and power < -40 and power < level[dc,j].max() + 1.5:
            continue
        if abs(speed) > .55 and level[k, max(1,j-2):j+3].max() > power + 10:
            opposite = 2*k-i
            if 0 <= opposite < len(v):
                mirror = slab[max(0,opposite-2):opposite+3].max()
                if abs(mirror-power) < 7:
                    continue
        out.append((dist,speed))
    return out


@dataclass(frozen=True)
class Estimate:
    distance: float
    speed: float
    joint: bool
    index: int


class WalkingTrack:
    """One main indoor trajectory, retaining all independently measured peaks."""
    max_gap = FS//4

    def __init__(self):
        self.reset()

    def reset(self):
        self.key = self.last = self.state = self.output = None
        self.hits = 0

    def update(self, stamp, peaks, ul, pairs, fc, baseline, angle, key):
        # No extrapolated points during dropouts. Keep a short internal
        # prediction so a missed slot does not destroy a validated track.
        if self.key != key or (self.last is not None and
                                (stamp < self.last or stamp-self.last > self.max_gap)):
            self.reset()
        self.key = key
        if self.last == stamp:
            return self.output
        self.last = stamp
        self.output = None
        if self.state is not None and stamp-self.measured > self.max_gap:
            self.state = None
        if not peaks:
            return None
        def observation(i):
            d,s = peaks[i]
            if i in pairs and ul is not None:
                path, hz, _ = ul.peaks[pairs[i]]
                ell,f = project(d,s,fc,baseline,angle)
                leg = np.hypot(d-baseline*np.cos(np.deg2rad(angle)),baseline*np.sin(np.deg2rad(angle)))
                slope = 1 + (d-baseline*np.cos(np.deg2rad(angle)))/max(leg,1e-6)
                if slope >= 1:
                    # Limit the contribution of the coarser bistatic observation.
                    d += .2*np.clip((path-ell)/slope,-1.,1.)
                    s += .2*np.clip((hz-f)*C/fc/slope,-.15,.15)
            return np.array([d,s])
        values = [observation(i) for i in range(len(peaks))]
        chosen = None
        if self.state is not None:
            dt = (stamp-self.measured)/FS
            prior = np.array([self.state[0]+dt*self.state[1],self.state[1]])
            candidates = []
            for i, val in enumerate(values):
                diff = (val-prior)/np.array([1.65+dt, .62+2*dt])
                cost = float(diff@diff)
                if cost <= 1:
                    candidates.append((cost + .10*i - .14*(i in pairs),i))
            if candidates:
                chosen = min(candidates)[1]
                gain = 1-np.exp(-dt/np.array([.38,.095]))
                self.state = prior + gain*(values[chosen]-prior)
                self.hits += 1
        if chosen is None:
            chosen = next((k for k in range(len(peaks)) if k in pairs),0)
            self.state = values[chosen]
            self.hits = 1
            self.first = stamp
        self.chosen = chosen
        self.measured = stamp
        if self.hits >= 3 and stamp-self.first >= FS//10:
            self.output = Estimate(*self.state,chosen in pairs,chosen)
        return self.output


class ConfirmedWalk(WalkingTrack):
    """Confirm on radio time. A short burst can span several overlapping CPIs."""
    max_gap = FS * 2 // 5

    @staticmethod
    def range_support(dt, ranges, speed):
        """Test unsmoothed peak displacement, never the track's predicted range."""
        if dt[-1] < .30 or len(dt) < 4:
            return False
        # Keep the normal onset time for a dense, steadily progressing echo.
        # A single delay-bin jump cannot supply the required step count.
        step = np.diff(dt)
        measured = np.diff(ranges) * np.sign(speed)
        travel = abs(speed) * dt[-1]
        progress = np.count_nonzero(measured >= .25*abs(speed)*step)
        if progress < 2:
            return False
        net = measured.sum()
        if (step.max() <= .15 + 1e-9 and .5*travel <= net <= 1.5*travel
                and progress*3 >= 2*len(step) and net >= .8*np.abs(measured).sum()):
            return True
        # Adjacent 400 ms CPIs share most samples. For intermittent peaks,
        # compare pairs at least one CPI apart.
        if dt[-1] < .5:
            return False
        span = dt[:, None] - dt[None, :]
        end, start = np.where(span >= .4 - 1e-9)
        if len(end) < 2:
            return False
        distance = ranges[end] - ranges[start]
        expected = speed * span[end, start]
        # A contradictory range rate or repeated delay-bin hopping is
        # inconsistent with the narrow Doppler line of a moving reflector.
        ratio = distance / expected
        return np.count_nonzero((ratio >= .5) & (ratio <= 1.5)) * 3 >= 2 * len(end)

    def reset(self):
        super().reset()
        self.last_motion = None
        self.support = []
        self.confirmed = False

    def update(self, stamp, peaks, ul, pairs, fc, baseline, angle, key, branches=None):
        if self.key == key and self.last == stamp:
            return self.output
        # Distinguish explicit missed observations from a slow display cadence.
        if (self.state is not None and self.last > self.measured
                and stamp-self.measured > FS//5):
            self.state = None
        if self.confirmed and self.output and abs(self.output.speed) >= .4:
            self.last_motion = (self.measured, self.output.distance, self.output.speed)
        estimate = super().update(stamp, peaks, ul, pairs, fc, baseline, angle, key)
        if not peaks:
            return None
        i = self.chosen
        d, v = peaks[i]
        # Only independent port candidates can corroborate a fused cell.
        both = branches is not None and len(branches) == 2 and all(
            any(abs(r-d) <= 1.25 and abs(s-v) <= .22 for r,s in port)
            for port in branches)
        if self.hits == 1:
            self.support.clear()
            self.confirmed = False
        self.support = [x for x in self.support if stamp-x[0] <= .8*FS]
        self.support.append((stamp, d, v, both, i in pairs))
        if estimate is None:
            return None
        if self.confirmed:
            if len(self.support) >= 2 and self.support[-2][2]*v < 0:
                self.confirmed = False
                self.support = self.support[-1:]
                self.output = None
                return None
            return estimate
        self.output = None
        if len(self.support) < 3:
            return None
        t,r,s,dual,joint = np.array(self.support).T
        dt = (t-t[0])/FS
        speed = np.median(s)
        # Check direction and a robust constant-velocity fit. A single range
        # tap can contain a genuine slow walker throughout this interval.
        if np.mean(s*speed > 0) < .8 or s[-1]*speed <= 0:
            return None
        intercept = r - speed*dt
        if abs(intercept[-1]-np.median(intercept)) > 1.25:
            return None
        cross = np.count_nonzero(dual + joint) >= 2
        # A nearby reversal can inherit evidence for a short time. It still
        # requires fresh observations with consistent signs in the new leg.
        reversal = False
        if self.last_motion:
            tick, pos, old_speed = self.last_motion
            reversal = (stamp-tick <= .75*FS and abs(d-pos) <= 1.35 and
                        speed*old_speed < 0 and abs(speed) >= .4 and cross)
        if reversal:
            required = .10
        elif abs(speed) >= .65:
            required = .10 if cross else .30
            if (not cross and branches is not None and len(branches) == 2
                    and abs(speed) >= 1.35 and not self.range_support(dt, r, speed)):
                return None
        else:
            # Short slow echoes are often clutter. Compare early and late
            # ranges to Doppler, but permit sub-bin motion with longer dwell.
            k = max(1, len(r)//3)
            delta = (np.median(r[-k:])-np.median(r[:k]))*np.sign(speed)
            if delta < -.25:
                return None
            required = .40 if cross and (joint.sum() >= 2 or delta >= .15) else .70
            # SRS activity is a scene cue, never a second position. Require
            # a stable measured DL track before reducing slow-target dwell.
            if (getattr(ul, "moving", False) and len(t)>=3 and cross and dual.sum()>=2 and
                    np.median(abs(intercept-np.median(intercept))) < .32 and
                    np.median(abs(s-speed)) < .14 and delta >= -.12):
                required = min(required, .30)
        if dt[-1] >= required and np.median(abs(s-speed)) <= .32:
            self.confirmed = True
            self.output = estimate
        return self.output
