"""DL dual-port projection onto each RX's measured direct path."""
import numpy as np
import simde_ops as ops


def reference(tx, rx, lag):
    if tx.ndim == 2:
        return tx
    if tx.shape != (len(rx), 2, rx.shape[1]) or not 0 <= lag < rx.shape[1]//2:
        raise ValueError("双发参考格式或时延异常")
    # Estimate only the fixed direct tap. A separate fit for each RX avoids
    # assuming equal phase/power. A shared precoder can make rank one legitimate.
    stats = ops.kernel(tx,rx,lag,True)
    if stats is not None:
        aa,bb,corr,ay,by = stats
        gram = np.array([[aa.real,corr],[corr.conjugate(),bb.real]])
        rhs = np.array([ay,by])
    else:
        stop = rx.shape[1]-lag
        x = tx[:, :, :stop]
        # Reduce each row in float32, accumulate rows in float64 on the 50 ms path.
        def inner(a,b):
            return np.einsum('nk,nk->n', a.conj(), b).sum(dtype=np.complex128)
        a,b = x[:,0],x[:,1]
        corr = inner(a,b)
        gram = np.array([[inner(a,a).real, corr],[corr.conjugate(),inner(b,b).real]])
        rhs = np.array([inner(a,rx[:,lag:]),inner(b,rx[:,lag:])])
    if gram.trace().real <= 0:
        raise ValueError("两路发射参考均为空")
    gain = np.linalg.pinv(gram, rcond=1e-4, hermitian=True) @ rhs
    norm = np.linalg.norm(gain)
    if norm < 1e-10 or not np.isfinite(norm):
        raise ValueError("双发直达路径无法标定")
    return ops.mix(tx, (gain/norm).astype(np.complex64))


def tx_fields(tx):
    return {'tx':tx} if tx.ndim == 2 else {'tx':tx[:,0], 'tx2':tx[:,1]}
