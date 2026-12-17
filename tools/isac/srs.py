"""Dual polarization SRS for the single-port, 30 kHz n78 profile."""
from dataclasses import dataclass
from pathlib import Path
import time
import numpy as np
from scipy import fft
from scipy.ndimage import maximum_filter
from processing import FS, C
import simde_ops as ops

SLOT = FS // 2000
WRAP = 1024 * 20
SHIFT = 12 * (4096 + 288) + 64 + 288 - 1600 - 144
SPAN = 800  # 400 ms at 30 kHz
DEPTH = 1024
META = 'frame slot rnti period offset symbol first count comb fft_start sequence reserved'.split()
ROW = np.dtype([('tag', '<u8'), ('ns', '<u8')] + [(k, '<u4') for k in META]
               + [(k, '<i2', (1650, 2)) for k in ('channel', 'pilot')])
IQ = np.dtype([('tag', '<u8'), ('iq', '<i2', (4096, 2))])


def complex_iq(x):
    return np.ascontiguousarray(x, dtype=np.float32).view(np.complex64)[..., 0]


def unwrap(rows, end):
    """Map the 10.24 s NR frame cycle to the latest prior absolute slot."""
    ids = rows['frame'].astype(np.int64) * 20 + rows['slot']
    return end - 1 - (end - 1 - ids) % WRAP


@dataclass
class Sounding:
    ticks: np.ndarray
    a: np.ndarray
    b: np.ndarray
    period: int
    rnti: int
    comb: int
    start: int


class SRS:
    def __init__(self, directory):
        path = Path(directory) / 'srs.iq'
        self.header = np.memmap(path, mode='r', dtype='<u8', shape=(2,))
        if self.header[0] != 1 or path.stat().st_size != 16 + DEPTH * ROW.itemsize:
            raise ValueError('SRS 记录格式异常')
        self.data = np.memmap(path, mode='r', dtype=ROW, offset=16, shape=(DEPTH,))
        meta = np.fromfile(Path(directory) / 'ul.iq', dtype='<u8', count=8)
        if len(meta) != 8 or meta[0] != 1 or meta[1] != FS or meta[2] == 0:
            raise ValueError('上行 IQ 头部异常')
        self.fc = int(meta[2])
        self.ul = np.memmap(Path(directory) / 'ul.iq', mode='r', dtype=IQ, offset=64, shape=(3200,))

    def latest_start(self):
        """Latest complete 400 ms window on the UL clock, stepped by 50 ms."""
        tick = int(self.ul['tag'].max()) - SHIFT - 1
        if tick < SPAN * SLOT or tick % SLOT:
            raise ValueError('等待完整上行采集窗')
        hop = FS // 20
        return tick // hop * hop - SPAN * SLOT

    def recent(self, n=192):
        end = int(self.header[1])
        seq = np.arange(max(0, end - min(DEPTH-2, n)), end)
        if not len(seq):
            raise ValueError('等待 SRS')
        idx = seq % DEPTH
        rows = self.data[idx]
        if not (np.all(rows['tag'] == seq + 1) and np.all(self.data['tag'][idx] == seq + 1)):
            raise ValueError('SRS 写入冲突')
        return rows

    def read(self, start):
        if start % SLOT:
            raise ValueError('SRS 与下行未对齐')
        first = int(start) // SLOT
        rows = self.recent()
        last = rows[-1]
        period, rnti, comb, n, offset, sc = map(int, last[['period','rnti','comb','count','offset','first']].tolist())
        if period not in (160, 20, 10) or offset >= period or offset % 10 not in (8, 9):
            raise ValueError('SRS 周期或偏移不匹配')
        if comb != 2 or n != 1632 or sc != 0 or last['fft_start'] != 2458:
            raise ValueError('SRS 未使用预期 272 RB 梳状资源')
        slots = unwrap(rows, first + SPAN)
        now = time.monotonic_ns()
        use = ((slots >= first) & (rows['rnti'] == rnti) & (rows['ns'] <= now)
               & (rows['ns'] >= now - 900000000))
        rows, slots = rows[use], slots[use]
        if not len(rows):
            raise ValueError('等待同步 SRS')
        if (np.any(slots % period != offset) or np.any(np.diff(slots) <= 0)
                or any(np.any(rows[k] != last[k]) for k in META[3:-1]) or last['symbol'] != 12):
            raise ValueError('SRS 时隙或资源跳变')
        ticks = slots * SLOT
        idx = slots * 2 % len(self.ul)
        raw = self.ul[idx]
        if not np.all((raw['tag'] == ticks + SHIFT + 1) & (self.ul['tag'][idx] == raw['tag'])):
            raise ValueError('第二板 SRS 样点时戳缺失')
        a = complex_iq(rows['channel'][:, :n])
        pilot = complex_iq(rows['pilot'][:, :n])
        bins = (int(last['fft_start']) + sc + np.arange(n) * comb) % 4096
        b = fft.fft(complex_iq(raw['iq']), axis=1)[:, bins] * pilot.conj()
        return Sounding(ticks, a, b, period, rnti, comb, int(start))


@dataclass
class Spectrum:
    excess: np.ndarray
    doppler: np.ndarray
    level: np.ndarray
    peaks: list
    coherence: tuple
    raw_coherence: tuple
    valid: int
    period: int
    moving: bool = False


def align(x):
    """Remove the UE common delay, gain and phase relative to a strong snapshot."""
    energy = np.linalg.norm(x, axis=1)
    n = x.shape[1]
    ref = np.argsort(energy)[len(x)//2]
    y = x / np.maximum(energy[:, None], 1e-10)
    raw = np.abs((y[1:] * y[:-1].conj()).sum(axis=1))
    cross = y * y[ref].conj()
    peak = np.argmax(abs(fft.ifft(cross, axis=1)), axis=1)
    coarse = ((peak + n//2) % n - n//2).astype(np.float32)
    # Estimate residual phase slope using subbands. Fit a line only, keeping multipath ripple.
    k = np.arange(n, dtype=np.float32) * (2 * np.pi / n)
    rot = ops.phase(coarse[:, None] * k)
    sub = (cross * rot).reshape(len(x), 8, -1).sum(axis=2)
    phases = np.unwrap(np.angle(sub), axis=1)
    weights = abs(sub)
    centers = np.arange(8, dtype=np.float32) * (2 * np.pi / 8)
    centers = centers - (weights @ centers / np.maximum(weights.sum(axis=1), 1e-12))[:, None]
    slope = (weights * centers * phases).sum(1) / np.maximum((weights * centers**2).sum(1), 1e-12)
    y *= rot * ops.phase(-slope[:, None] * k)
    # Refine the residual linear phase, using all REs without another delay FFT.
    cross = y * y[ref].conj()
    mean = cross.sum(axis=1)
    k0 = k - np.pi
    grad = cross @ k0
    hess = cross @ (k0**2)
    curvature = (hess * mean.conj()).real - abs(grad)**2
    step = np.clip((grad * mean.conj()).imag / np.maximum(curvature, 1e-8), -.12, .12)
    slope += step
    y *= ops.phase(-step[:, None] * k)
    channel = (y * y[ref].conj()).sum(axis=1)
    y *= np.exp(-1j * np.angle(channel))[:, None]
    y /= np.maximum(abs(channel), .5)[:, None]
    return y, abs(channel), float(np.median(raw)), coarse - slope


def spectrum(u):
    n = SPAN // u.period
    if u.period not in (10, 20) or len(u.ticks) < .9 * n:
        raise ValueError('SRS 有效观测不足')
    if (u.a.shape != (len(u.ticks), 1632) or u.b.shape != u.a.shape or u.comb != 2
            or not np.isfinite(u.a).all() or not np.isfinite(u.b).all()):
        raise ValueError('SRS 信道格式异常')
    ticks = u.ticks - u.start
    if (ticks.min() < 0 or ticks.max() >= SPAN*SLOT or np.any(ticks % SLOT)
            or np.any(np.diff(ticks) <= 0) or np.any(np.diff(ticks) % (u.period * SLOT))):
        raise ValueError('SRS 时戳不连续')
    ix = ticks // (u.period * SLOT)
    a, ca, ra, da = align(u.a)
    b, cb, rb, db = align(u.b)
    # Common UE timing changes should be seen on both synchronized receivers.
    diff = da - db
    good = (ca > .75) & (cb > .65) & (abs(diff - np.median(diff)) < .6)
    if good.sum() < n * .9:
        raise ValueError('SRS 双板参考不稳定')
    width = u.a.shape[1]
    spacing = u.comb * 30000
    dr = C / (spacing * width * 2)
    r = np.arange(int(np.ceil(50 / dr)) + 1) * dr
    freq = fft.fftshift(fft.fftfreq(n, u.period * SLOT / FS))
    weights = np.hanning(n).astype(np.float32)[ix[good]]
    taper = np.hanning(width).astype(np.float32)
    maps = []
    for y in (a, b):
        # Zero pad frequency for display only. Delay resolution is c/B, not c/(2B).
        cir = fft.ifft(y[good] * taper, n=2*width, axis=1)
        center = cir.mean(axis=0)
        zero = np.argmax(abs(center))
        delays = (zero + np.arange(len(r))) % len(center)
        residual = (cir[:, delays] - center[delays]) / max(abs(center[zero]), 1e-12)
        grid = np.zeros((n, len(r)), np.complex64)
        grid[ix[good]] = residual * weights[:, None]
        z = fft.fftshift(fft.ifft(grid, axis=0), axes=0) * (n / weights.sum())
        maps.append(20 * np.log10(np.maximum(abs(z), 1e-7)))
    # Equal weight in dB. Require evidence on both polarizations for a joint marker.
    level = (maps[0] + maps[1]) / 2

    keep = ((level == maximum_filter(level, size=(3, 3))) & (level > -37)
            & (abs(freq[:, None]) >= 5) & (r[None, :] >= 3) & (r[None, :] <= 50))
    for power in maps:
        keep &= ((power > -44) & (power > np.median(power, axis=0) + 9)
                 & (power > np.median(power, axis=1)[:, None] + 9))
    peaks = [(float(r[j]), float(freq[i]), float(level[i, j])) for i, j in zip(*np.where(keep))]
    return Spectrum(r, freq, level, peaks, (float(np.median(ca)), float(np.median(cb))),
                    (ra, rb), int(good.sum()), u.period)


def project(distance, velocity, fc, baseline=4., angle=15.):
    """Centerline radial-motion hypothesis. Positive means increasing path length."""
    proj = baseline * np.cos(np.deg2rad(angle))
    leg = np.hypot(distance - proj, baseline * np.sin(np.deg2rad(angle)))
    rate = velocity * (1 + (distance - proj) / max(leg, 1e-6))
    return distance + leg - baseline, rate * fc / C


def associate(peaks, ul, fc, baseline=4., angle=15.):
    """One-to-one support. Never veto a DL-only candidate in a bistatic blind zone."""
    options = []
    for i, (distance, speed) in enumerate(peaks):
        length, fd = project(distance, speed, fc, baseline, angle)
        if length < 3 or abs(fd) < 5 or abs(fd) > 1000 / ul.period - 2.5:
            continue
        for j, (path, doppler, _) in enumerate(ul.peaks):
            cost = ((length - path) / 3.1)**2 + ((fd - doppler) / 3.75)**2
            if cost <= 1:
                options.append((cost, i, j))
    pairs = {}
    for _, i, j in sorted(options):
        if i not in pairs and j not in pairs.values():
            pairs[i] = j
    return pairs


def load_sounding(snapshot):
    values = {k: snapshot['srs_' + k] for k in Sounding.__annotations__}
    for key in ('period', 'rnti', 'comb', 'start'):
        values[key] = int(values[key])
    return Sounding(**values)
