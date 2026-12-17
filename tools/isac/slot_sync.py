"""Timing audit for the n78 273 PRB, 30 kHz, 7D + 6D4F4U + 2U IQX7400 profile."""
from pathlib import Path

import numpy as np
from scipy import fft

from simde_ops import kernel
from mimo import reference as tx_reference
from capture import BANKS, BLOCK_ROWS, CPI_ROWS, ROWS, WIDTH

SLOT = 61440
PERIOD = 10 * SLOT
ADVANCE = 276
PREFIX = 320
RECORDS = 262144
JOURNALS = {64 + n * (8 + 4 * WIDTH) for n in (3 * ROWS, BANKS * BLOCK_ROWS)}
RECORD = np.dtype([("seq", "<u8"), ("hw", "<i8"), ("requested", "<i8"),
                   ("samples", "<u4"), ("burst", "<u4")])


def recent(directory, side, count):
    path = Path(directory) / (side + '.iq')
    footer = path.stat().st_size - 8
    journal = footer - RECORDS * RECORD.itemsize
    if journal not in JOURNALS:
        raise ValueError("缺少逐块时戳记录，请使用新版采集模块")
    ring = np.memmap(path, mode='r', dtype=RECORD, offset=journal, shape=RECORDS)
    end = int(np.fromfile(path, offset=footer, dtype='<u8', count=1)[0])
    # Leave two seconds of headroom for concurrent DMA while copying a large snapshot.
    seq = np.arange(max(0, end - min(count, RECORDS - 4096)), end, dtype=np.int64)
    index = seq % RECORDS
    data = ring[index]
    if not len(seq) or not np.all(data['seq'] == seq + 1) or not np.all(ring['seq'][index] == seq + 1):
        raise ValueError("时戳记录未就绪或已覆盖")
    return data


def check_slots(tx, rx, start, periods):
    """Check all scheduled transfers, including silent slots, on a half-open time interval."""
    stop = start + periods * PERIOD
    if periods < 1 or start % PERIOD:
        raise ValueError("需要完整 TDD 周期")
    first = start - ADVANCE - PREFIX
    last = stop - ADVANCE - PREFIX
    tx = tx[(tx['hw'] >= first) & (tx['hw'] < last)]
    rx = rx[(rx['hw'] + rx['samples'] > first) & (rx['hw'] < stop)]
    if len(tx) != periods * 8:
        raise ValueError(f"下行提交次数异常 {len(tx)}/{periods * 8}")
    if not len(rx) or rx['hw'][0] > first or rx['hw'][-1] + rx['samples'][-1] < stop:
        raise ValueError("感知 RX 时戳覆盖不足")
    if np.any(rx['samples'] != SLOT) or np.any(np.diff(rx['hw']) != SLOT):
        raise ValueError("感知 RX 时戳跳变或块长异常")
    slot = np.arange(len(tx)) % 8
    boundary = start + np.arange(len(tx)) // 8 * PERIOD + slot * SLOT
    requested = boundary - np.where(slot == 0, PREFIX, 0)
    if np.any(tx['requested'] != requested) or np.any(tx['hw'] != requested - ADVANCE):
        raise ValueError("OAI 下行时隙或 TX 提前量异常")
    if np.any(tx['burst'] != np.where(slot == 0, 2, np.where(slot == 7, 3, 1))):
        raise ValueError("TDD 突发标记异常")
    # w47 may submit one extra flexible symbol. Only the first six are DL.
    lengths = tx['samples']
    if np.any(lengths[slot < 7] != (boundary + SLOT - requested)[slot < 7]):
        raise ValueError("完整下行时隙长度异常")
    mixed = lengths[slot == 7]
    if not np.all(np.isin(mixed, [6 * 4384 + 64, 7 * 4384 + 64])):
        raise ValueError("混合时隙长度异常")
    return dict(first_tick=int(start), end_tick=int(stop), periods=int(periods), tx_slots=len(tx),
                rx_blocks=len(rx), rx_phase_samples=int(rx['hw'][0] % SLOT),
                mixed_extra_symbol_count=int(np.sum(mixed == 30752)))


def waveform_check(tx, rx, reference, *, cross=None):
    """Check the actual RF path independent of the software's time tags."""
    active = np.any(tx, axis=1)
    if np.count_nonzero(active) < 12:
        raise ValueError("下行有效窗太少，等待时隙校验")
    if cross is None:
        x, y = tx[active], rx[active]
        cross = (fft.fft(y, 2 * WIDTH) * fft.fft(x, 2 * WIDTH).conj()).sum(axis=0)
    lag = int(abs(fft.ifft(cross)).argmax())
    if lag >= len(cross) // 2:
        lag -= len(cross)
    if not 0 <= lag < WIDTH // 2 or abs(lag - reference) > 2:
        raise ValueError(f"直达峰偏移异常 {lag} 点，参考 {reference} 点")
    stats = kernel(tx,rx,lag,False)
    if stats is not None:
        same = stats[active,2]
        scores = []
        for shift,col in [(-2,1),(2,3)]:
            ids = np.flatnonzero(active)
            ids = ids[(ids+shift>=0) & (ids+shift<len(rx))]
            valid = stats[ids+shift,0]>0
            if valid.any():
                scores.append(float(np.median(stats[ids[valid],col])))
    else:
        x, y = tx[active], rx[active]
        x = x[:, :WIDTH-lag]
        def norm(a):
            return np.sqrt(np.einsum("ij,ij->i", a.real, a.real) + np.einsum("ij,ij->i", a.imag, a.imag))

        energy = norm(x)
        conjugate = x.conj()

        def coherence(z):
            z = z[:, lag:]
            scale = energy * norm(z)
            return abs(np.einsum("ij,ij->i", conjugate, z)) / np.maximum(scale, 1.)

        same = coherence(y)
        # Only compare adjacent slots inside this CPI. No synthetic wraparound.
        scores = []
        received = np.any(rx, axis=1)
        for shift in (-2, 2):
            index = np.flatnonzero(active) + shift
            valid = (index >= 0) & (index < len(rx))
            adjacent = rx[index.clip(0, len(rx)-1)]
            valid &= received[index.clip(0, len(rx)-1)]
            if valid.any():
                scores.append(float(np.median(coherence(adjacent)[valid])))
    median = float(np.median(same))
    if not scores or median < .55 or median - max(scores) < .25:
        raise ValueError("同槽波形未通过相邻时隙对照")
    return dict(lag=lag, median=median, adjacent=max(scores), windows=int(active.sum()))


def validate_frame(directory, frame, reference, *, cross=None, rx_name="rx"):
    tx, rx, stamps, fs, _ = frame
    start = int(stamps[0])
    if fs != 122880000 or len(stamps) not in (ROWS, BLOCK_ROWS, CPI_ROWS) or np.any(np.diff(stamps) != SLOT // 2):
        raise ValueError("采样率或观测窗间距异常")
    rx_log = recent(directory, rx_name, 4096)
    check_slots(recent(directory, 'tx', 4096), rx_log, start, len(stamps) // 20)
    if tx.ndim == 3:
        check_slots(recent(directory, 'tx2', 4096), rx_log, start, len(stamps) // 20)
        if cross is None:
            tx = tx_reference(tx, rx, reference)
        else:
            raise ValueError("双发校验需要合成参考")
    elif (Path(directory)/"tx2.iq").exists():
        check_slots(recent(directory, 'tx2', 4096), rx_log, start, len(stamps) // 20)
    return waveform_check(tx, rx, reference, cross=cross)
