"""Display-only, single-CPI clutter attenuation. Input and output in dB."""
import numpy as np
from scipy.ndimage import uniform_filter1d

FLOOR = -60
TOP = -20
DL_FLOOR, DL_TOP = -85, -45


def denoise(level, *, uplink=False, compensated=False):
    """Reduce non-localized energy without renormalizing each frame or raising any pixel."""
    # A column spans Doppler at fixed delay. Its upper quartile follows near-range
    # leakage. A row spans all delays and follows scheduling or phase-error stripes.
    z = np.asarray(level)
    column = np.percentile(z, 75, axis=0, keepdims=True)
    row = np.percentile(z, 75, axis=1, keepdims=True)
    threshold = np.maximum(column + (15 if uplink else 11), row + (6 if uplink else 8))
    if uplink:
        # On the SRS grid a resolution cell spans two display columns.
        # Estimate the horizontal floor on the flanks, excluding the central three.
        wide = uniform_filter1d(z, 13, axis=1, mode="reflect")
        core = uniform_filter1d(z, 3, axis=1, mode="reflect")
        threshold = np.maximum(threshold, (13*wide - 3*core)/10 + 5)
    # A fixed lower bound prevents a quiet capture from promoting random noise.
    threshold = np.maximum(threshold, -40 if uplink else (-71 if compensated else -45))
    # A soft knee rather than a binary mask. Strong returns retain measured power.
    attenuation = np.clip((3.6 if uplink else 2.0) * (threshold - z), 0, 30)
    return np.ma.array(z - attenuation, mask=np.ma.getmask(level), copy=False)
