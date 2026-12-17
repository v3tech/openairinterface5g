"""Checked NumPy boundary for the optional SIMDe IQ extension."""
import ctypes as ct
import os
import numpy as np
from scipy import ndimage
from pathlib import Path

native, tier = None, 0
if os.environ.get("ISAC_SIMDE", "1") != "0":
    try:
        lib = ct.CDLL(str(Path(__file__).with_name('libisac_iq.so')))
        def array(dtype):
            return np.ctypeslib.ndpointer(dtype, flags=('C_CONTIGUOUS', 'ALIGNED'))
        c, f, b = map(array,(np.complex64, np.float32, np.uint8))
        i, n = ct.c_int, ct.c_size_t
        iq = [c, c, i, i, i, array(np.float64)]
        for op, sig in [(lib.isac_scores, iq), (lib.isac_gram, iq),
                        (lib.isac_phase,[f,c,n]), (lib.isac_project,[c,c,c,n]),
                        (lib.isac_mix,[c,c,c,i,i]), (lib.isac_cross,[c,c,n,i]),
                        (lib.isac_active,[c,b,i,i]), (lib.isac_maximum,[f,f,f,i,i,i])]:
            op.argtypes, op.restype = sig, None
        tier = lib.isac_selected_tier()
        native = lib
    except (OSError, AttributeError):
        pass

def ok(x, dtype=np.complex64):
    return x.dtype == dtype and x.flags.c_contiguous and x.flags.aligned and x.size < 2**29

def mix(x, weights):
    if native and x.ndim == 3 and x.shape[1] == 2 and weights.shape == (2,) and ok(x) and ok(weights):
        y = np.empty((len(x),x.shape[2]),np.complex64)
        native.isac_mix(x,weights,y,*y.shape)
        return y
    return np.einsum('npk,p->nk', x, weights)

def active(x):
    if native and x.ndim == 2 and ok(x):
        flags = np.empty(len(x),np.uint8)
        native.isac_active(x,flags,*x.shape)
        return np.flatnonzero(flags)
    return np.flatnonzero(np.any(x,axis=1))

def cross(x,y,power):
    if (native and tier>=3 and ok(x) and ok(y) and x.size%8==0 and x.flags.writeable
            and y.flags.writeable and x.shape==y.shape and not np.shares_memory(x,y)):
        native.isac_cross(x,y,x.size,int(power))
    else:
        np.conjugate(x,out=x)
        y *= x
        if power:
            norm(x)

def norm(x):
    np.square(x.real,out=x.real)
    np.square(x.imag,out=x.imag)
    x.real += x.imag
    x.imag.fill(0)

def project(kernel,h,taps,pad):
    if (native and (taps,pad)==(66,12) and kernel.ndim==2 and kernel.shape[1]==131
            and h.shape==(66,) and ok(kernel) and ok(h)):
        y = np.empty((len(kernel),42),np.complex64)
        native.isac_project(kernel,h,y,len(kernel))
        return y
    rows=np.lib.stride_tricks.sliding_window_view(kernel,taps,axis=1)
    return np.einsum('ijk,k->ij',rows[:,pad:-pad],h)

def phase(angle):
    if native and ok(angle,np.float32):
        y = np.empty(angle.shape,np.complex64)
        native.isac_phase(angle,y,angle.size)
        return y
    return np.exp(1j*angle)

def maximum(x,width):
    if native and x.ndim==2 and width in (3,5) and ok(x,np.float32) and np.isfinite(x).all():
        t,y = np.empty_like(x),np.empty_like(x)
        native.isac_maximum(x,t,y,*x.shape,width//2)
        return y
    return ndimage.maximum_filter(x,size=(width,width),mode="nearest")

def kernel(tx, rx, lag, dual):
    if not native or not 0 <= lag < 2048 or not (ok(tx) and ok(rx)):
        return None
    if rx.shape != (200,4096) or tx.shape != ((200,2,4096) if dual else rx.shape):
        return None
    out = np.zeros(10 if dual else (200,4), np.float64)
    operation = native.isac_gram if dual else native.isac_scores
    operation(tx, rx, 200, 4096, int(lag), out)
    return out.view(np.complex128) if dual else out
