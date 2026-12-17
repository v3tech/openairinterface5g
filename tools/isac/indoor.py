"""Rolling 400 ms Doppler processing for the 122.88 MS/s indoor receiver."""
from collections import deque
from dataclasses import dataclass

import numpy as np
from scipy import fft, linalg
import simde_ops as ops

from range_replica import reject_sidelobes
from mirror import suppress as suppress_mirrors
from mimo import reference as tx_reference
from capture import BLOCK_ROWS, CPI_BLOCKS, CPI_ROWS, WIDTH
from processing import C, FS, db, motion_candidates
from precision import reject_replicas, refine
from slot_sync import validate_frame

RANGE_M = 50
STEP = FS // 4000
HOP = BLOCK_ROWS * STEP
WINDOW = np.hanning(CPI_ROWS).astype(np.float32)
RANGES = np.arange(int(np.ceil(2 * RANGE_M * FS / C)) + 1) * C / (2 * FS)
# Model several taps on either side of the displayed interval, including
# the direct path and its fractional-delay sidelobes.
PAD = 12
TAPS = len(RANGES) + 2 * PAD


@dataclass
class Block:
    frame: tuple
    check: dict
    active: np.ndarray
    matched: np.ndarray
    acf: np.ndarray
    spectrum: tuple


def prepare(frame, offset, directory=None, reference=None, rx_name="rx"):
    tx, rx, stamps, fs, fc = frame
    if fs != FS or len(stamps) != BLOCK_ROWS or np.any(np.diff(stamps) != STEP):
        raise ValueError("50 ms 采集块时间不连续")
    tx = tx_reference(tx, rx, reference if reference is not None else offset)
    active = ops.active(tx)
    if not len(active):
        raise ValueError("等待下行发射")
    # Pad through the largest inspected delay so circular overlap cannot
    # contaminate the near-range lags. Keep a multiple of 1024 for the PSD.
    pad = max(abs(offset + (reference or 0)) + TAPS, (reference or 0) + 3)
    nfft = WIDTH + 1024 * ((pad + 1023) // 1024)
    x = fft.fft(tx[active], nfft, workers=4)
    cross = fft.fft(rx[active], nfft, workers=4)

    def density(spec):
        average = np.einsum("ij,ij->j", spec.real, spec.real) + np.einsum("ij,ij->j", spec.imag, spec.imag)
        average = fft.fftshift(average.reshape(1024, -1).mean(axis=1))
        return 10 * np.log10(np.maximum(average / (len(active) * WIDTH * 32768.**2 * FS), 1e-30))

    frequencies = fft.fftshift(fft.fftfreq(1024, 1 / fs)) / 1e6
    spectrum = frequencies, density(x), density(cross)
    ops.cross(x, cross, False)
    check = {}
    if reference is not None:
        check = validate_frame(directory, (tx, rx, stamps, fs, fc), reference, cross=cross.sum(axis=0), rx_name=rx_name)
        offset += check['lag']
    if abs(offset) + TAPS >= WIDTH:
        raise ValueError("参考时延越界")
    # Compare the same samples on both sides. The TX tail beyond the RX
    # buffer must not contribute to the fitted static channel or normalization.
    if 0 < offset < WIDTH // 2:
        nfft = WIDTH if offset >= TAPS else fft.next_fast_len(WIDTH - offset + TAPS)
        x = fft.fft(tx[active, :-offset], nfft, workers=4)
        cross = fft.fft(rx[active, offset:], nfft, workers=4)
        ops.cross(x, cross, True)
        offset = 0
    else:
        ops.norm(x)
    lags = (offset + np.arange(TAPS) - PAD) % nfft
    matched = fft.ifft(cross, workers=4, overwrite_x=True)[:, lags].copy()
    # The autocorrelation is Hermitian. Only non-negative lags are needed.
    acf = fft.ifft(x, workers=4, overwrite_x=True)[:, :TAPS].copy()
    return Block(frame, check, active, matched, acf, spectrum)


def static_prediction(acf, matched):
    # Fit a single static multipath channel over the whole CPI. Each TX window
    # has its own matched-filter response because the scheduler changes its PRBs.
    column = acf.sum(axis=0, dtype=np.complex128)
    column[0] *= 1.001
    channel = linalg.solve_toeplitz(column, matched.sum(axis=0, dtype=np.complex128))
    kernel = np.concatenate((acf[:, 1:][:, ::-1].conj(), acf), axis=1)
    return ops.project(kernel, channel[::-1].astype(np.complex64), TAPS, PAD)


def align_clutter(prediction, measured, energy):
    """Adjust the static prediction by the complex gain at the reference tap.

    The reference itself is a blind cell. A fading or unstable reference
    falls back to the original static fit without sensitive detection.
    """
    model = prediction[:, 0]
    ratio = np.abs(model) / np.maximum(energy, 1e-12)
    normal = np.median(ratio)
    good = (energy > 0) & (ratio > max(.2 * normal, 1e-10))
    gain = np.ones(len(model), np.complex64)
    np.divide(measured[:, 0], model, out=gain, where=good)
    good &= np.isfinite(gain) & (np.abs(gain - 1) < .25)
    if np.count_nonzero(good) < .95 * len(good):
        return prediction, False, np.ones_like(good)
    gain[~good] = 1
    return prediction * gain[:, None], True, good


def indoor_candidates(velocity, rd, alias, max_range=10):
    """Keep strong returns plus local CFAR peaks in the indoor walking band."""
    peaks = [p for p in motion_candidates(RANGES, velocity, rd, alias, max_range=max_range) if p[0] > 0]
    if alias >= -3:
        return []
    # Estimate a per-range floor using the whole low-speed band. Avoid the
    # reference tap, near-DC leakage, and repeated TDD spectral images.
    band = (abs(velocity) <= 5) & (abs(velocity) >= .2)
    floor = np.median(rd[band], axis=0)
    valid = ((abs(velocity) >= .2) & (abs(velocity) <= 3.5))[:, None]
    valid = valid & ((RANGES > 0) & (RANGES <= max_range))[None, :]
    local = ops.maximum(rd, 5)
    keep = valid & (rd == local) & (rd > np.maximum(-68., floor + 15))
    for i, j in zip(*np.where(keep)):
        if rd[i, j] <= np.median(rd[i, 1:]) + 8:
            continue
        rr = np.arange(max(0, i-9), min(len(rd), i+10))
        cc = np.arange(max(1, j-6), min(len(RANGES), j+7))
        train = (abs(rr-i) > 2)[:, None] | (abs(cc-j) > 3)[None, :]
        noise = rd[np.ix_(rr, cc)][train & band[rr, None]]
        point = (RANGES[j], velocity[i])
        if len(noise) >= 32 and rd[i, j] > np.percentile(noise, 75) + 10 and point not in peaks:
            peaks.append(point)
    return peaks


def confirmed_peaks(velocity, rd, alias, grid, acf, active, scale, fc, *, clean=False, aligned=False):
    """Validate weaker peaks after projecting out stronger echoes and their TDD replicas."""
    candidates = (indoor_candidates(velocity, rd, alias) if aligned else
                  motion_candidates(RANGES, velocity, rd, alias, max_range=10))
    if not candidates:
        return []
    bins = [(abs(velocity-v).argmin(), abs(RANGES-r).argmin()) for r, v in candidates]
    bins.sort(key=lambda ij: rd[ij], reverse=True)
    residual = grid[active].copy()
    kept = []
    weights = WINDOW[active]
    for i, j in bins:
        phase = np.exp(-2j*np.pi*2*fc/C * velocity[i]*active*STEP/FS).astype(np.complex64)
        demod = weights * phase.conj()
        amplitude = demod @ residual[:, j]
        if abs(amplitude) < 0.5 * abs(demod @ grid[active, j]):
            continue
        kept.append((RANGES[j], velocity[i]))
        delta = np.arange(len(RANGES)) - j
        response = acf[:, abs(delta)]
        response[:, :j] = response[:, :j].conj()
        amplitude /= weights @ (acf[:, 0].real / scale)
        residual -= response * (phase * amplitude / scale)[:, None]
    if aligned and len(kept) > 1:
        kept = reject_sidelobes(kept,RANGES,velocity,rd,grid,active,WINDOW,acf,scale)
    if clean and kept:
        # Reuse the actual waveform projection to reduce TDD replicas on the
        # display. Retain measured main lobes, never synthesize peak pixels.
        grid[active] = residual
    return kept


def doppler(blocks, suppress_static=True, *, detect=False, clean=False, diagnostics=None, precise=False):
    if len(blocks) != CPI_BLOCKS:
        raise ValueError("等待 400 ms 连续采集")
    start = int(blocks[0].frame[2][0])
    fc = blocks[0].frame[4]
    for i, block in enumerate(blocks):
        if int(block.frame[2][0]) != start + i * HOP or block.frame[4] != fc:
            raise ValueError("相干积累时戳跳变")
    active = np.concatenate([b.active + i * BLOCK_ROWS for i, b in enumerate(blocks)])
    matched = np.concatenate([b.matched for b in blocks])
    acf = np.concatenate([b.acf for b in blocks])
    energy = acf[:, 0].real
    if not np.isfinite(energy).all() or np.median(energy) <= 0:
        raise ValueError("有效下行参考能量不足")
    dual_tx = blocks[0].frame[0].ndim == 3
    if dual_tx:
        # A control-only half-slot can have just one active port. Its spatial
        # channel is different from the scheduled two-port PDSCH. Keep the
        # actual sample grid and gate only after full timing/PSD validation.
        wide = energy >= .12 * np.percentile(energy, 90)
        if wide.sum() >= CPI_ROWS // 5:
            active, matched, acf, energy = active[wide], matched[wide], acf[wide], energy[wide]
    # Bound amplification of low-energy control-only windows.
    scale = np.maximum(energy, .2 * np.median(energy))
    aligned = False
    rejected = sum(len(b.active) for b in blocks)-len(active)
    if suppress_static:
        prediction = static_prediction(acf, matched)
        prediction, aligned, good = align_clutter(prediction, matched[:, PAD:-PAD], energy)
        if aligned and not good.all():
            # A momentary missing direct signal would otherwise subtract a
            # full model from an empty row and create a broadband transient.
            # Refit on the accepted rows, preserving their slow-time indices.
            rejected += int((~good).sum())
            active, matched, acf = active[good], matched[good], acf[good]
            energy = acf[:, 0].real
            scale = np.maximum(energy, .2 * np.median(energy))
            prediction, aligned, keep = align_clutter(
                static_prediction(acf, matched), matched[:, PAD:-PAD], energy)
            if not keep.all():
                rejected += int((~keep).sum())
                active, matched, acf = active[keep], matched[keep], acf[keep]
                prediction, energy, scale = prediction[keep], energy[keep], scale[keep]
        if aligned:
            # Preserve energy weighting for wideband data. Do not give
            # narrow control windows as much influence as a full allocation.
            scale = np.full_like(energy, energy.mean())
    if diagnostics is not None:
        diagnostics["aligned"] = aligned
        diagnostics["rejected"] = rejected
    def ambiguity(divisor):
        weight = np.zeros(CPI_ROWS, np.float32)
        weight[active] = WINDOW[active] * energy / divisor
        response = abs(fft.rfft(weight))
        if dual_tx:
            # The half-slot comb at 2 kHz aliases by ~82 m/s at n78.
            # Test every offset capable of folding into the indoor +/-5 m/s
            # band from the +/-40 m/s displayed span, including TDD images.
            response = response[:1+int(np.ceil(45 * 2*fc/C * CPI_ROWS*STEP/FS))]
        return 20 * np.log10(max(float(response[3:].max() / response[0]), 1e-12)) if response[0] else 0.

    alias = ambiguity(scale)
    if aligned and alias >= -3:
        # Interleaved low-power pilots can make energy weighting itself
        # ambiguous. Recheck a square-root taper before dropping the CPI.
        softer = np.sqrt(np.maximum(energy, .2 * np.median(energy)) * energy.mean())
        trial_alias = ambiguity(softer)
        if trial_alias < alias:
            scale, alias = softer, trial_alias
    raw = matched[:, PAD:-PAD] / scale[:, None]
    grid = np.zeros((CPI_ROWS, len(RANGES)), np.complex64)
    grid[active] = raw
    raw_power = abs(grid)**2
    raw_rd = abs(fft.fft(grid * WINDOW[:, None], axis=0))**2
    power, rd = raw_power, raw_rd
    if suppress_static:
        grid[active] -= prediction / scale[:, None]
        if dual_tx and aligned:
            # Remove repeatable residuals at each TDD phase (5 ms period).
            # This also rejects harmonics of 200 Hz outside the walking band.
            for phase in range(20):
                rows = active[active % 20 == phase]
                if len(rows) >= 20:
                    grid[rows] -= grid[rows].mean(axis=0)
        power = abs(grid)**2
        rd = abs(fft.fft(grid * WINDOW[:, None], axis=0))**2
        if detect and dual_tx and aligned:
            speed_bin = FS/(STEP*CPI_ROWS) * C/(2*fc)
            # Preserve the baseline exactly unless this broad pair would enter
            # the measured candidate list. Never steer this gate with XY or SRS.
            if diagnostics is not None:
                width=min(int(5.2/speed_bin),CPI_ROWS//2-1)
                diagnostics['near_lines']=db(rd[-np.arange(-width,width+1),:16],raw_rd.max())
            observed = None
            def witness(speed):
                nonlocal observed
                if observed is None:
                    velocity0 = -fft.fftshift(fft.fftfreq(CPI_ROWS,STEP/FS))[::-1]*C/(2*fc)
                    base = db(fft.fftshift(rd,axes=0)[::-1],raw_rd.max())
                    observed = confirmed_peaks(velocity0,base,alias,grid,acf,active,scale,fc,aligned=True)
                return any(abs(abs(v)-speed) <= 1.5*speed_bin for _,v in observed)
            rd, tones = suppress_mirrors(grid,active,energy/scale,WINDOW,rd,speed_bin,witness)
            if tones:
                power=abs(grid)**2
            if diagnostics is not None:
                diagnostics["tone"] = [k*speed_bin for k in tones]
    velocity = -fft.fftshift(fft.fftfreq(CPI_ROWS, STEP / FS))[::-1] * C / (2 * fc)
    rd = fft.fftshift(rd, axes=0)[::-1]
    result = (RANGES, velocity, db(rd, raw_rd.max()), db(power.sum(0), raw_power.sum(0).max()),
              *blocks[-1].spectrum)
    history = np.ma.array(db(power, raw_power.max()), mask=np.broadcast_to((~grid.any(axis=1))[:, None], power.shape))
    peaks = confirmed_peaks(velocity, result[2], alias, grid, acf, active, scale, fc, clean=clean, aligned=aligned) if detect and suppress_static else []
    if precise and peaks:
        # Use the spectral samples before any display-only projection.
        accepted = reject_replicas(RANGES, velocity, result[2], peaks)
        peaks = refine(RANGES, velocity, result[2], accepted)
    if diagnostics is not None:
        diagnostics["raw_rd"] = result[2]
    if clean and peaks:
        residual = abs(fft.fft(grid * WINDOW[:, None], axis=0))**2
        level = np.minimum(result[2], db(fft.fftshift(residual, axes=0)[::-1], raw_rd.max()))
        for distance, speed in peaks:
            i = abs(velocity - speed).argmin()
            j = abs(RANGES - distance).argmin()
            core = np.s_[max(0, i-1):i+2, max(0, j-1):j+2]
            level[core] = result[2][core]
        result = (*result[:2], level, *result[3:])
    return result, history, float(alias), peaks


class SlidingCPI:
    def __init__(self, rings, reference):
        self.rings = rings
        self.reference = reference
        self.blocks = deque(maxlen=CPI_BLOCKS)
        self.offset = None

    def update(self, offset, last=None):
        if last is None:
            last = self.rings.latest()
        first = last - CPI_BLOCKS + 1
        if self.blocks and self.offset == offset:
            previous = int(self.blocks[-1].frame[2][0]) // HOP
            if first <= previous <= last:
                first = previous + 1
            else:
                self.blocks.clear()
        else:
            self.blocks.clear()
        self.offset = offset
        for index in range(first, last + 1):
            frame = self.rings.block(index, self.reference is not None)
            self.blocks.append(prepare(frame, offset, self.rings.directory, self.reference, self.rings.rx_name))
        return self.blocks

def replay_blocks(frame, offset):
    tx, rx, stamps, fs, fc = frame
    return [prepare((tx[i:i+BLOCK_ROWS], rx[i:i+BLOCK_ROWS], stamps[i:i+BLOCK_ROWS], fs, fc), offset)
            for i in range(0, CPI_ROWS, BLOCK_ROWS)]
