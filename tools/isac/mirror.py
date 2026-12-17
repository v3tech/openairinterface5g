"""Reject broad paired narrowband interference on the *measured* slow-time grid."""
import numpy as np
from scipy import fft

def suppress(grid, active, weights, taper, rd, bin_speed, witness=None):
    # Require symmetric excess across multiple independent near-range taps.
    # Do not notch a fixed frequency or a single isolated high-power return.
    stop = min(int(4/bin_speed),len(rd)//3)
    if stop<10 or grid.shape[1]<11 or len(active)<50:
        return rd, []
    band=np.arange(1,stop+6)
    near=10*np.log10(np.maximum(np.stack([rd[band,1:11],rd[-band,1:11]]),1e-24))
    floor=np.median(near,axis=1,keepdims=True)
    above=near-floor
    shared=np.min(above,axis=0)
    score=np.median(shared,axis=1)
    possible=np.flatnonzero((score>8)&(np.sum(shared>7,axis=1)>=5)&
                            (score>=np.roll(score,1))&(score>np.roll(score,-1))&
                            (band*bin_speed>=1.35)&(band<=stop))
    if not len(possible):
        return rd,[]
    tones=[]
    for j in possible[np.argsort(-score[possible])]:
        if len(tones)>=2 or any(abs(t-(j+1))<4 for t in tones):continue
        # Robust log-quadratic interpolation of the conjugate peaks.
        y=above[:,j-1:j+2,:]
        a,b,c=np.median(y,axis=(0,2))
        if 2*b-a-c<2:continue
        k=j+1+np.clip(.5*(c-a)/(2*b-a-c),-.5,.5)
        if witness is not None and not witness(k*bin_speed):
            continue
        phase=np.exp(2j*np.pi*k*active/len(grid)).astype(np.complex64)
        basis=np.column_stack((phase,phase.conj()))*weights[:,None]
        adj=basis.T.conj()*taper[active]
        fit=np.linalg.pinv(adj@basis,rcond=.001)@(adj@grid[active])
        # Protect a strong one-sided or sharply localized return at the
        # same Doppler. Only remove cells with evidence of the interference.
        loc=np.arange(1,min(16,grid.shape[1]))
        peaks=np.array([rd[side*(j+1),loc] for side in (1,-1)])
        ratio=10*np.log10(np.maximum(peaks,1e-25))
        strong=ratio>np.median(ratio[:,:10],axis=1,keepdims=True)+10
        protect=strong | (ratio>ratio[::-1]+10)
        clean=np.zeros_like(fit)
        clean[:,loc]=np.where(protect,0,fit[:,loc])
        grid[active]-=basis@clean
        tones.append(float(k))
    return (abs(fft.fft(grid*taper[:,None],axis=0))**2 if tones else rd),tones
