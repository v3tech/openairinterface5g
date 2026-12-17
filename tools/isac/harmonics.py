"""Paired, octave-related lines across delay cells in aligned dual-RX captures."""
import numpy as np

def screen(level, dv):
    # Input is relative to the direct reference, convention [zero,+v,...,-v].
    n = len(level)//2
    if n < 24 or level.shape[1]<11 or not np.isfinite(level).all():
        return {}
    cells=level[:,1:11]
    floor=np.median(cells[abs(np.arange(-n,n+1))>=4],axis=0)
    e=cells-floor
    # Search for coincident energy rising in multiple independent delay cells.
    k=np.arange(max(4,int(np.ceil(1.35/dv))),n//2)
    if not len(k):return {}
    broad=np.median(e,axis=1)
    rows=n+np.array([1,-1,2,-2])[:,None]*k
    offsets=np.array([-1,0,1])
    peaks=rows+offsets[broad[rows[:,:,None]+offsets].argmax(axis=2)]
    energy=broad[peaks]
    merit=np.minimum(energy[0],energy[1])+np.minimum(energy[2],energy[3])
    valid=(energy.min(axis=0)>=5)&(merit>=13)&(np.max(abs(peaks[:2]-n),axis=0)-np.min(abs(peaks[:2]-n),axis=0)<=1)
    if not valid.any():return {}
    j=np.argmax(np.where(valid,merit,-np.inf))
    found={}
    for center in peaks[:,j]:
        for row in range(center-1,center+2):
            far=abs(row-n)
            if not 1<=far<=n or broad[row]<2:continue
            power=level[row]
            mirror=level[2*n-row]
            # Preserve a locally dominant return and any clearly one-sided return.
            paired = abs(power-mirror) < 6
            weak=(power < -61)&((power < np.median(power[1:11])+13)|paired)&(power < mirror+13)
            # Near the edge of the reference lobe require local symmetry too.
            weak[3] &= abs(power[3]-mirror[3]) < 8
            found[row-n]=weak
    return found

def keep_points(points,lines,dv,dr):
    kept=[]
    for r,v in points:
        row=lines.get(round(v/dv))
        j=round(r/dr)
        if row is not None and 1<=j<=3 and row[j]:
            continue
        kept.append((r,v))
    return kept

def attenuate(image,velocity,rows,low):
    if not rows:return image
    out=image.copy()
    zero=int(abs(velocity).argmin())
    for k,weak in rows.items():
        i=zero+k
        if 0<=i<len(out):
            out[i,:len(weak)] = np.maximum(low,out[i,:len(weak)]-weak*18.)
    return out
