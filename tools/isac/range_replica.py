"""Check whether a second range peak is explained by the first echo's complex ACF."""
import numpy as np

# Sub-sample shifts of the measured waveform response. The three central
# samples are the only observations used to fit the dominant path.
_OFF = np.arange(-8, 9)
_SHIFT = np.linspace(-.5, .5, 33)[:, None] - _OFF
_KERNEL = np.sinc(_SHIFT) * np.sinc(_SHIFT/8) * (np.abs(_SHIFT) < 8)


def explained(z, corr, main, weak):
    """Require a close fit on the main lobe AND on held-out weak bins."""
    if min(main, weak) < 1 or abs(main-weak) < 3 or max(main,weak)+1 >= len(z):
        return False
    if abs(z[main]) < 3.1623*abs(z[weak]) or abs(z[weak]) <= 1e-15:
        return False
    core = np.arange(max(1,main-1),main+2)
    test = np.arange(max(1,weak-1),weak+2)
    if len(core) < 3:
        return False
    lag = np.r_[core,test][:,None] - main - _OFF
    if np.max(abs(lag)) >= len(corr):
        return False
    h = corr[abs(lag)]
    h[lag < 0] = h[lag < 0].conj()
    bank = _KERNEL @ h.T
    fit = bank[:,:3]
    energy = (abs(fit)**2).sum(axis=1)
    if not np.isfinite(energy).all() or energy.min() <= 1e-24:
        return False
    gain = (fit.conj() @ z[core])/energy
    error = (abs(z[core] - gain[:,None]*fit)**2).sum(axis=1)
    k = error.argmin()
    if error[k] > .025*(abs(z[core])**2).sum():
        return False
    residual = z[test] - gain[k]*bank[k,3:]
    # Require 6 dB at the candidate and 9 dB across its held-out neighbourhood.
    # A same-bin neighbour can still be an independent, unresolved return.
    return bool(abs(residual[weak-test[0]]) <= .5*abs(z[weak]) and
                np.linalg.norm(residual) <= 10**(-9/20)*np.linalg.norm(z[test]))


def reject_sidelobes(points, ranges, velocity, rd, grid, active, taper, acf, scale):
    """Read the unprojected data. Do not alter heatmaps or refine the primary twice."""
    if len(points) < 2:
        return points
    bins = [(int(abs(velocity-v).argmin()),int(abs(ranges-d).argmin())) for d,v in points]
    retained = []
    profiles = {}
    corr = None
    for i,j in bins:
        remove = False
        for row,main in retained:
            if row != i or abs(j-main) < 3 or rd[i,main] < rd[i,j]+10:
                continue
            if corr is None:
                corr = (taper[active]/scale) @ acf
            if i not in profiles:
                # Existing velocity axis is minus FFT frequency, shifted and reversed.
                freq = (len(grid)-1-i-len(grid)//2)/len(grid)
                demod = taper[active]*np.exp(-2j*np.pi*freq*active)
                profiles[i] = demod @ grid[active]
            if explained(profiles[i],corr,main,j):
                remove = True
                break
        if not remove:
            retained.append((i,j))
    return [(ranges[j],velocity[i]) for i,j in retained]
