"""Timestamped single-channel IQ frames from the OAI bench and IQX capture rings."""
from pathlib import Path

import numpy as np
from scipy import fft, signal
import simde_ops as ops

from capture import BANKS, BLOCK_ROWS, CPI_BLOCKS, CPI_ROWS, ROWS, WIDTH, samples

C = 299792458.
FS = 122880000
FC = 3500000000


def fixture(path):
    """Cycle through high-energy windows of the OAI frame on the synthetic slow-time grid."""
    raw = samples(Path(path).read_bytes())
    if raw.size != FS // 100:
        raise ValueError("expected exactly one 10 ms, 122.88 MS/s OAI CI16 frame")
    blocks = raw[:raw.size // WIDTH * WIDTH].reshape(-1, WIDTH)
    power = np.sum(abs(blocks)**2, axis=1)
    if not power.max():
        raise ValueError("empty TX waveform")
    selected = np.flatnonzero(power >= 0.8 * power.max())
    tx = blocks[np.resize(selected, ROWS)]
    return tx, None, np.arange(ROWS) * (FS // 4000), FS, FC


def snapshot(path, *, with_filter=False, rx_name="rx"):
    with np.load(path, allow_pickle=False) as data:
        tx, stamps = data['tx'], data['stamps']
        rx = data[rx_name] if rx_name in data else None
        fs, fc = float(data['fs']), float(data['fc'])
        tx2 = data["tx2"] if "tx2" in data else None
        equalize_reference = bool(data.get('equalize_reference', False))
    if (tx.shape not in ((ROWS, WIDTH), (CPI_ROWS, WIDTH)) or not np.iscomplexobj(tx) or stamps.shape != (len(tx),)
            or not np.issubdtype(stamps.dtype, np.integer) or fs <= 0 or fc <= 0
            or not np.isfinite([fs, fc]).all() or not np.isfinite(tx).all()
            or not np.all(np.diff(stamps) == round(fs / 4000))
            or rx is not None and (rx.shape != tx.shape or not np.iscomplexobj(rx) or not np.isfinite(rx).all())):
        raise ValueError("invalid IQ snapshot")
    if tx2 is not None:
        if not (len(tx) == CPI_ROWS and rx is not None and tx2.shape == tx.shape
                and np.iscomplexobj(tx2) and np.isfinite(tx2).all()):
            raise ValueError("invalid second TX snapshot")
        tx = np.stack((tx, tx2), axis=1)
    frame = tx, rx, stamps, fs, fc
    return (frame, equalize_reference) if with_filter else frame


class CaptureRings:
    def __init__(self, directory, rx_name="rx"):
        self.directory, self.rx_name = Path(directory), rx_name
        self.mimo = (self.directory/'tx2.iq').exists()
        streams = ('tx','tx2',rx_name) if self.mimo else ('tx',rx_name)
        self.rings = [self.open_port(self.directory/(port+'.iq')) for port in streams]

    def open_port(self, path):
        meta = np.fromfile(path, dtype="<u8", count=8)
        if len(meta) != 8:
            raise ValueError("incomplete IQ header")
        self.fc = getattr(self, "fc", int(meta[2]))
        expected = [1, FS, self.fc, WIDTH, BLOCK_ROWS, BANKS, FS//4000, BLOCK_ROWS]
        if not np.array_equal(meta, expected):
            raise ValueError("incompatible IQ ring")
        dtype = np.dtype([("tag", "<u8"), ("iq", "<i2", (WIDTH, 2))])
        return np.memmap(path, mode="r", dtype=dtype, offset=64, shape=(BANKS, BLOCK_ROWS))

    def latest(self):
        newest = min(int(r["tag"].max()) for r in self.rings)
        if not newest:
            raise ValueError("waiting for both hardware streams")
        return (newest - 1) // (BLOCK_ROWS * (FS // 4000)) - 1

    def block(self, index, check_tags):
        if index < 0:
            raise ValueError("等待完整采集窗")
        stamps = (index * BLOCK_ROWS + np.arange(BLOCK_ROWS)) * (FS // 4000)
        chunks = [r[index % BANKS] for r in self.rings]
        valid = np.logical_and.reduce([ch["tag"].copy() == stamps + 1 for ch in chunks])
        # Convert each mapped row directly into the final private allocation.
        # Verify the tags again after all reads, including the second TX port.
        tx = np.empty((len(stamps),2,WIDTH) if self.mimo else (len(stamps),WIDTH),np.complex64)
        rx = np.empty((len(stamps),WIDTH),np.complex64)
        streams = [tx[:,0],tx[:,1],rx] if self.mimo else [tx,rx]
        words = tx.view(np.float32).reshape(len(stamps),len(chunks)-1,WIDTH,2)
        for port,ch in enumerate(chunks[:-1]):
            words[:,port] = ch['iq']
        rx.view(np.float32).reshape(len(stamps),WIDTH,2)[:] = chunks[-1]['iq']
        for ch in chunks:
            valid &= ch["tag"] == stamps + 1
        if check_tags:
            expected = np.arange(BLOCK_ROWS) % 20 < 15
            if not np.array_equal(valid, expected):
                raise ValueError("TX/RX 配对时戳缺失或落在上行时隙")
        if valid.sum() < 4:
            raise ValueError("no overlapping TX/RX windows in the retained epochs")
        for iq in streams:
            iq[~valid] = 0
        return tx, rx, stamps, FS, self.fc


def echo(tx, stamps, fs, fc, objects):
    """Fractional delay, signed radial velocity, relative RCS and spherical spreading."""
    n = tx.shape[1]
    freq = fft.fftfreq(2 * n)
    spectrum = fft.fft(tx, n=2 * n, axis=1)
    time = (stamps - stamps[0]) / fs
    rng = np.random.default_rng(741)
    noise = rng.standard_normal(tx.shape) + 1j * rng.standard_normal(tx.shape)
    rx = (noise * np.sqrt(np.mean(abs(tx)**2)) * 0.003).astype(np.complex64)
    for distance, velocity, rcs in objects:
        delay = 2 * (distance + velocity * time) * fs / C
        delayed = fft.ifft(spectrum * np.exp(-2j * np.pi * delay[:, None] * freq), axis=1)[:, :n]
        t = time[:, None] + np.arange(n) / fs
        rx += delayed * np.exp(-2j * np.pi * 2 * velocity * fc / C * t) * 10**(rcs / 20) * (50 / distance)**2
    return rx


def db(power, peak=None):
    peak = float(power.max()) if peak is None else peak
    if peak <= 0:
        return np.full(power.shape, -200.)
    return 10 * np.log10(np.maximum(power / peak, 1e-20))


def downlink_spectra(tx, rx, fs):
    """Two-sided digital PSD in dBFS/Hz, relative to a CI16 full-scale complex tone."""
    active = np.any(tx, axis=1)
    spectra = []
    for iq in (tx, rx):
        freq, power = signal.welch(iq[active] / 32768., fs=fs, window='hann', nperseg=1024,
                                   noverlap=512, detrend=False, return_onesided=False, scaling='density')
        density = fft.fftshift(power.mean(axis=0))
        spectra.append(10 * np.log10(np.maximum(density, 1e-30)))
    return fft.fftshift(freq) / 1e6, spectra[0], spectra[1]


def motion_candidates(r, v, rd, alias_db, max_range=10):
    """Return isolated nonzero-Doppler peaks for the indoor viewer; levels reference raw RD."""
    if alias_db >= -3:
        return []
    local_max = ops.maximum(rd, 3)
    keep = ((rd == local_max) & (rd > -35) &
            (rd > np.median(rd, axis=0)[None, :] + 12) &
            (rd > np.median(rd, axis=1)[:, None] + 10) &
            ((v != 0) & (abs(v) <= 40))[:, None] & (r <= max_range)[None, :])
    # OS-CFAR screening of local maxima. At zero range, use only physically
    # available cells, without mirroring the direct path into the training set.
    vi, ri = np.where(keep)
    peaks = []
    for i, j in zip(vi, ri):
        rr = np.arange(max(0, i-6), min(len(v), i+7))
        cc = np.arange(max(0, j-6), min(len(r), j+7))
        train = (abs(rr-i)[:, None] > 1) | (abs(cc-j)[None, :] > 2)
        background = rd[np.ix_(rr, cc)][train & (v[rr] != 0)[:, None]]
        if background.size >= 32 and rd[i, j] > np.percentile(background, 75) + 12:
            peaks.append((r[j], v[i]))
    return peaks


def delay_doppler_power(cross, lags, window):
    corr = fft.ifft(cross, axis=1)[:, lags]
    rd = fft.fftshift(fft.fft(corr * window[:, None], axis=0), axes=0)
    return abs(corr)**2, abs(rd[::-1])**2


def analyze(tx, rx, stamps, fs, fc, offset=0, *, diagnostics=False, max_range_m=350, equalize_reference=False, suppress_static=False):
    if not np.any(tx):
        raise ValueError("本帧无有效 TX 参考")
    if not np.any(rx):
        raise ValueError("本帧无有效 RX 样点")
    n = tx.shape[1]
    x = fft.fft(tx, n=2*n, axis=1)
    y = fft.fft(rx, n=2*n, axis=1)
    delays = np.arange(int(np.ceil(max_range_m * 2 * fs / C)) + 1)
    if offset + delays[0] <= -n or offset + delays[-1] >= n:
        raise ValueError("calibration offset exceeds correlation window")
    cross = y * x.conj()
    if equalize_reference or suppress_static:
        ref_power = abs(x)**2
    if suppress_static:
        denom = ref_power.sum(axis=0)
        static_channel = np.divide(cross.sum(axis=0), denom, out=np.zeros_like(cross[0]), where=denom > 0)
        residual = cross - ref_power * static_channel
    if equalize_reference:
        # The dense digital fixture permits reference-spectrum compensation. Regularize
        # spectral nulls and taper the band edges before transforming back to delay.
        floor = 0.03 * ref_power.mean(axis=1, keepdims=True)
        taper = fft.ifftshift(signal.windows.tukey(2*n, alpha=0.6, sym=False)).astype(np.float32)
        gain = taper / np.maximum(ref_power + floor, np.finfo(np.float32).tiny)
        cross *= gain
        if suppress_static:
            residual *= gain
        response_energy = (ref_power * gain).sum(axis=1)
    lags = (delays + offset) % (2*n)
    slow_window = np.hanning(len(stamps))
    lag_power, power = delay_doppler_power(cross, lags, slow_window)
    rd_ref, lag_ref, profile_ref = power.max(), lag_power.max(), lag_power.sum(axis=0).max()
    if suppress_static:
        lag_power, power = delay_doppler_power(residual, lags, slow_window)
    velocity = -fft.fftshift(fft.fftfreq(len(stamps), (stamps[1]-stamps[0])/fs))[::-1] * C/(2*fc)
    result = (delays * C/(2*fs), velocity, db(power, rd_ref), db(lag_power.sum(axis=0), profile_ref),
              *downlink_spectra(tx, rx, fs))
    if not diagnostics:
        return result
    # At the correct delay of a stationary replica, matched-filter amplitude is TX window energy.
    energy = np.einsum("ij,ij->i", tx.real, tx.real) + np.einsum("ij,ij->i", tx.imag, tx.imag)
    weights = (response_energy if equalize_reference else energy) * np.hanning(len(stamps))
    response = abs(fft.rfft(weights))
    # Outside the central Hann lobe, compare competing Doppler bins with the zero bin.
    sidelobe_db = 20*np.log10(max(response[3:].max()/response[0], 1e-12)) if response[0] > 0 else 0.
    observed = energy > 0
    history = np.ma.array(db(lag_power, lag_ref), mask=np.broadcast_to(~observed[:, None], lag_power.shape))
    return result, history, float(sidelobe_db)
