# Shared IQ frame layout and atomic snapshot storage.
from pathlib import Path
import tempfile

import numpy as np

ROWS, WIDTH = 160, 4096
BLOCK_ROWS, BANKS, CPI_BLOCKS = 200, 16, 8
CPI_ROWS = BLOCK_ROWS * CPI_BLOCKS


def samples(data):
    iq = np.frombuffer(data, "<i2").reshape(-1, 2)
    return iq[:, 0].astype(np.complex64) + 1j * iq[:, 1]


def save(path, **fields):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / "frame.npz"
        temp.touch(mode=0o600)
        with temp.open("wb") as output:
            np.savez(output, **fields)
        temp.replace(path)
