"""Diversity for a single TX. Phase is fitted separately on each polarization."""
import numpy as np
from indoor import doppler
from harmonics import keep_points, screen
from precision import refine, reject_replicas


def branch(blocks, motion, clean):
    diag = {}
    data = doppler(blocks, motion, detect=True, clean=clean, diagnostics=diag, precise=True)
    diag['stamp'] = int(blocks[0].frame[2][0])
    return data, diag


def combine(a, b, weight):
    return 10*np.log10(weight*10**(a*.1)+(1-weight)*10**(b*.1))


def fuse(first, second):
    (a, ha, aa, pa), da = first
    (b, hb, ab, pb), db = second
    r, v = a[:2]
    if da["stamp"] != db["stamp"] or any(not np.array_equal(a[i], b[i]) for i in (0, 1, 4)):
        raise ValueError("双路采集时间或坐标不一致")
    qa, qb = (aa < -3, da["aligned"]), (ab < -3, db["aligned"])
    if qa != qb:
        return (*first, "RX1 优选") if qa > qb else (*second, "RX2 优选")
    # Per-port direct-path-normalised reference. Bound inverse-noise weights
    # so that the less noisy port cannot entirely erase the other polarization.
    band = (abs(v) >= .2) & (abs(v) <= 5)
    roi = (r >= 2) & (r <= 15)
    x, y = da["raw_rd"], db["raw_rd"]
    fa, fb = (np.median(z[np.ix_(band, roi)]) for z in (x, y))
    if not np.isfinite([fa,fb]).all():
        raise ValueError("双路噪声估计异常")
    w = float(np.clip(1/(1+10**((fa-fb)/10)), .2, .8))
    raw = combine(x, y, w)
    peaks = []
    # Only use candidates validated by the single-port waveform projection.
    # Require local support in the combined map before sub-bin refinement.
    for dist, speed in pa+pb:
        i, j = abs(v-speed).argmin(), abs(r-dist).argmin()
        tile = raw[i-1:i+2, max(1,j-1):j+2]
        di, dj = np.unravel_index(tile.argmax(), tile.shape)
        i, j = i-1+di, max(1,j-1)+dj
        if abs(v[i]) < .2 or raw[i,j] < np.median(raw[band,j])+13:
            continue
        if not any(abs(r[j]-d) <= 1.3 and abs(v[i]-s) <= .21 for d,s in peaks):
            peaks.append((r[j],v[i]))
    peaks = refine(r,v,raw,reject_replicas(r,v,raw,peaks))
    plot = (r,v,combine(a[2],b[2],w),combine(a[3],b[3],w),a[4],a[5],combine(a[6],b[6],w))
    diag = dict(da,raw_rd=raw,rejected=max(da["rejected"],db["rejected"]))
    if "near_lines" in da and "near_lines" in db:
        dv = v[1]-v[0]
        lines = screen(combine(da["near_lines"],db["near_lines"],w),dv)
        diag["harmonics"] = lines
        if lines:
            peaks = keep_points(peaks,lines,dv,r[1]-r[0])
    return (plot,combine(ha,hb,w),max(aa,ab),peaks), diag, f"融合 {w:.0%}/{1-w:.0%}"
