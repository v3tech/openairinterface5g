"""Causal post-confirmation for aligned indoor dual reception. No route model."""
from dataclasses import replace
import numpy as np
from precision import FS, Estimate, vertex

def paired_lines(points, r, v, db):
    """Veto weak reciprocal near-path lines. Keep isolated and dominant peaks."""
    kept=[]
    for d,s in points:
        j=int(np.argmin(abs(r-d)))
        if 0<j<=3 and 1.35<abs(s)<4.7:
            k=int(np.argmin(abs(v-s)))
            h=int(np.argmin(abs(v+s)))
            p=db[k,j]
            m=db[h,j]
            reciprocal=any(abs(w+s)<.06 and .8*r[1]<abs(x-d)<3*r[1] for x,w in points)
            if reciprocal and p < -61 and abs(p-m)<8:
                continue
        kept.append((d,s))
    return kept


class Radial:
    def __init__(self):
        self.reset()

    def reset(self):
        self.key=self.last=self.anchor=self.pending=self.second=None
        self.out={}
        self.two_until=-1
        self.seed=None
        self.entries={}

    @staticmethod
    def weak_peak(r,v,maps,d,s,dt):
        # Search near the last measured range, including one bin beyond the
        # normal search edge. Require a local Doppler maximum above both floors.
        fused,a,b=maps
        js=np.flatnonzero((r>1.5)&(abs(r-d)<=1.5))
        iset=np.flatnonzero((abs(v)>=.28)&(abs(v)<=min(1.85,abs(s)+.55+dt)))
        if not len(js) or not len(iset):return
        z=fused[np.ix_(iset,js)]
        peaks=(z>=fused[np.ix_(iset-1,js)])&(z>fused[np.ix_(iset+1,js)])
        floor=np.median(fused[:,js],axis=0)
        ok=peaks & (z>=np.maximum(-74,floor+16))
        if not ok.any():return
        choices=[]
        for i,j in zip(*np.where(ok)):
            k,l=iset[i],js[j]
            y=v[k]
            if abs(y-s)>.62+3*dt:continue
            h=int(abs(v+y).argmin())
            if z[i,j]<fused[h,l]+4:continue
            if z[i,j]<np.median(fused[k,1:13])+6:continue
            if min(x[k,l]-np.median(x[:,l]) for x in (a,b))<11:continue
            dr=vertex(*fused[k,l-1:l+2]) if 1<l<len(r)-1 else 0.
            dist=r[l]+dr*r[1]
            if abs(dist-d) > 1.15+min(dt,.5): continue
            choices.append((z[i,j]-4*abs(dist-d)-3*abs(y-s),dist,y))
        if choices:
            _,x,y=max(choices)
            return Estimate(float(x),float(y),False,-1)

    def update(self,stamp,key,tracks,peaks,br,r,v,maps):
        if key!=self.key or self.last is None or not 0<=stamp-self.last<=.4*FS:
            self.reset()
            self.key=key
        if self.last==stamp:return self.out
        self.last=stamp
        result=self.step(stamp,tracks,peaks,br,r,v,maps)
        self.out=result
        return result

    def near_entry(self,t,tracks,spacing):
        # Reference-adjacent range estimates often stick to the first tap.
        # A fast new track there must either arrive from farther out or
        # demonstrate displacement over an independent observation interval.
        accepted={}
        for slot,p in tracks.items():
            stamps=self.entries.get(slot,[])
            if (stamps and (t-stamps[-1][0]>.18*FS or stamps[-1][2]*p.speed<=0
                            or abs(stamps[-1][1]-p.distance)>1.3 or abs(stamps[-1][2]-p.speed)>.7)):
                stamps=[]
            stamps=[q for q in stamps if t-q[0]<=.8*FS]
            established=bool(stamps and stamps[-1][3])
            if p.distance>=2.5*spacing or abs(p.speed)<1.35 or p.joint:
                established=True
            elif not established and stamps and t-stamps[0][0]>=.4*FS:
                delta=p.distance-stamps[0][1]
                expected=(t-stamps[0][0])/FS*.5*(p.speed+stamps[0][2])
                established=.4<=delta/expected<=1.8
            self.entries[slot]=stamps+[(t,p.distance,p.speed,established)]
            if established:accepted[slot]=p
        return accepted

    def step(self,t,tracks,peaks,br,r,v,maps):
        tracks=self.near_entry(t,tracks,r[1])
        if self.anchor and t-self.anchor[0]>1.6*FS:
            self.anchor=self.pending=None
        if self.two_until>=t:
            if len(tracks)==2:self.two_until=t+2*FS
            self.anchor=None
            return tracks
        if self.anchor is None:
            if len(tracks)!=1:
                if len(tracks)>1:self.two_until=t+2*FS
                return tracks
            i,p=next(iter(tracks.items()))
            if abs(p.speed)>=.75:
                self.anchor=t,i,p,t
                self.seed=t,p.distance
            return tracks
        then,slot,old,confirmed=self.anchor
        dt=(t-then)/FS
        d,s=old.distance,old.speed
        def predicted(y):
            return d+.5*(s+y)*min(dt,.5)
        def cost(p):
            return abs(p.distance-predicted(p.speed))+.48*abs(p.speed-s)
        if len(tracks)==2:
            i=min(tracks,key=lambda i:cost(tracks[i]))
            a,b=tracks[i],tracks[1-i]
            # Transient indirect echoes share direction but may have
            # significantly different path rates. Never merge a crossing.
            if a.speed*b.speed>0 and abs(a.distance-b.distance)<3.6:
                if (not self.second or t-self.second[-1][0]>.16*FS
                        or abs(self.second[-1][1]-b.distance)>.8):
                    self.second=[]
                self.second=[x for x in self.second if t-x[0]<=.8*FS]
                self.second.append((t,b.distance,b.speed))
                when,pos,speed=self.second[0]
                age=(t-when)/FS
                # Require sustained independent range-rate support over a CPI.
                travel=.5*(speed+b.speed)*age
                if (age<.55 or len(self.second)<6 or
                        abs(b.distance-pos-travel)>.35 or abs(speed-b.speed)>.4):
                    tracks={i:a}
            if len(tracks)==2:
                self.two_until=t+2*FS
                self.anchor=None
                return tracks
        if tracks:
            i,p=next(iter(tracks.items()))
            err=p.distance-predicted(p.speed)
            if abs(err)>1.65+.4*dt or (p.speed*s>0 and err*s<0 and abs(err)>1.15):
                # Do not attach an unrelated range to the last trajectory.
                if dt>.65 or abs(err)>3.6:
                    self.anchor=t,i,p,t
                    self.seed=t,p.distance
                    return tracks
            else:
                self.pending=None
                gain=1-np.exp(-dt/.22)
                corr=np.clip(gain*err,-1.05*dt,1.05*dt)
                if dt>.55:corr=.6*err
                if abs(err)<=.16:corr=err
                p=replace(p,distance=float(predicted(p.speed)+corr))
                self.anchor=t,i,p,t
                return {i:p}
        # Recovery is evidence only. Never extend using prediction alone or
        # allow tentative observations to sustain themselves indefinitely.
        if confirmed-self.seed[0]<.25*FS or t-confirmed>1.55*FS or abs(s)>1.95 or d<2.4 or br is None:
            return {}
        options=[]
        for j,(x,y) in enumerate(peaks):
            if (abs(x-d)<1.15+.6*min(dt,.7) and .17<=abs(y)<=1.85
                    and abs(y-s)<.65+3*dt and all(any(abs(w-y)<.22 and abs(z-x)<1.3
                    for z,w in port) for port in br)):
                options.append(Estimate(x,y,False,j))
        p=min(options,key=cost) if options else self.weak_peak(r,v,maps,d,s,dt)
        if p is None:return {}
        earlier=self.pending
        self.pending=t,p
        if not (earlier and 0<t-earlier[0]<=.16*FS and
                earlier[1].speed*p.speed>0 and abs(earlier[1].speed-p.speed)<.42
                and abs(earlier[1].distance-p.distance)<1.05):
            return {}
        # A weak edge bin should not pull the range out at every update.
        # Use a bounded correction on weak observations.
        x=predicted(p.speed)
        correction=np.clip(.18*(p.distance-x),-.5*dt,.5*dt)
        p=replace(p,distance=float(x+correction))
        self.anchor=t,slot,p,confirmed
        return {slot:p}
